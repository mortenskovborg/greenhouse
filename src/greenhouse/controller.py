"""Control loop. Reads sensors, applies hysteresis to the fan, pulses the pump
with bounded burst + cooldown, and persists everything to SQLite.

Design notes
------------
- Single synchronous loop. gpiozero and adafruit_dht are blocking and the
  workload (3 sensors, 2 actuators, one greenhouse) is trivial. Threads/async
  would be premature complexity for this phase.
- Time is injected via `monotonic_clock` so the pump cooldown/burst can be
  unit-tested deterministically. Production uses time.monotonic.
- A single transient sensor failure (read() -> None) does NOT change actuator
  state — we just skip the reading and try again next tick. The actuators
  remain in whatever state the last good reading left them.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from .config import ControlConfig, DEFAULT_CONFIG
from .hardware import ClimateSensor, Relay, SoilSensor
from .storage import Storage


log = logging.getLogger(__name__)


@dataclass
class ControllerState:
    """In-memory state the loop keeps between ticks."""

    pump_on_until: float | None = None         # monotonic deadline to turn pump off
    pump_cooldown_until: float = 0.0           # monotonic time when pump may fire again
    last_fan_action: str | None = None         # for change-only logging
    last_pump_action: str | None = None


class Controller:
    def __init__(
        self,
        climate: ClimateSensor,
        soil: SoilSensor,
        fan: Relay,
        pump: Relay,
        storage: Storage,
        config: ControlConfig = DEFAULT_CONFIG,
        monotonic_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.climate = climate
        self.soil = soil
        self.fan = fan
        self.pump = pump
        self.storage = storage
        self.config = config
        self._now = monotonic_clock
        self.state = ControllerState()

    # --- Safety ----------------------------------------------------------

    def safe_startup(self) -> None:
        """Drive both actuators OFF before entering the loop. Idempotent."""
        self.fan.off()
        self.pump.off()
        self.state.pump_on_until = None
        self.state.pump_cooldown_until = 0.0
        self._record_event("fan", "off", "startup_safe_state")
        self._record_event("pump", "off", "startup_safe_state")
        log.info("Safe startup: fan and pump forced OFF")

    def safe_shutdown(self) -> None:
        """Drive both actuators OFF on shutdown."""
        try:
            self.fan.off()
            self.pump.off()
            self._record_event("fan", "off", "shutdown")
            self._record_event("pump", "off", "shutdown")
            log.info("Safe shutdown: fan and pump forced OFF")
        except Exception as exc:  # pragma: no cover - defensive only
            log.error("Error during safe shutdown: %s", exc)

    # --- Tick ------------------------------------------------------------

    def tick(self) -> None:
        """Run one iteration of the control logic. Public for testing."""
        now = self._now()

        # 1. Read climate. Skip on transient failure.
        reading = self.climate.read()
        if reading is None:
            log.debug("Skipping tick: climate sensor returned no reading")
        else:
            self.storage.record_reading("temperature_c", reading.temp_c)
            self.storage.record_reading("humidity_pct", reading.humidity_pct)
            self._apply_fan_policy(reading.temp_c)

        # 2. Read soil. Skip on transient failure.
        soil_value = self.soil.read()
        if soil_value is None:
            log.debug("Skipping tick: soil sensor returned no reading")
        else:
            self.storage.record_reading("soil_moisture", soil_value)
            self._apply_pump_policy(soil_value, now)

        # 3. Pump burst expiry runs every tick regardless of sensor health —
        #    we never want to leave the pump on past its deadline.
        self._maybe_stop_pump_burst(now)

    # --- Policies --------------------------------------------------------

    def _apply_fan_policy(self, temp_c: float) -> None:
        cfg = self.config
        if temp_c > cfg.fan_on_temp_c and not self.fan.is_on:
            self.fan.on()
            self._record_event("fan", "on", f"temp {temp_c:.2f}C > {cfg.fan_on_temp_c}C")
            log.info("Fan ON (temp=%.2fC > %.1fC)", temp_c, cfg.fan_on_temp_c)
        elif temp_c < cfg.fan_off_temp_c and self.fan.is_on:
            self.fan.off()
            self._record_event("fan", "off", f"temp {temp_c:.2f}C < {cfg.fan_off_temp_c}C")
            log.info("Fan OFF (temp=%.2fC < %.1fC)", temp_c, cfg.fan_off_temp_c)
        # else: inside the hysteresis band — leave fan as it was.

    def _apply_pump_policy(self, soil_value: float, now: float) -> None:
        cfg = self.config
        if soil_value >= cfg.soil_dry_threshold:
            # Soil is dry. Are we already pumping, or still in cooldown?
            if self.pump.is_on:
                return  # burst already in flight; expiry handler will stop it
            if now < self.state.pump_cooldown_until:
                return  # too soon since last burst
            # Fire a new burst.
            self.pump.on()
            self.state.pump_on_until = now + cfg.pump_burst_s
            self._record_event(
                "pump",
                "on",
                f"soil {soil_value:.2f} >= {cfg.soil_dry_threshold} (burst {cfg.pump_burst_s}s)",
            )
            log.info(
                "Pump ON burst (soil=%.2f >= %.2f, burst=%.1fs)",
                soil_value,
                cfg.soil_dry_threshold,
                cfg.pump_burst_s,
            )

    def _maybe_stop_pump_burst(self, now: float) -> None:
        if self.pump.is_on and self.state.pump_on_until is not None and now >= self.state.pump_on_until:
            self.pump.off()
            self.state.pump_on_until = None
            self.state.pump_cooldown_until = now + self.config.pump_cooldown_s
            self._record_event(
                "pump",
                "off",
                f"burst complete; cooldown {self.config.pump_cooldown_s}s",
            )
            log.info("Pump OFF (burst complete; cooldown %.1fs)", self.config.pump_cooldown_s)

    # --- Helpers ---------------------------------------------------------

    def _record_event(self, actuator: str, action: str, reason: str) -> None:
        try:
            self.storage.record_event(actuator, action, reason)
        except Exception as exc:  # pragma: no cover - defensive only
            # Persisting an event must never crash the control loop.
            log.error("Failed to record event %s/%s: %s", actuator, action, exc)

    # --- Run forever -----------------------------------------------------

    def run_forever(self, stop_event=None) -> None:
        """Run until stop_event.is_set() (if provided) or process is killed.

        Sleeps `sample_interval_s` between ticks. If a tick raises an
        unexpected exception we log and continue — the systemd unit will
        eventually restart us if things stay broken."""
        log.info(
            "Greenhouse controller starting: fan@%s, pump@%s, sample=%.1fs",
            getattr(self.fan, "_device", "?"),
            getattr(self.pump, "_device", "?"),
            self.config.sample_interval_s,
        )
        self.safe_startup()
        try:
            while True:
                if stop_event is not None and stop_event.is_set():
                    break
                try:
                    self.tick()
                except Exception as exc:
                    log.exception("Unhandled error in control tick: %s", exc)
                if stop_event is not None:
                    if stop_event.wait(self.config.sample_interval_s):
                        break
                else:
                    time.sleep(self.config.sample_interval_s)
        finally:
            self.safe_shutdown()
