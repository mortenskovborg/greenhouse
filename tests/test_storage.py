"""SQLite storage tests."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest

from greenhouse.storage import Storage


class StorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="greenhouse-storage-")
        self.db_path = os.path.join(self.tmpdir, "test.db")

    def test_creates_db_and_tables(self) -> None:
        with Storage(self.db_path):
            pass
        self.assertTrue(os.path.exists(self.db_path))
        conn = sqlite3.connect(self.db_path)
        tables = {row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        self.assertIn("sensor_readings", tables)
        self.assertIn("actuator_events", tables)
        conn.close()

    def test_wal_mode_enabled(self) -> None:
        with Storage(self.db_path):
            pass
        conn = sqlite3.connect(self.db_path)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")
        conn.close()

    def test_record_and_read_readings(self) -> None:
        with Storage(self.db_path) as s:
            s.record_reading("temperature_c", 22.5)
            s.record_reading("temperature_c", 23.0)
            s.record_reading("soil_moisture", 0.4)
            recent = s.recent_readings("temperature_c", limit=10)
            self.assertEqual(len(recent), 2)
            # most recent first
            self.assertEqual(recent[0][1], 23.0)
            self.assertEqual(recent[1][1], 22.5)

    def test_record_and_read_events(self) -> None:
        with Storage(self.db_path) as s:
            s.record_event("fan", "on", "temp>28C")
            s.record_event("fan", "off", "temp<26C")
            events = s.recent_events("fan", limit=10)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0][1], "off")
            self.assertEqual(events[1][1], "on")

    def test_create_if_not_exists_is_idempotent(self) -> None:
        with Storage(self.db_path) as s:
            s.record_reading("temperature_c", 22.5)
        # Reopen, should not blow away data
        with Storage(self.db_path) as s:
            recent = s.recent_readings("temperature_c", limit=10)
            self.assertEqual(len(recent), 1)


if __name__ == "__main__":
    unittest.main()
