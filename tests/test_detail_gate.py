from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase, mock
from detail_gate import DetailGate
from jma_detail import DetailResult, _DetailPool
from test_jma_detail import url


class Restart(TestCase):
    def test_reopen_after_busy(self):
        with TemporaryDirectory() as d:
            now = [1000]
            def reopen():
                return DetailGate(Path(d)/"gate.db", lambda:now[0])
            reopen().initialize()
            with mock.patch("jma_detail._fetch", return_value=DetailResult("upstream_busy", retry_seconds=600)) as fetch:
                _DetailPool(reopen()).poll([url(1)])
                now[0] += 599
                r = _DetailPool(reopen()).poll([url(2)])[url(2)]
                self.assertEqual((r.status, r.bulletin, fetch.call_count), ("deferred", None, 1))
                now[0] += 1
                _DetailPool(reopen()).poll([url(2)])
                self.assertEqual(fetch.call_count, 2)

    def test_missing_corrupt_and_budget(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"gate.db"
            with mock.patch("jma_detail._fetch") as fetch:
                for corrupt in (False, True):
                    if corrupt: p.write_bytes(b"not sqlite")
                    self.assertEqual(_DetailPool(DetailGate(p)).poll([url(1)])[url(1)].status, "deferred")
                fetch.assert_not_called()
            g = DetailGate(Path(d)/"another.db", lambda:1000)
            g.initialize()
            self.assertTrue(g.reserve(1, 2))
            self.assertFalse(DetailGate(g.path, lambda:1001).reserve(1,2))
            self.assertTrue(DetailGate(g.path, lambda:1061).reserve(1,2))
            self.assertFalse(DetailGate(g.path, lambda:1122).reserve(1,2))
