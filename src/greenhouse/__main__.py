"""Greenhouse controller entrypoint. Wires real hardware to the Controller and runs forever.

Run via systemd (see deploy/greenhouse.service) or directly: `python -m greenhouse`.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading

from . import __version__
from .config import (
    DEFAULT_CONFIG,
    DB_PATH,
    DHT_GPIO,
    FAN_RELAY_GPIO,
    PUMP_RELAY_GPIO,
    RELAY_ACTIVE_HIGH,
    SOIL_ADC_CHANNEL,
)
from .controller import Controller
from .hardware import DHT22Sensor, GpioRelay, MCP3008Soil
from .storage import Storage


log = logging.getLogger("greenhouse")


def _configure_logging() -> None:
    # journald picks up stdout/stderr from the systemd unit, so we just write
    # plain text without timestamps — journald adds its own.
    logging.basicConfig(
        level=logging.INFO,
        format="%(name)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )


def main() -> int:
    _configure_logging()
    log.info("greenhouse v%s starting", __version__)

    storage = Storage(DB_PATH)
    climate = DHT22Sensor(gpio_pin=DHT_GPIO)
    soil = MCP3008Soil(channel=SOIL_ADC_CHANNEL)
    fan = GpioRelay(FAN_RELAY_GPIO, active_high=RELAY_ACTIVE_HIGH)
    pump = GpioRelay(PUMP_RELAY_GPIO, active_high=RELAY_ACTIVE_HIGH)

    controller = Controller(climate, soil, fan, pump, storage, DEFAULT_CONFIG)

    stop = threading.Event()

    def _handle_signal(signum, _frame):
        log.info("Received signal %d, stopping", signum)
        stop.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        controller.run_forever(stop_event=stop)
    finally:
        storage.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
