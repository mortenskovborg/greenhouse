"""Hardware-free unit tests for the control loop. We drive a FakeClock so cooldown
and burst timing are deterministic."""

from __future__ import annotations

import os
import tempfile
import unittest

from greenhouse.config import ControlConfig
from greenhouse.controller import Controller
from greenhouse.hardware import (
    ClimateReading,
    FakeClimateSensor,
    FakeRelay,
    FakeSoilSensor,
)
from greenhouse.storage import Storage


class FakeClock:
    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt


def _make_controller(
    config: ControlConfig | None = None,
) -> tuple[Controller, FakeClimateSensor, FakeSoilSensor, FakeRelay, FakeRelay, Storage, FakeClock, str]:
    cfg = config or ControlConfig(
        fan_on_temp_c=28.0,
        fan_off_temp_c=26.0,
        soil_dry_threshold=0.65,
        sample_interval_s=30.0,
        pump_burst_s=5.0,
        pump_cooldown_s=60.0,
    )
    climate = FakeClimateSensor(temp_c=22.0, humidity_pct=50.0)
    soil = FakeSoilSensor(value=0.4)  # wet by default
    fan = FakeRelay()
    pump = FakeRelay()
    tmpdir = tempfile.mkdtemp(prefix="greenhouse-test-")
    db_path = os.path.join(tmpdir, "test.db")
    storage = Storage(db_path)
    clock = FakeClock(t=1000.0)
    controller = Controller(climate, soil, fan, pump, storage, cfg, monotonic_clock=clock)
    return controller, climate, soil, fan, pump, storage, clock, db_path


class FanHysteresisTests(unittest.TestCase):
    def test_fan_turns_on_above_threshold(self) -> None:
        ctrl, climate, _, fan, _, _, _, _ = _make_controller()
        ctrl.safe_startup()
        self.assertFalse(fan.is_on)
        climate.next_reading = ClimateReading(temp_c=29.0, humidity_pct=50.0)
        ctrl.tick()
        self.assertTrue(fan.is_on)

    def test_fan_does_not_flap_in_hysteresis_band(self) -> None:
        ctrl, climate, _, fan, _, _, _, _ = _make_controller()
        ctrl.safe_startup()
        # warm it up
        climate.next_reading = ClimateReading(temp_c=29.0, humidity_pct=50.0)
        ctrl.tick()
        self.assertTrue(fan.is_on)
        # 27C is in the hysteresis band — fan stays on
        climate.next_reading = ClimateReading(temp_c=27.0, humidity_pct=50.0)
        ctrl.tick()
        self.assertTrue(fan.is_on)
        # below the off threshold — fan turns off
        climate.next_reading = ClimateReading(temp_c=25.5, humidity_pct=50.0)
        ctrl.tick()
        self.assertFalse(fan.is_on)
        # back into the band — fan stays off
        climate.next_reading = ClimateReading(temp_c=27.5, humidity_pct=50.0)
        ctrl.tick()
        self.assertFalse(fan.is_on)

    def test_fan_off_at_lower_threshold(self) -> None:
        ctrl, climate, _, fan, _, _, _, _ = _make_controller()
        ctrl.safe_startup()
        climate.next_reading = ClimateReading(temp_c=30.0, humidity_pct=50.0)
        ctrl.tick()
        climate.next_reading = ClimateReading(temp_c=25.0, humidity_pct=50.0)
        ctrl.tick()
        self.assertFalse(fan.is_on)


class PumpBurstTests(unittest.TestCase):
    def test_pump_fires_when_soil_dry(self) -> None:
        ctrl, _, soil, _, pump, _, _, _ = _make_controller()
        ctrl.safe_startup()
        soil.value = 0.8  # dry
        ctrl.tick()
        self.assertTrue(pump.is_on)

    def test_pump_burst_ends_after_burst_duration(self) -> None:
        ctrl, _, soil, _, pump, _, clock, _ = _make_controller()
        ctrl.safe_startup()
        soil.value = 0.8
        ctrl.tick()
        self.assertTrue(pump.is_on)
        clock.advance(5.0)
        # Soil still dry but pump should turn off because the burst expired
        ctrl.tick()
        self.assertFalse(pump.is_on)

    def test_pump_respects_cooldown(self) -> None:
        ctrl, _, soil, _, pump, _, clock, _ = _make_controller()
        ctrl.safe_startup()
        soil.value = 0.8
        ctrl.tick()
        clock.advance(5.0)  # burst ends
        ctrl.tick()
        self.assertFalse(pump.is_on)

        # Still dry, but inside cooldown window — should NOT fire again
        clock.advance(30.0)
        ctrl.tick()
        self.assertFalse(pump.is_on)

        # Past cooldown — should fire
        clock.advance(40.0)  # total 70s after burst end
        ctrl.tick()
        self.assertTrue(pump.is_on)

    def test_pump_does_not_fire_when_wet(self) -> None:
        ctrl, _, soil, _, pump, _, _, _ = _make_controller()
        ctrl.safe_startup()
        soil.value = 0.3  # wet
        ctrl.tick()
        self.assertFalse(pump.is_on)


class SensorFailureTests(unittest.TestCase):
    def test_skipped_climate_reading_does_not_change_fan(self) -> None:
        ctrl, climate, _, fan, _, _, _, _ = _make_controller()
        ctrl.safe_startup()
        climate.next_reading = ClimateReading(temp_c=30.0, humidity_pct=50.0)
        ctrl.tick()
        self.assertTrue(fan.is_on)
        # Now sensor returns None — fan should stay on
        climate.should_fail = True
        ctrl.tick()
        self.assertTrue(fan.is_on)

    def test_skipped_soil_reading_does_not_change_pump(self) -> None:
        ctrl, _, soil, _, pump, _, _, _ = _make_controller()
        ctrl.safe_startup()
        soil.value = None
        ctrl.tick()
        self.assertFalse(pump.is_on)

    def test_loop_continues_when_only_one_sensor_fails(self) -> None:
        ctrl, climate, soil, fan, pump, _, _, _ = _make_controller()
        ctrl.safe_startup()
        # climate fine, soil broken
        climate.next_reading = ClimateReading(temp_c=30.0, humidity_pct=50.0)
        soil.value = None
        ctrl.tick()
        self.assertTrue(fan.is_on)  # climate side still worked
        self.assertFalse(pump.is_on)


class StartupSafetyTests(unittest.TestCase):
    def test_startup_forces_actuators_off(self) -> None:
        ctrl, _, _, fan, pump, _, _, _ = _make_controller()
        fan.on()
        pump.on()
        ctrl.safe_startup()
        self.assertFalse(fan.is_on)
        self.assertFalse(pump.is_on)

    def test_shutdown_forces_actuators_off(self) -> None:
        ctrl, _, _, fan, pump, _, _, _ = _make_controller()
        fan.on()
        pump.on()
        ctrl.safe_shutdown()
        self.assertFalse(fan.is_on)
        self.assertFalse(pump.is_on)


class PersistenceTests(unittest.TestCase):
    def test_readings_and_events_are_persisted(self) -> None:
        ctrl, climate, soil, _, _, storage, _, _ = _make_controller()
        ctrl.safe_startup()
        climate.next_reading = ClimateReading(temp_c=29.5, humidity_pct=60.0)
        soil.value = 0.8
        ctrl.tick()
        temps = storage.recent_readings("temperature_c", limit=5)
        soils = storage.recent_readings("soil_moisture", limit=5)
        self.assertTrue(temps)
        self.assertEqual(temps[0][1], 29.5)
        self.assertTrue(soils)
        self.assertEqual(soils[0][1], 0.8)

        fan_events = storage.recent_events("fan", limit=5)
        pump_events = storage.recent_events("pump", limit=5)
        # startup safe state + fan turn-on
        self.assertTrue(any(action == "on" for _ts, action, _r in fan_events))
        self.assertTrue(any(action == "on" for _ts, action, _r in pump_events))


if __name__ == "__main__":
    unittest.main()
