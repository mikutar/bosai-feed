"""Bounded VXSE53 detail retrieval prototype, not wired to the live feed."""
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from threading import Lock
from http.client import HTTPException
import re
from time import monotonic
from typing import NamedTuple, Optional, Sequence
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from jma_series import SeriesBulletin, read_vxse53

_DETAIL_URL = re.compile(
    r"https://www\.data\.jma\.go\.jp/developer/xml/data/[A-Za-z0-9_-]{1,192}\.xml"
)
MAX_REQUESTS = 4
MAX_BYTES = 512 * 1024
BATCH_SECONDS = 8.0
SOCKET_SECONDS = 3.0
CACHE_SECONDS = 120
CACHE_ENTRIES = 32
FAILURE_SECONDS = 60
BUSY_SECONDS = 300
MINUTE_REQUESTS = 8
DAY_BYTES = 256 * 1024 * 1024


class DetailResult(NamedTuple):
    status: str
    bulletin: Optional[SeriesBulletin] = None
    cache_age_seconds: Optional[float] = None
    retry_seconds: Optional[float] = None
    # Process-local deadline; never serialize as a wall-clock timestamp.
    expires_monotonic: Optional[float] = None

    def remaining_seconds(self):
        if self.expires_monotonic is None:
            return 0.0
        return max(0.0, self.expires_monotonic - monotonic())


def _busy_delay(value):
    """Respect longer Retry-After values; malformed values use the local floor."""
    if value:
        value = value.strip()
        if re.fullmatch(r"[0-9]+", value):
            return max(BUSY_SECONDS, float(value))
        try:
            target = parsedate_to_datetime(value)
            # RFC 9110 section 5.6.7: obsolete asctime-date has implicit UTC.
            if target.tzinfo is None and re.fullmatch(
                r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
                r"(?: [1-9]|[0-9]{2}) [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4}", value
            ):
                target = target.replace(tzinfo=timezone.utc)
            if target.tzinfo is not None:
                return max(BUSY_SECONDS, (target - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return BUSY_SECONDS


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(req, *, timeout):
    return build_opener(_NoRedirects()).open(req, timeout=timeout)


def _fetch(url, deadline):
    req = Request(url, headers={"User-Agent": "bosai-feed/0.2",
                               "Accept-Encoding": "identity"})
    try:
        timeout = min(SOCKET_SECONDS, deadline - monotonic())
        if timeout <= 0:
            return DetailResult("deferred")
        with _open(req, timeout=timeout) as response:
            if response.status != 200 or response.geturl() != url:
                return DetailResult("failed")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                return DetailResult("failed")
            size = response.headers.get("Content-Length")
            if size is not None:
                if not re.fullmatch(r"[0-9]{1,12}", size):
                    return DetailResult("failed")
                if int(size) > MAX_BYTES:
                    return DetailResult("oversize")
            payload = bytearray()
            while monotonic() < deadline:
                chunk = response.read1(min(16384, MAX_BYTES + 1 - len(payload)))
                if monotonic() >= deadline:
                    return DetailResult("failed")
                if not chunk:
                    break
                payload.extend(chunk)
                if len(payload) > MAX_BYTES:
                    return DetailResult("oversize")
            else:
                return DetailResult("failed")
            if size is not None and len(payload) != int(size):
                return DetailResult("failed")
    except HTTPError as exc:
        exc.close()
        if exc.code in (429, 503):
            delay = _busy_delay((exc.headers or {}).get("Retry-After"))
            return DetailResult("upstream_busy", retry_seconds=delay)
        return DetailResult("failed")
    except (OSError, HTTPException, ValueError):
        return DetailResult("failed")
    try:
        text = payload.decode("utf-8")
        if "\x00" in text or "<!DOCTYPE" in text:
            return DetailResult("failed")
        bulletin = read_vxse53(bytes(payload))
    except (ValueError, LookupError):
        return DetailResult("failed")
    if bulletin is None:
        return DetailResult("unsupported")
    return DetailResult("received", bulletin)


class _DetailPool:
    """One process-local pool for the sole allowed detail origin."""

    def __init__(self, gate=None):
        self.gate = gate
        self.gate_broken = False
        self.lock = Lock()
        self.cache = {}
        self.failed_until = {}
        self.busy_until = 0.0
        self.minute = deque()
        self.day = deque()

    def _reserve(self, now):
        # Charge the maximum application body, including the oversize probe,
        # even on failure. This bounds the ledger and needs no success refund.
        while self.minute and now - self.minute[0] >= 60:
            self.minute.popleft()
        while self.day and now - self.day[0] >= 86400:
            self.day.popleft()
        if (len(self.minute) >= MINUTE_REQUESTS
                or (len(self.day) + 1) * (MAX_BYTES + 1) > DAY_BYTES):
            return False
        self.minute.append(now)
        self.day.append(now)
        return True

    def poll(self, links):
        # Serialize overlapping polls, including their cooldown and accounting.
        deadline = monotonic() + BATCH_SECONDS
        with self.lock:
            results = {}
            attempts = 0
            for url in links:
                if url in results:
                    continue
                now = monotonic()
                if not _DETAIL_URL.fullmatch(url):
                    results[url] = DetailResult("invalid_url")
                    continue
                if url in self.cache:
                    stored, bulletin = self.cache[url]
                    if 0 <= now - stored < CACHE_SECONDS:
                        results[url] = DetailResult("cached", bulletin, now - stored,
                                                    expires_monotonic=stored + CACHE_SECONDS)
                        continue
                    del self.cache[url]  # never fall back after a failed refresh
                if (now >= deadline or attempts >= MAX_REQUESTS
                        or now < self.busy_until or now < self.failed_until.get(url, 0)
                        or not self._reserve(now)):
                    results[url] = DetailResult("deferred")
                    continue
                if self.gate is not None:
                    import sqlite3
                    try:
                        admitted = not self.gate_broken and self.gate.reserve(
                            MINUTE_REQUESTS, DAY_BYTES // (MAX_BYTES + 1))
                    except (sqlite3.Error, ValueError, OSError, OverflowError):
                        admitted = False
                    if not admitted:
                        results[url] = DetailResult("deferred")
                        continue
                attempts += 1
                result = _fetch(url, deadline)
                results[url] = result
                finished = monotonic()
                self.failed_until.pop(url, None)
                if self.gate is not None:
                    try:
                        if result.status == "upstream_busy":
                            self.gate.busy(result.retry_seconds)
                        else:
                            self.gate.finish()
                    except (sqlite3.Error, ValueError, OSError, OverflowError):
                        self.gate_broken = True
                if result.status == "received":
                    if len(self.cache) >= CACHE_ENTRIES:
                        del self.cache[next(iter(self.cache))]
                    self.cache[url] = (finished, result.bulletin)
                    results[url] = result._replace(expires_monotonic=finished + CACHE_SECONDS)
                elif result.status == "upstream_busy":
                    self.busy_until = finished + result.retry_seconds
                elif result.status != "deferred":
                    # At most two minute windows of failures can be active.
                    self.failed_until = {k: t for k, t in self.failed_until.items()
                                         if t > finished}
                    self.failed_until[url] = finished + FAILURE_SECONDS
            return results


_pool = _DetailPool()


def fetch_details(links: Sequence[str]) -> dict[str, DetailResult]:
    """Fetch prioritized VXSE53 URLs. Only 'received' is a new network read.

    'cached' is historical input, never evidence of a fresh check. Neither
    status guarantees complete coverage or a current observation. Keep every
    failed/deferred status. The pool does not survive process restarts.
    """
    return _pool.poll(links)
