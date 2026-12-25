"""브이월드·건축HUB·기상 자료 다루기. 바깥 서비스에는 접속하지 않는다."""

import io
import json
import unittest
from unittest import mock

from scripts import bldg_hub_service, building_codes, config, demo, fire_data, regions, vworld_service
from tests import fake_upstream as fake

VIEW = (fake.LON - 0.002, fake.LAT - 0.002, fake.LON + 0.002, fake.LAT + 0.002)


class Codes(unittest.TestCase):
    def test_every_mapped_item_exists(self):
        """건축물대장 대응표의 항목이 모두 실제 있는 항목이다"""
        vocabulary = set(fire_data.VOCABULARY)
        for use, items in building_codes.USE_ITEMS.items():
            self.assertLessEqual(set(items), vocabulary, use)
        for name in building_codes.STRUCTURE_WALL:
            self.assertIn(building_codes.wall_item(name), vocabulary)

    def test_codes_that_were_wrong(self):
        """예전에 틀렸던 용도·구조 코드가 바르게 바뀐다"""
        use, wall, structure = building_codes.use_from_code, building_codes.wall_item, building_codes.structure_from_code
        self.assertEqual(use("08000"), "운수시설")
        self.assertIn("장소중:숙박시설", building_codes.use_items(use("15000")))
        self.assertNotIn("장소중:음식점", building_codes.use_items(use("03001")))
        self.assertIsNone(wall(structure("33")))  # 강파이프구조는 화재 통계에 대응하는 분류가 없다
        self.assertEqual(wall(structure("12")), "구조(기둥벽):블록조")
        self.assertEqual(wall(structure("42")), "구조(기둥벽):철골철근콘크리트조")

    def test_restaurant_needs_ledger_evidence(self):
        """대장에 음식점이라고 적혀 있을 때만 음식점으로 본다"""
        items = building_codes.use_items
        self.assertIn("장소중:음식점", items("제2종근린생활시설", "제2종근린생활시설(일반음식점)"))
        for detail in (None, "근린생활시설", "일반음식점, 사무소"):
            self.assertNotIn("장소중:음식점", items("제2종근린생활시설", detail))


class Hub(unittest.TestCase):
    def test_ambiguous_lot_keeps_only_shared_values(self):
        """한 필지에 여러 동이 있으면 모두 같은 값만 쓴다"""
        base = {"sigunguCd": "99999", "bjdongCd": "12300", "bun": "0009", "ji": "0000", "mainPurpsCdNm": "공동주택"}
        rows = [{**base, "dongNm": "101동", "grndFlrCnt": 15}, {**base, "dongNm": "102동", "grndFlrCnt": 20}]
        dongs = {("99999", "12300"): bldg_hub_service.index_dong([bldg_hub_service.simplify(r) for r in rows], True)}
        bid = "9999912300100090000000001"
        either = bldg_hub_service.match_record(dongs, bid, "", "", "", "")
        self.assertEqual((either["use"], either["floors"]), ("공동주택", None))
        self.assertEqual(bldg_hub_service.match_record(dongs, bid, "", "", "", "102동")["floors"], 20)

    def test_road_token_is_exact(self):
        """도로명과 건물번호를 정확히 떼어 낸다"""
        self.assertEqual(bldg_hub_service.road_token("세종특별자치시 조치원읍 세종로 24"), "세종로 24")
        self.assertEqual(bldg_hub_service.road_token("서울특별시 송파구 가락로23길 12-3 (석촌동)"), "가락로23길 12-3")

    def test_key_errors_say_what_to_do(self):
        """건축HUB 오류 번호마다 무엇을 고칠지 알려 준다"""
        def xml(code):
            return f"<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg><returnReasonCode>{code}</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"

        for code, words in (("30", "BLDG_HUB_API_KEY"), ("20", "활용신청"), ("31", "연장")):
            with self.assertRaisesRegex(RuntimeError, words):
                bldg_hub_service._parse(xml(code))
        self.assertEqual(bldg_hub_service._parse(json.dumps({"response": {"header": {"resultCode": "00"}, "body": {"totalCount": 0}}})), {"totalCount": 0})
        config._PAUSED.clear()
        self.addCleanup(config._PAUSED.clear)
        with self.assertRaisesRegex(RuntimeError, "요청 수를 넘었습니다"):
            bldg_hub_service._parse(xml("22"))
        with self.assertRaisesRegex(RuntimeError, "쉬는 중"):  # 한도를 넘은 뒤에는 새 요청을 보내지 않는다
            config.check_pause("building_hub")

    def test_either_portal_key_works_and_bursts_are_retried(self):
        """Encoding·Decoding 키가 모두 되고, 너무 빠르다는 답이 오면 다시 묻는다"""
        def reply(code, **body):
            return io.BytesIO(json.dumps({"response": {"header": {"resultCode": code}, "body": body}}).encode())

        asked = []

        def opener(req, timeout):
            asked.append(req.full_url)
            return reply("23") if len(asked) == 1 else reply("00", totalCount=0)

        with mock.patch.object(bldg_hub_service.urllib.request, "urlopen", opener), mock.patch.object(bldg_hub_service.time, "sleep"):
            self.assertEqual(bldg_hub_service.fetch_dong(("11110", "10100"), "ab%2Bc%3D%3D"), ([], True))
            self.assertEqual(bldg_hub_service.fetch_dong(("11110", "10100"), "ab+c=="), ([], True))
        self.assertEqual(len(asked), 3)
        self.assertTrue(all("serviceKey=ab%2Bc%3D%3D&" in url for url in asked))


class Viewport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with fake.installed():
            cls.data = vworld_service.get_viewport_dataset(*VIEW)
        cls.b = {f["properties"]["address"].rsplit(" ", 1)[1]: f["properties"] for f in cls.data["buildings"]["features"]}

    def test_station_building_is_transport_not_school(self):
        """역은 교육연구시설이 아니라 운수시설로 읽는다"""
        p = self.b["2"]
        self.assertEqual(p["usage"], "운수시설")
        self.assertEqual(p["static_basket"], ["장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조", "건물규모:저층(1~2)", "연면적:462-2102㎡"])

    def test_ledger_values_are_joined(self):
        """브이월드에 빈 값을 건축물대장의 값으로 채운다"""
        self.assertIn("구조(지붕):샌드위치패널", self.b["24"]["static_basket"])
        self.assertEqual(self.b["26"]["built_year"], 2015)  # 브이월드에 비어 있어 건축HUB 값을 쓴다
        self.assertEqual(self.b["26"]["lot_address"], "세종특별자치시 시험동 3번지")

    def test_disagreeing_uses_are_shown(self):
        """두 자료의 용도가 다르면 알려 준다"""
        same = vworld_service.resolve_attributes({}, {"usability": "04000"}, {"use": "제1종근린생활시설"})
        other = vworld_service.resolve_attributes({}, {"usability": "17000"}, {"use": "창고시설"})
        self.assertIsNone(same["usage_conflict"])
        self.assertEqual((other["usage"], other["usage_conflict"]), ("공장", "창고시설"))

    def test_unknown_stays_unknown(self):
        """모르는 속성에 기본값을 넣지 않는다"""
        p = self.b["28"]
        self.assertEqual(p["static_basket"], [])
        for key in ("usage", "structure", "roof", "built_year", "age", "floors", "total_area_m2", "lot_address"):
            self.assertIsNone(p[key], key)
        self.assertEqual({o["state"] for o in p["official"]}, {"확인 불가"})

    def test_shop_goes_to_exact_address(self):
        """업소는 주소가 똑같은 건물에만 붙인다"""
        self.assertEqual(self.b["26"]["fire_poi_count"], 1)
        self.assertEqual(self.b["2"]["fire_poi_count"], 0)  # '시험로 26'도 '시험로 2-1'도 시험로 2가 아니다

    def test_only_real_stations(self):
        """이름에 '소방'이 든 업체를 소방서로 보지 않는다"""
        self.assertEqual({s["name"] for s in self.data["stations"]}, {"시험119안전센터", "시험소방서"})
        with fake.installed(), mock.patch.dict(fake.PLACES, clear=True):
            data = vworld_service.get_viewport_dataset(*VIEW)
        self.assertEqual(data["stations"], [])
        self.assertIsNone(data["buildings"]["features"][0]["properties"]["nearest_fire_station"])

    def test_same_view_is_not_asked_twice(self):
        """같은 화면은 다시 요청하지 않는다"""
        with fake.installed():
            first = vworld_service.get_viewport_dataset(*VIEW)
            with mock.patch.object(vworld_service, "_fetch_json", side_effect=AssertionError("다시 요청함")):
                self.assertEqual(vworld_service.get_viewport_dataset(*VIEW), first)

    def test_a_failed_shop_search_is_not_zero_shops(self):
        """업소 조회에 실패한 것을 '0곳'으로 적지 않는다"""
        def broken(url, **kw):
            if "/req/search" in url:
                raise RuntimeError("연결 실패")
            return fake.reply(url)

        with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", broken):
            data = vworld_service.get_viewport_dataset(*VIEW)
        self.assertEqual({f["properties"]["fire_poi_count"] for f in data["buildings"]["features"]}, {None})
        self.assertTrue(any("업소" in n for n in data["meta"]["notices"]))


class Upstream(unittest.TestCase):
    def test_vworld_errors_say_what_to_do(self):
        """브이월드 오류마다 무엇을 고칠지 알려 준다"""
        for code, words in (("INCORRECT_KEY", "VWORLD_DOMAIN"), ("INVALID_KEY", "VWORLD_API_KEY")):
            with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", lambda *a, **k: {"response": {"status": "ERROR", "error": {"code": code, "text": "x"}}}):
                with self.assertRaisesRegex(RuntimeError, words):
                    vworld_service.search_vworld_places("시험역")

    def test_missing_weather_is_an_error_not_a_default(self):
        """날씨가 없으면 기본값을 넣지 않고 오류로 다룬다"""
        with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", lambda *a, **k: {"current": {"time": "2026-12-25T02:15"}}):
            with self.assertRaises(vworld_service.NoData):
                vworld_service.fetch_live_weather(37, 127)

    def test_example_values_are_not_keys(self):
        """.env.example의 보기 값을 키로 여기지 않는다"""
        with mock.patch.dict("os.environ", {"VWORLD_API_KEY": "your_vworld_api_key_here"}), mock.patch.object(config, "read_env_file", dict):
            self.assertEqual(config.api_key("vworld"), "")
        with mock.patch.dict("os.environ", {"DATA_GO_KR_API_KEY": "abc"}, clear=True), mock.patch.object(config, "read_env_file", dict):
            self.assertEqual(config.api_key("building_hub"), "abc")  # 예전 문서의 이름

    def test_keys_do_not_leak_into_messages(self):
        """오류 안내에서 키를 지운다"""
        with fake.installed():
            self.assertEqual(config.mask_keys("https://x/?key=test-vworld-key&k=test-hub-key"), "https://x/?key=***&k=***")


class Demo(unittest.TestCase):
    def test_virtual_buildings_go_through_the_same_code(self):
        """가상 건물 35동도 실제 건물과 같은 코드로 읽는다"""
        data = demo.demo_data()
        rows = [f["properties"] for f in data["buildings"]["features"]]
        self.assertEqual(len(rows), 35)
        self.assertTrue(all(p["demo"] and "가상" in p["address"] for p in rows))
        station = next(p for p in rows if p["id"] == data["station"])
        self.assertIn("장소중:운수시설", station["static_basket"])
        self.assertEqual(sum(not p["static_basket"] for p in rows), 2)


class Regions(unittest.TestCase):
    known = {("광주광역시", "동구"), ("전라남도", "목포시"), ("인천광역시", "중구"), ("인천광역시", "동구"), ("인천광역시", "서구"), ("경기도", "화성시"), ("대구광역시", "군위군"), ("세종특별자치시", ""), ("경기도", "수원시 장안구")}

    def test_current_addresses_find_old_records(self):
        """바뀐 행정구역 주소로 옛 화재 기록을 찾는다"""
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
        """같은 지역의 여러 이름을 하나로 합친다"""
        self.assertEqual(regions.record_region("경상북도", "군위군"), ("대구광역시", "군위군"))
        self.assertEqual(regions.record_region("경기도", "경기도 부천시 소사구"), ("경기도", "부천시"))
        self.assertEqual(regions.record_region("강원도", "춘천시"), ("강원특별자치도", "춘천시"))


if __name__ == "__main__":
    unittest.main()
