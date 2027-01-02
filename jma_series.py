"""In-memory VXSE53 bulletin ordering. This module does not infer live conditions."""
from datetime import datetime, timezone
from hashlib import sha256
import re
from typing import NamedTuple, Optional
from xml.etree import ElementTree as ET

from jma_observation import ObservationMatch, nagoya_vxse53_observation

_CONTROL = "{http://xml.kishou.go.jp/jmaxml1/}"
_HEAD = "{http://xml.kishou.go.jp/jmaxml1/informationBasis1/}"
_TITLE = "震源・震度に関する情報"
_STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})")


class SeriesKey(NamedTuple):
    title: str
    editorial_office: str
    status: str
    event_id: str


class SeriesBulletin(NamedTuple):
    key: SeriesKey
    issued_at: datetime
    state: str  # published, unavailable, cancelled, or conflict
    observation: Optional[ObservationMatch]
    digest: str


def _single(node, tag):
    elements = node.findall(tag)
    if len(elements) != 1:
        raise ValueError(f"Expected one {tag}")
    return elements[0]


def _required(node, tag):
    element = _single(node, tag)
    value = (element.text or "").strip()
    if not value or len(element):
        raise ValueError(f"Invalid {tag}")
    return value


def read_vxse53(data: bytes) -> Optional[SeriesBulletin]:
    """Read a bounded input supplied by the caller, regardless of arrival time.

    Other products and training/test reports return None. Malformed envelopes
    raise ValueError; callers must not interpret that as successful coverage.
    """
    try:
        report = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("Unreadable bulletin XML") from exc
    if report.tag != _CONTROL + "Report":
        raise ValueError("Not a JMA Report")
    control = _single(report, _CONTROL + "Control")
    title = _required(control, _CONTROL + "Title")
    if title != _TITLE:
        return None
    status = _required(control, _CONTROL + "Status")
    if status in ("訓練", "試験"):
        return None
    if status != "通常":
        raise ValueError("Unknown status")

    head = _single(report, _HEAD + "Head")
    if _required(head, _HEAD + "InfoKind") != "地震情報":
        raise ValueError("Unexpected InfoKind")
    key = SeriesKey(title, _required(control, _CONTROL + "EditorialOffice"),
                    status, _required(head, _HEAD + "EventID"))
    raw_stamp = _required(control, _CONTROL + "DateTime")
    if not _STAMP.fullmatch(raw_stamp):
        raise ValueError("Invalid or unzoned Control DateTime")
    try:
        issued_at = datetime.fromisoformat(raw_stamp.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid Control DateTime") from exc

    observation = None
    info_type = _required(head, _HEAD + "InfoType")
    if info_type == "取消":
        state = "cancelled"
    elif info_type == "発表":
        result = nagoya_vxse53_observation(report)
        state = "published" if result.kind != "unavailable" else "unavailable"
        observation = result if state == "published" else None
    else:
        # Scoped, but not a supported publication. Never fall back to older data.
        state = "unavailable"
    return SeriesBulletin(key, issued_at, state, observation, sha256(data).hexdigest())


def apply_bulletin(series: dict[SeriesKey, SeriesBulletin],
                   bulletin: SeriesBulletin) -> None:
    """Retain the newest envelope for its exact series, including cancellations.

    An exact byte replay is idempotent. Different bytes at the same instant
    are conservatively unresolved; do not pick a winner by arrival order.
    """
    previous = series.get(bulletin.key)
    if previous is None or bulletin.issued_at > previous.issued_at:
        series[bulletin.key] = bulletin
    elif (bulletin.issued_at == previous.issued_at and previous.state != "conflict"
          and bulletin.digest != previous.digest):
        series[bulletin.key] = SeriesBulletin(
            bulletin.key, bulletin.issued_at, "conflict", None, "")
