"""気象庁の公開フィードをローカルで表示する小規模サーバー。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET

BASE = Path(__file__).parent
SOURCES = {
    "気象": "https://www.data.jma.go.jp/developer/xml/feed/extra.xml",
    "地震・火山": "https://www.data.jma.go.jp/developer/xml/feed/eqvol.xml",
}
NS = {"a": "http://www.w3.org/2005/Atom"}
# これは本ツール独自の目安であり、気象庁の配信保証ではありません。
STALE_AFTER_SECONDS = 300
FUTURE_TOLERANCE_SECONDS = 60
lock = threading.Lock()
cache = {"sources": [], "entries": []}
last_refresh = 0.0


def parse_timestamp(updated):
    """Return an aware UTC timestamp, or None for an invalid source value."""
    try:
        stamp = datetime.fromisoformat(updated.replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo is not None else None
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None


def entry_sort_key(entry):
    return parse_timestamp(entry.get("updated")) or datetime.min.replace(tzinfo=timezone.utc)


def freshness(updated, now):
    """フィードの更新時刻を取得時刻と区別して評価する。"""
    stamp = parse_timestamp(updated)
    if stamp is None:
        return "unknown"
    age = (now - stamp).total_seconds()
    if age < -FUTURE_TOLERANCE_SECONDS:
        return "unknown"
    return "stale" if age > STALE_AFTER_SECONDS else "recent"


def fetch_source(item):
    category, url = item
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "bosai-feed/0.2"})
        with urllib.request.urlopen(request, timeout=15) as response:
            root = ET.fromstring(response.read())
        if root.tag != "{http://www.w3.org/2005/Atom}feed":
            raise ValueError("Atomフィードではありません")
        entries = []
        for entry in root.findall("a:entry", NS):
            link = entry.find("a:link", NS)
            href = link.get("href", "") if link is not None else ""
            if not href.startswith("https://www.data.jma.go.jp/"):
                href = ""
            entries.append({
                "category": category,
                "title": entry.findtext("a:title", default="", namespaces=NS),
                "summary": entry.findtext("a:content", default="", namespaces=NS),
                "author": entry.findtext("a:author/a:name", default="", namespaces=NS),
                "updated": entry.findtext("a:updated", default="", namespaces=NS),
                "url": href,
            })
            record = entries[-1]
            if category == "地震・火山" and any(word in record["title"] for word in ("地震", "震度", "震源")):
                # Atom freshness cannot confirm separately fetched observations.
                record["observation_detail"] = {"state": "not_fetched", "expires_at": None}
        now = datetime.now(timezone.utc)
        updated = root.findtext("a:updated", default="", namespaces=NS)
        state = freshness(updated, now)
        return {"name": category, "ok": True, "updated": updated,
                "freshness": state, "checked": now.isoformat()}, entries
    except (OSError, ValueError, ET.ParseError) as exc:
        return {"name": category, "ok": False, "freshness": "unknown",
                "checked": datetime.now(timezone.utc).isoformat(), "error": str(exc)}, []


def project_details(snapshot, observations):
    """Project verified worker results at response time, never into the Atom cache.

    observations maps the exact detail URL to (DetailResult, accepted SeriesBulletin).
    The accepted record must come from the ordering store, not the HTTP response.
    Until the durable worker is integrated the live map is empty. No derived
    intensity leaves this endpoint, even when an accepted report is available.
    """
    import math
    entries = []
    for entry in snapshot["entries"]:
        pair = observations.get(entry.get("url")) if "observation_detail" in entry else None
        if pair is None:
            entries.append(entry)
            continue
        result, accepted = pair
        detail = {"state": "unverified", "remaining_ms": 0}
        if result.status in ("failed", "deferred", "upstream_busy", "oversize"):
            detail["state"] = "failed" if result.status in ("failed", "oversize") else "deferred"
        elif result.status in ("received", "cached") and result.bulletin is not None:
            if accepted and accepted.key == result.bulletin.key and accepted.state == "cancelled":
                detail["state"] = "cancelled"
            elif (accepted == result.bulletin and accepted.state == "published"
                  and accepted.observation is not None):
                remaining = result.remaining_seconds()
                ms = int(remaining * 1000) if math.isfinite(remaining) and 0 < remaining <= 120 else 0
                detail = {"state": "accepted_report" if ms else "expired", "remaining_ms": ms,
                          "issued_at": accepted.issued_at.isoformat()}
        entries.append({**entry, "observation_detail": detail})
    return {**snapshot, "entries": entries}


def get_data(observations=None):
    global cache, last_refresh
    with lock:
        if time.monotonic() - last_refresh >= 60 or not last_refresh:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(fetch_source, SOURCES.items()))
            entries = [entry for _, group in results for entry in group]
            entries.sort(key=entry_sort_key, reverse=True)
            cache = {"sources": [status for status, _ in results], "entries": entries,
                     "retrieved": datetime.now(timezone.utc).isoformat()}
            last_refresh = time.monotonic()
        return project_details(cache, observations or {})


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body = (BASE / "index.html").read_bytes()
            content_type = "text/html; charset=utf-8"
        elif self.path == "/api/feed":
            body = json.dumps(get_data(), ensure_ascii=False).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    print("ブラウザーで http://127.0.0.1:8765 を開いてください。終了は Ctrl+C")
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
