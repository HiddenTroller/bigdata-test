"""원자료 읽기, 장바구니, A-Priori·PCY, 피셔 검정, 로지스틱 회귀, 평가 지표."""

import math
import random
import unittest
from collections import Counter
from itertools import combinations

from scripts import audit_data, fire_data, logistic, metrics, mining
from scripts.mine_pcy_bonferroni_rules import fisher_greater, stratified_greater


def row(**kw):
    return {"FIRE_TYPE_NM": "건축,구조물", "RCPT_DT": "20230115023000", **kw}


class Basket(unittest.TestCase):
    def test_spelling_variants_are_merged(self):
        """'시멘트벽돌조', '샌드위치판넬' 같은 표기 차이를 한 항목으로 합친다"""
        b = fire_data.build_basket(row(BLDG_STRCTR_NM="시멘트벽돌조", BLDG_SRTRF_NM="샌드위치판넬"))
        self.assertLessEqual({"구조(기둥벽):벽돌조", "구조(지붕):샌드위치패널"}, b)

    def test_station_has_a_use(self):
        """역사·터미널·공항·항만 화재에 용도 항목이 생긴다"""
        for name in ("역사,터미널", "항공시설", "항만시설"):
            self.assertIn("장소중:운수시설", fire_data.build_basket(row(FCLT_PLC_MCLSF_NM=name)))

    def test_bad_humidity_makes_no_item(self):
        """-999, 0, 100% 초과 같은 습도 오류값으로 항목을 만들지 않는다"""
        for bad in ("-999.0", "0", "0.0", "996.0", "100.1", "", "NONE"):
            self.assertFalse(any(i.startswith("습도") for i in fire_data.build_basket(row(HR_UNIT_HUM=bad))), bad)
        self.assertIn("습도:건조(<30)", fire_data.build_basket(row(HR_UNIT_HUM="29.9")))

    def test_wind_is_read_from_category_text(self):
        """'5~8 m/s' 같은 풍속 구간을 읽는다"""
        for text, want in (("0~4 m/s", False), ("5~8 m/s", True), ("18 m/s 이상", True), ("NONE", False), ("", False)):
            self.assertEqual(fire_data.WIND_ITEM in fire_data.build_basket(row(HR_UNIT_WSPD_INFO=text)), want, text)

    def test_nothing_known_only_after_the_fire(self):
        """도착 시각·발화요인·피해액처럼 불이 난 뒤의 값은 조건에 들어가지 않는다"""
        self.assertFalse(set(fire_data.BASKET_COLUMNS) & set(audit_data.AFTER_FIRE))
        b = fire_data.build_basket(row(GRNDS_ARVL_DT="20230115024500", CMBS_EXPOBJ_LCLSF_NM="합성수지", IGTN_DMNT_LCLSF_NM="부주의", PRPT_DAM_AMT="900000"))
        self.assertEqual(b, {"시간대:심야(00-06)", "계절:겨울"})

    def test_items_stay_in_vocabulary(self):
        """모든 장소 분류가 정해진 항목으로만 바뀐다"""
        for name in fire_data.PLACE_MIDDLE:
            self.assertLessEqual(fire_data.build_basket(row(FCLT_PLC_MCLSF_NM=name, BLDG_GFA="128", GRND_NOFL="3")), set(fire_data.VOCABULARY))

    def test_only_building_fires(self):
        """건축물 화재만 쓴다 (쓰레기·선박·위험물·차량 제외)"""
        self.assertTrue(fire_data.is_building_fire(row()))
        for other in ("기타(쓰레기 화재등)", "선박,항공기", "위험물,가스제조소등", "자동차,철도차량"):
            self.assertFalse(fire_data.is_building_fire(row(FIRE_TYPE_NM=other)))

    def test_pairs_must_join_different_properties(self):
        """뜻이 겹치는 항목끼리는 쌍을 만들지 않는다"""
        ok = fire_data.is_valid_pair
        self.assertTrue(ok("구조(기둥벽):철골조", "시간대:심야(00-06)"))
        self.assertTrue(ok("구조(기둥벽):철골조", "구조(지붕):샌드위치패널"))
        self.assertFalse(ok("장소대:주거", "장소중:단독주택"))
        self.assertFalse(ok("건물용도:근린생활시설", "장소중:음식점"))
        self.assertFalse(ok("시간대:심야(00-06)", "계절:겨울"))

    def test_area_edges_and_limits(self):
        """연면적 구간의 경계와 상위 5% 기준을 바르게 계산한다"""
        for value, item in ((99.9, 0), (100, 1), (300, 3), (999, 4), (1000, 5), (9999, 6), (10000, 7)):
            self.assertEqual(fire_data.area_item(value), fire_data.AREA_ITEMS[item])
        self.assertIsNone(fire_data.area_item(0))
        self.assertEqual(fire_data.top_share_limit(range(100)), 95)


def burnt(sido, amount, reach="발화지점만 연소", year=2025):
    """피해 기준을 시험할 화재 한 건."""
    return {"sido": sido, "real": fire_data.real_amount(amount, year), "reach": reach, "place": ("주거", "단독주택", ""), "area": 90.0, "cas": 0, "minutes": 12.0}


class Damage(unittest.TestCase):
    def test_prices_are_compared_in_one_year(self):
        """그해의 금액을 공사비지수로 2025년 가격으로 바꾼다"""
        self.assertAlmostEqual(fire_data.real_amount(1000, 2020), 1314)
        self.assertEqual(fire_data.real_amount(1000, 2025), 1000)
        self.assertEqual([y for y in (*fire_data.TRAIN_YEARS, *fire_data.TEST_YEARS) if y not in fire_data.COST_INDEX], [])

    def test_recording_style_is_removed_but_real_difference_stays(self):
        """같은 화재를 세 배로 적는 시도의 차이는 없애고, 불이 정말 크게 번지는 시도의 차이는 남긴다"""
        rng = random.Random(9)
        wide, small = "발화건물 전체 연소", "발화지점만 연소"
        fires = []
        for sido, style, share in (("가", 1.0, 0.1), ("나", 3.0, 0.1), ("다", 1.0, 0.3)):  # (적는 방식의 배율, 넓게 번진 비율)
            for _ in range(8000):
                reach = wide if rng.random() < share else small
                fires.append(burnt(sido, style * rng.lognormvariate(9 if reach == wide else 6, 1), reach))
        limits = fire_data.damage_limits(fires)
        ratio, large = limits["ratio"], Counter(f["sido"] for f, y in zip(fires, fire_data.labels(fires, "prop", limits)) if y)
        self.assertAlmostEqual(ratio["나"] / ratio["가"], 3, delta=0.35)
        self.assertAlmostEqual(ratio["다"] / ratio["가"], 1, delta=0.15)
        self.assertAlmostEqual(sum(large.values()) / len(fires), 0.05, delta=0.002)
        self.assertAlmostEqual(large["나"] / large["가"], 1, delta=0.15)
        self.assertGreater(large["다"] / large["가"], 2.3)  # 시도마다 상위 5%를 잘랐다면 1이 된다

    def test_unknown_reach_is_not_counted_as_small(self):
        """번진 범위가 적히지 않은 화재를 '번지지 않음'으로 세지 않는다"""
        fires = [burnt("가", 1, r) for r in ("", "발화층만 연소", "다수층 연소", "인근 건물로 연소")]
        self.assertEqual(fire_data.labels(fires, "burn", {}), [None, False, True, True])
        self.assertEqual(len(fire_data.labelled(fires, "burn")), 3)
        self.assertEqual(len(fire_data.labelled(fires, "prop")), 4)
        self.assertEqual(fire_data.sido_ratios(fires[:1]), {})  # 번진 범위를 하나도 모르면 배율을 만들지 않는다


class Mining(unittest.TestCase):
    def test_pcy_equals_apriori_and_brute_force(self):
        """PCY와 A-Priori가 모두 세어 본 정답과 같다 (버킷 7·53·4,099개, 세 쌍까지)"""
        rng = random.Random(1)
        baskets = [tuple(sorted(rng.sample(range(14), rng.randint(0, 7)))) for _ in range(600)]
        for min_count in (5, 40, 120):
            truth = {}
            for k in (1, 2, 3):
                for s in combinations(range(14), k):
                    c = sum(set(s) <= set(b) for b in baskets)
                    if c >= min_count:
                        truth[s] = c
            self.assertEqual(mining.apriori(baskets, min_count, 3)[0], truth)
            for n_buckets in (7, 53, 4099):
                self.assertEqual(mining.pcy(baskets, min_count, 3, n_buckets)[0], truth)

    def test_fast_bucket_count_is_the_same_hash(self):
        """미리 계산한 해시가 쌍마다 계산한 해시와 같다"""
        rng = random.Random(2)
        baskets = [tuple(sorted(rng.sample(range(60), 6))) for _ in range(300)]
        for n in (31, 257, 4099):
            plain = [0] * n
            for b in baskets:
                for x, y in combinations(b, 2):
                    plain[mining.bucket_of(x, y, n)] += 1
            self.assertEqual(mining.count_buckets(mining.group(baskets), 60, n), plain)


class Statistics(unittest.TestCase):
    def test_fisher_matches_exact_fraction(self):
        """피셔 검정의 p값이 조합 공식과 같다"""
        n, positives, drawn = 60, 13, 21
        for k in range(15):
            exact = sum(math.comb(positives, x) * math.comb(n - positives, drawn - x) for x in range(k, min(positives, drawn) + 1)) / math.comb(n, drawn)
            self.assertAlmostEqual(fisher_greater(k, drawn, positives, n), exact, places=12)

    def test_stratified_test_never_overstates(self):
        """층화 검정의 p값이 초기하분포를 모두 더한 정확한 값보다 작지 않고, 5배를 넘게 크지도 않다"""
        rng = random.Random(8)
        for _ in range(12):
            strata = Counter({s: rng.randint(80, 400) for s in range(6)})
            positives = Counter({s: rng.randint(3, n // 6) for s, n in strata.items()})
            drawn = Counter({s: rng.randint(5, n // 2) for s, n in strata.items()})
            exact = [1.0]
            for s, n in strata.items():
                one = [math.comb(positives[s], x) * math.comb(n - positives[s], drawn[s] - x) / math.comb(n, drawn[s]) if x <= drawn[s] else 0.0 for x in range(positives[s] + 1)]
                exact = [sum(exact[i] * one[k - i] for i in range(max(0, k - len(one) + 1), min(k, len(exact) - 1) + 1)) for k in range(len(exact) + len(one) - 1)]
            for k in range(len(exact)):
                truth, (expected, p) = sum(exact[k:]), stratified_greater(k, drawn, strata, positives)
                if k <= expected:
                    self.assertEqual(p, 1.0)
                elif 1e-5 < truth < 0.02:
                    self.assertGreaterEqual(p, truth * 0.999)
                    self.assertLess(p, truth * 5)

    def test_region_mix_alone_does_not_make_a_rule(self):
        """피해율이 높은 지역에 많은 건물이라는 이유만으로는 규칙이 되지 않는다"""
        strata, positives, drawn = Counter({0: 5000, 1: 5000}), Counter({0: 500, 1: 50}), Counter({0: 1000, 1: 100})
        hits = 102  # 지역마다의 평균과 거의 같은 건수
        self.assertLess(fisher_greater(hits, 1100, 550, 10000), 1e-6)
        self.assertGreater(stratified_greater(hits, drawn, strata, positives)[1], 0.3)

    def test_ranking_measures_match_their_definitions(self):
        """AUC·상위 비율·순위 상관이 정의대로 계산한 값과 같다"""
        rng = random.Random(3)
        y = [rng.random() < 0.2 for _ in range(400)]
        s = [round(rng.gauss(1.0 * t, 1), 1) for t in y]  # 동점이 많게
        pos, neg = [a for a, t in zip(s, y) if t], [a for a, t in zip(s, y) if not t]
        auc = sum((p > q) + 0.5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))
        g = metrics.groups(s, y)
        self.assertAlmostEqual(metrics.roc_auc(g), auc, places=12)
        self.assertAlmostEqual(metrics.top_rate(g, 1.0), sum(y) / len(y), places=12)
        mixed = list(zip(s, y))
        rng.shuffle(mixed)
        self.assertEqual(metrics.groups([a for a, _ in mixed], [t for _, t in mixed]), g)  # 자료 순서와 무관
        self.assertAlmostEqual(metrics.spearman(s, [2 * a + 1 for a in s]), 1.0, places=12)

    def test_difference_interval_agrees_with_resampling(self):
        """AUC 차이의 95% 구간이 부트스트랩 300번의 결과와 맞는다"""
        rng = random.Random(4)
        n = 1500
        y = [rng.random() < 0.1 for _ in range(n)]
        a = [rng.gauss(1.1 * t, 1) for t in y]
        b = [0.5 * x + rng.gauss(0.2 * t, 1) for x, t in zip(a, y)]
        got = metrics.compare(a, b, y)["auc_diff"]
        diffs = []
        for _ in range(300):
            pick = [rng.randrange(n) for _ in range(n)]
            ys = [y[i] for i in pick]
            diffs.append(metrics.roc_auc(metrics.groups([a[i] for i in pick], ys)) - metrics.roc_auc(metrics.groups([b[i] for i in pick], ys)))
        diffs.sort()
        self.assertAlmostEqual(got["ci95"][0], diffs[7], delta=0.015)
        self.assertAlmostEqual(got["ci95"][1], diffs[292], delta=0.015)

    def test_logistic_reaches_the_optimum(self):
        """로지스틱 회귀가 최적점(기울기 0)에 닿는다"""
        rng = random.Random(5)
        rows = [tuple(sorted(rng.sample(range(8), 3))) for _ in range(3000)]
        labels = [rng.random() < (0.4 if 1 in r and 2 in r else 0.05 + 0.1 * (0 in r)) for r in rows]
        c = 0.5
        w, _ = logistic.train(rows, labels, 8, c)
        p = [1 / (1 + math.exp(-(w[-1] + sum(w[i] for i in r)))) for r in rows]
        for k in range(8):  # 최적점에서는 기울기가 0이다
            self.assertAlmostEqual(w[k] / c + sum(q - t for q, t, r in zip(p, labels, rows) if k in r), 0, delta=0.05)
        self.assertAlmostEqual(sum(p), sum(labels), delta=0.05)


if __name__ == "__main__":
    unittest.main()
