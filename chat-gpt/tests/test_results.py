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
        """모든 쌍을 같은 기준(향상도 1 초과, 피셔와 층화 검정의 본페로니)으로 판정했다"""
        self.assertEqual(self.meta["n_tests"], len(self.pairs) * len(TARGETS))
        self.assertAlmostEqual(self.meta["alpha_adjusted"], 0.05 / self.meta["n_tests"])
        for r in self.pairs:
            self.assertTrue(fire_data.is_valid_pair(*r["items"]))
            self.assertGreaterEqual(r["total_fires"], self.meta["min_count"])
            for t in TARGETS:
                self.assertEqual(r[f"pass_{t}"], r[f"lift_{t}"] > 1 and max(r[f"p_{t}"], r[f"p_same_{t}"]) < self.meta["alpha_adjusted"])

    def test_rates_with_one_condition_match_the_source(self):
        """조건 하나만 맞는 화재의 피해율을 원자료에서 다시 세어 맞춘다"""
        steel, night = "구조(기둥벽):철골조", "시간대:심야(00-06)"
        r = next(r for r in self.pairs if set(r["items"]) == {steel, night})
        hurt = fire_data.labels(self.fires, "prop", self.meta["limits"])
        for item, want in zip(r["items"], r["alone_prop"]):
            other = night if item == steel else steel
            group = other.split(":")[0]
            mine = [y for f, y in zip(self.fires, hurt) if item in f["basket"] and other not in f["basket"] and any(i.startswith(group) for i in f["basket"])]
            self.assertAlmostEqual(sum(mine) / len(mine), want, places=4)
        for t in TARGETS:
            self.assertTrue(all(r[f"pass_{t}"] for r in self.pairs if r[f"above_each_{t}"]))

    def test_unrelated_data_rarely_passes(self):
        """피해를 섞은 자료에서 규칙이 하나라도 통과한 비율이 목표한 5% 아래다"""
        checks = load_json("pair_checks.json")
        self.assertLess(checks["shuffled"]["both"]["all"]["share_with_any"], 0.05)
        for t in TARGETS:
            self.assertEqual(checks["shuffled"]["both"]["targets"][t]["observed"], self.meta["tally"][t]["passed"])
            self.assertEqual(checks["matched"]["targets"][t]["above_each"], self.meta["tally"][t]["above_each"])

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
        from scripts import map_validation
        model = load_json(scoring.MODEL_NAME)
        projected = map_validation.common(self.fires)
        audit = model["verification"]
        self.assertEqual(model["metadata"]["n_fires"], len(self.fires))
        for t in TARGETS:
            spec = model["targets"][t]
            self.assertEqual(spec["c"], audit["c"][t])
            self.assertEqual({tuple(p[:2]) for p in spec["pairs"]}, {tuple(sorted(r["items"])) for r in model["map_rules"]["pairs"] if r[f"pass_{t}"]})
            self.assertEqual(set(spec["items"]), set(model["map_rules"]["metadata"]["frequent_items"]))
            self.assertEqual(spec["limit"], self.meta["limits"][t])
            self.assertEqual(spec["checked_limit"], self.report["limits"][t])
            self.assertEqual(spec["checked_grades"], audit["targets"][t]["common"]["grades"])
            m = scoring.Model(spec)
            mean = math.fsum(m.probability(f["basket"]) for f in projected) / len(self.fires)
            self.assertAlmostEqual(mean, spec["base_rate"], places=4)  # 배운 자료에서는 평균이 맞아야 한다

    def test_audit_and_year_order(self):
        """재검정, 보완 대조군, 시험 연도와 학습·설정 연도가 분리되어 있는지 확인"""
        v = load_json(scoring.MODEL_NAME)["verification"]
        self.assertEqual((v["unsupported_before"], v["unsupported_after"]), (8878, 0))
        for year in v["yearly"]:
            self.assertLess(max(year["train_end"], year["selection_end"], year["area_end"]), year["test_year"])
        for t, changed, fisher, both in zip(TARGETS, (5458, 4093, 2962), (129, 73, 113), (126, 73, 105)):
            result = v["targets"][t]
            self.assertEqual(result["changed"], changed)
            self.assertEqual(result["common"]["held"], 4)
            self.assertEqual(sum(r["n"] for r in result["coverage"]), v["test_n"])
            row = self.report["targets"][t]["retention"]["passed"]
            self.assertEqual((row["significant_again"], row["both_again"]), (fisher, both))
            self.assertAlmostEqual(row["alpha"] * row["n"], 0.05)

    def test_scores_are_percentiles(self):
        """점수가 백분위라서 등급마다 과거 화재의 20%씩 든다"""
        m = scoring.load_models()[0]["prop"]
        from scripts import map_validation
        scores = [m.score(f["basket"]) for f in map_validation.common(self.fires[::50])]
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
