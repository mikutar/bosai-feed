import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import app

class FreshnessTest(unittest.TestCase):
    def test_freshness(self):
        now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        for stamp, expected in [
            ("2026-12-07T11:59:00Z", "recent"),
            ("2026-12-07T20:55:00+09:00", "recent"),
            ("2026-12-07T11:54:59Z", "stale"),
            ("2026-12-07T12:02:00Z", "unknown"),
            ("2026-12-07T12:00:00", "unknown"),
            ("", "unknown"),
            ("invalid", "unknown"),
        ]:
            with self.subTest(stamp=stamp):
                self.assertEqual(app.freshness(stamp, now), expected)

    def test_chronological_sort(self):
        entries = [
            {"updated": "2026-12-07T21:00:00+09:00"},
            {"updated": "2026-12-07T12:01:00Z"},
            {"updated": "2026-12-07T23:59:00"},
            {"updated": "invalid"},
        ]
        ordered = sorted(entries, key=app.entry_sort_key, reverse=True)
        self.assertEqual(ordered[:2], [entries[1], entries[0]])
        self.assertEqual(ordered[2:], entries[2:])

    @patch("app.urllib.request.urlopen")
    def test_invalid_response_not_success(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = b"<html/>"
        status, entries = app.fetch_source(("test", "https://example.invalid/feed"))
        self.assertFalse(status["ok"])
        self.assertEqual(entries, [])

    @patch("app.urllib.request.urlopen", side_effect=OSError("offline"))
    def test_failed_response(self, _):
        status, entries = app.fetch_source(("test", "https://example.invalid/feed"))
        self.assertFalse(status["ok"])
        self.assertEqual(entries, [])

    @patch("app.urllib.request.urlopen")
    def test_valid_empty_old_feed(self, open_url):
        open_url.return_value.__enter__.return_value.read.return_value = b'<feed xmlns="http://www.w3.org/2005/Atom"><updated>2000-01-01T00:00:00Z</updated></feed>'
        status, entries = app.fetch_source(("test", "https://example.invalid/feed"))
        self.assertTrue(status["ok"])
        self.assertEqual(status["freshness"], "stale")
        self.assertEqual(entries, [])

if __name__ == "__main__":
    unittest.main()
