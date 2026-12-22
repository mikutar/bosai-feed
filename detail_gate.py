"""Opt-in restart-persistent admission ledger for a single detail worker.

Provision once, never recreate missing state on normal startup. No bulletin
or URL is stored. Not an Atom budget and not wired into production polling.
"""
from contextlib import closing
from pathlib import Path
import sqlite3
import time


class DetailGate:
    def __init__(self, path, clock=time.time):
        self.path = Path(path).resolve()
        self.clock = clock

    def initialize(self):
        self.path.touch(exist_ok=False)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript("""
                BEGIN;
                CREATE TABLE gate(id INTEGER PRIMARY KEY CHECK(id=1), until_s INTEGER NOT NULL, last_s INTEGER NOT NULL);
                INSERT INTO gate VALUES(1,0,0);
                CREATE TABLE attempts(at_s INTEGER NOT NULL);
                COMMIT;
            """)

    def _change(self, delay, minute, day):
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=0.25)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = int(self.clock())
            row = db.execute("SELECT until_s,last_s FROM gate WHERE id=1").fetchone()
            if not row or any(type(v) is not int or v < 0 for v in row) or now < row[1]:
                raise ValueError("unusable gate state")
            if delay is not None:
                import math
                until = max(row[0], math.ceil(self.clock() + delay))
                db.execute("UPDATE gate SET until_s=?,last_s=? WHERE id=1", (until, now))
                return True
            db.execute("UPDATE gate SET last_s=? WHERE id=1", (now,))
            if now < row[0]:
                return False
            db.execute("DELETE FROM attempts WHERE at_s < ?", (now-86400,))
            n, m = db.execute("SELECT count(*),count(CASE WHEN at_s >= ? THEN 1 END) FROM attempts", (now-60,)).fetchone()
            if n >= day or m >= minute:
                return False
            db.execute("INSERT INTO attempts VALUES(?)", (now,))
            return True

    def reserve(self, minute, day):
        return self._change(None, minute, day)

    def busy(self, seconds):
        self._change(seconds, 0, 0)
