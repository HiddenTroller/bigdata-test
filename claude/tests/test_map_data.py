import unittest
from unittest import mock

from scripts import bldg_hub_service, building_codes, config, fire_data, regions, vworld_service
from tests import fake_upstream as fake

VIEW = (fake.LON - 0.002, fake.LAT - 0.002, fake.LON + 0.002, fake.LAT + 0.002)


class Codes(unittest.TestCase):
    def test_every_mapped_item_exists(self):
        vocabulary = set(fire_data.VOCABULARY)
        for use, items in building_codes.USE_ITEMS.items():
            self.assertLessEqual(set(items), vocabulary, use)
        for name in building_codes.STRUCTURE_WALL:
            self.assertIn(building_codes.wall_item(name), vocabulary)

    def test_codes_that_main_had_wrong(self):
        use, wall = building_codes.use_from_code, building_codes.wall_item
        structure = building_codes.structure_from_code
        self.assertEqual(use("08000"), "운수시설")
        self.assertIn("장소중:숙박시설", building_codes.use_items(use("15000")))
        self.assertNotIn("장소중:음식점", building_codes.use_items(use("03001")))
        self.assertIsNone(wall(structure("33")))  # 강파이프구조
        self.assertEqual(wall(structure("12")), "구조(기둥벽):블록조")
        self.assertEqual(wall(structure("42")), "구조(기둥벽):철골철근콘크리트조")

    def test_restaurant_needs_ledger_evidence(self):
        items = building_codes.use_items
        self.assertIn("장소중:음식점", items("제2종근린생활시설", "제2종근린생활시설(일반음식점)"))
        for detail in (None, "근린생활시설", "일반음식점, 사무소"):
            self.assertNotIn("장소중:음식점", items("제2종근린생활시설", detail))


class Hub(unittest.TestCase):
    def test_ambiguous_lot_keeps_only_shared_values(self):
        base = {"sigunguCd": "99999", "bjdongCd": "12300", "bun": "0009", "ji": "0000", "mainPurpsCdNm": "공동주택"}
        rows = [{**base, "dongNm": "101동", "grndFlrCnt": 15}, {**base, "dongNm": "102동", "grndFlrCnt": 20}]
        dongs = {("99999", "12300"): bldg_hub_service.index_dong([bldg_hub_service.simplify(r) for r in rows], True)}
        numbers = ["9999912300100090000"]
        either = bldg_hub_service.match_record(dongs, numbers, "", "", "", "")
        self.assertEqual((either["use"], either["floors"]), ("공동주택", None))
        exact = bldg_hub_service.match_record(dongs, numbers, "", "", "", "102동")
        self.assertEqual(exact["floors"], 20)

    def test_old_district_numbers(self):
        """행정구역이 바뀌기 전 번호가 남은 건물도 지금의 번호로 대장을 찾는다"""
        for old, new in (("4473025021", "3611025021"), ("4211010100", "5111010100"), ("4511110100", "5211110100"), ("4772025021", "2772025021"), ("1111010100", "1111010100")):
            self.assertEqual("".join(bldg_hub_service.dong_key(old + "100010000")), new)

    def test_road_token_is_exact(self):
        self.assertEqual(bldg_hub_service.road_token("세종특별자치시 조치원읍 세종로 24"), "세종로 24")
        self.assertNotEqual(bldg_hub_service.road_token("세종로 24"), "세종로 2")
        self.assertEqual(bldg_hub_service.road_token("서울특별시 송파구 가락로23길 12-3 (석촌동)"), "가락로23길 12-3")


class Viewport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with fake.installed():
            cls.data = vworld_service.get_viewport_dataset(*VIEW)
        cls.b = {f["properties"]["address"].rsplit(" ", 1)[1]: f["properties"] for f in cls.data["buildings"]["features"]}

    def test_station_building_is_transport_not_school(self):
        p = self.b["2"]
        self.assertEqual(p["usage"], "운수시설")
        self.assertEqual(p["static_basket"], ["장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조", "건물규모:저층(1~2)"])

    def test_ledger_values_are_joined(self):
        p = self.b["24"]
        self.assertIn("구조(지붕):샌드위치패널", p["static_basket"])
        self.assertTrue(all(p["known"].values()))
        self.assertEqual(self.b["26"]["built_year"], 2015)  # 브이월드에 비어 있어 건축HUB 값을 쓴다
        # 공장은 건물관리번호에 옛 지번이 남아 있어, 지적도의 필지 번호로 찾지 않으면 지붕을 모른다
        with fake.installed(), mock.patch.object(fake, "PARCELS", []):
            data = vworld_service.get_viewport_dataset(*VIEW)
        factory = next(f["properties"] for f in data["buildings"]["features"] if f["properties"]["address"].endswith(" 24"))
        self.assertFalse(factory["known"]["지붕"])

    def test_unknown_stays_unknown(self):
        p = self.b["28"]
        self.assertEqual(p["static_basket"], [])
        for key in ("usage", "structure", "roof", "built_year", "age", "floors", "total_area_m2"):
            self.assertIsNone(p[key], key)
        self.assertFalse(any(p["known"].values()))

    def test_shop_goes_to_exact_address(self):
        self.assertEqual(self.b["26"]["fire_poi_count"], 1)
        self.assertEqual(self.b["2"]["fire_poi_count"], 0)  # '시험로 26'도 '시험로 2-1'도 시험로 2가 아니다

    def test_only_real_stations(self):
        self.assertEqual({s["name"] for s in self.data["stations"]}, {"시험119안전센터", "시험소방서"})

    def test_same_input_same_output(self):
        with fake.installed():
            again = vworld_service.get_viewport_dataset(*VIEW)
        self.assertEqual(again["buildings"], self.data["buildings"])

    def test_no_station_is_not_invented(self):
        with fake.installed(), mock.patch.dict(fake.PLACES, clear=True):
            data = vworld_service.get_viewport_dataset(*VIEW)
        self.assertEqual(data["stations"], [])
        self.assertIsNone(data["buildings"]["features"][0]["properties"]["nearest_fire_station"])


class Weather(unittest.TestCase):
    def test_missing_value_is_an_error_not_a_default(self):
        with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", lambda *a, **k: {"current": {"time": "2026-12-25T02:15"}}):
            with self.assertRaises(vworld_service.NoData):
                vworld_service.fetch_live_weather(37, 127)

    def test_all_search_failures_are_reported(self):
        def broken(*a, **k):
            raise RuntimeError("연결 실패")

        with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", broken):
            with self.assertRaises(RuntimeError):
                vworld_service.search_vworld_places("시험역")


class Regions(unittest.TestCase):
    known = {("광주광역시", "동구"), ("전라남도", "목포시"), ("인천광역시", "중구"), ("인천광역시", "동구"), ("인천광역시", "서구"), ("경기도", "화성시"), ("대구광역시", "군위군"), ("세종특별자치시", ""), ("경기도", "수원시 장안구")}

    def test_current_addresses_find_old_records(self):
        for address, want in (
            ("전남광주통합특별시 동구 금남로 1", {("광주광역시", "동구")}),
            ("전남광주통합특별시 목포시 영산로 1", {("전라남도", "목포시")}),
            ("인천광역시 제물포구 우현로 1", {("인천광역시", "중구"), ("인천광역시", "동구")}),
            ("인천광역시 검단구 검단로 1", {("인천광역시", "서구")}),
            ("경기도 화성시 동탄구 동탄로 1", {("경기도", "화성시")}),
            ("경기도 수원시 장안구 정조로 1", {("경기도", "수원시 장안구")}),
            ("세종특별자치시 조치원읍 으뜸길 1", {("세종특별자치시", "")}),
        ):
            self.assertEqual(set(regions.address_regions(address, self.known)[1]), want, address)
        self.assertEqual(regions.address_regions("위도 37.1, 경도 127.1", self.known), ("", []))

    def test_records_use_one_name(self):
        self.assertEqual(regions.record_region("경상북도", "군위군"), ("대구광역시", "군위군"))
        self.assertEqual(regions.record_region("경기도", "경기도 부천시 소사구"), ("경기도", "부천시"))
        self.assertEqual(regions.record_region("강원도", "춘천시"), ("강원특별자치도", "춘천시"))


class Keys(unittest.TestCase):
    def test_example_values_are_not_keys(self):
        with mock.patch.dict("os.environ", {"VWORLD_API_KEY": "your_vworld_api_key_here"}), mock.patch.object(config, "read_env_file", dict):
            self.assertEqual(config.api_key("vworld"), "")

    def test_old_name_in_the_readme_still_works(self):
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "abc"}, clear=True), mock.patch.object(config, "read_env_file", dict):
            self.assertEqual(config.api_key("building_hub"), "abc")


if __name__ == "__main__":
    unittest.main()
