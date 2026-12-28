"""704f2b5 판을 검토한 글(2026년 12월 28일)이 짚은 스물한 가지가 되살아나지 않는지 본다. 시험 이름의 번호가 그 글의 항목 번호다.

화면에서만 보이는 것(07의 표와 되돌리기, 08, 17·18의 문장)은 tests/browser.py가 실제 브라우저로 확인한다.
"""

import math
import random
import re
import unittest
from collections import Counter
from pathlib import Path

from scripts import annual, at_fire, benchmark, bldg_hub_service, build_regions, check_limits, find_unit, fire_data, link_buildings, metrics, occurrence, outside_check, register, scoring, similar_fire_lsh, solar, validate_scores, vworld_service
from scripts.fire_data import TARGETS
from scripts.register import YEARS

ROOT = Path(__file__).resolve().parent.parent
YEAR_OF_ERA = (None, 1960, 1975, 1985, 1995, 2005, 2012, 2017, 2022)  # register.ERAS마다 그 안의 한 해


class Yearly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.annual = annual.load()
        cls.fires = fire_data.load_building_fires()[1]

    def test_01_every_combination_gives_an_answer(self):
        """시도와 용도·층수·연면적(모르는 것까지)의 조합 6,426가지에서 한 번도 멈추지 않고, 값을 내거나 '계산 불가'라고 답한다"""
        occ, n, gone = self.annual.occurrence, 0, {}
        steel = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡", fire_data.ARRIVAL_ITEMS[2]]
        for row in register.load_rows():  # 대장에 줄은 있지만 관측 기간에는 아직 없던 건물(2026년 승인)
            years = register.exposure(YEARS)[(row.sido, row.cell[0])]
            gone[(row.sido, row.cell)] = gone.get((row.sido, row.cell), False) or any(v and w for v, w in zip(row.n, years))
        self.assertIn(False, gone.values())
        for sido in occ.factors:
            for use in (*range(5), None):
                for floors in (*range(6), None):
                    for area in (*range(8), None):
                        cell, n = (use, floors, area), n + 1
                        rate, why = occ.rate(sido, cell), self.annual.why_not(sido, cell)
                        self.assertEqual(rate is None or occ.rate("전국", cell) is None, bool(why), (sido, cell))
                        if rate is not None:
                            self.assertTrue(0 < rate < 1, (sido, cell, rate))
                        self.assertEqual(self.annual.result(steel, sido, cell) is None, bool(why))
        self.assertEqual(n, 6_426)
        self.assertIsNotNone(occ.rate("강원특별자치도", (None, 5, 3)))  # 검토 글이 든 보기: 용도 미상, 21층, 350㎡
        for sido, table in occ.homes.items():
            self.assertTrue(all(homes > 0 for homes in table.values()), sido)

    def test_02_the_nation_is_graded_exactly_like_the_map(self):
        """전국 건물에 매긴 점수와 지도가 같은 건물에 매긴 점수·등급이 똑같다. 값을 낼 수 없는 건물은 0으로 치지 않고 순위에서 뺀다"""
        values, rows = annual.Values(self.annual.models, self.annual.occurrence), register.load_rows()
        values.pulls = self.annual.pulls
        everyone = list(annual.population())
        blank = [x for x in everyone if values.known(x[0]) and not values.full[x[0]]]
        never = [x for x in everyone if not values.known(x[0])]
        rng = random.Random(28)
        for i, k, _ in (*rng.sample(everyone, 2_000), *rng.sample(blank, 2_000), *rng.sample(never, min(200, len(never)))):
            r = rows[i]
            shown = self.annual.result(r.basket(), r.sido, r.cell, register.use_name(r.use, r.detail), YEAR_OF_ERA[k], r.frame)
            self.assertEqual(values.known(i), shown is not None)
            if shown is None:
                continue
            self.assertEqual(self.annual.score("fires", values.rate(i, k)), shown["score"])
            for t in TARGETS:
                score = self.annual.score(t, values.yearly(t, i, k))
                self.assertEqual((score, annual.grade_of(score)), (shown[t]["score"], shown[t]["grade"]), (r.sido, r.cell, sorted(r.basket())))
        self.assertGreater(len(blank), 10_000)
        excluded = fire_data.load_json("validation_report.json")["nation"]["excluded"]["buildings"]
        self.assertAlmostEqual(excluded / sum(n for *_, n in never), 1, delta=0.1)
        self.assertEqual(sum(n for *_, n in values.homes()) + sum(n for *_, n in never), sum(n for *_, n in everyone))
        compared = fire_data.load_json(annual.ANNUAL_NAME)["metadata"]["compared"]  # 모형을 만들 때는 전국의 건물을 모두 견준다 (build_model.py)
        self.assertEqual((compared["different"], compared["buildings"], compared["no_value"]), (0, sum(n for *_, n in everyone), sum(n for *_, n in never)))

    def test_03_every_counted_fire_is_learned_from(self):
        """화재는 그 기간에 건물이 있던 칸에만 놓이고, 나눠 놓은 것을 모두 더하면 센 화재 수와 같다. 옮긴 몫도 적혀 있다"""
        counted, homes, links = occurrence.count_fires(self.fires, YEARS), register.cells(YEARS), register.load_links()
        for sido, table in counted.table.items():
            for cell, n in table.items():
                self.assertGreater(homes[sido][cell][0], 0)
                self.assertGreater(n, 0)
        whole = math.fsum(n for table in counted.table.values() for n in table.values())
        self.assertAlmostEqual(whole, counted.total, places=5)
        self.assertAlmostEqual(whole, math.fsum(links.registered_share(f) for f in self.fires if f["sido"]), places=5)
        saved = fire_data.load_json(occurrence.OCCURRENCE_NAME)["metadata"]["placed"]
        for name, value in saved.items():
            self.assertAlmostEqual(getattr(counted, name), value, places=1, msg=name)
        self.assertGreater(saved["moved"], 0)

    def test_03_the_reason_for_no_answer_is_the_right_one(self):
        """시도를 모르는 것과, 시도는 알지만 용도·층수·연면적을 모르는 것을 구별해 알린다"""
        steel = ["구조(기둥벽):철골조"]
        for sido, cell, why in (("강원특별자치도", (None, None, None), "size"), ("", (0, 0, 0), "sido"), ("경기도", (0, 0, 0), "")):
            use = (None, None) if cell[0] is None else (cell[0], "단독주택")
            got = vworld_service.assess(steel, sido, use[0], use[1] or "", "일반철골", None if cell[1] is None else 1, None if cell[2] is None else 50, None)
            self.assertEqual((got["annual_missing"], got["annual"] is None), (why, bool(why)))

    def test_09_only_the_first_four_years_choose(self):
        """발생률에 무엇을 넣을지는 2020-2023년의 값만으로 정해진다. 2024-2025년의 값이 없어도 같은 것을 고른다"""
        looks = fire_data.load_json(register.LINKS_NAME)["looks"]
        blind = [{"looks": r["looks"], "chosen_on": r["chosen_on"]} for r in looks["rows"]]
        self.assertEqual(list(link_buildings.pick(blind)), looks["chosen"])
        self.assertIn("frame", looks["chosen"])
        self.assertEqual(looks["prior"], max(looks["priors"], key=lambda r: r["chosen_on"])["prior"])
        rows = [{"looks": list(names), "chosen_on": v} for names, v in (((), 0.0), (("가",), 50.0), (("나",), 1.0), (("가", "나"), 51.0))]
        self.assertEqual(link_buildings.pick(rows), ("가",))  # 하나를 더해도 거의 나아지지 않으면 넣지 않는다
        leak, report = (fire_data.load_json(name) for name in (validate_scores.LEAK_NAME, validate_scores.REPORT_NAME))  # 두 해의 화재를 뒤섞어 넣고 다시 골라 본 결과
        self.assertEqual((leak["same"], leak["years"], leak["mixed_fires"]), (True, report["test_years"], report["n_test"]))


class Buildings(unittest.TestCase):
    SITE = {"sigunguCd": "99999", "bjdongCd": "12300", "bun": "0009", "ji": "0000"}

    def link(self, ledgers, *buildings):
        dongs = {("99999", "12300"): bldg_hub_service.index_dong([bldg_hub_service.simplify({**self.SITE, **r}) for r in ledgers], True)}
        blank = {"numbers": ["9999912300100090000"], "road": "", "name": "", "dong": "", "use": (), "day": "", "area": None, "footprint": 100.0}
        return bldg_hub_service.link_ledgers([{**blank, **b} for b in buildings], dongs)

    def test_04_one_ledger_never_goes_to_two_buildings(self):
        """공장의 대장이 이름이 같은 옆 건물에 다시 붙지 않는다. 크기를 견줄 수 없는 대장은 이름이 다르면 붙이지 않는다"""
        factory, shed = {"bldNm": "가나공장", "mainPurpsCdNm": "공장", "totArea": 800, "archArea": 800}, {"mainPurpsCdNm": "창고시설", "totArea": 35, "archArea": ""}
        homes = {"name": "가나공장", "footprint": 800.0}, {"name": "가나공장", "footprint": 35.0}
        for ledgers in ([factory, shed], [shed, factory]):
            for order in (homes, homes[::-1]):
                found = {b["footprint"]: r for b, (r, _) in zip(order, self.link(ledgers, *order))}
                self.assertEqual(found[800.0]["total_area"], 800)
                self.assertNotEqual((found[35.0] or {}).get("total_area"), 800)
            self.assertIsNone(self.link(ledgers, homes[1])[0][0])  # 공장이 화면 밖에 있어 창고만 받았어도 이름만 보고 공장의 대장을 붙이지 않는다
        rng = random.Random(4)
        for _ in range(500):  # 이름과 크기를 아무렇게나 섞어도 대장 한 건은 건물 하나에만 붙는다
            names = ("", "가", "나")
            ledgers = [{"bldNm": rng.choice(names), "dongNm": rng.choice(("", "1동", "2동")), "totArea": rng.choice(("", 100, 300)), "archArea": rng.choice(("", 100, 150)), "etcRoof": f"{k}"} for k in range(rng.randrange(1, 4))]
            got = self.link(ledgers, *({"name": rng.choice(names), "dong": rng.choice(("", "1동")), "area": rng.choice((None, 100.0)), "footprint": rng.choice((40.0, 100.0, 160.0))} for _ in range(3)))
            single = Counter(r["roof_detail"] for r, _ in got if r and r["roof_detail"])
            self.assertLessEqual(max(single.values(), default=0), 1)

    @staticmethod
    def shape(*rings, **properties):
        """미터로 적은 고리들. 첫째가 바깥 테두리다."""
        ring = lambda points: [[127 + x / 88_900, 37 + y / 111_000] for x, y in (*points, points[0])]  # noqa: E731
        return {"geometry": {"type": "Polygon", "coordinates": [ring(r) for r in rings]}, "properties": properties}

    def test_05_a_courtyard_is_not_floor(self):
        """중정이 있는 건물과 ㄱ자 건물도 한 동이고, 바닥면적에서 안뜰을 빼며, 위치는 건물 안의 한 점이다"""
        square = lambda a, b: [(a, a), (b, a), (b, b), (a, b)]  # noqa: E731
        for name, rings, area in (("중정", (square(0, 60), square(6, 54)), 3_600 - 2_304), ("ㄱ자", ([(0, 0), (60, 0), (60, 6), (6, 6), (6, 60), (0, 60)],), 684)):
            with self.subTest(name):
                merged = vworld_service.merge_layers([self.shape(*rings, buld_nm=name)], [self.shape(*rings, pnu="하나")])
                self.assertEqual([m["bp"].get("pnu") for m in merged], ["하나"])
                geom, lat, lon, size = vworld_service.round_geometry_and_metrics(self.shape(*rings)["geometry"])
                self.assertAlmostEqual(size / area, 1, delta=0.01)
                self.assertTrue(vworld_service._contains(geom, lon, lat))
        yard, inside = self.shape(square(0, 60), square(6, 54), buld_nm="본관"), self.shape(square(25, 35), pnu="안뜰의 정자")
        merged = vworld_service.merge_layers([yard], [inside])
        self.assertEqual({m["bp"].get("pnu") for m in merged if m["sp"].get("buld_nm") == "본관"}, {None})  # 안뜰에 선 다른 건물의 대장을 붙이지 않는다

    def test_06_a_written_use_stays_in_every_formula(self):
        """대장에 적힌 용도는 화재 통계에 같은 분류가 없어도 바꿔 넣지 않는다. 빈칸에 넣은 용도는 모든 계산에 똑같이 쓰인다"""
        size = {"grnd_flr": "1", "totalarea": "400", "useapr_day": "19990101"}
        tank = vworld_service.resolve_attributes({}, {"usability": "19000", **size}, None, "경기도")
        self.assertEqual((tank["usage"], tank["use_name"]), ("위험물저장및처리시설",) * 2)
        self.assertNotIn("용도", tank["fillable"])
        done = vworld_service.fill_attributes(tank, {"usage": "공장"})
        self.assertEqual((done["filled"], done["values"], done["annual"], done["static_basket"]), ([], {}, tank["annual"], tank["static_basket"]))
        blank, plant = (vworld_service.resolve_attributes({}, {**use, **size}, None, "경기도") for use in ({}, {"usability": "17000"}))
        done = vworld_service.fill_attributes(blank, {"usage": "공장"})
        self.assertEqual((done["filled"], done["values"]), (["용도"], {"usage": "공장"}))
        for key in ("annual", "official", "use_class", "use_name"):
            self.assertEqual(done[key], plant[key], key)
        self.assertEqual(sorted(done["static_basket"]), sorted(plant["static_basket"]))
        self.assertNotEqual(done["annual"], blank["annual"])

    def test_07_the_checklist_says_which_values_were_typed_in(self):
        """점검 목록은 직접 넣은 값으로 문장을 만들고, 대장에서 확인한 값이 아니라고 적는다"""
        building = {"static_basket": ["장소대:산업시설", "장소중:공장시설", "구조(지붕):샌드위치패널"], "usage": "공장", "floors": 2, "total_area_m2": 1_500, "roof": "샌드위치패널", "given": ["용도", "층수", "연면적", "없는 이름"]}
        sent = solar.evidence({"target": "prop", "building": building, "result": {"score": 82, "grade": "A"}})
        facts = sent["근거"]["B"]
        self.assertEqual((facts["용도"], facts["지상 층수"], facts["연면적(㎡)"], facts[solar.GIVEN]), ("공장", 2, 1_500, ["용도", "층수", "연면적"]))
        told = {c["title"]: c["detail"] for c in solar.candidates(sent, building["static_basket"])}
        self.assertTrue(told["기계 둘레의 탈 것"].startswith("직접 넣은 값으로는 공장입니다."))
        self.assertTrue(told["용접과 용단 작업"].startswith("지붕이 샌드위치패널인 건물입니다."))  # 지붕은 대장의 값이다
        plain = solar.evidence({"target": "prop", "building": {**building, "given": []}, "result": {"score": 82, "grade": "A"}})
        self.assertNotIn(solar.GIVEN, plain["근거"]["B"])


class Proof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.links = fire_data.load_json(register.LINKS_NAME)
        cls.report = fire_data.load_json("validation_report.json")
        cls.fires = fire_data.load_building_fires()[1]

    def test_10_towns_are_scored_on_fires_that_did_not_choose(self):
        """읍면동 찾기의 설정은 채점하지 않는 해로 고르고, 작은 동네의 오차도 따로 적는다"""
        found = self.links["inferred"]
        self.assertEqual(sorted(found["picked"]), [str(y) for y in found["tried_on"]])
        self.assertFalse(set(found["learned_on"]) & set(found["tried_on"]))
        rows = found["counts"]["by_size"]
        self.assertEqual([r["label"] for r in rows], [label for _, label in find_unit.SIZES])
        self.assertEqual(sum(r["fires"] for r in rows), found["n"])
        shares = [r["off_share"] for r in rows[1:]]
        self.assertEqual(shares, sorted(shares, reverse=True))  # 화재가 적은 동네일수록 많이 어긋난다

    def test_11_one_building_and_several_are_told_apart(self):
        """이어진 화재를 건물 하나로 가려진 것, 조건이 같은 여럿, 조건이 다른 여럿, 못 이은 것으로 나누고, 이어진 화재만의 성적을 나란히 적는다"""
        whole = Counter("known" if f["year"] <= 2023 else "recent" for f in self.fires)
        for name, parts in self.links["linked"].items():
            self.assertEqual(sum(parts.values()), whole[name])
            self.assertEqual(set(parts), {"one", "alike", "several", "none"})
        one = register.one_home()
        self.assertEqual(len(one), sum(parts["one"] for parts in self.links["linked"].values()))
        found = register.load_fire_links()
        self.assertTrue(all(len(found[name]) == 1 for name in list(one)[::50]))
        for t, row in self.report["nation"]["targets"].items():
            self.assertLess(row["one_home"]["n"], row["linked_only"]["n"])
            self.assertLessEqual(row["linked_only"]["n"], row["n_hits"])
            for name in ("linked_only", "one_home"):
                self.assertTrue(0.5 < row[name]["auc"] < 1, (t, name))

    def test_12_other_ways_of_weighting_are_shown(self):
        """이어지지 않은 화재의 몫을 채우는 방법을 바꾼 결과가 모두 적혀 있고, 지도의 방법만 대장의 건물에서 난 화재의 피해율과 맞는다"""
        for t, row in self.report["map"]["targets"].items():
            ways, truth = row["ways"], row["registered_rate"]
            self.assertEqual(list(ways), list(at_fire.WAYS))
            self.assertEqual((ways["apart"]["auc"], ways["apart"]["grades"]), (row["auc"], row["grades"]))
            self.assertAlmostEqual(ways["apart"]["observed"], truth, delta=0.001)
            for name in ("together", "linked", "one"):
                self.assertGreater(abs(ways[name]["observed"] - truth), 0.001, (t, name))
            self.assertLess(ways["one"]["n"], ways["linked"]["n"])
            for r in ways.values():
                self.assertAlmostEqual(sum(g["fires"] for g in r["grades"]) / r["n"], 1, delta=0.001)

    def test_13_both_tests_are_repeated(self):
        """처음에 두 검정으로 고른 규칙은 다시 검정할 때도 두 검정을 모두 쓴다. 지역의 차이로만 높은 쌍은 피셔 검정만 통과한다"""
        for t in TARGETS:
            r = self.report["targets"][t]["retention"]["passed"]
            self.assertTrue(0 < r["both_again"] <= r["fisher_again"] <= r["n"], r)
        rng, fires = random.Random(13), []
        for k in range(12_000):  # 큰 피해가 잦은 시도에 이 쌍이 몰려 있을 뿐, 같은 시도 안에서는 쌍과 피해가 관계없다
            risky = k % 2 == 0
            pair = rng.random() < (0.5 if risky else 0.1)
            fires.append({"year": 2024 + k // 2 % 2, "sido": "가" if risky else "나", "cas": int(rng.random() < (0.3 if risky else 0.05)), "basket": frozenset({"조건:가", "조건:나"} if pair else {"조건:다"})})
        rule = {"items": ["조건:가", "조건:나"], "pass_cas": True, "lift_cas": 1.5}
        got = validate_scores.retention([rule], fires, "cas", {"cas": 1})["passed"]
        self.assertEqual((got["n"], got["lift_above_1"], got["fisher_again"], got["both_again"]), (1, 1, 1, 0))

    def test_14_the_same_groups_are_compared(self):
        """시도 보정을 확인할 때 번진 범위만, 시간만 맞춘 비교에서도 용도와 연면적은 똑같은 구분으로 맞춘다. 보정 전후에 바뀐 화재 수도 적는다"""
        for f in self.fires[::5_000]:
            use, area, reach, minutes = fire_data.alike(f)
            self.assertEqual(check_limits.same_reach(f), (use, area, reach))
            self.assertEqual(check_limits.same_minutes(f), (use, area, minutes))
        saved = fire_data.load_json("limits_check.json")
        self.assertAlmostEqual(saved["moved"]["out"] - saved["moved"]["in"], sum(r["hits_price"] - r["hits_after"] for r in saved["sido"].values()), delta=0)
        self.assertGreater(saved["moved"]["out"], 0)

    def test_15_a_lot_without_a_count_is_not_a_single_building(self):
        """건물 수가 정확히 1로 적힌 대지만 쓰고, 뺀 대지를 까닭마다 센다"""
        lot = {"use": "단독주택", "frame": "블록", "floors": 1, "area": 80.0, "year": 1985, "fire": False}
        rows, left = outside_check.one_building([{**lot, "count": n} for n in (1, 1, None, 0, 2, 7)] + [{**lot, "count": 1, "area": None}], occurrence.load())
        self.assertEqual((len(rows), dict(left)), (2, {"건물 수가 비어 있음": 1, "0동으로 적힘": 1, "여러 동": 2, "연면적이 비어 있음": 1}))
        saved = fire_data.load_json(outside_check.OUTSIDE_NAME)["gyeongnam"]
        self.assertEqual(saved["single"] + sum(saved["left_out"].values()), saved["lots"])

    def test_16_different_units_are_not_compared(self):
        """5년 동안 불이 난 대지의 수와 한 해의 화재 건수를 견주지 않는다. 연면적만 쓴 것보다 나은지는 구간과 함께 적는다"""
        saved = fire_data.load_json(outside_check.OUTSIDE_NAME)["gyeongnam"]
        self.assertNotIn("years", saved)
        self.assertAlmostEqual(saved["auc"] - saved["auc_area_only"], saved["auc_gap"]["value"], delta=0.0002)
        row = saved["by_area"][-1]
        self.assertAlmostEqual(row["actual"], (row["fires"] / row["calm"]) / (saved["fires"] / saved["calm"]), delta=0.01)


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regions = fire_data.load_json("regions.json")

    def test_17_expected_fires_are_not_called_a_chance(self):
        """한 해에 예상되는 화재 수를 불이 날 확률이라고 적지 않는다. 한 건물에서 여러 번 날 수도 있다"""
        for name in ("static/app_lsh.js", "static/report.js", "report_lsh.html", "index_lsh.html", "README.md", "docs/보고서.md", "docs/검증.md", "docs/없앤_오류와_범위.md"):
            text = (ROOT / name).read_text(encoding="utf-8").replace("이 건물은 불이 날 확률이 87%다", "")  # 쓰면 안 되는 말의 보기
            self.assertIsNone(re.search(r"불이 날 (가능성|확률)(이|은)? [\d.$]", text), name)
        r = annual.load().result(["장소대:산업시설", "장소중:공장시설"], "경기도", (2, 0, 7), "공장", 1985)
        self.assertGreater(r["fires"], 100)  # 1만 동에서 한 해에 난 화재의 수다
        self.assertFalse([k for k in r if "chance" in k or "probab" in k])

    def test_18_shared_fires_widen_the_interval(self):
        """확실히 이 동네의 화재면 보통의 구간이고, 확률로 나눠 센 화재가 섞이면 구간이 넓어진다. 배분을 되풀이해 다시 뽑은 구간과도 맞는다"""
        rng = random.Random(18)
        flags = [rng.random() < 0.2 for _ in range(60)]
        sure, shared = [1.0] * 60, [1.0] * 20 + [rng.choice((0.2, 0.5, 0.8)) for _ in range(40)]
        self.assertEqual(metrics.shared_wilson(flags, sure), metrics.wilson(sum(flags), 60))
        low, high = metrics.shared_wilson(flags, shared)
        plain = metrics.wilson(sum(w for y, w in zip(flags, shared) if y), sum(shared))
        self.assertGreater(high - low, plain[1] - plain[0])
        for again in (build_regions.redraw([(flags, shared)] * 5), self.regions["emd"]["interval"]):
            self.assertGreater(again["drawn"], 1)
            self.assertAlmostEqual(again["formula"] / again["drawn"], 1, delta=0.05)
        for row in self.regions["emd"]["rows"]:  # 비율이 있으면 건수도 0이 아니다
            for t in TARGETS:
                if row[t]["n"]:
                    self.assertAlmostEqual(row[t]["rate"], row[t]["hits"] / row[t]["n"], delta=0.02 + 0.011 / row[t]["n"])
                    self.assertTrue(row[t]["hits"] > 0 or row[t]["rate"] < 0.02, row["name"])

    def test_19_empty_towns_have_no_value(self):
        """대장에 건물이 없는 구역에는 1년 값이 없고, 화재 기록이 없는 구역에는 두 값이 모두 없다"""
        rows = self.regions["emd"]["rows"]
        no_homes, no_fires = [r for r in rows if not r["homes"]], [r for r in rows if not r["fires"]]
        self.assertEqual({"no_homes": len(no_homes), "no_fires": len(no_fires)}, self.regions["emd"]["blank"])
        self.assertTrue({"진서면", "임남면"} <= {r["name"] for r in no_homes})
        for r in rows:
            for t in TARGETS:
                self.assertEqual(r["shown"]["now"][t] is None, not r[t]["n"], (r["name"], t))
                self.assertEqual(r["shown"]["year"][t] is None, not (r["homes"] and r["fires"]), (r["name"], t))
        self.assertTrue(all(c is not None for kind in ("cuts", "year_cuts") for t in TARGETS for c in self.regions["emd"][kind][t]))

    def test_20_spread_has_one_meaning_everywhere(self):
        """확산은 어디에서나 여러 층, 건물 전체, 옆 건물로 번진 것이다"""
        self.assertEqual(fire_data.TARGET_DEFS["burn"], "여러 층·건물 전체·옆 건물로 번짐")
        self.assertEqual(len(fire_data.WIDE), 3)
        for name in ("static/app_lsh.js", "static/report.js", "report_lsh.html", "index_lsh.html", "README.md", "scripts/scope.py", "docs/보고서.md", "docs/검증.md", "docs/없앤_오류와_범위.md"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                for m in re.finditer(r"건물 전체(나|·|와|, )(<br>)?옆 건물", line):
                    self.assertRegex(line[max(0, m.start() - 12) : m.start()], r"여러 층(이나|·|, |과)? ?(<br>)?$", f"{name}: {line[:80]}")

    def test_21_the_search_is_tested_like_the_map_uses_it(self):
        """검색 시험이 지도와 같은 용도로 찾고, 후보와 견준 수와 발화요인을 세며 견준 수를 따로 알린다"""
        index = similar_fire_lsh.get_lsh_index()
        uses = [u for u in index.by_use if index.tokens[u].startswith(("장소중", "건물용도"))]
        queries = benchmark.make_queries(index, sorted(uses), 3, 7)
        for q in queries:
            wanted = similar_fire_lsh.purpose_item(index.tokens[i] for i in q["tokens"])
            self.assertEqual(index.tokens[q["use"]], wanted)
        check = fire_data.load_json("lsh_check.json")["new_queries"]["overall"]
        self.assertTrue(0 < check["through_lsh"]["n"] < check["n"])
        got = index.query(["장소대:산업시설", "장소중:공장시설", "건물규모:저층(1~2)", "연면적:500-1000㎡"], [], address="", top_k=3, target="prop", scope="major")
        s = got["stats"]
        self.assertEqual(s["counted_sets"], len(index.by_use[index.token_id["장소중:공장시설"]]))
        self.assertLessEqual(s["compared_sets"], s["counted_sets"])
        self.assertGreaterEqual(s["total_ms"], s["search_ms"])


assert scoring.BUILDING_GROUPS == tuple(vworld_service.FILL)

if __name__ == "__main__":
    unittest.main()
