"""발생률과 '1년 동안'의 위험: 화재 수와 맞는가, 분류를 바르게 잇는가."""

import math
import random
import unittest

from scripts import annual, building_codes, fire_data, metrics, occurrence, regions, register, vworld_service
from scripts.fire_data import TARGETS
from scripts.occurrence import AREAS, FLOORS, TABLES, USES, YEARS

STEEL = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡"]


class Classes(unittest.TestCase):
    def test_official_tables_add_up(self):
        """공식 건물 수 표의 시도 합이 전국과 같고, 세 표의 전체 동수가 서로 같다"""
        totals = {}
        for name, labels in TABLES:
            stock = register.read_official(name)
            for year in range(2019, 2026):
                parts = [stock[(year, s)] for y, s in stock if y == year and s != "합계"]
                self.assertEqual(len(parts), 17)
                for k in range(len(labels)):
                    self.assertAlmostEqual(sum(p[k] for p in parts) / stock[(year, "합계")][k], 1, delta=1e-3)
                totals.setdefault(year, []).append(sum(stock[(year, "합계")]))
        for year, values in totals.items():
            self.assertLess(max(values) - min(values), 1, year)

    def test_every_place_goes_to_one_official_use(self):
        """화재 장소의 분류가 공식 통계의 다섯 용도에 바르게 이어진다"""
        for place, want in (
            (("주거", "단독주택", "다가구주택(원룸포함)"), "주거용"),
            (("주거", "공동주택", "아파트"), "주거용"),
            (("생활서비스", "음식점", "한식"), "상업용"),
            (("판매,업무시설", "일반업무", "오피스텔"), "상업용"),
            (("의료,복지시설", "의료시설", "의원"), "상업용"),  # 의원은 근린생활시설
            (("의료,복지시설", "의료시설", "종합병원"), "교육·사회용"),
            (("의료,복지시설", "건강시설", "목욕장(사우나, 찜질방)"), "상업용"),
            (("산업시설", "공장시설", "방직공업"), "공업용"),
            (("산업시설", "창고시설", "창고, 물품저장소"), "기타"),
            (("판매,업무시설", "공공기관", "국가 및 지방자치단체 청사"), "기타"),
            (("판매,업무시설", "청소년시설", "기타 청소년시설"), "교육·사회용"),
            (("산업시설", "위생시설", "납골당"), "교육·사회용"),
        ):
            self.assertEqual(USES[register.use_of_fire(place)], want, place)
        for place in (("기타서비스", "기타건축물", "기타 건축물"), ("산업시설", "작업장", "철공소"), ("주거", "기타주택", "비닐하우스"), ("문화제시설", "문화재", "기타 문화재")):
            self.assertIsNone(register.use_of_fire(place), place)

    def test_register_uses_match_fire_places(self):
        """대장 용도와 화재 장소를 따로 이어도 같은 용도에 닿는다"""
        for use, items in building_codes.USE_ITEMS.items():
            parts = dict(i.split(":", 1) for i in items)
            middle = next((m for m, item in fire_data.PLACE_MIDDLE.items() if item == parts.get("장소중")), "")
            if use == "장례시설" or "장소대" not in parts:  # 근린생활시설은 화재 장소의 분류가 아니라 특정소방대상물 칸에 있다
                continue
            self.assertEqual(register.use_of_building(use), register.use_of_fire((parts["장소대"], middle, "")), use)
        self.assertEqual(USES[register.use_of_building("업무시설", "14100")], "기타")  # 공공업무시설
        self.assertEqual(USES[register.use_of_building("업무시설", "14200")], "상업용")
        self.assertIsNone(register.use_of_building(None))

    def test_size_classes(self):
        """층수와 연면적 구간의 경계가 공식 표와 같다"""
        for floors, want in ((1, "1층"), (2, "2-4층"), (4, "2-4층"), (5, "5층"), (6, "6-10층"), (10, "6-10층"), (11, "11-20층"), (21, "21층이상")):
            self.assertEqual(FLOORS[register.floor_class(floors)], want)
        for area, want in ((99.9, "100㎡미만"), (100, "100-200㎡"), (999, "500-1000㎡"), (10_000, "10000㎡이상")):
            self.assertEqual(AREAS[register.area_class(area)], want)
        self.assertEqual([i.split(":")[1] for i in fire_data.AREA_ITEMS], list(AREAS))
        for nothing in (None, 0):
            self.assertIsNone(register.floor_class(nothing))
            self.assertIsNone(register.area_class(nothing))

    def test_sido_of_an_address(self):
        """주소에서 시도를 읽고, 옛 이름·새 이름·통합 뒤의 이름을 하나로 맞춘다"""
        for address, number, want in (
            ("강원도 춘천시", None, "강원특별자치도"), ("전남광주통합특별시 북구 용봉로", None, "광주광역시"), ("전남광주통합특별시 순천시", None, "전라남도"),
            ("세종특별자치시 조치원읍", "4473010100", "세종특별자치시"), ("", "4517010100", "전북특별자치도"), ("가상도시 시연로", None, ""), (None, None, ""),
        ):
            self.assertEqual(regions.address_sido(address, number), want)


class Rates(unittest.TestCase):
    def test_it_recovers_known_rates(self):
        """발생률을 정해 놓고 만든 자료에서 정한 값을 되찾는다"""
        rng = random.Random(1)
        first, second = {k: rng.uniform(0.5, 2) for k in range(6)}, {k: rng.uniform(0.5, 2) for k in range(8)}
        cells = [(a, b) for a in first for b in second]
        homes = [rng.uniform(0.5, 1.5) * 100_000 for _ in cells]
        fires = [n * 0.003 * first[a] * second[b] for n, (a, b) in zip(homes, cells)]
        mean, factors = register.balance(homes, fires, [[a for a, _ in cells], [b for _, b in cells]], prior=0.0, tol=1e-12)
        for a, b in cells:
            self.assertAlmostEqual(mean * factors[0][a] * factors[1][b] / (0.003 * first[a] * second[b]), 1, places=8)

    def test_rare_groups_are_pulled_toward_the_others(self):
        """화재가 많은 묶음은 화재 수를 그대로 맞추고, 드문 묶음의 배수는 1에 가깝게 둔다"""
        homes, places = [10_000.0, 10_000.0, 10_000.0, 40.0], [("가", 1), ("가", 2), ("나", 1), ("나", 2)]
        fires = [5_000.0, 1_000.0, 3_000.0, 0.0]
        mean, (pair,) = register.balance(homes, fires, [places], prior=5.0)
        self.assertAlmostEqual(pair[("가", 1)], 5_005 / (10_000 * mean + 5))
        self.assertAlmostEqual(pair[("나", 2)], 5 / (40 * mean + 5))  # 예상 12건에 0건이면 0이 아니라 0.3배로 본다
        for prior in (1.0, 30.0):
            _, (again,) = register.balance(homes, fires, [places], prior=prior)
            self.assertEqual(again[("나", 2)] > pair[("나", 2)], prior > 5)  # 세게 당길수록 1에 가깝다
        _, tables = register.balance(homes, fires, [[a for a, _ in places], [("", b if b == 1 else None) for _, b in places]], centered=(1,))
        self.assertEqual(tables[1][("", None)], 1.0)  # 모르는 값에는 배수를 두지 않는다

    def test_expected_fires_match_the_records(self):
        """시도마다의 용도·층수·연면적과 전국의 세 속성 칸마다, 지도의 발생률로 예상한 화재 수가 대장의 건물에서 난 화재 수와 같다 (드문 칸은 빼고)"""
        saved, counts = occurrence.load(), occurrence.count_fires(fire_data.load_building_fires()[1], YEARS).table
        expected, actual = {}, {}
        for sido, table in saved.homes.items():
            for cell, homes in table.items():
                n, y = saved.exact(sido, cell) * homes * len(YEARS), counts.get(sido, {}).get(cell, 0.0)
                for name in ((sido, 0, cell[0]), (sido, 1, cell[1]), (sido, 2, cell[2]), cell):
                    expected[name] = expected.get(name, 0.0) + n
                    actual[name] = actual.get(name, 0.0) + y
        for name, y in actual.items():
            if y >= 200:
                self.assertAlmostEqual(expected[name] / y, 1, delta=0.01, msg=name)

    def test_attributes_are_seen_together(self):
        """속성을 함께 볼수록 배우지 않은 해의 화재가 난 건물을 더 잘 짚는다"""
        shapes = fire_data.load_json(occurrence.OCCURRENCE_NAME)["shapes"]
        for name in ("chosen_on", "confirmed_on"):
            self.assertEqual([r[name] for r in shapes], sorted(r[name] for r in shapes))

    def test_it_predicts_the_years_it_has_not_seen(self):
        """2020-2023년의 발생률로 예상한 2024-2025년 화재 수가 실제와 5% 안에서 맞는다"""
        saved = fire_data.load_json(occurrence.OCCURRENCE_NAME)
        self.assertLess(abs(saved["future"]["ratio"] - 1), 0.05)
        for name in ("floors", "area"):  # 계산에 쓰지 않은 공식 동수
            for row in saved["official"][name]:
                self.assertAlmostEqual(row["ratio"], 1, delta=0.06, msg=row["label"])

    def test_unknown_parts_are_averaged(self):
        """모르는 속성이 있으면 나머지 조건이 같은 건물들의 평균 발생률이 된다"""
        saved = occurrence.load()
        homes = {c: n for c, n in saved.homes["경기도"].items() if c[:2] == (0, 1)}
        rates = [saved.rate("경기도", c) for c in homes]
        middle = saved.rate("경기도", (0, 1, None))
        self.assertTrue(min(rates) < middle < max(rates))
        self.assertAlmostEqual(middle, sum(r * n for r, n in zip(rates, homes.values())) / sum(homes.values()))
        self.assertAlmostEqual(saved.rate("경기도", (0, 1, 2)), saved.exact("경기도", (0, 1, 2)))
        everywhere = [(saved.exact(s, (0, 1, 2)), t[(0, 1, 2)]) for s, t in saved.homes.items()]
        self.assertAlmostEqual(saved.rate("전국", (0, 1, 2)), sum(r * n for r, n in everywhere) / sum(n for _, n in everywhere))
        self.assertIsNone(saved.rate("경기도", (None, None, None)))
        self.assertIsNone(saved.rate("", (0, 1, 2)))

    def test_direct_rates_are_plain_division(self):
        """그림에 보이는 발생률이 화재 수 ÷ 건물 수와 같다"""
        saved, links = fire_data.load_json(occurrence.OCCURRENCE_NAME), register.load_links()
        known = [f for f in fire_data.load_building_fires()[1] if f["area"] and f["floors"]]
        homes = sum(n for table in register.cells(YEARS).values() for cell, (n, _) in table.items() if cell[2] == 7)
        row = saved["direct"]["area"][7]
        fires = math.fsum(links.registered_share(f) * dict(links.sizes(f)).get(7, 0.0) for f in known)
        self.assertAlmostEqual(row["fires"] / fires, 1, delta=0.02)  # 층수가 빠진 화재 1%를 나눠 넣는다
        self.assertAlmostEqual(row["rate"], 1e4 * row["fires"] / homes, delta=0.1)
        self.assertTrue(row["ci95"][0] < row["rate"] < row["ci95"][1])

    def test_looks_use_only_known_values(self):
        """지은 때, 세부 용도, 골조를 알 때만 배수를 곱한다"""
        saved = occurrence.load()
        names = [name for name, _ in saved.look("제2종근린생활시설", "음식점", 1975)]
        self.assertEqual(names, ["제2종근린생활시설 (음식점)", "1970년대"])
        self.assertEqual(saved.look("공장"), [])
        light = saved.look("공장", frame=register.frame_group("경량철골구조"))
        self.assertEqual([name for name, _ in light], ["골조 경량철골"])
        self.assertGreater(light[0][1], dict(saved.look("공장", frame=register.frame_group("철근콘크리트구조")))["골조 철근콘크리트"])
        self.assertEqual(saved.look("공장", frame=""), [])
        self.assertEqual([name for name, _ in saved.look(None, built_year=2021)], ["2020년 이후"])
        self.assertEqual(saved.look("숙박시설", cell=(1, 1, 0)), [])  # 100㎡ 미만 건물에서는 재지 못했다
        hotel = dict(saved.look("숙박시설", cell=(1, 1, 5))) | dict(saved.look("숙박시설", cell=(1, 3, 6)))
        self.assertEqual(set(hotel), {"숙박시설"})

    def test_details_average_to_one(self):
        """용도·층수·연면적이 같은 전국 건물에서 세부 용도의 배수를 평균하면 1이다"""
        table, n, total = occurrence.load().looks["use"], {}, {}
        for row in register.load_rows():
            if None not in row.cell:
                name = register.use_name(row.use, row.detail)
                n[row.cell] = n.get(row.cell, 0) + sum(row.n)
                total[row.cell] = total.get(row.cell, 0.0) + sum(row.n) * (table[name][row.cell[1]][row.cell[2]] if name in table else 1.0)
        for cell, homes in n.items():
            if homes >= 100:
                self.assertAlmostEqual(total[cell] / homes, 1, delta=0.002, msg=cell)

    def test_hours_add_up(self):
        """시간대 × 계절의 시간당 배수를 시간으로 가중 평균하면 1이다"""
        table = fire_data.load_json(occurrence.OCCURRENCE_NAME)["hourly"]
        hours = {"시간대:심야(00-06)": 6, "시간대:주간(06-18)": 12, "시간대:야간(18-24)": 6}
        days = {"계절:봄": 92, "계절:여름": 92, "계절:가을": 91, "계절:겨울": 90.33}
        mean = sum(table[t][s] * h * d for t, h in hours.items() for s, d in days.items()) / sum(h * d for h in hours.values() for d in days.values())
        self.assertAlmostEqual(mean, 1, delta=0.002)


class Year(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.annual = annual.load()
        cls.cell = (2, 0, 4)

    def test_risk_is_rate_times_damage(self):
        """1년 위험 = 발생률 × 지은 때, 세부 용도, 골조의 배수 × 피해율이고, 점수는 전국 건물 가운데의 백분위다"""
        crew = fire_data.ARRIVAL_ITEMS[3]
        r = self.annual.result([*STEEL, crew], "경기도", self.cell, "공장", 1985)
        rate = self.annual.occurrence.exact("경기도", self.cell) * self.annual.occurrence.looks["era"]["1980년대"]
        self.assertEqual(r["looks"], [["1980년대", self.annual.occurrence.looks["era"]["1980년대"]]])
        self.assertAlmostEqual(r["fires"], 1e4 * rate, places=1)
        for t in TARGETS:
            share, (times, power) = self.annual.models[t].probability([*STEEL, crew, "세부용도:공장", "다섯용도:공업용", "지은때:1980년대"]), self.annual.pulls[t]
            by_hand = times * (rate * share) ** power
            self.assertAlmostEqual(r[t]["count"], 1e4 * by_hand, places=2)
            self.assertAlmostEqual(r[t]["share"], by_hand / rate, places=5)
            self.assertEqual(r[t]["grade"], annual.grade_of(r[t]["score"]))
        self.assertEqual(r["unknown"], [])
        self.assertEqual(self.annual.result(STEEL, "경기도", (2, None, 4), "공장")["unknown"], ["층수"])
        for nothing in ([], [crew]):  # 동네만 알고 건물을 모르면 점수를 내지 않는다
            self.assertIsNone(self.annual.result(nothing, "경기도", (None, None, None)))
        self.assertIsNone(self.annual.result(STEEL, "", self.cell))

    def test_unknown_parts_are_averaged_over_real_buildings(self):
        """받지 못한 속성은 대장에서 나머지 조건이 같은 건물들의 비율대로 평균한다. 도착 시간을 모르면 다섯 구간을 섞는다"""
        known = [*STEEL, "세부용도:공장", "다섯용도:공업용", "지은때:1980년대"]
        no_roof = [i for i in known if not i.startswith("구조(지붕)")] + [fire_data.ARRIVAL_ITEMS[2]]
        options = self.annual.combos.options(no_roof)
        self.assertGreater(len(options), 3)
        self.assertIn((), [extra for extra, _ in options])  # 대장에도 지붕이 적혀 있지 않은 건물이 실제로 있다
        self.assertAlmostEqual(sum(share for _, share in options), 1)
        for t in TARGETS:
            m = self.annual.models[t]
            self.assertAlmostEqual(self.annual.share(t, no_roof), math.fsum(share * m.probability([*no_roof, *extra]) for extra, share in options), places=6)
            self.assertAlmostEqual(self.annual.share(t, known), sum(m.probability([*known, i]) for i in fire_data.ARRIVAL_ITEMS) / 5, places=6)

    def test_damage_shares_match_the_fires_they_were_learned_from(self):
        """대장의 조건으로 배운 피해율을 배운 화재에서 평균하면 실제 비율과 1% 안에서 맞는다. 대장에 빈칸이 있는 건물은 평균한 값이라 똑같지는 않다"""
        limits, fires = fire_data.load_json("pcy_rules.json")["metadata"]["limits"], fire_data.load_building_fires()[1]
        values = annual.Values(self.annual.models, self.annual.occurrence)
        for t in TARGETS:
            placed = annual.place(fires, t, limits)
            actual = math.fsum(w for (_, _, hurt), w in placed.items() if hurt)
            self.assertAlmostEqual(math.fsum(w * values.share(t, i, k) for (i, k, _), w in placed.items()) / actual, 1, delta=0.01)

    def test_large_values_are_pulled_to_the_average(self):
        """부풀려진 정도를 정해 놓고 만든 자료에서 그 값을 되찾고, 당겨도 전국의 건수는 그대로다"""
        rng = random.Random(3)
        folds = [{k: (1.0, n * math.exp(k / annual.STEP), n * level * math.exp(0.9 * k / annual.STEP)) for k in range(-160, -40) for n in (rng.uniform(1e3, 1e6),)} for level in (0.5, 0.7)]
        self.assertAlmostEqual(annual.slope(folds), 0.9, places=6)
        values = annual.Values(self.annual.models, self.annual.occurrence)
        homes = values.homes()
        for t in TARGETS:
            before = math.fsum(n * values.yearly(t, i, k) for i, k, n in homes)
            values.set_pulls({t: self.annual.pulls[t][1]}, homes)
            self.assertAlmostEqual(math.fsum(n * values.yearly(t, i, k) for i, k, n in homes) / before, 1, places=5)
            self.assertAlmostEqual(values.pulls[t][0] / self.annual.pulls[t][0], 1, places=4)
            self.assertTrue(0.8 < self.annual.pulls[t][1] < 1.05)

    def test_levels(self):
        """1년 기준 등급은 전국 건물의 상위 1·5·20·50%에서 나뉜다"""
        self.assertEqual([annual.grade_of(s) for s in (100, 99, 98.9, 95, 80, 79.9, 50, 49.9, 0)], list("AABBCDDEE"))
        cuts = annual.weighted_cuts([(1.0, 900.0), (2.0, 90.0), (3.0, 10.0)])
        self.assertEqual((cuts[499], cuts[898], cuts[900], cuts[988], cuts[990]), (1.0, 1.0, 2.0, 2.0, 3.0))

    def test_filling_in_what_the_register_lacks(self):
        """직접 넣은 값은 대장에 없는 칸에만 쓰이고, 넣은 결과가 대장에서 확인한 것과 같다"""
        base = {"static_basket": STEEL[:2], "use_class": 2, "use_name": "공장", "sido": "경기도", "frame": "", "usage": "공장", "structure": None, "roof": None, "floors": None, "total_area_m2": None, "built_year": None}
        done = vworld_service.fill_attributes(base, {"usage": "단독주택", "structure": "철골조", "roof": "샌드위치패널", "floors": 1, "total_area_m2": 700})
        self.assertEqual(done["filled"], ["구조", "지붕", "층수", "연면적"])  # 용도는 이미 알고 있어 바꾸지 않는다
        self.assertEqual(sorted(done["static_basket"]), sorted(STEEL))
        self.assertEqual(done["annual"], self.annual.result(STEEL, "경기도", self.cell, "공장", frame=register.UNKNOWN))  # 철골조만으로는 일반철골인지 경량철골인지 모른다
        empty = vworld_service.fill_attributes({**base, "static_basket": [], "use_class": None, "use_name": "", "usage": None}, {"usage": "공장"})
        self.assertEqual((empty["filled"], empty["static_basket"], empty["use_class"], empty["use_name"]), (["용도"], STEEL[:2], 2, "공장"))
        brick = vworld_service.fill_attributes(base, {"structure": "벽돌조"})
        self.assertEqual(brick["frame"], register.frame_group("벽돌구조"))


class Measures(unittest.TestCase):
    def test_population_rank(self):
        """전국 건물 속의 순위(AUC)와 상위 몇 %가 담은 몫이 정의대로 계산한 값과 같다"""
        rng = random.Random(6)
        people = [(rng.randrange(8), rng.uniform(1, 5)) for _ in range(200)]
        cases = [(rng.randrange(8), rng.uniform(0.5, 2)) for _ in range(60)]
        truth = sum(v * w * ((c > s) + 0.5 * (c == s)) for c, v in cases for s, w in people) / sum(w for _, w in people) / sum(v for _, v in cases)
        got = metrics.population_rank(cases, people, range(60), (0.2, 1.0))
        self.assertAlmostEqual(got["auc"], truth, places=4)
        self.assertEqual(got["capture"]["100%"], 1.0)
        self.assertTrue(got["ci95"][0] < got["auc"] < got["ci95"][1])

    def test_auc_within_places(self):
        """시도 안에서만 짝지은 AUC에는 시도 사이의 차이가 들어가지 않는다"""
        scores, labels, places = [1, 2, 11, 12], [False, True, True, False], ["가", "가", "나", "나"]
        self.assertAlmostEqual(metrics.within_auc(scores, labels, places), 0.5)
        shifted = [s + 100 * (p == "나") for s, p in zip(scores, places)]
        self.assertAlmostEqual(metrics.within_auc(shifted, labels, places), 0.5)


if __name__ == "__main__":
    unittest.main()
