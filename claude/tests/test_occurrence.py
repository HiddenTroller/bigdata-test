"""발생률과 '1년 동안'의 위험: 공식 건물 수와 맞는가, 분류를 바르게 잇는가."""

import math
import random
import unittest
from collections import Counter

from scripts import building_codes, fire_data, metrics, occurrence, regions, scoring, vworld_service
from scripts.fire_data import TARGETS
from scripts.occurrence import AREAS, FLOORS, TABLES, USES, YEARS

STEEL = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡"]


class Classes(unittest.TestCase):
    def test_official_tables_add_up(self):
        """공식 건물 수 표의 시도 합이 전국과 같고, 세 표의 전체 동수가 서로 같다"""
        totals = {}
        for name, labels in TABLES:
            stock = occurrence.read_stock(name)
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
            self.assertEqual(USES[occurrence.use_of_fire(place)], want, place)
        for place in (("기타서비스", "기타건축물", "기타 건축물"), ("산업시설", "작업장", "철공소"), ("주거", "기타주택", "비닐하우스"), ("문화제시설", "문화재", "기타 문화재")):
            self.assertIsNone(occurrence.use_of_fire(place), place)

    def test_register_uses_match_fire_places(self):
        """대장 용도와 화재 장소를 따로 이어도 같은 용도에 닿는다"""
        for use, items in building_codes.USE_ITEMS.items():
            parts = dict(i.split(":", 1) for i in items)
            middle = next((m for m, item in fire_data.PLACE_MIDDLE.items() if item == parts.get("장소중")), "")
            if use == "장례시설" or "장소대" not in parts:  # 근린생활시설은 화재 장소의 분류가 아니라 특정소방대상물 칸에 있다
                continue
            self.assertEqual(occurrence.use_of_building(use), occurrence.use_of_fire((parts["장소대"], middle, "")), use)
        self.assertEqual(USES[occurrence.use_of_building("업무시설", "14100")], "기타")  # 공공업무시설
        self.assertEqual(USES[occurrence.use_of_building("업무시설", "14200")], "상업용")
        self.assertIsNone(occurrence.use_of_building(None))

    def test_size_classes(self):
        """층수와 연면적 구간의 경계가 공식 표와 같다"""
        for floors, want in ((1, "1층"), (2, "2-4층"), (4, "2-4층"), (5, "5층"), (6, "6-10층"), (10, "6-10층"), (11, "11-20층"), (21, "21층이상")):
            self.assertEqual(FLOORS[occurrence.floor_class(floors)], want)
        for area, want in ((99.9, "100㎡미만"), (100, "100-200㎡"), (999, "500-1000㎡"), (10_000, "10000㎡이상")):
            self.assertEqual(AREAS[occurrence.area_class(area)], want)
        self.assertEqual([i.split(":")[1] for i in fire_data.AREA_ITEMS], list(AREAS))
        for nothing in (None, 0):
            self.assertIsNone(occurrence.floor_class(nothing))
            self.assertIsNone(occurrence.area_class(nothing))

    def test_sido_of_an_address(self):
        """주소에서 시도를 읽고, 옛 이름·새 이름·통합 뒤의 이름을 하나로 맞춘다"""
        for address, number, want in (
            ("강원도 춘천시", None, "강원특별자치도"), ("전남광주통합특별시 북구 용봉로", None, "광주광역시"), ("전남광주통합특별시 순천시", None, "전라남도"),
            ("세종특별자치시 조치원읍", "4473010100", "세종특별자치시"), ("", "4517010100", "전북특별자치도"), ("가상도시 시연로", None, ""), (None, None, ""),
        ):
            self.assertEqual(regions.address_sido(address, number), want)


class Raking(unittest.TestCase):
    def test_it_recovers_known_rates(self):
        """발생률을 정해 놓고 만든 자료에서 정한 값을 되찾는다"""
        rng = random.Random(1)
        use, floors, area = [0.002, 0.004, 0.006, 0.003, 0.005], [1, 1.3, 1.6, 2, 2.5, 3], [1, 1.2, 1.5, 2, 3, 4, 6, 9]
        homes = {(u, f, a): rng.uniform(0.5, 1.5) * 10_000 for u in range(5) for f in range(6) for a in range(8)}
        fires = Counter({c: n * use[c[0]] * floors[c[1]] * area[c[2]] for c, n in homes.items()})
        margins = [[sum(n for c, n in homes.items() if c[d] == k) for k in range(size)] for d, size in enumerate((5, 6, 8))]
        got = occurrence.against_first(occurrence.rake(fires, margins, tol=1e-10), fires)
        for found, want in zip(got, (use, floors, area)):
            for a, b in zip(found, want):
                self.assertAlmostEqual(a / b, 1, places=6)

    def test_too_few_fires_are_handled(self):
        """화재가 없는 구간이 있어도 나머지는 맞고, 세 표를 함께 맞출 수 없으면 용도만 맞춘다 (숫자가 깨지지 않는다)"""
        margins = [[100.0, 50.0, 1.0, 1.0, 1.0], [80.0, 60.0, 5.0, 5.0, 2.0, 1.0], [70.0, 40.0, 20.0, 10.0, 5.0, 4.0, 2.0, 2.0]]
        full = Counter({(u, f, a): 1 + (u + f + a) % 3 for u in range(5) for f in range(5) for a in range(8)})  # 21층 이상만 화재가 없다
        got = occurrence.rake(full, margins)
        share = (sum(margins[1]) - 1) / sum(margins[1])
        for k in range(5):
            self.assertAlmostEqual(sum(n / math.prod(got[d][c[d]] for d in range(3)) for c, n in full.items() if c[0] == k) / margins[0][k], share, delta=1e-3)
        few = Counter({(0, 0, 0): 3, (1, 1, 1): 2})  # 층수 1층 건물이 용도 0보다 적어 맞출 수 없다
        self.assertIsNone(occurrence.rake(few, margins))
        usual = [[0.01] * 5, [1.0, 1.5, 2.0, 2.5, 3.0, 4.0], [1.0, 1.2, 1.5, 2.0, 3.0, 4.0, 6.0, 9.0]]
        use, floors, area = occurrence.use_only(few, margins[0], usual)
        self.assertEqual((floors, area), (usual[1], usual[2]))
        self.assertAlmostEqual(3 / (use[0] * 1 * 1), 100)
        self.assertAlmostEqual(2 / (use[1] * 1.5 * 1.2), 50)
        self.assertEqual(use[2], 0.01)

    def test_it_matches_the_official_counts(self):
        """화재를 발생률로 나눠 되돌린 건물 수가 시도마다 공식 표의 모든 칸과 맞는다 (드문 구간에 전국 배수를 쓴 세종·제주는 3% 안에서)"""
        saved, used_nation = occurrence.load(), set()
        for sido, cells in saved.fires.items():
            gaps, rare = [], False
            for d, (name, labels) in enumerate(TABLES):
                want = occurrence.building_years(occurrence.read_stock(name), sido, YEARS)
                for k in range(len(labels)):
                    if sum(n for c, n in cells.items() if c[d] == k) < occurrence.MIN_FIRES:
                        rare |= d > 0  # 층수·면적의 드문 구간만 전국 배수를 쓴다
                    else:
                        gaps.append(abs(sum(saved.buildings(sido, c) for c in cells if c[d] == k) / want[k] - 1))
            if rare:
                used_nation.add(sido)
            self.assertLess(max(gaps), 0.03 if rare else 0.001, sido)
        self.assertEqual(used_nation, {"세종특별자치시", "제주특별자치도"})

    def test_unknown_parts_are_averaged(self):
        """모르는 속성이 있으면 나머지 조건이 같은 건물들의 평균 발생률이 된다"""
        saved = occurrence.load()
        cell = (0, 1, 2)
        known = [saved.rate("경기도", (0, 1, a)) for a in range(8) if saved.fires["경기도"].get((0, 1, a))]
        middle = saved.rate("경기도", (0, 1, None))
        self.assertTrue(min(known) < middle < max(known))
        fires = sum(n for (u, f, _), n in saved.fires["경기도"].items() if (u, f) == (0, 1))
        homes = sum(saved.buildings("경기도", c) for c in saved.fires["경기도"] if c[:2] == (0, 1))
        self.assertAlmostEqual(middle, fires / homes)
        self.assertAlmostEqual(saved.rate("경기도", cell), saved.exact("경기도", cell))
        self.assertIsNone(saved.rate("경기도", (None, None, None)))
        self.assertIsNone(saved.rate("", cell))

    def test_direct_rates_are_plain_division(self):
        """가정 없이 구한 발생률이 화재 수 ÷ 건물 수와 같다"""
        saved = fire_data.load_json(occurrence.OCCURRENCE_NAME)
        fires = fire_data.load_building_fires()[1]
        n = sum(f["area"] is not None and f["area"] >= 10_000 for f in fires)
        homes = sum((occurrence.read_stock("area")[(y - 1, "합계")][7] + occurrence.read_stock("area")[(y, "합계")][7]) / 2 for y in YEARS)
        row = saved["direct"]["area"][7]
        self.assertEqual(row["fires"], n)
        self.assertAlmostEqual(row["rate"], 1e4 * n / homes, places=2)
        self.assertTrue(row["ci95"][0] < row["rate"] < row["ci95"][1])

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
        """1년 위험 = 발생률 × 피해율이고, 점수는 전국 건물 가운데의 백분위다"""
        r = self.annual.result(STEEL, "경기도", self.cell)
        rate = self.annual.occurrence.exact("경기도", self.cell)
        self.assertAlmostEqual(r["fires"], 1e4 * rate, places=1)
        for t in TARGETS:
            model = self.annual.models[t]
            by_hand = math.fsum(share * model.probability([*STEEL, *items]) for items, share in self.annual.mix)
            self.assertAlmostEqual(r[t]["share"], by_hand, places=5)
            self.assertAlmostEqual(r[t]["count"], 1e4 * rate * by_hand, places=2)
            self.assertEqual(r[t]["grade"], scoring.annual_grade(r[t]["score"]))
        self.assertEqual(r["unknown"], [])
        self.assertEqual(self.annual.result(STEEL, "경기도", (2, None, 4))["unknown"], ["층수"])
        self.assertIsNone(self.annual.result([], "경기도", self.cell))
        self.assertIsNone(self.annual.result(STEEL, "", self.cell))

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
        base = {"static_basket": STEEL[:2], "use_class": 2, "sido": "경기도", "floors": None, "total_area_m2": None, "built_year": None}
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
        cases = [rng.randrange(8) for _ in range(60)]
        total = sum(w for _, w in people)
        truth = sum(w * ((c > s) + 0.5 * (c == s)) for c in cases for s, w in people) / total / len(cases)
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
