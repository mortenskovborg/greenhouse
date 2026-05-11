# Hardware notes

Wiring details, calibration steps, and gotchas for the Phase 1 setup.

## Bill of materials

- Raspberry Pi 4 (or 3B+, Zero 2 W, Pi 5) + SD card + 5V/3A power supply.
- DHT22 / AM2302 temperature + humidity sensor.
- Capacitive soil moisture sensor v1.2 or v2.0.
- MCP3008 8-channel SPI ADC (DIP-16 package).
- 2-channel 5V relay module (e.g. SainSmart, KeyeStudio, or similar — confirm whether yours is active-LOW or active-HIGH).
- 12V brushless fan + matching PSU (don't run the fan off the Pi).
- 12V water pump (or a mains pump driven by a properly enclosed SSR) + matching PSU.
- A 10kΩ resistor for the DHT22 data-line pull-up.
- Hookup wire, breadboard or perfboard, and proper enclosure if this is going in a greenhouse with water and 12V.

## Pin map (BCM, default)

```
Pi GPIO 4  ──── DHT22 DATA (+ 10kΩ pull-up to 3.3V)
Pi GPIO 17 ──── Fan relay IN1
Pi GPIO 27 ──── Pump relay IN2

Pi GPIO 8  (CE0)  ──── MCP3008 CS
Pi GPIO 11 (SCLK) ──── MCP3008 CLK
Pi GPIO 10 (MOSI) ──── MCP3008 DIN
Pi GPIO 9  (MISO) ──── MCP3008 DOUT

MCP3008 VDD, VREF ──── 3.3V from Pi
MCP3008 AGND, DGND ─── GND
MCP3008 CH0  ────────  Capacitive soil sensor AOUT
Capacitive soil V+ ──── 3.3V (NOT 5V)
Capacitive soil GND ── GND

Relay VCC ──── 5V from Pi
Relay GND ──── GND
(Relay COM/NO/NC: wire the fan and pump *power* line through COM and NO so
 the relay opens the circuit when de-energised — fail safe.)
```

If your relay module is **active-HIGH**, flip `RELAY_ACTIVE_HIGH = True` in `src/greenhouse/config.py` and restart the service.

## Soil-probe calibration

The capacitive probe outputs ~1.0V (wet) to ~3.0V (dry), and the MCP3008 returns `0.0` to `1.0` accordingly. `gpiozero.MCP3008.value` already gives you the normalised reading.

The default `SOIL_DRY_THRESHOLD = 0.65` is a reasonable starting point but **you should re-calibrate against your soil and probe**:

1. Stop the service: `sudo systemctl stop greenhouse`.
2. Run a quick interactive read:
   ```bash
   sudo -u greenhouse uv run --project /opt/greenhouse python - <<'PY'
   from gpiozero import MCP3008
   import time
   probe = MCP3008(channel=0)
   for _ in range(20):
       print(round(probe.value, 3))
       time.sleep(0.5)
   PY
   ```
3. Note the reading with the probe sitting in a glass of water (your **wet baseline**) and again with it dry on the bench (your **dry baseline**).
4. Pick a threshold partway between, biased toward dry so you don't over-water. A common rule of thumb: `wet + 0.6 * (dry - wet)`.
5. Update `SOIL_DRY_THRESHOLD` in `config.py` and restart: `sudo systemctl start greenhouse`.

## DHT22 gotchas

- DHT22 reads fail intermittently — about 5–20% of the time on a quiet bus is normal. The controller treats `None` reads as "skip this tick" so this doesn't cause problems.
- If reads fail constantly, check:
  - The 10kΩ pull-up between DATA and 3.3V is in place.
  - DATA is on the GPIO listed in `config.py` (default `GPIO 4`).
  - You're using a real DHT22, not a DHT11 (the libs are similar but not interchangeable).
- `use_pulseio=False` is set in `hardware.py`. The pulseio backend conflicts with other things on modern Pi OS — leave that flag alone.

## Relay safety

- Never run mains AC through the cheap blue 5V relay boards. They're rated for low-voltage DC. If your pump is mains-powered, use a proper enclosed SSR (e.g. Fotek SSR-25DA) controlled by the Pi GPIO instead.
- Wire the fan/pump power line through **COM → NO** (not NC). That way an unpowered relay = open circuit = actuator off.
- Don't share grounds between the Pi 3.3V/5V rails and the 12V supply unless you understand what you're doing. A common ground reference for the relay logic side is fine, but the load side should be electrically isolated through the relay contacts.

## SPI prerequisites

The MCP3008 needs SPI enabled. The bootstrap script adds `dtparam=spi=on` to `/boot/firmware/config.txt` (or `/boot/config.txt` on older images) if it isn't already there. **You must reboot after first enabling SPI** before the controller can read the soil sensor.

Verify:

```bash
ls /dev/spidev*       # should show /dev/spidev0.0 and /dev/spidev0.1
```

The `greenhouse` user must be in the `spi` group — the bootstrap script handles this. Verify with `groups greenhouse`.

## Things the board needs to confirm

Surface to the board:

- Confirm Pi model + OS image — we default to **Pi 4 + Bookworm 64-bit Lite**.
- Confirm relay module polarity (active-LOW vs active-HIGH).
- Confirm pump electrical type (12V DC vs mains AC) so we use the right relay/SSR.
- Confirm the pin map matches the wiring they intend to use — if not, edit `config.py` once and we're aligned.
