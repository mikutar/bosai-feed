"""Synthetic offline regression tests; none of these bulletins are live."""
from itertools import permutations
import unittest
from xml.etree import ElementTree as ET

from jma_series import apply_bulletin, read_vxse53
from test_jma_observation import report

R = "{http://xml.kishou.go.jp/jmaxml1/}"
H = "{http://xml.kishou.go.jp/jmaxml1/informationBasis1/}"


def data(stamp="2026-01-01T01:00:00Z", event="20260101005900", office="気象庁本庁",
         info_type="発表", status="通常", serial="99", body=True, title=None):
    root = report(info_type=info_type, status=status, include_observation=body)
    control = root.find(R + "Control")
    head = root.find(H + "Head")
    ET.SubElement(control, R + "DateTime").text = stamp
    ET.SubElement(control, R + "EditorialOffice").text = office
    ET.SubElement(head, H + "EventID").text = event
    ET.SubElement(head, H + "Serial").text = serial
    if title is not None:
        control.find(R + "Title").text = title
    return ET.tostring(root, encoding="utf-8")


def replay(*items):
    series = {}
    for payload in items:
        bulletin = read_vxse53(payload)
        if bulletin is not None:
            apply_bulletin(series, bulletin)
    return series


class SeriesTest(unittest.TestCase):
    def test_cancel_wins_every_order_and_replay(self):
        first = data()
        second = data("2026-01-01T01:03:00Z", serial="1")
        cancel = data("2026-01-01T01:05:00Z", info_type="取消", body=False, serial="1")
        for order in permutations((first, second, cancel)):
            with self.subTest(order=order.index(cancel)):
                state, = replay(*order, cancel, first).values()
                self.assertEqual(state, read_vxse53(cancel))
                self.assertEqual(state.state, "cancelled")
                self.assertIsNone(state.observation)

    def test_newer_simplified_body_does_not_reuse_old_observation(self):
        old = data()
        new = data("2026-01-01T10:03:00+09:00", body=False)
        for order in ((old, new), (new, old)):
            state, = replay(*order).values()
            self.assertEqual((state.state, state.observation), ("unavailable", None))

    def test_equal_instant_conflict_never_picks_one_report(self):
        first = data()
        cancel = data("2026-01-01T10:00:00+09:00", info_type="取消", body=False)
        self.assertEqual(replay(first, first), replay(first))
        for order in ((first, cancel), (cancel, first)):
            state, = replay(*order, first).values()
            self.assertEqual((state.state, state.observation), ("conflict", None))
            newer = data("2026-01-01T01:01:00Z", body=False)
            self.assertEqual(replay(*order, newer), replay(newer))

    def test_cancel_does_not_cross_office_event_or_product(self):
        normal = data()
        other_office = data(office="大阪管区気象台")
        other_event = data(event="20260101005800")
        cancel = data("2026-01-01T01:05:00Z", info_type="取消", body=False)
        different_product = data(title="震源に関する情報", info_type="取消")
        training = data(status="訓練", info_type="取消")
        states = replay(normal, other_office, other_event, cancel, different_product, training)
        self.assertEqual(len(states), 3)
        self.assertEqual(states[read_vxse53(normal).key].state, "cancelled")
        for outside in (other_office, other_event):
            self.assertEqual(states[read_vxse53(outside).key].state, "published")

    def test_unknown_information_type_leaves_latest_unavailable(self):
        revised = data("2026-01-01T01:05:00Z", info_type="訂正")
        state, = replay(data(), revised).values()
        self.assertEqual((state.state, state.observation), ("unavailable", None))

    def test_unscoped_or_invalid_envelope_is_not_a_successful_read(self):
        duplicate = ET.fromstring(data())
        ET.SubElement(duplicate.find(H + "Head"), H + "EventID").text = "duplicate"
        for payload in (data(stamp="2026-01-01T01:00:00"),
                        data(stamp="2026-02-30T01:00:00Z"),
                        data(event=""), data(office=""), ET.tostring(duplicate), b"<bad"):
            with self.subTest(payload=payload[:50]):
                with self.assertRaises(ValueError):
                    read_vxse53(payload)
