# greenhouse

Raspberry Pi greenhouse controller — Phase 1. A small Python service that:

- Reads temperature + humidity (DHT22).
- Reads soil moisture (capacitive probe through an MCP3008 ADC).
- Drives a fan and a pump through 5V relays.
- Runs a simple-threshold control loop with hysteresis on the fan and a bounded burst + cooldown on the pump.
- Persists every reading and every actuator state change to SQLite.
- Runs as a `systemd` unit that survives reboot and restarts on failure.

No web UI in this phase — that's [FIRA-6 / Phase 2](/FIRA/issues/FIRA-6).

## Hardware (defaults — confirm against your setup)

| Role | Model | Notes |
| --- | --- | --- |
| Compute | Raspberry Pi 4 (or 3B+, Zero 2 W) running 64-bit Raspberry Pi OS Bookworm | Pi 5 also fine. |
| Temp/humidity | DHT22 (AM2302) | Single-wire digital, 10kΩ pull-up on data line recommended. |
| Soil moisture | Capacitive Soil Moisture Sensor v1.2/v2.0 (analogue out) | Buy capacitive, not resistive — resistive probes corrode. |
| ADC | Microchip MCP3008 (8-channel SPI ADC) | Needed because the Pi has no analogue inputs. |
| Relay board | 2-channel 5V relay module (active-LOW) | Most cheap modules are active-LOW; bootstrap defaults assume this. Set `RELAY_ACTIVE_HIGH=True` in `src/greenhouse/config.py` if yours is active-HIGH. |
| Fan | 12V brushless fan switched through one relay channel | External 12V supply for the fan — do NOT power the fan from the Pi's 5V. |
| Pump | 12V (or mains via SSR) water pump switched through the other relay channel | External supply for the pump too. Mains? Use a properly enclosed SSR or contactor, not the included relay. |

### Default pin map (BCM)

| Signal | GPIO | Notes |
| --- | --- | --- |
| DHT22 data | GPIO 4 | 10kΩ pull-up to 3.3V on the data line. |
| Fan relay | GPIO 17 | Active LOW by default. |
| Pump relay | GPIO 27 | Active LOW by default. |
| MCP3008 SPI | CE0 (`/dev/spidev0.0`) | DIN→GPIO 10 (MOSI), DOUT→GPIO 9 (MISO), CLK→GPIO 11 (SCLK), CS→GPIO 8 (CE0). |
| Soil probe | MCP3008 channel 0 | Tie probe `+` to 3.3V (NOT 5V — MCP3008 inputs go to the Pi's ADC reading). |

The pin map and thresholds live in `src/greenhouse/config.py` and are constants for Phase 1. Phase 2 makes them configurable through the web UI.

See [`docs/hardware.md`](docs/hardware.md) for wiring details, calibration steps, and gotchas.

## Control logic

- Fan: turns ON when `temperature > 28°C`, turns OFF when `temperature < 26°C`. The 2°C hysteresis band stops the relay clicking when temperature hovers right at the threshold.
- Pump: when soil moisture reading ≥ `0.65` (capacitive probe: higher = drier), runs the pump for `5s`, then enforces a `60s` cooldown before it can fire again.
- Sample interval: every `30s`.
- Sensor read failures are tolerated: a single bad read just skips that tick. Actuators keep their previous state.
- On startup and shutdown, both relays are forced OFF before/after the loop runs.

All thresholds are constants in `config.py` for v1 — change them there and restart the service to retune.

## OS image

Tested target: **Raspberry Pi OS Bookworm, 64-bit, Lite**. Use the official Raspberry Pi Imager to flash it:

1. Download [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. Pick **Raspberry Pi OS (other) → Raspberry Pi OS Lite (64-bit)**.
3. Click the gear icon to preconfigure SSH, Wi‑Fi, hostname (`greenhouse`), and a user account.
4. Flash to the SD card, slot it into the Pi, power on, and SSH in.

## Bring-up from zero

On the Pi, with internet access:

```bash
git clone https://github.com/firstone/greenhouse.git
cd greenhouse
sudo bash deploy/bootstrap.sh
```

Or, single line:

```bash
curl -fsSL https://raw.githubusercontent.com/firstone/greenhouse/main/deploy/bootstrap.sh | sudo bash
```

The bootstrap script:

- installs system packages (python3, sqlite, libgpiod, build deps),
- installs `uv` into `/usr/local/bin`,
- creates the `greenhouse` system user and adds it to `gpio`, `spi`, `i2c`,
- enables SPI in `/boot/firmware/config.txt` if it isn't already (reboot once after first install),
- clones the repo to `/opt/greenhouse` and runs `uv sync`,
- installs and enables `deploy/greenhouse.service` and starts it.

If SPI was off before, the script enables it — reboot once after the first run:

```bash
sudo reboot
```

## Verifying it's working

```bash
# Service running?
sudo systemctl status greenhouse

# Live logs:
sudo journalctl -u greenhouse -f

# Recent readings:
sudo sqlite3 /var/lib/greenhouse/greenhouse.db \
  "SELECT timestamp, sensor_name, value FROM sensor_readings ORDER BY id DESC LIMIT 20;"

# Recent actuator events:
sudo sqlite3 /var/lib/greenhouse/greenhouse.db \
  "SELECT timestamp, actuator_name, action, trigger_reason FROM actuator_events ORDER BY id DESC LIMIT 20;"
```

### Smoke tests (acceptance)

These match the [acceptance bar in FIRA-5](/FIRA/issues/FIRA-5):

1. **Service is up.** `systemctl status greenhouse` shows `active (running)`.
2. **Fan hysteresis.** Either warm the DHT22 with a hand cupped around it, or temporarily lower `FAN_ON_TEMP_C` to `20.0` in `config.py` and restart the service. Watch the journal: `Fan ON (temp=…)` once the threshold is crossed, then `Fan OFF (temp=…)` once temperature drops below `FAN_OFF_TEMP_C`. The fan should *not* flap when temperature wobbles inside the band.
3. **Pump burst + cooldown.** Either touch the soil probe to a dry rag, or temporarily lower `SOIL_DRY_THRESHOLD` to `0.1` in `config.py` and restart. You should see a 5-second burst followed by 60 seconds of nothing, regardless of how dry the sensor stays. Repeat to confirm.
4. **Persistence.** Run the `sqlite3` queries above and confirm rows are landing.

## Development

Run the tests on any machine (no Pi hardware required — the controller is mocked):

```bash
uv sync --all-extras
uv run pytest -v
```

Layout:

```
greenhouse/
├── deploy/
│   ├── bootstrap.sh        # one-line installer
│   └── greenhouse.service  # systemd unit
├── docs/
│   └── hardware.md         # wiring, calibration, gotchas
├── src/greenhouse/
│   ├── __init__.py
│   ├── __main__.py         # entrypoint (wires real hardware to Controller)
│   ├── config.py           # thresholds, timings, pin map
│   ├── controller.py       # the control loop
│   ├── hardware.py         # sensor + relay protocols + real impls + fakes
│   └── storage.py          # SQLite wrapper
└── tests/
    ├── test_controller.py
    └── test_storage.py
```

## What's next (Phase 2 / [FIRA-6](/FIRA/issues/FIRA-6))

- LAN web UI with live status, recent history charts, manual overrides.
- Weather forecast fetch + display.
- Make thresholds configurable through the UI (persist alongside the data).
- More sensors (multiple DHT22s, light, CO2).

## License

MIT. See [LICENSE](LICENSE).
