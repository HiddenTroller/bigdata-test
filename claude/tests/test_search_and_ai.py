"""비슷한 화재 찾기(LSH)와 AI 체크리스트."""

import json
import re
import unittest
from collections import Counter
from unittest import mock

import fire_pipeline
from scripts import building_codes, config, fire_data, similar_fire_lsh, solar
from scripts.scoring import MIN_MATCH


class Similar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = similar_fire_lsh.get_lsh_index()

    def query(self, place=("장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조"), env=("시간대:심야(00-06)",), **kw):
        return self.index.query(place, env, **{"address": "세종특별자치시 조치원읍 으뜸길 2", **kw})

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
        for c in self.query(house, target="burn", top_k=10)["similar_cases"]:
            self.assertIn(c["reach"], fire_data.WIDE)
        for c in self.query(house, scope="quick", top_k=10)["similar_cases"]:
            self.assertFalse(c["has_casualty"])
            self.assertTrue(0 < c["minutes"] <= similar_fire_lsh.QUICK_MINUTES)
        ten = self.query(house, top_k=10)["similar_cases"]
        self.assertEqual(len(ten), 10)
        self.assertEqual([c["jaccard"] for c in ten], sorted((c["jaccard"] for c in ten), reverse=True))

    def test_early_out_comes_from_the_record(self):
        """'소방대가 끄기 전에 꺼짐'은 진압결과 칸에 적힌 것만 쓰고, 비율은 가장 비슷한 화재들에서 바로 센 값과 같다"""
        ended, flats = fire_data.read_self_out(), ("장소대:주거", "장소중:공동주택")
        for c in self.query(flats, scope="self", top_k=10)["similar_cases"]:
            self.assertIs(c["self_out"], True)
            self.assertGreaterEqual(c["date"][:4], "2021")  # 그 전에는 기록이 없다. 일찍 꺼졌어도 어림하지 않는다
        got = self.query(flats, env=())["peers"]["self_out"]
        other = {fire_data.WIND_ITEM, fire_data.NEIGHBORHOOD_ITEM}  # 이 조건이 더 있으면 똑같이 비슷한 화재가 아니다
        same = [ended[f["id"]] for f in fire_data.load_building_fires()[1] if set(flats) <= f["basket"] and other.isdisjoint(f["basket"]) and f["id"] in ended]
        self.assertEqual(got, {"n": len(same), "share": round(sum(same) / len(same), 3)})
        self.assertGreater(got["share"], self.query(("장소대:산업시설", "장소중:창고시설"), env=())["peers"]["self_out"]["share"] * 3)

    def test_lsh_finds_what_the_full_scan_finds(self):
        """LSH가 더 적게 비교하고도 전수 비교와 같은 유사도를 찾는다"""
        flats = ("장소대:주거", "장소중:공동주택", "구조(기둥벽):철근콘크리트조", "구조(지붕):슬라브가", "건물규모:고층(6+)", "연면적:3000-10000㎡")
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
        want = Counter()
        other = {fire_data.WIND_ITEM, fire_data.NEIGHBORHOOD_ITEM}  # 이 조건이 더 있으면 똑같이 비슷한 화재가 아니다
        same = [f for f in fire_data.load_building_fires()[1] if set(factory) <= f["basket"] and other.isdisjoint(f["basket"])]
        for f, large in zip(same, fire_data.labels(same, "prop", self.index.limits)):
            if large:
                want[f["cause"] or "미상·기타"] += 1
        self.assertEqual(r["peers"]["n"], want.total())
        self.assertGreater(want.total(), 1000)
        for c in r["peers"]["causes"]:
            self.assertAlmostEqual(c["share"], want[c["cause"]] / want.total(), places=3)
        # 조건을 모두 알면 똑같이 비슷한 화재가 몇 건뿐이다. 비율을 낼 만큼 모일 때까지 그다음으로 비슷한 화재를 넣는다
        few = self.query((*factory, "구조(지붕):샌드위치패널", "연면적:500-1000㎡"), env=("시간대:심야(00-06)", "계절:겨울", "습도:건조(<30)", fire_data.WIND_ITEM))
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
GOOD = {"order": [2, 1, 3]}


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

    def test_ai_only_chooses_among_our_sentences(self):
        """AI가 무엇을 답하든 화면에 나오는 문장은 우리가 자료의 값으로 만든 후보뿐이다"""
        found = solar.candidates(solar.evidence(PAYLOAD), PAYLOAD["building"]["static_basket"])
        self.assertGreater(len(found), 3)
        for answer in (GOOD, {"order": [3, 2, 1], "summary": "불이 날 확률은 87%입니다.", "items": [{"title": "스프링클러가 없습니다"}]}):
            solar._CACHE.clear()
            with answering(answer):
                r = solar.generate_checklist(PAYLOAD)
            self.assertEqual(r["source"], "solar")
            self.assertEqual(r["items"], [found[k - 1] for k in answer["order"]])
            self.assertNotIn("87", json.dumps(r, ensure_ascii=False))

    def test_sentences_hold_only_known_facts(self):
        """점검 문장의 숫자가 모두 보낸 자료에 있고, 소방시설이 있다거나 없다고 말하지 않는다"""
        peers = {"n": 1487, "causes": [{"cause": "미상·기타", "share": 0.4}, {"cause": "부주의", "share": 0.3}, {"cause": "전기적 요인", "share": 0.27}], "self_out": {"n": 1312, "share": 0.284}}
        for use, items in building_codes.USE_ITEMS.items():
            building = {**BUILDING, "usage": use, "static_basket": [*items, "구조(기둥벽):목조", "구조(지붕):샌드위치패널", "건물규모:고층(6+)", fire_data.ARRIVAL_ITEMS[4]], "arrival_min": 9.4, "built_year": 1981}
            sent = solar.evidence({**PAYLOAD, "building": building, "peers": peers, "environment": [fire_data.TIME_NIGHT]})
            found = solar.candidates(sent, building["static_basket"])
            self.assertEqual(len({i["title"] for i in found}), len(found))
            for i in found:
                self.assertIn(i["source"], sent["근거"])
                self.assertLessEqual(set(re.findall(r"\d+(?:\.\d+)?", i["detail"].replace(",", ""))), set(re.findall(r"\d+(?:\.\d+)?", json.dumps(sent, ensure_ascii=False))) | {"6"})  # '6층 이상'은 항목의 이름이다
                self.assertNotRegex(i["detail"], r"(스프링클러|소화기|감지기|경보기|소화전)[^.]*(있습니다|없습니다)")
                self.assertTrue(i["detail"].endswith(("확인하세요.", "좁아집니다.")), i)
        self.assertNotIn("동네", " ".join(i["detail"] for i in solar.candidates(solar.evidence(PAYLOAD), [*PAYLOAD["building"]["static_basket"], fire_data.ARRIVAL_ITEMS[4]])))  # 도착 시간을 받지 못했으면 말하지 않는다

    def test_good_answer_is_kept_and_not_asked_again(self):
        """쓸 수 있는 답은 저장해 다시 묻지 않는다"""
        with answering(GOOD) as chat:
            first, second = solar.generate_checklist(PAYLOAD), solar.generate_checklist(PAYLOAD)
        self.assertEqual((first["source"], first["attempts"], chat.call_count), ("solar", 1, 1))
        self.assertIs(first, second)

    def test_wrong_choices_are_rejected(self):
        """후보에 없는 번호, 모자라거나 넘치는 답, 모양이 다른 답을 버리고 정해진 순서로 보여 준다"""
        for bad, why in (({"order": [1, 2, 99]}, "없는 번호"), ({"order": [1, "2", 3]}, "없는 번호"), ({"order": [True, 2, 3]}, "없는 번호"), ({"order": [1, 1, 1]}, "골라야"), ({"order": "1,2,3"}, "없는 번호"), ({"items": []}, "JSON"), ([1, 2, 3], "JSON"), ("JSON이 아님", "JSON")):
            solar._CACHE.clear()
            with self.subTest(bad), answering(bad, bad):
                r = solar.generate_checklist(PAYLOAD)
                self.assertEqual(r["source"], "basic")
                self.assertIn(why, r["reason"])

    def test_one_retry_with_the_reason(self):
        """버린 까닭을 알려 주고 한 번만 다시 묻는다"""
        with answering({"order": [99, 1, 2]}, GOOD) as chat:
            r = solar.generate_checklist(PAYLOAD)
        self.assertEqual((r["source"], r["attempts"]), ("solar", 2))
        self.assertIn("후보에 없는 번호", chat.call_args.args[1])

    def test_failure_keeps_the_basic_checklist(self):
        """AI가 실패해도 규칙, 비슷한 화재, 건물의 속성으로 만든 목록을 보여 준다"""
        with answering(solar.SolarError("연결 실패")):
            r = solar.generate_checklist(PAYLOAD)
        self.assertEqual((r["source"], r["reason"]), ("basic", "연결 실패"))
        self.assertEqual([i["source"] for i in r["items"]][:2], ["R1", "C1"])
        self.assertIn("모르는 속성", r["items"][-1]["title"])
        peers = {"n": 1487, "causes": [{"cause": "미상·기타", "share": 0.4}, {"cause": "부주의", "share": 0.3}, {"cause": "전기적 요인", "share": 0.27}]}
        with answering(solar.SolarError("연결 실패")):
            r = solar.generate_checklist({**PAYLOAD, "peers": peers})
        self.assertEqual([i["source"] for i in r["items"]][:2], ["R1", "S"])  # 사례 한 건보다 비슷한 화재 전체가 먼저다
        self.assertIn("1,487건에서 원인이 적힌 것 가운데 가장 많은 발화요인은 부주의 (30%)", r["items"][1]["detail"])
        self.assertNotIn("S", solar.evidence({**PAYLOAD, "peers": {**peers, "n": MIN_MATCH - 1}})["근거"])  # 몇 건으로 비율을 말하지 않는다
        for n, share, said in ((312, 0.28, True), (MIN_MATCH - 1, 0.28, False), (312, None, False), (312, 0.0, False)):
            sent = solar.evidence({**PAYLOAD, "peers": {**peers, "self_out": {"n": n, "share": share}}})
            early = [i for i in solar.candidates(sent, PAYLOAD["building"]["static_basket"]) if i["source"] == "E"]
            self.assertEqual([i["detail"] for i in early], ["조건이 비슷한 화재 312건 가운데 28%는 소방대가 불을 끄기 전에 꺼졌습니다. 소화기가 어디에 있는지, 쓰는 법을 아는 사람이 있는지 확인하세요."] * said)
        with mock.patch.object(config, "api_key", lambda name: ""):
            self.assertIn("UPSTAGE_API_KEY", solar.generate_checklist(PAYLOAD)["reason"])

    def test_pattern_labels_are_numbers_only(self):
        """강의용 파이프라인의 조합 분류도 번호로만 받는다"""
        self.assertEqual(fire_pipeline.read_labels('답: {"자명": [2], "실질": [1, 4], "설명": "87%"}', 4), ["실질", "자명", "답 없음", "실질"])
        for bad in ("없음", "[1]", '{"자명": []}', '{"자명": [5]}', '{"자명": [1], "실질": [1]}', '{"자명": "1"}', '{"자명": [[1]]}'):
            with self.subTest(bad):
                self.assertRaises(solar.RejectedAnswer, fire_pipeline.read_labels, bad, 4)

    def test_wrong_payload(self):
        """형식이 틀린 요청을 거절한다"""
        for bad in ({}, {**PAYLOAD, "target": "x"}, {**PAYLOAD, "building": {**BUILDING, "static_basket": []}}, {**PAYLOAD, "rules": "x", "building": "y"}):
            self.assertRaises(ValueError, solar.generate_checklist, bad)


if __name__ == "__main__":
    unittest.main()
