"""Hardware-free demo. Drives the Controller through a scripted scenario with
Fake sensors and prints the journal logs + the SQLite contents. Useful for
sanity-checking the control logic on any laptop before flashing a Pi.

Run:  PYTHONPATH=src python3 scripts/demo.py
"""

from __future__ import annotations

import logging
import os
import sqlite3
import sys
import tempfile

# Make `greenhouse` importable when run from repo root without `uv sync`.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from greenhouse.config import ControlConfig
from greenhouse.controller import Controller
from greenhouse.hardware import (
    ClimateReading,
    FakeClimateSensor,
    FakeRelay,
    FakeSoilSensor,
)
from greenhouse.storage import Storage


class ScriptedClock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")

    tmpdir = tempfile.mkdtemp(prefix="greenhouse-demo-")
    db_path = os.path.join(tmpdir, "demo.db")

    climate = FakeClimateSensor(temp_c=22.0, humidity_pct=55.0)
    soil = FakeSoilSensor(value=0.4)
    fan = FakeRelay()
    pump = FakeRelay()
    storage = Storage(db_path)
    clock = ScriptedClock()

    cfg = ControlConfig(
        fan_on_temp_c=28.0,
        fan_off_temp_c=26.0,
        soil_dry_threshold=0.65,
        sample_interval_s=30.0,
        pump_burst_s=5.0,
        pump_cooldown_s=60.0,
    )
    controller = Controller(climate, soil, fan, pump, storage, cfg, monotonic_clock=clock)

    print("\n=== Safe startup ===")
    controller.safe_startup()

    print("\n=== Scenario: temperature ramp ===")
    for temp in [22.0, 25.0, 27.0, 28.5, 29.0, 27.5, 26.5, 25.5, 24.0]:
        climate.next_reading = ClimateReading(temp_c=temp, humidity_pct=55.0)
        print(f"  -- tick with temp={temp}C, fan_on_before={fan.is_on}")
        controller.tick()
        print(f"     fan_on_after={fan.is_on}")
        clock.advance(30.0)

    print("\n=== Scenario: soil drying out, pump should burst then cool down ===")
    soil.value = 0.8  # dry
    for i in range(8):
        print(f"  -- tick {i}: soil={soil.value}, pump_on_before={pump.is_on}, clock={clock.t:.1f}")
        controller.tick()
        print(f"     pump_on_after={pump.is_on}")
        clock.advance(10.0)

    controller.safe_shutdown()

    print("\n=== sensor_readings (last 10) ===")
    conn = sqlite3.connect(db_path)
    for row in conn.execute(
        "SELECT timestamp, sensor_name, value FROM sensor_readings ORDER BY id DESC LIMIT 10"
    ):
        print(" ", row)

    print("\n=== actuator_events (all) ===")
    for row in conn.execute(
        "SELECT timestamp, actuator_name, action, trigger_reason FROM actuator_events ORDER BY id"
    ):
        print(" ", row)
    conn.close()

    print(f"\nDemo DB at: {db_path}")


if __name__ == "__main__":
    main()
