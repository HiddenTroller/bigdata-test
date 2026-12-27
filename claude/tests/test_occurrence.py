"""발생률과 '1년 동안'의 위험: 화재 수와 맞는가, 분류를 바르게 잇는가."""

import math
import random
import unittest

from scripts import building_codes, fire_data, logistic, metrics, occurrence, regions, register, scoring, vworld_service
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
        saved, counts = occurrence.load(), occurrence.count_fires(fire_data.load_building_fires()[1], YEARS)
        expected, actual = {}, {}
        for sido, table in saved.homes.items():
            for cell, homes in table.items():
                n, y = saved.exact(sido, cell) * homes * len(YEARS), counts[sido].get(cell, 0.0)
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
        """지은 때와 세부 용도를 알 때만 배수를 곱한다"""
        saved = occurrence.load()
        names = [name for name, _ in saved.look("제2종근린생활시설", "음식점", 1975)]
        self.assertEqual(names, ["제2종근린생활시설 (음식점)", "1970년대"])
        self.assertEqual(saved.look("공장"), [])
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
        cls.annual = scoring.load_annual()
        cls.cell = (2, 0, 4)

    def test_risk_is_rate_times_damage(self):
        """1년 위험 = 발생률 × 지은 때와 세부 용도의 배수 × 피해율이고, 점수는 전국 건물 가운데의 백분위다"""
        look = self.annual.occurrence.look("공장", built_year=1985)
        r = self.annual.result(STEEL, "경기도", self.cell, look)
        rate = self.annual.occurrence.exact("경기도", self.cell) * self.annual.occurrence.looks["era"]["1980년대"]
        self.assertEqual(r["looks"], [["1980년대", self.annual.occurrence.looks["era"]["1980년대"]]])
        self.assertAlmostEqual(r["fires"], 1e4 * rate, places=1)
        for t in TARGETS:
            model = self.annual.models[t]
            average = math.fsum(share * model.probability([*STEEL, *items]) for items, share in self.annual.mix)
            shift, by_damage, by_rate = self.annual.correction[t]
            by_hand = scoring.sigmoid(shift + by_damage * math.log(average / (1 - average)) + by_rate * math.log(1e4 * rate))
            self.assertAlmostEqual(r[t]["share"], by_hand, places=5)
            self.assertAlmostEqual(r[t]["count"], 1e4 * rate * by_hand, places=2)
            self.assertEqual(r[t]["grade"], scoring.annual_grade(r[t]["score"]))
        self.assertEqual(r["unknown"], [])
        self.assertEqual(self.annual.result(STEEL, "경기도", (2, None, 4))["unknown"], ["층수"])
        self.assertIsNone(self.annual.result([], "경기도", self.cell))
        self.assertIsNone(self.annual.result(STEEL, "", self.cell))

    def test_correction_keeps_the_average(self):
        """대장의 조건으로 매긴 피해율을 이어진 화재에 맞추면, 그 화재들의 평균이 실제 비율과 같아진다"""
        limits, (rates, raw), era = fire_data.load_json("pcy_rules.json")["metadata"]["limits"], self.annual.values(), self.annual.by_era()
        fires = fire_data.load_building_fires()[1]
        for t in TARGETS:
            known = fire_data.labelled(fires, t)
            hurt = fire_data.labels(known, t, limits)
            hits, rest = (register.spots([f for f, y in zip(known, hurt) if y == side]) for side in (True, False))
            actual = math.fsum(w for *_, w in hits)
            predicted = math.fsum(w * self.annual.correct(t, raw[t][i], rates[i] * era[col]) for _, i, col, w in (*hits, *rest))
            self.assertAlmostEqual(predicted / actual, 1, places=3)
        points = [(1.0, x, z) for x in (-3.0, -1.0, 0.5) for z in (0.0, 1.0, 4.0)]
        for got, want in zip(logistic.recalibrate([(p, 1000.0, 1000 * scoring.sigmoid(-0.5 + 0.8 * p[1] - 0.2 * p[2])) for p in points]), (-0.5, 0.8, -0.2)):
            self.assertAlmostEqual(got, want)

    def test_time_and_weather_shares_add_up(self):
        """1년 평균에 쓰는 시간·날씨 조합의 비율을 더하면 1이다"""
        self.assertAlmostEqual(sum(share for _, share in self.annual.mix), 1, places=6)

    def test_levels(self):
        """1년 기준 등급은 전국 건물의 상위 1·5·20·50%에서 나뉜다"""
        self.assertEqual([scoring.annual_grade(s) for s in (100, 99, 98.9, 95, 80, 79.9, 50, 49.9, 0)], list("AABBCDDEE"))
        cuts = scoring.weighted_cuts([(1.0, 900.0), (2.0, 90.0), (3.0, 10.0)])
        self.assertEqual((cuts[499], cuts[898], cuts[900], cuts[988], cuts[990]), (1.0, 1.0, 2.0, 2.0, 3.0))

    def test_filling_in_what_the_register_lacks(self):
        """직접 넣은 값은 대장에 없는 칸에만 쓰이고, 넣은 결과가 대장에서 확인한 것과 같다"""
        base = {"static_basket": STEEL[:2], "use_class": 2, "use_name": "공장", "sido": "경기도", "floors": None, "total_area_m2": None, "built_year": None}
        done = vworld_service.fill_attributes(base, {"usage": "단독주택", "structure": "철골조", "roof": "샌드위치패널", "floors": 1, "total_area_m2": 700})
        self.assertEqual(done["filled"], ["구조", "지붕", "층수", "연면적"])  # 용도는 이미 알고 있어 바꾸지 않는다
        self.assertEqual(sorted(done["static_basket"]), sorted(STEEL))
        self.assertEqual(done["annual"], self.annual.result(STEEL, "경기도", self.cell))
        empty = vworld_service.fill_attributes({**base, "static_basket": [], "use_class": None}, {"usage": "공장"})
        self.assertEqual((empty["filled"], empty["static_basket"], empty["use_class"]), (["용도"], STEEL[:2], 2))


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
