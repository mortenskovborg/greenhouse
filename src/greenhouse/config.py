"""Phase 1 configuration. All values are constants in code; FIRA-6 makes them configurable."""

from dataclasses import dataclass


# --- Control thresholds ---------------------------------------------------

FAN_ON_TEMP_C: float = 28.0
FAN_OFF_TEMP_C: float = 26.0  # hysteresis band to prevent relay chatter

# Capacitive soil sensor on MCP3008: reading is 0.0 (wet) .. 1.0 (dry).
# 0.65 is a reasonable starting threshold for typical capacitive probes; the
# board should re-calibrate against wet/dry references on the actual setup
# (see docs/hardware.md). Phase 2 will expose this in the UI.
SOIL_DRY_THRESHOLD: float = 0.65

# --- Timings --------------------------------------------------------------

SAMPLE_INTERVAL_S: float = 30.0
PUMP_BURST_S: float = 5.0
PUMP_COOLDOWN_S: float = 60.0

# --- Pins (BCM numbering) -------------------------------------------------

DHT_GPIO: int = 4         # DHT22 data pin
FAN_RELAY_GPIO: int = 17  # 5V relay channel 1 (active LOW)
PUMP_RELAY_GPIO: int = 27 # 5V relay channel 2 (active LOW)

# MCP3008 over SPI: defaults to /dev/spidev0.0 (CE0). The soil probe sits on
# ADC channel 0.
SOIL_ADC_CHANNEL: int = 0

# Most cheap 5V relay modules trigger on LOW. If your relay board is
# active-HIGH instead, flip this to True.
RELAY_ACTIVE_HIGH: bool = False

# --- Storage --------------------------------------------------------------

DB_PATH: str = "/var/lib/greenhouse/greenhouse.db"


@dataclass(frozen=True)
class ControlConfig:
    """Bundle of tuning knobs the controller actually reads. Keeping it as a
    dataclass lets tests construct alternate configs without monkeypatching
    module-level constants."""

    fan_on_temp_c: float = FAN_ON_TEMP_C
    fan_off_temp_c: float = FAN_OFF_TEMP_C
    soil_dry_threshold: float = SOIL_DRY_THRESHOLD
    sample_interval_s: float = SAMPLE_INTERVAL_S
    pump_burst_s: float = PUMP_BURST_S
    pump_cooldown_s: float = PUMP_COOLDOWN_S


DEFAULT_CONFIG = ControlConfig()
