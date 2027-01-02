"""Offline response serialization over one cached Atom snapshot."""
from unittest import TestCase, mock
from tempfile import TemporaryDirectory
from pathlib import Path
import app
from jma_detail import DetailResult
from jma_series import read_vxse53
from jma_series_store import record_batch
from test_jma_series import data


class DetailProjection(TestCase):
    def test_expiry_and_ordering_do_not_mutate_atom(self):
        atom = {"entries":[{"url":"quake","observation_detail":{"state":"not_fetched"}},
                           {"url":"weather"}]}
        with TemporaryDirectory() as tmp, mock.patch.object(app,"cache",atom), \
                mock.patch.object(app,"last_refresh",119), mock.patch("app.time.monotonic",return_value=119):
            path=Path(tmp)/"order.sqlite"
            b=read_vxse53(data())
            newer=read_vxse53(data("2026-01-01T01:05:00Z"))
            result=DetailResult("cached",b,expires_monotonic=120)
            def project(r, accepted):
                response=app.get_data({"quake":(r,accepted)})
                self.assertEqual(response["entries"][1],{"url":"weather"})
                self.assertEqual(atom["entries"][0]["observation_detail"]["state"],"not_fetched")
                detail=response["entries"][0]["observation_detail"]
                self.assertLessEqual(detail.keys(),{"state","issued_at","remaining_ms"})
                return detail
            accepted=record_batch(path,[b])[b.key]
            with mock.patch("jma_detail.monotonic",return_value=119):
                self.assertEqual(project(result,accepted)["remaining_ms"],1000)
                self.assertEqual(project(result,accepted)["state"],"accepted_report")
            with mock.patch("jma_detail.monotonic",return_value=120):
                self.assertEqual(project(result,accepted)["state"],"expired")
            for why in ("failed","deferred"):
                self.assertEqual(project(DetailResult(why),None)["state"],why)
            record_batch(path,[newer])
            self.assertEqual(project(result,record_batch(path,[b])[b.key])["state"],"unverified")
            cancel=read_vxse53(data("2026-01-01T01:06:00Z",info_type="取消",body=False))
            record_batch(path,[cancel])
            self.assertEqual(project(result,record_batch(path,[b])[b.key])["state"],"cancelled")

    def test_restored_snapshot_is_not_evidence_of_continuity(self):
        old = read_vxse53(data())
        cancel = read_vxse53(data("2026-01-01T01:06:00Z", info_type="取消", body=False))
        with TemporaryDirectory() as tmp:
            live = Path(tmp) / "live.sqlite"
            restored = Path(tmp) / "restored.sqlite"
            record_batch(live, [old])
            restored.write_bytes(live.read_bytes())  # closed, pre-cancellation snapshot
            record_batch(live, [cancel], existing_only=True)
            self.assertEqual(record_batch(live, [old], existing_only=True)[old.key], cancel)
            self.assertEqual(record_batch(restored, [old], existing_only=True)[old.key], old)
        atom = {"entries": [{"url": "quake", "observation_detail": {"state": "not_fetched"}}]}
        with mock.patch.object(app, "cache", atom), mock.patch.object(app, "last_refresh", 100), \
                mock.patch("app.time.monotonic", return_value=100):
            self.assertEqual(app.get_data()["entries"][0]["observation_detail"], {"state": "not_fetched"})
