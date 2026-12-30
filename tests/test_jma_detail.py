"""Offline detail fetch checks; no requests to a real endpoint."""
from io import BytesIO
from unittest import TestCase, mock
from urllib.error import HTTPError

from jma_detail import _DetailPool, MAX_REQUESTS, _NoRedirects, fetch_details
from test_jma_series import data


def url(i):
    return f"https://www.data.jma.go.jp/developer/xml/data/fixture_{i}_VXSE53.xml"


class Response(BytesIO):
    status = 200

    def __init__(self, address, payload, headers=None):
        super().__init__(payload)
        self.address = address
        self.headers = headers or {}

    def geturl(self):
        return self.address


class DetailTest(TestCase):
    def setUp(self):
        patch = mock.patch("jma_detail._pool", _DetailPool())
        patch.start()
        self.addCleanup(patch.stop)

    def test_success_and_deduplication(self):
        with mock.patch("jma_detail._open", return_value=Response(url(1), data())) as op:
            result, = fetch_details([url(1), url(1)]).values()
        self.assertEqual(op.call_count, 1)
        self.assertEqual((result.status, result.bulletin.state), ("received", "published"))

    def test_wrong_origin_path_or_query_is_not_requested(self):
        links = ["https://example.org/report.xml",
                 "https://www.data.jma.go.jp/developer/xml/feed/eqvol.xml",
                 url(1) + "?unexpected=1"]
        with mock.patch("jma_detail._open") as op:
            self.assertEqual({r.status for r in fetch_details(links).values()}, {"invalid_url"})
        op.assert_not_called()

    def test_no_redirects_and_no_content_from_another_url(self):
        self.assertIsNone(_NoRedirects().redirect_request(None, None, 302, "", {}, url(2)))
        with mock.patch("jma_detail._open", return_value=Response(url(2), data())):
            self.assertEqual(fetch_details([url(1)])[url(1)].status, "failed")

    def test_stop_after_request_budget(self):
        links = [url(i) for i in range(MAX_REQUESTS + 1)]
        with mock.patch("jma_detail._open", side_effect=TimeoutError) as op:
            result = fetch_details(links)
        self.assertEqual(op.call_count, MAX_REQUESTS)
        self.assertEqual([r.status for r in result.values()], ["failed"] * MAX_REQUESTS + ["deferred"])

    def test_rate_limit_defers_other_links_without_retry(self):
        error = HTTPError(url(1), 429, "rate limited", {}, BytesIO())
        with mock.patch("jma_detail._open", side_effect=error) as op:
            result = fetch_details([url(1), url(2)])
        self.assertEqual(op.call_count, 1)
        self.assertEqual([r.status for r in result.values()], ["upstream_busy", "deferred"])

    def test_content_length_and_stream_caps(self):
        for headers in ({}, {"Content-Length": "11"}):
            with mock.patch("jma_detail._pool", _DetailPool()), mock.patch("jma_detail.MAX_BYTES", 10), mock.patch(
                "jma_detail._open", return_value=Response(url(1), b" " * 11, headers)
            ):
                self.assertEqual(fetch_details([url(1)])[url(1)].status, "oversize")
        with mock.patch("jma_detail._open", return_value=Response(
            url(1), data(), {"Content-Length": str(len(data()) + 1)}
        )):
            self.assertEqual(fetch_details([url(1)])[url(1)].status, "failed")

    def test_malformed_and_unrelated_report_are_not_a_successful_read(self):
        for body, status in ((b"<broken", "failed"),
                             (data(title="震源に関する情報"), "unsupported")):
            with mock.patch("jma_detail._open", return_value=Response(url(1), body)):
                result = _DetailPool().poll([url(1)])[url(1)]
                self.assertEqual((result.status, result.bulletin), (status, None))

    def test_batch_deadline_defers_an_unattempted_link(self):
        with mock.patch("jma_detail.monotonic", side_effect=[0.0, 9.0]), mock.patch("jma_detail._open") as op:
            self.assertEqual(fetch_details([url(1)])[url(1)].status, "deferred")
        op.assert_not_called()


class PollTest(TestCase):
    def setUp(self):
        self.pool = _DetailPool()
        self.now = 0.0
        for patch in (mock.patch("jma_detail._pool", self.pool),
                      mock.patch("jma_detail.monotonic", side_effect=lambda: self.now)):
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch("jma_detail._open", side_effect=lambda req, **kw:
                           Response(req.full_url, data()))
        self.open = patch.start()
        self.addCleanup(patch.stop)

    def read(self, i):
        return fetch_details([url(i)])[url(i)]

    def test_hit_is_not_new_confirmation_and_cannot_extend_ttl(self):
        original = self.read(1)
        self.assertEqual(original.remaining_seconds(), 120)
        for self.now in (45, 119):
            hit = self.read(1)
            self.assertEqual((hit.status, hit.cache_age_seconds), ("cached", self.now))
            self.assertEqual(hit.bulletin, original.bulletin)
            self.assertEqual(hit.expires_monotonic, original.expires_monotonic)
            self.assertEqual(hit.remaining_seconds(), 120 - self.now)
        self.assertEqual(self.open.call_count, 1)
        self.now = 120
        self.assertEqual(hit.remaining_seconds(), 0)
        self.assertEqual(original.remaining_seconds(), 0)
        self.open.side_effect = TimeoutError
        failed = self.read(1)
        self.assertEqual((failed.status, failed.bulletin), ("failed", None))
        self.assertIsNone(self.read(1).bulletin)

    def test_ordered_store_does_not_confirm_old_success_after_detail_failure(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from jma_series_store import record_batch

        with TemporaryDirectory() as folder:
            path = Path(folder) / "order.sqlite"
            current = data("2026-01-01T01:05:00Z")
            later = data("2026-01-01T01:08:00Z")
            self.open.side_effect = [Response(url(1), current), TimeoutError,
                                     Response(url(1), data()), Response(url(2), later),
                                     Response(url(3), data("2026-01-01T01:09:00Z", info_type="取消", body=False)),
                                     Response(url(4), current)]
            def accepted(index):
                result = self.read(index)
                self.assertEqual(result.status, "received")
                return record_batch(path, [result.bulletin])[result.bulletin.key]

            first = accepted(1)
            self.assertIsNotNone(first.observation)
            self.now = 120
            failed = self.read(1)
            self.assertEqual((failed.status, failed.bulletin), ("failed", None))
            self.now = 180
            older = accepted(1)
            self.assertEqual(older.issued_at, first.issued_at)
            self.assertIsNone(older.observation)
            newer = accepted(2)
            self.assertGreater(newer.issued_at, first.issued_at)
            self.assertIsNotNone(newer.observation)
            self.assertEqual(accepted(3).state, "cancelled")
            ignored = accepted(4)
            self.assertEqual((ignored.state, ignored.observation), ("cancelled", None))

    def test_cache_capacity_and_no_extra_charge_on_hit(self):
        with mock.patch("jma_detail.CACHE_ENTRIES", 2):
            for i in (1, 2, 3, 2, 1):
                self.read(i)
        self.assertEqual(len(self.pool.cache), 2)
        self.assertEqual(len(self.pool.day), 4)
        self.assertEqual(self.open.call_count, 4)

    def test_failure_only_pauses_its_own_url(self):
        self.open.side_effect = [TimeoutError, Response(url(2), data()), Response(url(1), data())]
        self.assertEqual(self.read(1).status, "failed")
        self.now = 59
        self.assertEqual(self.read(1).status, "deferred")
        self.assertEqual(self.read(2).status, "received")
        self.now = 60
        self.assertEqual(self.read(1).status, "received")

    def test_retry_after_applies_across_urls_and_polls(self):
        self.open.side_effect = [
            HTTPError(url(1), 503, "busy", {"Retry-After": "600"}, BytesIO()),
            Response(url(2), data())]
        self.assertEqual(self.read(1).status, "upstream_busy")
        self.now = 599
        self.assertEqual(self.read(2).status, "deferred")
        self.now = 600
        self.assertEqual(self.read(2).status, "received")
        self.assertEqual(self.open.call_count, 2)

    def test_asctime_retry_is_utc_across_urls(self):
        from datetime import datetime, timezone
        with mock.patch("jma_detail.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 17, 11, 25, tzinfo=timezone.utc)
            self.open.side_effect = [
                HTTPError(url(1), 503, "busy", {"Retry-After": "Thu Dec 17 11:35:00 2026"}, BytesIO()),
                Response(url(2), data())]
            self.assertEqual(self.read(1).status, "upstream_busy")
            self.now = 599
            self.assertEqual(self.read(2).status, "deferred")
            self.assertEqual(self.open.call_count, 1)
            self.now = 600
            self.assertEqual(self.read(2).status, "received")

    def test_busy_floor_even_when_retry_header_is_short_or_malformed(self):
        from jma_detail import _busy_delay
        for delay in ("2", "???", None, "Thu, 01 Jan 1970 00:00:00 GMT"):
            self.assertEqual(_busy_delay(delay), 300)
        self.assertGreater(_busy_delay("Fri, 01 Jan 2100 00:00:00 GMT"), 300)

    def test_rolling_minute_counts_failures_and_expires_individually(self):
        self.open.side_effect = TimeoutError
        with mock.patch("jma_detail.MINUTE_REQUESTS", 2):
            self.assertEqual(self.read(1).status, "failed")
            self.now = 12
            self.assertEqual(self.read(2).status, "failed")
            self.now = 59
            self.assertEqual(self.read(3).status, "deferred")
            self.now = 60
            self.assertEqual(self.read(3).status, "failed")
            self.assertEqual(self.read(4).status, "deferred")
        self.assertEqual(self.open.call_count, 3)

    def test_byte_reservation_includes_probe_and_counts_failed_reads(self):
        from jma_detail import MAX_BYTES
        self.open.side_effect = TimeoutError
        with mock.patch("jma_detail.DAY_BYTES", 2 * MAX_BYTES + 1):
            self.assertEqual(self.read(1).status, "failed")
            self.now = 86399
            self.assertEqual(self.read(2).status, "deferred")
            self.now = 86400
            self.assertEqual(self.read(2).status, "failed")
        self.assertEqual(self.open.call_count, 2)

    def test_cached_publish_does_not_supersede_newer_cancellation(self):
        from jma_series import apply_bulletin
        self.open.side_effect = [Response(url(1), data()),
                                 Response(url(2), data("2026-01-01T02:00:00Z",
                                                      info_type="取消", body=False))]
        self.read(1)
        series = {}
        results = fetch_details([url(2), url(1)])
        for result in results.values():
            apply_bulletin(series, result.bulletin)
        self.assertEqual(results[url(1)].status, "cached")
        self.assertEqual(next(iter(series.values())).state, "cancelled")

    def test_overlapping_polls_share_one_request(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered, release = Event(), Event()

        def slow(req, **kw):
            entered.set()
            self.assertTrue(release.wait(3))
            return Response(req.full_url, data())

        self.open.side_effect = slow
        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(self.read, 1)
            self.assertTrue(entered.wait(3))
            second = executor.submit(self.read, 1)
            release.set()
            self.assertEqual(first.result().status, "received")
            self.assertEqual(second.result().status, "cached")
        self.open.assert_called_once()
