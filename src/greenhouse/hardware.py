"""Hardware abstraction. Real implementations use gpiozero + adafruit-circuitpython-dht;
fakes are provided for tests so the control loop can be exercised without a Pi.

The real classes import their hardware libs lazily inside __init__ so this module
imports cleanly on a dev machine without Pi drivers installed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol


log = logging.getLogger(__name__)


# --- Public protocols -----------------------------------------------------

@dataclass(frozen=True)
class ClimateReading:
    temp_c: float
    humidity_pct: float


class ClimateSensor(Protocol):
    def read(self) -> ClimateReading | None:
        """Return a fresh reading or None on transient error. Must not raise."""


class SoilSensor(Protocol):
    def read(self) -> float | None:
        """Return moisture in [0.0 wet, 1.0 dry] or None on transient error."""


class Relay(Protocol):
    def on(self) -> None: ...
    def off(self) -> None: ...
    @property
    def is_on(self) -> bool: ...


# --- Real Pi implementations ---------------------------------------------

class DHT22Sensor:
    """Wraps adafruit_dht.DHT22. DHT22 reads are flaky by design — half of them
    can fail with a RuntimeError on a quiet bus. We swallow those and return None
    so the control loop keeps ticking."""

    def __init__(self, gpio_pin: int) -> None:
        # Imported here so the module loads on dev machines without blinka.
        import adafruit_dht
        import board

        pin = getattr(board, f"D{gpio_pin}")
        # use_pulseio=False is the recommended setting on modern Pi OS images
        # because the kernel pulseio driver tends to conflict with other GPIO use.
        self._device = adafruit_dht.DHT22(pin, use_pulseio=False)

    def read(self) -> ClimateReading | None:
        try:
            t = self._device.temperature
            h = self._device.humidity
        except RuntimeError as exc:
            # Documented transient: "Checksum did not validate", "DHT sensor not found", etc.
            log.debug("DHT22 transient read error: %s", exc)
            return None
        except Exception as exc:  # pragma: no cover - hardware-only path
            log.warning("DHT22 hard read error: %s", exc)
            return None
        if t is None or h is None:
            return None
        return ClimateReading(temp_c=float(t), humidity_pct=float(h))


class MCP3008Soil:
    """Capacitive soil probe through an MCP3008 ADC, channel-addressed.

    gpiozero.MCP3008 returns 0.0..1.0. Capacitive probes read *higher* voltage
    when dry, which means MCP3008.value is closer to 1.0 when dry — matches the
    SoilSensor protocol directly.
    """

    def __init__(self, channel: int) -> None:
        from gpiozero import MCP3008
        self._device = MCP3008(channel=channel)

    def read(self) -> float | None:
        try:
            return float(self._device.value)
        except Exception as exc:  # pragma: no cover - hardware-only path
            log.warning("MCP3008 read error: %s", exc)
            return None


class GpioRelay:
    """5V relay module driven by a single GPIO line. Most cheap modules trigger
    on LOW, so we expose an `active_high` flag — gpiozero handles the inversion
    via `OutputDevice(active_high=...)`. We force OFF in __init__ so the relay
    starts in a known-safe state before the controller runs its own startup
    safety pass."""

    def __init__(self, gpio_pin: int, active_high: bool = False) -> None:
        from gpiozero import OutputDevice
        self._device = OutputDevice(
            gpio_pin,
            active_high=active_high,
            initial_value=False,  # OFF regardless of active_high
        )

    def on(self) -> None:
        self._device.on()

    def off(self) -> None:
        self._device.off()

    @property
    def is_on(self) -> bool:
        return bool(self._device.value)


# --- Fakes (for tests) ----------------------------------------------------

class FakeClimateSensor:
    """Deterministic climate sensor. Set `next_reading` to control what read() returns,
    or set `should_fail` to simulate a transient error."""

    def __init__(self, temp_c: float = 22.0, humidity_pct: float = 50.0) -> None:
        self.next_reading: ClimateReading | None = ClimateReading(temp_c, humidity_pct)
        self.should_fail = False
        self.read_count = 0

    def read(self) -> ClimateReading | None:
        self.read_count += 1
        if self.should_fail:
            return None
        return self.next_reading


class FakeSoilSensor:
    def __init__(self, value: float = 0.4) -> None:
        self.value: float | None = value
        self.read_count = 0

    def read(self) -> float | None:
        self.read_count += 1
        return self.value


class FakeRelay:
    def __init__(self) -> None:
        self._on = False
        self.transitions: list[bool] = []

    def on(self) -> None:
        if not self._on:
            self.transitions.append(True)
        self._on = True

    def off(self) -> None:
        if self._on:
            self.transitions.append(False)
        self._on = False

    @property
    def is_on(self) -> bool:
        return self._on
