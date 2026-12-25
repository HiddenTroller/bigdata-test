import math
import random
import unittest
from itertools import combinations

from scripts import fire_data, mining
from scripts.mine_pcy_bonferroni_rules import fisher_greater


def row(**kw):
    base = {"FIRE_TYPE_NM": "건축,구조물", "RCPT_DT": "20230115023000"}
    return {**base, **kw}


class Basket(unittest.TestCase):
    def test_spelling_variants_are_merged(self):
        b = fire_data.build_basket(row(BLDG_STRCTR_NM="시멘트벽돌조", BLDG_SRTRF_NM="샌드위치판넬"))
        self.assertIn("구조(기둥벽):벽돌조", b)
        self.assertIn("구조(지붕):샌드위치패널", b)

    def test_bad_humidity_makes_no_item(self):
        for bad in ("-999.0", "0", "0.0", "996.0", "", "NONE"):
            self.assertFalse(any(i.startswith("습도") for i in fire_data.build_basket(row(HR_UNIT_HUM=bad))), bad)
        self.assertIn("습도:건조(<30)", fire_data.build_basket(row(HR_UNIT_HUM="29.9")))

    def test_wind_is_read_from_category_text(self):
        for text, want in (("0~4 m/s", False), ("5~8 m/s", True), ("18 m/s 이상", True), ("NONE", False), ("", False)):
            self.assertEqual(fire_data.WIND_ITEM in fire_data.build_basket(row(HR_UNIT_WSPD_INFO=text)), want, text)

    def test_nothing_known_only_after_the_fire(self):
        b = fire_data.build_basket(row(GRNDS_ARVL_DT="20230115024500", CMBS_EXPOBJ_LCLSF_NM="합성수지", IGTN_DMNT_LCLSF_NM="부주의"))
        self.assertEqual(b, {"시간대:심야(00-06)", "계절:겨울"})
        self.assertFalse(any(d in v for v in fire_data.VOCABULARY for d in ("출동", "발화", "연소")))

    def test_items_stay_in_vocabulary(self):
        for name in fire_data.PLACE_MIDDLE:
            self.assertLessEqual(fire_data.build_basket(row(FCLT_PLC_MCLSF_NM=name)), set(fire_data.VOCABULARY))

    def test_only_building_fires(self):
        self.assertTrue(fire_data.is_building_fire(row()))
        for other in ("기타(쓰레기 화재등)", "선박,항공기", "위험물,가스제조소등", "자동차,철도차량"):
            self.assertFalse(fire_data.is_building_fire(row(FIRE_TYPE_NM=other)))

    def test_pairs_must_join_different_properties(self):
        ok = fire_data.is_valid_pair
        self.assertTrue(ok("구조(기둥벽):철골조", "시간대:심야(00-06)"))
        self.assertTrue(ok("구조(기둥벽):철골조", "구조(지붕):샌드위치패널"))
        self.assertFalse(ok("장소대:주거", "장소중:단독주택"))
        self.assertFalse(ok("건물용도:근린생활시설", "장소중:음식점"))
        self.assertFalse(ok("시간대:심야(00-06)", "계절:겨울"))


class Mining(unittest.TestCase):
    def test_pcy_equals_apriori_and_brute_force(self):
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


class Fisher(unittest.TestCase):
    def test_matches_exact_fraction(self):
        n, positives, drawn = 60, 13, 21
        for k in range(0, 15):
            exact = sum(math.comb(positives, x) * math.comb(n - positives, drawn - x) for x in range(k, min(positives, drawn) + 1)) / math.comb(n, drawn)
            self.assertAlmostEqual(fisher_greater(k, drawn, positives, n), exact, places=12)


if __name__ == "__main__":
    unittest.main()
