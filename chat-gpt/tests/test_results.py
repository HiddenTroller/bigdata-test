"""data/의 결과 파일이 원자료와 맞고 서로 어긋나지 않는지 본다."""

import math
import unittest

from scripts import fire_data, logistic, scoring
from scripts.fire_data import TARGETS, TEST_YEARS, TRAIN_YEARS, load_json


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.total, cls.fires = fire_data.load_building_fires()
        cls.rules = load_json("pcy_rules.json")
        cls.meta, cls.pairs = cls.rules["metadata"], cls.rules["pairs"]
        cls.report = load_json("validation_report.json")

    def test_area_edges_are_quartiles_of_the_training_years(self):
        """연면적 구간이 2020–2023년의 사분위수다"""
        areas = sorted(f["area"] for f in fire_data.by_years(self.fires, TRAIN_YEARS) if f["area"])
        self.assertEqual(tuple(round(areas[len(areas) * k // 4]) for k in (1, 2, 3)), fire_data.AREA_EDGES)

    def test_limits_and_counts_match_the_source(self):
        """규칙의 건수와 피해 기준을 원자료에서 다시 세어 맞춘다"""
        self.assertEqual((self.meta["n_all_fires"], self.meta["n_fires"]), (self.total, len(self.fires)))
        self.assertEqual(self.meta["limits"], fire_data.damage_limits(self.fires))
        for t in TARGETS:
            self.assertEqual(self.meta["positives"][t], sum(fire_data.labels(self.fires, t, self.meta["limits"])))
        for r in self.pairs[::40]:
            hit = [f for f in self.fires if set(r["items"]) <= f["basket"]]
            self.assertEqual(len(hit), r["total_fires"])
            for t in TARGETS:
                self.assertEqual(sum(fire_data.labels(hit, t, self.meta["limits"])), r[f"count_{t}"])

    def test_every_pair_is_judged_by_the_same_rule(self):
        """모든 쌍을 같은 기준(향상도 1 초과, 본페로니)으로 판정했다"""
        self.assertEqual(self.meta["n_tests"], len(self.pairs) * len(TARGETS))
        self.assertAlmostEqual(self.meta["alpha_adjusted"], 0.05 / self.meta["n_tests"])
        for r in self.pairs:
            self.assertTrue(fire_data.is_valid_pair(*r["items"]))
            self.assertGreaterEqual(r["total_fires"], self.meta["min_count"])
            for t in TARGETS:
                self.assertEqual(r[f"pass_{t}"], r[f"lift_{t}"] > 1 and r[f"p_{t}"] < self.meta["alpha_adjusted"])

    def test_test_years_were_not_used_for_choices(self):
        """시험 기간의 화재를 기준이나 설정을 정하는 데 쓰지 않았다"""
        self.assertFalse(set(TRAIN_YEARS) & set(TEST_YEARS))
        self.assertEqual((self.report["n_train"], self.report["n_test"]), tuple(len(fire_data.by_years(self.fires, y)) for y in (TRAIN_YEARS, TEST_YEARS)))
        self.assertEqual(self.report["limits"], fire_data.damage_limits(fire_data.by_years(self.fires, TRAIN_YEARS)))
        for t in TARGETS:
            curve = self.report["selection"]["c"][t]["curve"]
            self.assertEqual(max(curve.values()), curve[str(self.report["selection"]["c"][t]["chosen"])])

    def test_the_map_model_is_the_validated_method(self):
        """지도 모형이 검증한 방법 그대로이고, 예측 평균이 실제 비율과 맞는다"""
        model = load_json(scoring.MODEL_NAME)
        self.assertEqual(model["metadata"]["n_fires"], len(self.fires))
        for t in TARGETS:
            spec = model["targets"][t]
            self.assertEqual(spec["c"], self.report["selection"]["c"][t]["chosen"])
            self.assertEqual({tuple(p[:2]) for p in spec["pairs"]}, {tuple(sorted(r["items"])) for r in self.pairs if r[f"pass_{t}"]})
            self.assertEqual(set(spec["items"]), set(self.meta["frequent_items"]))
            self.assertEqual(spec["checked_grades"], self.report["targets"][t]["grades"])
            m = scoring.Model(spec)
            mean = math.fsum(m.probability(f["basket"]) for f in self.fires) / len(self.fires)
            self.assertAlmostEqual(mean, spec["base_rate"], places=4)  # 배운 자료에서는 평균이 맞아야 한다

    def test_scores_are_percentiles(self):
        """점수가 백분위라서 등급마다 과거 화재의 20%씩 든다"""
        m = scoring.load_models()[0]["prop"]
        scores = [m.score(f["basket"]) for f in self.fires[::50]]
        for g, want in zip("ABCDE", (0.2,) * 5):
            self.assertAlmostEqual(sum(scoring.grade_of(s) == g for s in scores) / len(scores), want, delta=0.03)

    def test_damage_falls_with_grade(self):
        """시험 기간의 실제 피해 비율이 A에서 E로 갈수록 낮아진다"""
        for t in TARGETS:
            rates = [g["rate"] for g in self.report["targets"][t]["grades"]]
            self.assertEqual(rates, sorted(rates, reverse=True))

    def test_other_files_describe_the_same_data(self):
        """다른 결과 파일들도 같은 자료를 가리킨다"""
        mining = load_json("mining.json")
        self.assertEqual(mining["basic"]["building"]["n"], len(self.fires))
        self.assertEqual(mining["basic"]["building"]["pcy_candidates"], self.meta["pcy"]["c2_candidates"])
        self.assertEqual(mining["chosen_buckets"]["n_buckets"], mining["chosen_buckets"]["smallest_memory"])
        self.assertEqual(load_json("lsh_benchmark.json")["n_fires"], len(self.fires))
        regions = load_json("regions.json")
        for level in ("sido", "sgg"):
            self.assertEqual(sum(r["fires"] for r in regions[level]["rows"].values()) + regions["no_region"], len(self.fires))
        audit = load_json("audit.json")
        self.assertEqual((audit["repeated_ids"], audit["ids_in_train_and_test"], audit["after_fire_columns_used"]), (0, 0, []))
        self.assertTrue(all(load_json("submission_check.json")["reproduced"].values()))
        self.assertEqual(load_json("comparison.json")["questions"]["prop_now"]["rows"]["now"]["auc"], self.report["targets"]["prop"]["methods"]["map"]["auc"])

    def test_prediction_helper(self):
        """회귀의 예측 함수가 식과 같다"""
        self.assertAlmostEqual(logistic.predict([0.5, -1.0, 0.25], (0,)), 1 / (1 + math.exp(-0.75)))


if __name__ == "__main__":
    unittest.main()
