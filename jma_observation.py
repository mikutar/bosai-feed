"""Read Nagoya ward references from the observation section of one VXSE53 report.

This module is not connected to the feed or UI. It neither computes current
conditions nor reconciles corrections/cancellations across reports.
"""
from typing import NamedTuple, Optional
from xml.etree.ElementTree import Element

_NS = {
    "r": "http://xml.kishou.go.jp/jmaxml1/",
    "h": "http://xml.kishou.go.jp/jmaxml1/informationBasis1/",
    "s": "http://xml.kishou.go.jp/jmaxml1/body/seismology1/",
}
_TYPES = {
    "Pref/Code": "地震情報／都道府県等",
    "Pref/Area/Code": "地震情報／細分区域",
    "Pref/Area/City/Code": "気象・地震・火山情報／市町村等",
}
# JMA 2026-12-10 individual code archive, earthquake workbook sheet 24.
# City here is the ward-level observation unit, not the weather city code.
_NAGOYA_WARDS = frozenset(str(2310000 + 100 * i) for i in range(1, 17))
# JMA VXSE53 product guide II.33: its observation maxima start at 1.
_BELOW_PENDING_THRESHOLD = frozenset(("1", "2", "3", "4"))
_INTENSITIES = _BELOW_PENDING_THRESHOLD | {"5-", "5+", "6-", "6+", "7"}
_PENDING = "震度５弱以上未入電"


class WardObservation(NamedTuple):
    code: str
    received_max_intensity: Optional[str]
    pending: bool  # The flag is not a measured intensity.


class ObservationMatch(NamedTuple):
    kind: str  # ward, region, not_listed, or unavailable
    wards: tuple[WardObservation, ...] = ()

    @property
    def ward_codes(self) -> tuple[str, ...]:
        """Explicit ward references, including wards with only pending observations."""
        return tuple(ward.code for ward in self.wards)


def _text(node: Element, path: str) -> str:
    return node.findtext(path, default="", namespaces=_NS).strip()


def nagoya_vxse53_observation(report: Element) -> ObservationMatch:
    """Classify a parsed report, not a live event. Absence never implies safety."""
    unavailable = ObservationMatch("unavailable")
    if (
        report.tag != f"{{{_NS['r']}}}Report"
        or _text(report, "r:Control/r:Title") != "震源・震度に関する情報"
        or _text(report, "r:Control/r:Status") != "通常"
        or _text(report, "h:Head/h:InfoKind") != "地震情報"
        or _text(report, "h:Head/h:InfoType") != "発表"
    ):
        return unavailable

    sections = report.findall("s:Body/s:Intensity/s:Observation", _NS)
    if len(sections) != 1:
        return unavailable
    observation = sections[0]
    for xpath, code_type in _TYPES.items():
        definitions = observation.findall(f"s:CodeDefine/s:Type[@xpath='{xpath}']", _NS)
        if len(definitions) != 1 or (definitions[0].text or "").strip() != code_type:
            return unavailable

    wards: dict[str, WardObservation] = {}
    broad = False
    prefectures = observation.findall("s:Pref", _NS)
    if not prefectures:
        return unavailable
    for prefecture in prefectures:
        if _text(prefecture, "s:Code") != "23":
            continue
        for area in prefecture.findall("s:Area", _NS):
            if _text(area, "s:Code") != "451":
                continue
            broad |= _text(area, "s:MaxInt") in _INTENSITIES
            for city in area.findall("s:City", _NS):
                code = _text(city, "s:Code")
                if code not in _NAGOYA_WARDS:
                    continue
                maxima = city.findall("s:MaxInt", _NS)
                conditions = city.findall("s:Condition", _NS)
                if code in wards or len(maxima) > 1 or len(conditions) > 1:
                    return unavailable
                value = _text(city, "s:MaxInt")
                pending = _text(city, "s:Condition") == _PENDING
                if conditions and not pending:
                    return unavailable
                if maxima and value not in _INTENSITIES:
                    return unavailable
                if pending and maxima and value not in _BELOW_PENDING_THRESHOLD:
                    return unavailable
                if not maxima and not pending:
                    return unavailable
                wards[code] = WardObservation(code, value or None, pending)
    if wards:
        return ObservationMatch("ward", tuple(wards[code] for code in sorted(wards)))
    return ObservationMatch("region" if broad else "not_listed")
