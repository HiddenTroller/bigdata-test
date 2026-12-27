"""비슷한 화재 찾기(LSH)와 AI 점검표."""

import json
import unittest
from collections import Counter
from unittest import mock

from scripts import config, fire_data, similar_fire_lsh, solar
from scripts.scoring import MIN_MATCH


class Similar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = similar_fire_lsh.get_lsh_index()

    def query(self, place=("장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조"), env=("시간대:심야(00-06)",), **kw):
        return self.index.query(place, env, **{"address": "세종특별자치시 조치원읍 으뜸길 2", **kw})

    def test_query_timing_includes_causes(self):
        """전체 질의 시간에 유사 사례의 발화요인 집계까지 포함"""
        with mock.patch.object(similar_fire_lsh.time, "perf_counter", side_effect=[0, .001, .003, .009]):
            stats = self.query()["stats"]
        self.assertEqual((stats["search_ms"], stats["total_ms"]), (2, 9))
        self.assertGreater(stats["peer_sets"], 0)
        self.assertGreater(stats["first_sets"], 0)

    def test_same_use_only(self):
        """같은 용도의 화재만 비슷한 사례로 보여 준다"""
        for target in fire_data.TARGETS:
            r = self.query(target=target)
            self.assertEqual(r["purpose_label"], "운수시설")
            self.assertTrue(r["similar_cases"])
            for c in r["similar_cases"] + r["regional"]["cases"]:
                self.assertRegex(c["place"], "역사,터미널|항공시설|항만시설")

    def test_rare_uses_are_compared_with_every_fire(self):
        """기록이 적은 용도는 모두 비교한다"""
        s = self.query()["stats"]
        self.assertIn("전수", s["method"])
        self.assertEqual(self.query()["similar_cases"], self.query(exact=True)["similar_cases"])

    def test_cases_fit_the_question(self):
        """고른 피해·범위에 맞는 사례를 비슷한 순서로 보여 준다"""
        house = ("장소대:주거", "장소중:단독주택")
        for c in self.query(house, target="cas")["similar_cases"]:
            self.assertTrue(c["has_casualty"])
        for c in self.query(house, scope="quick", top_k=10)["similar_cases"]:
            self.assertFalse(c["has_casualty"])
            self.assertTrue(0 < c["minutes"] <= similar_fire_lsh.QUICK_MINUTES)
        ten = self.query(house, top_k=10)["similar_cases"]
        self.assertEqual(len(ten), 10)
        self.assertEqual([c["jaccard"] for c in ten], sorted((c["jaccard"] for c in ten), reverse=True))

    def test_lsh_finds_what_the_full_scan_finds(self):
        """LSH가 더 적게 비교하고도 전수 비교와 같은 유사도를 찾는다"""
        flats = ("장소대:주거", "장소중:공동주택", "구조(기둥벽):철근콘크리트조", "구조(지붕):슬라브가", "건물규모:고층(6+)", "연면적:2102㎡이상")
        a, b = self.query(flats), self.query(flats, exact=True)
        self.assertEqual(a["stats"]["method"], "LSH")
        self.assertLess(a["stats"]["compared_fires"], b["stats"]["compared_fires"])
        self.assertEqual([c["jaccard"] for c in a["similar_cases"]], [c["jaccard"] for c in b["similar_cases"]])

    def test_causes_come_from_every_similar_fire(self):
        """보여 주는 몇 건이 아니라 똑같이 비슷한 화재 전체에서 발화요인 비율을 낸다"""
        factory = ("장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "건물규모:저층(1~2)")
        r, full = self.query(factory, env=()), self.query(factory, env=(), exact=True)
        self.assertEqual(r["stats"]["method"], "LSH")
        self.assertEqual(r["peers"], full["peers"])  # LSH 후보만 세면 건수가 모자란다
        limit, want = self.index.limits["prop"], Counter()
        other = {fire_data.WIND_ITEM, fire_data.NEIGHBORHOOD_ITEM}  # 이 조건이 더 있으면 똑같이 비슷한 화재가 아니다
        for row in fire_data.load_building_fires()[1]:
            if set(factory) <= row["basket"] and other.isdisjoint(row["basket"]) and row["prop"] >= limit:
                want[row["cause"] or "미상·기타"] += 1
        self.assertEqual(r["peers"]["n"], want.total())
        self.assertGreater(want.total(), 1000)
        for c in r["peers"]["causes"]:
            self.assertAlmostEqual(c["share"], want[c["cause"]] / want.total(), places=3)
        # 조건을 모두 알면 똑같이 비슷한 화재가 몇 건뿐이다. 비율을 낼 만큼 모일 때까지 그다음으로 비슷한 화재를 넣는다
        few = self.query((*factory, "구조(지붕):샌드위치패널", "연면적:462-2102㎡"), env=("시간대:심야(00-06)", "계절:겨울", "습도:건조(<30)", fire_data.WIND_ITEM))
        self.assertLess(few["peers"]["least"], few["similar_cases"][-1]["jaccard"])
        self.assertGreaterEqual(few["peers"]["n"], MIN_MATCH)

    def test_unknown_conditions_do_not_count_against_a_case(self):
        """모르는 조건 때문에 유사도가 낮아지지 않는다"""
        similarity, encode = self.index.similarity, self.index.encode
        query, other = encode(["장소중:공장시설"]), encode(["장소중:공장시설", "구조(지붕):슬라브가", "시간대:심야(00-06)"])
        self.assertEqual(similarity(query, other, self.index.ignored(query)), 1.0)

    def test_no_case_is_shown_twice(self):
        """같은 화재를 두 번 보여 주지 않는다"""
        r = self.query(("장소대:주거", "장소중:공동주택"))
        ids = [c["case_id"] for c in r["regional"]["cases"] + r["similar_cases"]]
        self.assertEqual(len(ids), len(set(ids)))


BUILDING = {"usage": "운수시설", "structure": "일반철골구조", "roof": None, "floors": 2, "total_area_m2": 2800.0, "built_year": 2005, "static_basket": ["장소중:운수시설"], "name": "비밀역", "address": "비밀시 비밀로 1"}
RULE = {"items": ["구조(기둥벽):철골조", "시간대:심야(00-06)"], "total_fires": 3218, "count": 912, "rate": 0.2834, "lift": 5.6684, "top_cause": "전기적 요인 (39%)"}
CASE = {"place": "운수자동차시설 > 역사,터미널", "structure": "철골조", "cause": "부주의(담배꽁초)", "property_display": "3.3억원", "casualties": "인명피해 없음", "region": "비밀시"}
PAYLOAD = {"target": "prop", "building": BUILDING, "result": {"score": 97.9, "grade": "A"}, "environment": ["시간대:심야(00-06)"], "rules": [RULE], "cases": [CASE]}
GOOD = {"summary": "운수시설의 재산피해 위험을 점검합니다.", "items": [{"priority": "긴급", "title": "분전반 점검", "detail": "전기적 요인이 39%입니다. 점검 기록을 확인하세요.", "source": "R1"}] * 4}


def answering(*answers):
    replies = [a if isinstance(a, Exception) else (a if isinstance(a, str) else json.dumps(a, ensure_ascii=False), "solar-test") for a in answers]
    return mock.patch.object(solar, "chat", side_effect=replies)


class Checklist(unittest.TestCase):
    def setUp(self):
        solar._CACHE.clear()
        patch = mock.patch.object(config, "api_key", lambda name: "test-key")
        patch.start()
        self.addCleanup(patch.stop)

    def test_address_and_name_are_never_sent(self):
        """AI에 주소와 건물 이름을 보내지 않고, 모르는 속성은 '미확인'으로 보낸다"""
        with answering(GOOD) as chat:
            solar.generate_checklist(PAYLOAD)
        sent = " ".join(map(str, chat.call_args.args))
        self.assertNotIn("비밀", sent)
        self.assertIn("미확인", sent)  # 지붕

    def test_good_answer_is_kept_and_not_asked_again(self):
        """검사를 통과한 답은 저장해 다시 묻지 않는다"""
        with answering(GOOD) as chat:
            first, second = solar.generate_checklist(PAYLOAD), solar.generate_checklist(PAYLOAD)
        self.assertEqual((first["source"], first["attempts"], chat.call_count), ("solar", 1, 1))
        self.assertIs(first, second)

    def test_unfounded_answers_are_rejected(self):
        """다른 용도, 다른 피해, 없는 숫자, 시설 단정, 없는 근거 번호가 든 답을 버린다"""
        change = lambda **kw: {**GOOD, "items": [{**GOOD["items"][0], **kw}] * 4}
        for bad, why in (
            ({**GOOD, "summary": "학교의 재산피해"}, "다른 용도"),
            ({**GOOD, "summary": "운수시설의 인명피해"}, "다른 피해"),
            (change(detail="위험은 87%입니다."), "없는 숫자"),
            (change(detail="스프링클러가 설치되어 있습니다."), "단정"),
            (change(detail="소화기가 없습니다."), "단정"),
            (change(source="R9"), "근거 번호"),
            ({"summary": "요약", "items": []}, "항목"),
            ("JSON이 아님", "JSON"),
        ):
            solar._CACHE.clear()
            with self.subTest(why), answering(bad, bad):
                r = solar.generate_checklist(PAYLOAD)
                self.assertEqual(r["source"], "basic")
                self.assertIn(why, r["reason"])

    def test_one_retry_with_the_reason(self):
        """버린 까닭을 알려 주고 한 번만 다시 묻는다"""
        with answering({**GOOD, "summary": "학교"}, GOOD) as chat:
            r = solar.generate_checklist(PAYLOAD)
        self.assertEqual((r["source"], r["attempts"]), ("solar", 2))
        self.assertIn("학교", chat.call_args.args[1])

    def test_failure_keeps_the_basic_checklist(self):
        """AI가 실패하면 규칙과 사례로 만든 기본 점검표를 보여 준다"""
        with answering(solar.SolarError("연결 실패")):
            r = solar.generate_checklist(PAYLOAD)
        self.assertEqual((r["source"], r["reason"]), ("basic", "연결 실패"))
        self.assertEqual([i["source"] for i in r["items"]], ["R1", "C1", "B"])
        peers = {"n": 1487, "causes": [{"cause": "미상·기타", "share": 0.4}, {"cause": "부주의", "share": 0.3}, {"cause": "전기적 요인", "share": 0.27}]}
        payload = {**PAYLOAD, "peers": peers}
        with answering(solar.SolarError("연결 실패")):
            r = solar.generate_checklist(payload)
        self.assertEqual([i["source"] for i in r["items"]], ["R1", "S", "B"])  # 사례 한 건보다 비슷한 화재 전체가 먼저다
        self.assertIn("1,487건에서 원인이 적힌 것 가운데 가장 많은 발화요인은 부주의 (30%)", r["items"][1]["detail"])
        self.assertNotIn("S", solar.evidence({**PAYLOAD, "peers": {**peers, "n": MIN_MATCH - 1}})["근거"])  # 몇 건으로 비율을 말하지 않는다
        sent = solar.evidence(payload)
        for item in r["items"]:
            self.assertLessEqual(solar._numbers(item["detail"]), solar._numbers(json.dumps(sent, ensure_ascii=False)))
        with mock.patch.object(config, "api_key", lambda name: ""):
            self.assertIn("UPSTAGE_API_KEY", solar.generate_checklist(PAYLOAD)["reason"])

    def test_wrong_payload(self):
        """형식이 틀린 요청을 거절한다"""
        for bad in ({}, {**PAYLOAD, "target": "x"}, {**PAYLOAD, "building": {**BUILDING, "static_basket": []}}, {**PAYLOAD, "rules": "x", "building": "y"}):
            self.assertRaises(ValueError, solar.generate_checklist, bad)


if __name__ == "__main__":
    unittest.main()
