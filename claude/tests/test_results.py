"""data/ 안의 결과 파일이 규칙을 지키는지, 그리고 원자료와 맞는지 본다."""

import json
import unittest

from scripts import fire_data, scoring


def load(name):
    return json.loads((fire_data.DATA_DIR / name).read_text(encoding="utf-8"))


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = load(fire_data.RULES_NAME)
        cls.meta, cls.rules = cls.data["metadata"], cls.data["rules"]
        cls.total, cls.fires = fire_data.load_building_fires()

    def test_every_rule_passes_its_own_test(self):
        alpha = self.meta["bonferroni"]["alpha_adjusted"]
        self.assertAlmostEqual(alpha, 0.05 / (2 * self.meta["bonferroni"]["n_pairs"]))
        for r in self.rules:
            self.assertTrue(r["pass_prop"] or r["pass_cas"])
            self.assertTrue(fire_data.is_valid_pair(*r["items"]))
            for t in scoring.TARGETS:
                self.assertEqual(r[f"pass_{t}"], r[f"lift_{t}"] > 1 and max(r[f"p_{t}"], r[f"p_same_{t}"]) < alpha, r["items"])

    def test_counts_match_the_source(self):
        self.assertEqual(self.meta["n_total_fires"], self.total)
        self.assertEqual(self.meta["n_building_fires"], len(self.fires))
        limit = self.meta["large_damage_threshold_thousand_krw"]
        self.assertEqual(self.meta["n_large_damage"], sum(f["prop"] >= limit for f in self.fires))
        self.assertAlmostEqual(self.meta["large_damage_rate"], 0.05, places=3)
        for r in self.rules[::20]:
            hit = [f for f in self.fires if set(r["items"]) <= f["basket"]]
            self.assertEqual((len(hit), sum(f["prop"] >= limit for f in hit), sum(f["cas"] > 0 for f in hit)), (r["total_fires"], r["count_prop"], r["count_cas"]))

    def test_rates_with_one_condition_match_the_source(self):
        steel, night = "구조(기둥벽):철골조", "시간대:심야(00-06)"
        r = next(r for r in self.rules if set(r["items"]) == {steel, night})
        limit = self.meta["large_damage_threshold_thousand_krw"]
        for item, want in zip(r["items"], r["alone_prop"]):
            other = night if item == steel else steel
            mine = [f["prop"] >= limit for f in self.fires if item in f["basket"] and other not in f["basket"] and any(i.startswith(other.split(":")[0]) for i in f["basket"])]
            self.assertAlmostEqual(sum(mine) / len(mine), want, places=4)

    def test_nothing_passing_was_left_out(self):
        b = self.meta["bonferroni"]
        self.assertEqual(sum(r["pass_prop"] for r in self.rules), b["prop"]["passed"])
        self.assertEqual(sum(r["pass_cas"] for r in self.rules), b["cas"]["passed"])
        self.assertEqual(len(self.data["rejected"]), b["prop"]["rejected"] + b["cas"]["rejected"])

    def test_scores_follow_lift(self):
        prop = sorted((r for r in self.rules if r["pass_prop"]), key=lambda r: r["lift_prop"])
        self.assertEqual([r["score_prop"] for r in prop], sorted(r["score_prop"] for r in prop))
        self.assertEqual([r["grade_prop"] for r in prop], sorted((r["grade_prop"] for r in prop), reverse=True))
        self.assertTrue(all(r["score_prop"] is None for r in self.rules if not r["pass_prop"]))

    def test_casualty_lift_never_raises_property_score(self):
        only_cas = next(r for r in self.rules if r["pass_cas"] and r["lift_prop"] < 1)
        indexed = scoring.index_rules([only_cas], "prop")
        self.assertEqual(scoring.property_result(only_cas["items"], indexed), (0.0, "E"))


class Validation(unittest.TestCase):
    def test_damage_falls_with_grade(self):
        for t in load(fire_data.VALIDATION_NAME)["targets"].values():
            rates = [g["rate"] for g in t["grades"]]
            self.assertEqual(len(rates), 5)
            self.assertEqual(rates, sorted(rates, reverse=True))

    def test_tree_depth_comes_from_validation(self):
        self.assertEqual(load(fire_data.TREE_NAME)["max_depth"], load(fire_data.VALIDATION_NAME)["tree_depth"]["chosen"]["cas"])

    def test_benchmarks_describe_the_current_rules(self):
        rules, bench = load(fire_data.RULES_NAME)["metadata"], load(fire_data.MINING_BENCH_NAME)
        self.assertEqual(rules["pcy"]["n_buckets"], bench["chosen_n_buckets"])
        self.assertEqual(rules["pcy"]["c2_candidates"], bench["chosen"]["c2_candidates"])
        self.assertTrue(all(s["identical_to_apriori"] for s in bench["pcy_sweep"]))
        self.assertEqual(load(fire_data.LSH_BENCH_NAME)["indexed_fires"], rules["n_building_fires"])


if __name__ == "__main__":
    unittest.main()
