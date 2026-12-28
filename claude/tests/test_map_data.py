"""브이월드·건축HUB·기상 자료 다루기. 바깥 서비스에는 접속하지 않는다."""

import io
import json
import math
import random
import re
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from scripts import bldg_hub_service, building_codes, config, demo, fire_data, get_register, regions, register, scoring, vworld_service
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
        self.assertEqual(wall(structure("42")), "구조(기둥벽):철근콘크리트조")  # 철골철근콘크리트 건물은 화재 기록에 대부분 이렇게 적힌다

    def test_real_codes_around_jochiwon(self):
        """실제 브이월드 응답(조치원역 둘레 938동)의 용도·구조 코드를 빠짐없이 읽는다"""
        sample = json.loads((Path(__file__).parent / "jochiwon_codes.json").read_text(encoding="utf-8"))
        known, unread = 0, set()
        for use, structure, floors, n in sample["groups"]:
            items = building_codes.use_items(building_codes.use_from_code(use)) if use != "missing" else ()
            wall = building_codes.wall_item(building_codes.structure_from_code(structure)) if structure != "missing" else None
            unread |= {("용도", use)} if use != "missing" and not items else set()
            unread |= {("구조", structure)} if structure != "missing" and not wall else set()
            known += n * bool(items and wall and fire_data.scale_item(floors or None))
        self.assertEqual(sum(g[3] for g in sample["groups"]), sample["total"])
        self.assertEqual(unread, {("구조", "19"), ("구조", "33")})  # 기타조적·강파이프는 화재 통계에 대응하는 분류가 없다
        self.assertEqual(known, 360)

    def test_restaurant_needs_ledger_evidence(self):
        """대장의 세부 용도에 음식점이 적혀 있을 때만 음식점으로 본다"""
        items = building_codes.use_items
        for detail in ("제2종근린생활시설(일반음식점)", "일반음식점, 사무소"):
            self.assertIn("장소중:음식점", items("제2종근린생활시설", detail))
        for detail in (None, "근린생활시설", "사무소"):
            self.assertNotIn("장소중:음식점", items("제2종근린생활시설", detail))
        self.assertNotIn("장소중:음식점", items("업무시설", "일반음식점"))

    def test_the_map_reads_the_register_as_the_model_did(self):
        """대장의 설명 글을 가중치를 배운 자료와 똑같이 읽는다"""
        for text in ("경량철골조/샌드위치판넬", "시멘트블록조, 목조", "조적조(연와)", "철골철근콘크리트조", "비닐하우스 파이프", "철근콘크리트조", "컨테이너", ""):
            short = get_register.word(text, get_register.WALL_WORDS)
            learned = register.describe("01001", "", "99", short, "", "")[2]
            self.assertEqual((building_codes.wall_item("기타구조", text) or ":").split(":", 1)[1], learned, text)
        for text in ("샌드위치판넬", "칼라강판", "스레트", "시멘트기와", "평슬라브", "컨테이너", "비닐", ""):
            short = get_register.word(text, get_register.ROOF_WORDS)
            learned = register.describe("01001", "", "21", "", "90", short)[3]
            self.assertEqual((building_codes.roof_item("기타지붕", text) or ":").split(":", 1)[1], learned, text)


class Hub(unittest.TestCase):
    @staticmethod
    def linked(ledgers, *buildings):
        """대장 목록과 건물 목록을 이어 본다. 적지 않은 칸은 비어 있는 것으로 둔다."""
        site = {"sigunguCd": "99999", "bjdongCd": "12300", "bun": "0009", "ji": "0000"}
        dongs = {("99999", "12300"): bldg_hub_service.index_dong([bldg_hub_service.simplify({**site, **r}) for r in ledgers], True)}
        blank = {"numbers": ["9999912300100090000"], "road": "", "name": "", "dong": "", "use": (), "day": "", "area": None, "footprint": 100.0}
        return bldg_hub_service.link_ledgers([{**blank, **b} for b in buildings], dongs)

    def test_ambiguous_lot_keeps_only_shared_values(self):
        """한 대지에 여러 동이 있으면 모두 같은 값만 쓴다"""
        rows = [{"mainPurpsCdNm": "공동주택", "dongNm": "101동", "grndFlrCnt": 15}, {"mainPurpsCdNm": "공동주택", "dongNm": "102동", "grndFlrCnt": 20}]
        for either, why in self.linked(rows, {}, {}):
            self.assertEqual((either["use"], either["floors"]), ("공동주택", None))
            self.assertIn("2건에서 같은 값만", why)
        (other, why), (second, _) = self.linked(rows, {}, {"dong": "102동"})
        self.assertEqual((other, second["floors"]), (None, 20))  # 남은 것이 101동의 대장뿐이라는 까닭만으로 이름 없는 건물에 붙이지 않는다
        self.assertIn("쓰지 않음", why)
        (other, why), _ = self.linked([{**r, "archArea": 110} for r in rows], {}, {"dong": "102동"})
        self.assertEqual((other["floors"], why), (15, "크기가 맞는 하나뿐인 대장"))

    def test_same_class_under_different_names_is_shared(self):
        """이름이 달라도 화재 통계에서 같은 분류면 같은 값으로 본다"""
        rows = [{"mainPurpsCdNm": "제1종근린생활시설", "strctCdNm": "일반철골구조", "roofCdNm": "기타지붕", "etcRoof": "샌드위치판넬"},
                {"mainPurpsCdNm": "제2종근린생활시설", "strctCdNm": "경량철골구조", "roofCdNm": "기타지붕", "etcRoof": "샌드위치패널"}]
        ((found, _),) = self.linked(rows, {})
        attrs = vworld_service.resolve_attributes({}, {}, found)
        self.assertEqual(attrs["static_basket"], ["건물용도:근린생활시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널"])

    def test_identical_approval_and_area_is_the_same_ledger(self):
        """여러 동 가운데 사용승인일과 연면적이 똑같은 대장을 고른다"""
        rows = [{"useAprDay": "20010101", "totArea": 500, "etcRoof": "가"}, {"useAprDay": "20010101", "totArea": 720.4, "etcRoof": "나"}]
        ((found, why),) = self.linked(rows, {"day": "20010101", "area": 720.0})
        self.assertEqual((found["roof_detail"], why), ("나", "사용승인일·연면적이 같은 대장"))

    def test_one_ledger_goes_to_one_building(self):
        """대지에 대장이 하나인데 건물이 둘이면 건축면적이 가까운 쪽에만 붙인다"""
        house = [{"mainPurpsCdNm": "단독주택", "archArea": 95}]
        (main, _), (shed, why) = self.linked(house, {"footprint": 102.0}, {"footprint": 14.0})
        self.assertEqual((main["use"], shed), ("단독주택", None))
        self.assertIn("다른 건물", why)
        self.assertIsNone(self.linked(house, {"footprint": 14.0})[0][0])  # 화면에 창고만 보여도 안채의 대장을 붙이지 않는다

    def test_the_surest_match_comes_first(self):
        """같은 날 승인된 공장과 부속동이 있으면, 연면적까지 같은 공장에만 공장의 대장을 붙인다. 건물을 어떤 차례로 넣어도 같다"""
        rows = [{"mainPurpsCdNm": "공장", "useAprDay": "20050301", "totArea": 800, "archArea": 780, "etcRoof": "가"}]
        factory, shed = {"day": "20050301", "area": 800.0, "footprint": 790.0}, {"day": "20050301", "footprint": 35.0}
        for order in ((factory, shed), (shed, factory)):
            found = dict(zip((b["footprint"] for b in order), self.linked(rows, *order)))
            self.assertEqual((found[790.0][0]["use"], found[35.0][0]), ("공장", None))
        rows.append({"mainPurpsCdNm": "창고시설", "useAprDay": "20050301", "totArea": 36, "archArea": 36, "etcRoof": "나"})
        for order in ((factory, shed), (shed, factory)):  # 부속동의 대장이 따로 있으면 그것이 붙는다
            found = dict(zip((b["footprint"] for b in order), self.linked(rows, *order)))
            self.assertEqual((found[790.0][0]["roof_detail"], found[35.0][0]["roof_detail"]), ("가", "나"))

    def test_equal_ledgers_are_told_apart_by_name(self):
        """사용승인일과 연면적이 같은 동이 여럿이면 동 이름으로 고르고, 이름을 모르면 같은 값만 쓴다"""
        rows = [{"dongNm": f"{k}동", "useAprDay": "19990101", "totArea": 9000, "grndFlrCnt": 15, "etcRoof": f"{k}"} for k in (101, 102)]
        (named, _), (unnamed, why) = self.linked(rows, {"day": "19990101", "area": 9000.0, "dong": "102동"}, {"day": "19990101", "area": 9000.0})
        self.assertEqual((named["roof_detail"], unnamed["roof_detail"], unnamed["floors"]), ("102", None, 15))
        self.assertIn("2건에서 같은 값만", why)

    def test_buildings_without_a_ledger_rarely_get_one(self):
        """진짜 짝을 아는 대지 1,000곳을 지어내 이어 보면, 하나로 이은 대장의 97% 넘게 맞고 대장이 없는 창고에는 거의 붙지 않는다"""
        rng = random.Random(11)
        rows, homes, uses = [], [], ("단독주택", "공장", "창고시설", "제2종근린생활시설")
        for k in range(1, 1001):
            place, day = {"sigunguCd": "99999", "bjdongCd": "12300", "bun": f"{k}", "ji": "0"}, f"{rng.randrange(1970, 2024)}0315"
            for j in range(rng.choice((1, 1, 2, 3))):
                size, use = rng.uniform(80, 900) if j == 0 else rng.uniform(20, 300), rng.choice(uses)
                rows.append({**place, "mainPurpsCdNm": use, "useAprDay": day, "totArea": round(size, 1), "archArea": round(size, 1), "etcRoof": f"{k}-{j}"})
                known = rng.random() < 0.5  # 절반은 브이월드에 아무 값도 없다
                homes.append(({"use": building_codes.use_items(use) if known else (), "day": day if known else "", "area": round(size, 1) if known else None, "footprint": size * rng.uniform(0.8, 1.35)}, f"{k}-{j}", k))
            homes += [({"footprint": rng.uniform(8, 60)}, None, k) for _ in range(rng.choice((0, 0, 1, 2)))]
        rng.shuffle(homes)
        dongs = {("99999", "12300"): bldg_hub_service.index_dong([bldg_hub_service.simplify(r) for r in rows], True)}
        blank = {"road": "", "name": "", "dong": "", "use": (), "day": "", "area": None}
        found = bldg_hub_service.link_ledgers([{**blank, "numbers": [f"9999912300{1}{k:04d}0000"], **b} for b, _, k in homes], dongs)
        one = [(r["roof_detail"], truth) for (r, _), (_, truth, _) in zip(found, homes) if r and r["roof_detail"]]
        sheds = [bool(r) for (r, _), (_, truth, _) in zip(found, homes) if truth is None]
        self.assertGreater(len(one), 0.75 * len(rows))
        self.assertGreater(sum(got == truth for got, truth in one) / len(one), 0.97)
        self.assertLess(sum(sheds) / len(sheds), 0.05)
        self.assertEqual(len({got for got, _ in one}), len(one))  # 한 대장이 두 건물에 붙지 않는다

    def test_a_contradicting_use_is_another_building(self):
        """브이월드에 창고라고 적힌 건물에 같은 대지의 공장 대장을 붙이지 않는다. 사용승인일과 연면적이 모두 같으면 용도만 바뀐 것이다"""
        rows = [{"mainPurpsCdNm": "공장", "useAprDay": "20050301", "totArea": 800, "archArea": 100}]
        warehouse = {"use": building_codes.use_items("창고시설")}
        self.assertIsNone(self.linked(rows, {**warehouse, "day": "20050301"})[0][0])
        self.assertIsNone(self.linked(rows, warehouse)[0][0])
        self.assertEqual(self.linked(rows, {**warehouse, "day": "20050301", "area": 800.0})[0][0]["use"], "공장")

    def test_ledger_of_another_building_is_not_used(self):
        """사용승인일과 연면적이 모두 다르거나 도로명주소가 다른 대장은 쓰지 않는다"""
        rows = [{"useAprDay": "19800101", "totArea": 60, "newPlatPlc": "시험시 시험로 4"}]
        self.assertIsNone(self.linked(rows, {"day": "20200101", "area": 900.0})[0][0])
        self.assertIsNone(self.linked(rows, {"road": "시험로 6"})[0][0])
        self.assertIsNotNone(self.linked(rows, {"road": "시험로 4"})[0][0])

    def test_old_district_numbers(self):
        """세종·강원·전북·군위의 옛 행정구역 번호를 지금 번호로 바꾼다"""
        for old, new in (("4473025021", "3611025021"), ("4211010100", "5111010100"), ("4511110100", "5211110100"), ("4772025021", "2772025021"), ("1111010100", "1111010100")):
            self.assertEqual("".join(bldg_hub_service.dong_key(old + "100010000")), new)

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
        for odd in ("", "Unexpected errors", "[]", "{}", '{"response": null}', '{"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"returnReasonCode": "23"}}}', '{"response": {"header": {"resultCode": "99", "resultMsg": "SERVICE ERROR"}}}'):
            with self.subTest(odd), self.assertRaisesRegex(bldg_hub_service.TryAgain, "^건축HUB 응답 오류: .{5,}"):  # 처음 보는 모양의 답도 까닭을 적고 다시 묻는다
                bldg_hub_service._parse(odd)
        config._PAUSED.clear()
        self.addCleanup(config._PAUSED.clear)
        with self.assertRaisesRegex(RuntimeError, "요청 수를 넘었습니다"):
            bldg_hub_service._parse(xml("22"))
        with self.assertRaisesRegex(RuntimeError, "쉬는 중"):  # 한도를 넘은 뒤에는 새 요청을 보내지 않는다
            config.check_pause("building_hub")

    def test_either_portal_key_works_and_bursts_are_retried(self):
        """Encoding·Decoding 키가 모두 되고, 포털이 잠깐 답하지 못하면 쉬었다가 다시 묻는다"""
        def reply(code, **body):
            return json.dumps({"response": {"header": {"resultCode": code}, "body": body}})

        def ask(key, *answers):
            """answers를 차례로 받는다. (결과, 물은 횟수). 예외도 답이 될 수 있다."""
            asked = []

            def opener(req, timeout):
                self.assertIn("serviceKey=ab%2Bc%3D%3D&", req.full_url)
                asked.append(answers[len(asked)])
                if isinstance(asked[-1], Exception):
                    raise asked[-1]
                return io.BytesIO(asked[-1].encode())

            with mock.patch.object(bldg_hub_service.urllib.request, "urlopen", opener), mock.patch.object(bldg_hub_service.time, "sleep"):
                try:
                    return bldg_hub_service.fetch_dong(("11110", "10100"), key), len(asked)
                except RuntimeError as exc:
                    return str(exc), len(asked)

        fine, busy = reply("00", totalCount=0), '{"cmmMsgHeader": {"errMsg": "SERVICE ERROR"}}'  # 실제로 'response'가 없는 답이 온 적이 있다
        denied = lambda code: urllib.error.HTTPError("https://x", code, "", {}, io.BytesIO(b"Unauthorized"))  # noqa: E731
        for key in ("ab%2Bc%3D%3D", "ab+c=="):
            self.assertEqual(ask(key, fine), (([], True), 1))
        for bad in (reply("23"), busy, "", denied(502), TimeoutError()):
            with self.subTest(bad):
                self.assertEqual(ask("ab+c==", bad, fine), (([], True), 2))
        self.assertEqual(ask("ab+c==", *[busy] * 4), ("건축HUB 응답 오류: SERVICE ERROR", 4))  # 계속 실패하면 까닭을 알린다
        rows = [{"sigunguCd": "11110", "bjdongCd": "10100", "bun": f"{k}"} for k in range(1, 251)]  # 여러 쪽이면 전체 건수를 보고 끝까지 받는다
        with mock.patch.object(bldg_hub_service, "_ask", lambda url: {"totalCount": len(rows), "items": {"item": rows[100 * (k - 1) : 100 * k]}} if (k := int(re.search(r"pageNo=(\d+)", url)[1])) else {}):
            records, complete = bldg_hub_service.fetch_dong(("11110", "10100"), "ab+c==")
        self.assertEqual([int(r["lot"][-8:-4]) for r in records], list(range(1, 251)))
        self.assertTrue(complete)
        for lasting in (reply("30"), denied(401)):
            message, times = ask("ab+c==", lasting)
            self.assertIn("등록되지 않은 키", message)
            self.assertEqual(times, 1)  # 다시 물어도 같은 답이 올 오류는 되묻지 않는다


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
        self.assertEqual(p["static_basket"], ["장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조", "건물규모:저층(1~2)", "연면적:1000-3000㎡"])

    def test_yearly_risk_uses_the_sido_of_the_address(self):
        """1년 위험은 주소의 시도와 공식 통계의 용도, 지은 때로 계산하고, 속성을 하나도 모르는 건물은 계산하지 않는다"""
        p = self.b["2"]
        self.assertEqual((p["sido"], p["use_class"]), ("세종특별자치시", 1))  # 운수시설은 공식 통계에서 상업용이다
        self.assertEqual([label for label, _ in p["annual"]["parts"]], ["상업용 · 2-4층 · 1000-3000㎡", "세종특별자치시"])
        self.assertEqual([label for label, _ in p["annual"]["looks"]], ["운수시설", "1990년대", "골조 일반철골"])
        self.assertLess(p["annual"]["looks"][0][1], 1)  # 같은 크기의 점포보다 불이 드물다
        rate = math.prod(v for _, v in (*p["annual"]["parts"], *p["annual"]["looks"]))
        self.assertAlmostEqual(p["annual"]["fires"] / rate, 1, delta=0.02)
        self.assertIsNone(self.b["28"]["annual"])

    def test_ledger_values_are_joined(self):
        """브이월드에 빈 값을 건축물대장의 값으로 채운다"""
        self.assertEqual(self.b["26"]["built_year"], 2015)  # 브이월드에 비어 있어 건축HUB 값을 쓴다

    def test_current_parcel_finds_the_ledger(self):
        """건물관리번호의 옛 지번이 아니라 지적도의 지금 지번으로 대장을 찾는다"""
        self.assertIn("구조(지붕):샌드위치패널", self.b["24"]["static_basket"])
        self.assertEqual((self.b["24"]["lot_address"], self.b["24"]["ledger"]), ("세종특별자치시 시험동 12", "사용승인일·연면적이 같은 대장"))
        self.assertEqual(self.data["meta"]["parcels"], {"buildings": 4, "same_as_management_number": 3})
        self.assertIsNone(self.b["2"]["roof"])  # 지번은 같지만 도로명주소가 다른 대장

    def test_a_failed_cadastral_map_is_said_out_loud(self):
        """지적도를 받지 못해도 지도는 나오고, 그 사실을 알린다"""
        def broken(url, **kw):
            if "LP_PA_CBND_BUBUN" in url:
                raise RuntimeError("연결 실패")
            return fake.reply(url)

        with fake.installed(), mock.patch.object(vworld_service, "_fetch_json", broken):
            data = vworld_service.get_viewport_dataset(*VIEW)
        self.assertEqual(len(data["buildings"]["features"]), 4)
        self.assertTrue(any("지적도" in n for n in data["meta"]["notices"]))

    def test_disagreeing_uses_are_shown(self):
        """같은 대장인데 두 자료의 용도가 다르면 건축HUB의 지금 값을 쓰고 알려 준다"""
        same = vworld_service.resolve_attributes({}, {"usability": "04000"}, {"use": "제1종근린생활시설"})
        other = vworld_service.resolve_attributes({}, {"usability": "14100"}, {"use": "제2종근린생활시설", "use_detail": "일반음식점"})
        self.assertIsNone(same["usage_conflict"])
        self.assertEqual((other["usage"], other["usage_conflict"], other["use_class"]), ("제2종근린생활시설", "업무시설", register.use_of_building("제2종근린생활시설")))
        self.assertIn("장소중:음식점", other["static_basket"])  # 세부 용도도 바뀐 용도의 것이다

    def test_one_shape_goes_to_one_building(self):
        """대장 도형 하나에 안채와 창고가 함께 그려져 있으면 넓게 겹친 안채에만 대장을 붙인다"""
        def box(x0, y0, x1, y1, **properties):
            ring = [[127 + x / 1e5, 37 + y / 1e5] for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
            return {"geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": properties}

        roads = [box(16, 0, 20, 4, buld_nm="창고"), box(0, 0, 15, 10, buld_nm="안채"), box(40, 0, 60, 10, buld_nm="상가")]
        ledgers = [box(0, 0, 20, 10, pnu="집"), box(41, 1, 43, 9, pnu="계단실"), box(44, 0, 60, 10, pnu="상가")]
        for rows in (roads, roads[::-1]):
            merged = {m["sp"]["buld_nm"]: m["bp"].get("pnu") for m in vworld_service.merge_layers(rows, ledgers)}
            self.assertEqual(merged, {"창고": None, "안채": "집", "상가": "상가"})

    def test_unknown_stays_unknown(self):
        """모르는 속성에 기본값을 넣지 않는다"""
        p = self.b["28"]
        self.assertEqual(p["static_basket"], [])
        for key in ("usage", "structure", "roof", "built_year", "age", "floors", "total_area_m2", "ledger"):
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

    def test_exact_names_come_first(self):
        """이름에 찾는 말이 들어 있을 뿐인 가게보다, 이름이 똑같은 곳을 먼저 보여 준다"""
        names = [f"국제시장 분식 {k}호점" for k in range(12)] + ["국제 시장"]
        found = [{"title": f"<b>{n}</b>", "category": "", "address": {"road": f"부산광역시 중구 시험로 {k}"}, "point": {"x": f"{129 + k / 100}", "y": "35.1"}} for k, n in enumerate(names)]
        with fake.installed(), mock.patch.object(vworld_service, "_search", lambda *a, **k: found):
            self.assertEqual([r["title"] for r in vworld_service.search_vworld_places("국제시장")][:3], ["국제 시장", *names[:2]])

    def test_missing_weather_is_an_error_not_a_default(self):
        """날씨가 없으면 기본값을 넣지 않고 오류로 다룬다"""
        full = {"time": "2026-12-25T02:15", "temperature_2m": 1, "relative_humidity_2m": 40, "wind_speed_10m": 2}
        for broken in ({"time": full["time"]}, {**full, "relative_humidity_2m": 0}, {**full, "relative_humidity_2m": 140}, {**full, "wind_speed_10m": -1}, {**full, "temperature_2m": None}):
            with self.subTest(broken), fake.installed(), mock.patch.object(vworld_service, "_fetch_json", lambda *a, broken=broken, **k: {"current": broken}):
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
        self.assertEqual(sum(not any(scoring.split_groups(p["static_basket"])) for p in rows), 2)  # 대장이 없는 건물
        self.assertTrue(all(p["arrival_min"] for p in rows))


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
