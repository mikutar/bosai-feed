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
            g.finish()
            self.assertFalse(DetailGate(g.path, lambda:1001).reserve(1,2))
            g2 = DetailGate(g.path, lambda:1061)
            self.assertTrue(g2.reserve(1,2))
            g2.finish()
            self.assertFalse(DetailGate(g.path, lambda:1122).reserve(1,2))

    def test_process_death_and_failed_busy_commit(self):
        import subprocess
        import sys
        worker = """
import os, sqlite3, sys
from pathlib import Path
from unittest.mock import patch
from detail_gate import DetailGate
from jma_detail import DetailResult, _DetailPool
from test_jma_detail import url
path, mode, now = sys.argv[1:]
g = DetailGate(path, lambda:int(now))
if mode == 'failed':
    # Real database rejection after reservation, before committing Retry-After.
    with sqlite3.connect(path) as db:
        db.execute("CREATE TRIGGER reject BEFORE UPDATE OF until_s ON gate BEGIN SELECT RAISE(ABORT,'failed'); END")
def fetch(*_):
    if mode == 'killed':
        import signal
        os.kill(os.getpid(), signal.SIGKILL)
    return DetailResult('upstream_busy', retry_seconds=600)
with patch('jma_detail._fetch', side_effect=fetch) as f:
    key = url(2 if mode == 'probe' else 1)
    r = _DetailPool(g).poll([key])[key]
    print(r.status, r.bulletin, f.call_count, flush=True)
os._exit(0)
"""
        root = Path(__file__).resolve().parents[1]
        import os
        import signal
        env = dict(os.environ, PYTHONPATH=str(root)+os.pathsep+str(root/"tests"))
        for mode in ("killed", "failed", "busy"):
            with self.subTest(mode=mode), TemporaryDirectory() as d:
                path = Path(d)/"gate.db"
                DetailGate(path).initialize()
                def run(m, t):
                    return subprocess.run([sys.executable,"-c",worker,str(path),m,str(t)],
                                          capture_output=True,text=True,env=env,timeout=10)
                first = run(mode,1000)
                self.assertEqual(first.returncode,-signal.SIGKILL if mode=="killed" else 0, first.stderr)
                early = run("probe",1599)
                self.assertEqual(early.stdout.strip(), "deferred None 0", early.stderr)
                later = run("probe",1600)
                self.assertEqual(later.stdout.strip(), "upstream_busy None 1" if mode=="busy"
                                 else "deferred None 0", later.stderr)
