"""Temporary databases and synthetic bulletins only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
import sqlite3
import subprocess
import sys

from jma_series import read_vxse53
from jma_series_store import StoreCapacityError, record_batch
from test_jma_series import data


class SeriesStoreTest(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "ordering.sqlite3"

    def test_cancel_survives_a_new_process_receiving_only_an_older_issue(self):
        cancel = read_vxse53(data("2026-01-01T01:05:00Z", info_type="取消", body=False))
        old_data = data()
        record_batch(self.path, [cancel])
        result = subprocess.run(
            [sys.executable, "-c",
             "import sys; from pathlib import Path; from jma_series import read_vxse53; "
             "from jma_series_store import record_batch; "
             "item, = record_batch(Path(sys.argv[1]), [read_vxse53(sys.stdin.buffer.read())]).values(); "
             "print(item.state, item.observation)",
             str(self.path)], input=old_data, capture_output=True, check=True,
        )
        self.assertEqual(result.stdout.strip(), b"cancelled None")

    def test_history_is_not_restored_as_a_numeric_reading(self):
        older = read_vxse53(data())
        current = read_vxse53(data("2026-01-01T01:05:00Z"))
        self.assertEqual(record_batch(self.path, [current])[current.key], current)
        stored = record_batch(self.path, [older])[current.key]
        self.assertEqual(stored.issued_at, current.issued_at)
        self.assertIsNone(stored.observation)
        self.assertEqual(record_batch(self.path, [current])[current.key], current)

    def test_unavailable_and_same_instant_conflicts_survive_reopen(self):
        older = read_vxse53(data())
        unseen = read_vxse53(data("2026-01-01T01:03:00Z", body=False))
        conflicting = read_vxse53(data("2026-01-01T01:03:00Z"))
        self.assertEqual(record_batch(self.path, [older, unseen])[older.key].state, "unavailable")
        self.assertEqual(record_batch(self.path, [older])[older.key].state, "unavailable")
        self.assertEqual(record_batch(self.path, [conflicting])[older.key].state, "conflict")
        state = record_batch(self.path, [unseen])[older.key]
        self.assertEqual((state.state, state.observation), ("conflict", None))

    def test_limit_failure_rolls_back_without_evicting_a_cancellation(self):
        cancel = read_vxse53(data("2026-01-01T01:05:00Z", info_type="取消"))
        record_batch(self.path, [cancel])
        other = read_vxse53(data(event="20260101010000"))
        newer = read_vxse53(data("2026-01-01T01:06:00Z"))
        with mock.patch("jma_series_store._MAX_SERIES", 1):
            with self.assertRaises(StoreCapacityError):
                record_batch(self.path, [newer, other])
        state = record_batch(self.path, [read_vxse53(data())])[cancel.key]
        self.assertEqual(state, cancel)

    def test_corrupt_store_is_not_silently_replaced(self):
        self.path.write_bytes(b"not a database")
        with self.assertRaises(sqlite3.DatabaseError):
            record_batch(self.path, [read_vxse53(data())])
        self.assertEqual(self.path.read_bytes(), b"not a database")

    def test_existing_only_never_bootstraps_missing_file_or_table(self):
        batch = [read_vxse53(data())]
        with self.assertRaises(sqlite3.OperationalError):
            record_batch(self.path, batch, existing_only=True)
        self.assertFalse(self.path.exists())
        self.path.touch()
        with self.assertRaises(sqlite3.OperationalError):
            record_batch(self.path, batch, existing_only=True)
        self.assertEqual(self.path.read_bytes(), b"")

    def test_existing_only_retains_cancel_and_propagates_write_failure(self):
        cancel = read_vxse53(data("2026-01-01T01:05:00Z", info_type="取消"))
        record_batch(self.path, [cancel])
        self.assertEqual(record_batch(self.path, [read_vxse53(data())],
                                      existing_only=True)[cancel.key], cancel)
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TRIGGER refuse BEFORE UPDATE ON vxse53_order_v1 "
                       "BEGIN SELECT RAISE(ABORT, 'refused'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            record_batch(self.path, [read_vxse53(data("2026-01-01T01:06:00Z"))],
                         existing_only=True)
        self.assertEqual(record_batch(self.path, [read_vxse53(data())],
                                      existing_only=True)[cancel.key], cancel)
