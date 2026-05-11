"""SQLite persistence for sensor readings and actuator events. Create-if-not-exists
schema, WAL mode, no migrations."""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


log = logging.getLogger(__name__)


SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    sensor_name TEXT NOT NULL,
    value REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sensor_readings_ts ON sensor_readings(timestamp);
CREATE INDEX IF NOT EXISTS idx_sensor_readings_name_ts ON sensor_readings(sensor_name, timestamp);

CREATE TABLE IF NOT EXISTS actuator_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    actuator_name TEXT NOT NULL,
    action TEXT NOT NULL,
    trigger_reason TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_actuator_events_ts ON actuator_events(timestamp);
"""


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Storage:
    """Thin SQLite wrapper. One connection per Storage instance, used from a
    single thread (the control loop). Phase 2 may need a separate read-only
    connection for the web UI."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, isolation_level=None)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # pragma: no cover
            pass

    def __enter__(self) -> "Storage":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- Writes -----------------------------------------------------------

    def record_reading(self, sensor_name: str, value: float) -> None:
        self._conn.execute(
            "INSERT INTO sensor_readings(timestamp, sensor_name, value) VALUES (?, ?, ?)",
            (_utcnow_iso(), sensor_name, float(value)),
        )

    def record_event(self, actuator_name: str, action: str, trigger_reason: str) -> None:
        self._conn.execute(
            "INSERT INTO actuator_events(timestamp, actuator_name, action, trigger_reason) "
            "VALUES (?, ?, ?, ?)",
            (_utcnow_iso(), actuator_name, action, trigger_reason),
        )

    # --- Reads (useful for tests + ad-hoc inspection) ---------------------

    def recent_readings(self, sensor_name: str, limit: int = 10) -> list[tuple[str, float]]:
        cur = self._conn.execute(
            "SELECT timestamp, value FROM sensor_readings "
            "WHERE sensor_name = ? ORDER BY id DESC LIMIT ?",
            (sensor_name, limit),
        )
        return list(cur.fetchall())

    def recent_events(self, actuator_name: str, limit: int = 10) -> list[tuple[str, str, str]]:
        cur = self._conn.execute(
            "SELECT timestamp, action, trigger_reason FROM actuator_events "
            "WHERE actuator_name = ? ORDER BY id DESC LIMIT ?",
            (actuator_name, limit),
        )
        return list(cur.fetchall())


@contextmanager
def open_storage(db_path: str | Path) -> Iterator[Storage]:
    storage = Storage(db_path)
    try:
        yield storage
    finally:
        storage.close()
