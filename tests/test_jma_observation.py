"""Synthetic reports; no network and no presentation of historical data as live."""
import unittest
from xml.etree import ElementTree as ET

from jma_observation import ObservationMatch, nagoya_vxse53_observation


def report(epicenter="愛知県東部", epicenter_code="450", city_code="2310100",
           city_intensity="4", status="通常", info_type="発表", area_code="451",
           prefecture_code="23", city_type="気象・地震・火山情報／市町村等",
           area_intensity="4", include_observation=True):
    # The synthetic observation and epicenter are deliberately independent.
    observation = f"""
    <Intensity><Observation>
      <CodeDefine>
        <Type xpath="Pref/Code">地震情報／都道府県等</Type>
        <Type xpath="Pref/Area/Code">地震情報／細分区域</Type>
        <Type xpath="Pref/Area/City/Code">{city_type}</Type>
      </CodeDefine>
      <Pref><Code>{prefecture_code}</Code>
        <Area><Code>{area_code}</Code><MaxInt>{area_intensity}</MaxInt>
          <City><Code>{city_code}</Code><MaxInt>{city_intensity}</MaxInt>
            <IntensityStation><Code>2310100</Code><Int>4</Int></IntensityStation>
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
                                 ObservationMatch("ward", ("2310100",)))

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

    def test_invalid_intensity_does_not_confirm_ward(self):
        self.assertEqual(nagoya_vxse53_observation(report(city_intensity="")),
                         ObservationMatch("region"))
        self.assertEqual(nagoya_vxse53_observation(report(city_intensity="不明", area_intensity="")),
                         ObservationMatch("not_listed"))

    def test_unsupported_or_non_live_report_unavailable(self):
        for options in ({"status": "訓練"}, {"status": "試験"}, {"info_type": "取消"},
                        {"info_type": "訂正"}, {"city_type": "震度観測点"}):
            with self.subTest(options=options):
                self.assertEqual(nagoya_vxse53_observation(report(**options)),
                                 ObservationMatch("unavailable"))

    def test_unrelated_xml_unavailable(self):
        self.assertEqual(nagoya_vxse53_observation(ET.fromstring("<Report/>")),
                         ObservationMatch("unavailable"))
