"""Offline prototype: retain VXSE53 ordering across process restarts.

The database contains only ordering metadata, never a cached intensity.
A caller must assess source coverage and freshness separately.
"""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Sequence

from jma_series import SeriesBulletin, SeriesKey, apply_bulletin

_MAX_SERIES = 4096
_MAX_BATCH = 128
_FIELDS = ("title", "editorial_office", "status", "event_id")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS vxse53_order_v1 (
    title TEXT NOT NULL,
    editorial_office TEXT NOT NULL,
    status TEXT NOT NULL,
    event_id TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('published','cancelled','unavailable','conflict')),
    digest TEXT NOT NULL,
    PRIMARY KEY(title, editorial_office, status, event_id)
)
"""
_KEY = " AND ".join(field + " = ?" for field in _FIELDS)


class StoreCapacityError(ValueError):
    """State could not be stored without discarding an earlier series."""


def record_batch(path: Path, batch: Sequence[SeriesBulletin], *,
                 existing_only: bool = False) -> dict[SeriesKey, SeriesBulletin]:
    """Commit a batch before returning its latest-in-series records.

    If only an older bulletin was seen, the returned newer stored record has
    observation=None, even if its metadata says published. Missing database,
    an empty batch, or a storage failure never proves current source coverage.
    Propagate storage errors so the caller can show verification unavailable.
    """
    if len(batch) > _MAX_BATCH:
        raise StoreCapacityError("Too many bulletins in one batch")
    if not batch:
        return {}
    # mode=rw checks existence atomically at open, unlike path.exists().
    target = path.absolute().as_uri() + "?mode=rw" if existing_only else path
    with closing(sqlite3.connect(target, timeout=2, uri=existing_only)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not existing_only:
            db.execute(_SCHEMA)
        results: dict[SeriesKey, SeriesBulletin] = {}
        before = {}
        for bulletin in batch:
            if any(not value or len(value) > 256 for value in bulletin.key):
                raise ValueError("Unsupported series key")
            if bulletin.key not in before:
                row = db.execute(
                    "SELECT issued_at, state, digest FROM vxse53_order_v1 WHERE " + _KEY,
                    bulletin.key,
                ).fetchone()
                before[bulletin.key] = row
                if row is not None:
                    stamp, state, digest = row
                    issued_at = datetime.fromisoformat(stamp)
                    if issued_at.tzinfo is None:
                        raise ValueError("Stored bulletin timestamp is unzoned")
                    results[bulletin.key] = SeriesBulletin(
                        bulletin.key, issued_at.astimezone(timezone.utc), state, None, digest)
            # The actual same-byte bulletin can supply details that were never stored.
            previous = results.get(bulletin.key)
            if (previous is not None and previous.state == "published"
                    and bulletin.issued_at == previous.issued_at
                    and bulletin.digest == previous.digest):
                results[bulletin.key] = bulletin
            else:
                apply_bulletin(results, bulletin)
        count, = db.execute("SELECT count(*) FROM vxse53_order_v1").fetchone()
        if count + sum(row is None for row in before.values()) > _MAX_SERIES:
            raise StoreCapacityError("No safe eviction policy is configured")
        for key, item in results.items():
            values = (item.issued_at.astimezone(timezone.utc).isoformat(), item.state, item.digest)
            if values != before[key]:
                db.execute(
                    """INSERT INTO vxse53_order_v1 VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(title, editorial_office, status, event_id) DO UPDATE SET
                    issued_at=excluded.issued_at, state=excluded.state, digest=excluded.digest""",
                    (*key, *values),
                )
    return results
