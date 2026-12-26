"""Synthetic reports; no network and no presentation of historical data as live."""
import unittest
from xml.etree import ElementTree as ET

from jma_observation import ObservationMatch, WardObservation, nagoya_vxse53_observation


PENDING = "震度５弱以上未入電"


def report(epicenter="愛知県東部", epicenter_code="450", city_code="2310100",
           city_intensity="4", status="通常", info_type="発表", area_code="451",
           prefecture_code="23", city_type="気象・地震・火山情報／市町村等",
           area_intensity="4", include_observation=True, city_condition=None):
    # The synthetic observation and epicenter are deliberately independent.
    area_max = "" if area_intensity is None else f"<MaxInt>{area_intensity}</MaxInt>"
    city_max = "" if city_intensity is None else f"<MaxInt>{city_intensity}</MaxInt>"
    condition = "" if city_condition is None else f"<Condition>{city_condition}</Condition>"
    stations = []
    if city_intensity is not None:
        stations.append(f"<IntensityStation><Code>2310100</Code><Int>{city_intensity}</Int></IntensityStation>")
    if city_condition == PENDING:
        stations.append(f"<IntensityStation><Code>2310101</Code><Int>{PENDING}</Int></IntensityStation>")
    observation = f"""
    <Intensity><Observation>
      <CodeDefine>
        <Type xpath="Pref/Code">地震情報／都道府県等</Type>
        <Type xpath="Pref/Area/Code">地震情報／細分区域</Type>
        <Type xpath="Pref/Area/City/Code">{city_type}</Type>
      </CodeDefine>
      <Pref><Code>{prefecture_code}</Code>
        <Area><Code>{area_code}</Code>{area_max}
          <City><Code>{city_code}</Code>{city_max}{condition}
            {"".join(stations)}
          </City>
        </Area>
      </Pref>
    </Observation></Intensity>""" if include_observation else ""
    return ET.fromstring(f"""
<Report xmlns="http://xml.kishou.go.jp/jmaxml1/">
  <Control><Title>震源・震度に関する情報</Title><Status>{status}</Status></Control>
  <Head xmlns="http://xml.kishou.go.jp/jmaxml1/informationBasis1/">
    <InfoType>{info_type}</InfoType><InfoKind>地震情報</InfoKind>
  </Head>
  <Body xmlns="http://xml.kishou.go.jp/jmaxml1/body/seismology1/">
    <Earthquake><Hypocenter><Area><Name>{epicenter}</Name>
      <Code type="震央地名">{epicenter_code}</Code>
    </Area></Hypocenter></Earthquake>
    {observation}
  </Body>
</Report>""")


class NagoyaObservationTest(unittest.TestCase):
    def test_epicenter_revision_does_not_change_observation_match(self):
        for name, code in (("静岡県西部", "443"), ("愛知県東部", "450")):
            with self.subTest(name=name):
                self.assertEqual(nagoya_vxse53_observation(report(name, code)),
                                 ObservationMatch("ward", (WardObservation("2310100", "4", False),)))

    def test_epicenter_code_is_not_observation_code(self):
        self.assertEqual(nagoya_vxse53_observation(report("愛知県西部", "451",
                                                        include_observation=False)),
                         ObservationMatch("unavailable"))

    def test_region_other_city_and_station_code_do_not_confirm_nagoya_ward(self):
        for code in ("2323400", "2310000", "2311700", ""):
            with self.subTest(code=code):
                self.assertEqual(nagoya_vxse53_observation(report(city_code=code)),
                                 ObservationMatch("region"))

    def test_wrong_hierarchy_does_not_match(self):
        self.assertEqual(nagoya_vxse53_observation(report(prefecture_code="22")),
                         ObservationMatch("not_listed"))
        self.assertEqual(nagoya_vxse53_observation(report(area_code="450")),
                         ObservationMatch("not_listed"))

    def test_pending_only_is_explicit_ward_without_measured_intensity(self):
        for area_intensity in (None, "4"):
            with self.subTest(area_intensity=area_intensity):
                result = nagoya_vxse53_observation(report(
                    city_intensity=None, city_condition=PENDING,
                    area_intensity=area_intensity))
                self.assertEqual(result, ObservationMatch(
                    "ward", (WardObservation("2310100", None, True),)))
                self.assertEqual(result.ward_codes, ("2310100",))

    def test_received_four_can_coexist_with_pending_station(self):
        result = nagoya_vxse53_observation(report(city_condition=PENDING))
        self.assertEqual(result, ObservationMatch(
            "ward", (WardObservation("2310100", "4", True),)))

    def test_non_nagoya_pending_never_confirms_nagoya_ward(self):
        for options, expected in (
            ({"city_code": "2323400", "area_intensity": "4"}, "region"),
            ({"city_code": "2323400", "area_intensity": None}, "not_listed"),
            ({"prefecture_code": "22"}, "not_listed"),
            ({"area_code": "450"}, "not_listed"),
        ):
            with self.subTest(options=options):
                self.assertEqual(nagoya_vxse53_observation(report(
                    city_intensity=None, city_condition=PENDING, **options)),
                    ObservationMatch(expected))

    def test_unknown_missing_or_inconsistent_ward_data_is_unavailable(self):
        for intensity, condition in (
            (None, None), ("", None), ("不明", None), ("0", None),
            ("不明", PENDING), ("0", PENDING), ("5-", PENDING),
            (None, "未入電"), ("4", "未入電"),
        ):
            with self.subTest(intensity=intensity, condition=condition):
                self.assertEqual(nagoya_vxse53_observation(report(
                    city_intensity=intensity, city_condition=condition)),
                    ObservationMatch("unavailable"))

    def test_pending_and_received_in_different_wards_remain_separate(self):
        value = report(city_condition=PENDING, area_intensity="5-")
        ns = "http://xml.kishou.go.jp/jmaxml1/body/seismology1/"
        area = value.find(f".//{{{ns}}}Area[{{{ns}}}City]")
        city = ET.SubElement(area, f"{{{ns}}}City")
        ET.SubElement(city, f"{{{ns}}}Code").text = "2310200"
        ET.SubElement(city, f"{{{ns}}}MaxInt").text = "5-"
        self.assertEqual(nagoya_vxse53_observation(value), ObservationMatch(
            "ward", (WardObservation("2310100", "4", True),
                     WardObservation("2310200", "5-", False))))

    def test_duplicate_ward_or_condition_is_unavailable(self):
        ns = "http://xml.kishou.go.jp/jmaxml1/body/seismology1/"
        for duplicate in ("City", "Condition", "MaxInt"):
            with self.subTest(duplicate=duplicate):
                value = report(city_condition=PENDING)
                area = value.find(f".//{{{ns}}}Area[{{{ns}}}City]")
                city = area.find(f"{{{ns}}}City")
                parent = area if duplicate == "City" else city
                parent.append(parent.find(f"{{{ns}}}{duplicate}"))
                self.assertEqual(nagoya_vxse53_observation(value),
                                 ObservationMatch("unavailable"))

    def test_unsupported_or_non_live_report_unavailable(self):
        for options in ({"status": "訓練"}, {"status": "試験"}, {"info_type": "取消"},
                        {"info_type": "訂正"}, {"city_type": "震度観測点"}):
            with self.subTest(options=options):
                self.assertEqual(nagoya_vxse53_observation(report(**options)),
                                 ObservationMatch("unavailable"))

    def test_unrelated_xml_unavailable(self):
        self.assertEqual(nagoya_vxse53_observation(ET.fromstring("<Report/>")),
                         ObservationMatch("unavailable"))
