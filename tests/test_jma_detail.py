"""Offline detail fetch checks; no requests to a real endpoint."""
from io import BytesIO
from unittest import TestCase, mock
from urllib.error import HTTPError

from jma_detail import MAX_REQUESTS, _NoRedirects, fetch_details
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
            with mock.patch("jma_detail.MAX_BYTES", 10), mock.patch(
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
                result = fetch_details([url(1)])[url(1)]
                self.assertEqual((result.status, result.bulletin), (status, None))

    def test_batch_deadline_defers_an_unattempted_link(self):
        with mock.patch("jma_detail.monotonic", side_effect=[0.0, 9.0]), mock.patch("jma_detail._open") as op:
            self.assertEqual(fetch_details([url(1)])[url(1)].status, "deferred")
        op.assert_not_called()
