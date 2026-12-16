"""Bounded VXSE53 detail retrieval prototype, not wired to the live feed."""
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
MAX_BYTES = 256 * 1024
BATCH_SECONDS = 8.0
SOCKET_SECONDS = 3.0


class DetailResult(NamedTuple):
    status: str
    bulletin: Optional[SeriesBulletin] = None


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
        return DetailResult("upstream_busy" if exc.code in (429, 503) else "failed")
    except (OSError, HTTPException, ValueError):
        return DetailResult("failed")
    try:
        text = payload.decode("utf-8")
        if "\x00" in text or "<!DOCTYPE" in text:
            return DetailResult("failed")
        bulletin = read_vxse53(bytes(payload))
    except ValueError:
        return DetailResult("failed")
    if bulletin is None:
        return DetailResult("unsupported")
    return DetailResult("received", bulletin)


def fetch_details(links: Sequence[str]) -> dict[str, DetailResult]:
    """Fetch only preselected VXSE53 candidates, at most once per unique URL.

    Input order is the caller's priority; it is not bulletin chronology.
    Only received means a scoped envelope was read, not that coverage or
    observations are current. Preserve failed/deferred results in the caller.
    """
    results = {}
    attempts = 0
    busy = False
    deadline = monotonic() + BATCH_SECONDS
    for url in links:
        if url in results:
            continue
        if not _DETAIL_URL.fullmatch(url):
            result = DetailResult("invalid_url")
        elif busy or attempts >= MAX_REQUESTS or monotonic() >= deadline:
            result = DetailResult("deferred")
        else:
            attempts += 1
            result = _fetch(url, deadline)
            busy = result.status == "upstream_busy"
        results[url] = result
    return results
