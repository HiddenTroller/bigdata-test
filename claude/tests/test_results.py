"""data/의 결과 파일이 원자료와 맞고 서로 어긋나지 않는지 본다."""

import math
import unittest

from scripts import build_regions, fire_data, logistic, regions, register, scoring, similar_fire_lsh
from scripts.fire_data import TARGETS, TEST_YEARS, TRAIN_YEARS, load_json


class Results(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.total, cls.fires = fire_data.load_building_fires()
        cls.rules = load_json("pcy_rules.json")
        cls.meta, cls.pairs = cls.rules["metadata"], cls.rules["pairs"]
        cls.report, cls.regions = load_json("validation_report.json"), load_json("regions.json")

    def test_limits_and_counts_match_the_source(self):
        """규칙의 건수와 피해 기준을 원자료에서 다시 세어 맞춘다"""
        self.assertEqual((self.meta["n_all_fires"], self.meta["n_fires"]), (self.total, len(self.fires)))
        self.assertEqual(self.meta["limits"], fire_data.damage_limits(self.fires))
        for t in TARGETS:
            known = fire_data.labelled(self.fires, t)
            self.assertEqual((self.meta["n_known"][t], self.meta["positives"][t]), (len(known), sum(fire_data.labels(known, t, self.meta["limits"]))))
        for r in self.pairs[::40]:
            hit = [f for f in self.fires if set(r["items"]) <= f["basket"]]
            self.assertEqual(len(hit), r["total_fires"])
            for t in TARGETS:
                known = fire_data.labelled(hit, t)
                self.assertEqual((len(known), sum(fire_data.labels(known, t, self.meta["limits"]))), (r[f"n_{t}"], r[f"count_{t}"]))
                self.assertAlmostEqual(r[f"rate_{t}"], r[f"count_{t}"] / r[f"n_{t}"], places=4)

    def test_damage_means_the_same_everywhere(self):
        """재산피해의 기준을 정하는 방법을 시험 기간을 보지 않고 골랐고, 맞춘 뒤 해와 시도의 차이가 줄었다"""
        c = load_json("limits_check.json")
        self.assertEqual(c["best"], "matched")  # 지금 쓰는 방법
        self.assertFalse(set(c["chosen_on_years"]) & set(TEST_YEARS))
        self.assertEqual(min(c["methods"], key=lambda m: c["methods"][m]["chosen_on"]["gap"]), c["best"])
        for when in ("chosen_on", "confirmed_on"):
            now, before = c["methods"]["matched"][when], c["methods"]["recorded"][when]
            self.assertLess(now["gap"] - 1, 0.75 * (before["gap"] - 1))
            self.assertGreater(now["rank_60"], max(before["rank_60"], c["methods"]["own"][when]["rank_60"]))
        self.assertLess(c["price"]["largest_over_smallest"]["real"], 1.15)
        self.assertEqual({s: r["ratio"] for s, r in c["sido"].items()}, {s: self.meta["limits"]["ratio"][s] for s in c["sido"]})
        self.assertAlmostEqual(sum(r["fires"] * r["after"] for r in c["sido"].values()) / len(self.fires), self.meta["base_rates"]["prop"], places=3)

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
        model = load_json(scoring.MODEL_NAME)
        self.assertEqual(model["metadata"]["n_fires"], len(self.fires))
        self.assertEqual((model["metadata"]["limits"], model["metadata"]["checked_limits"]), (self.meta["limits"], self.report["limits"]))  # 범례가 검증 때의 기준을 밝힌다
        for t in TARGETS:
            spec = model["targets"][t]
            self.assertEqual(spec["c"], self.report["selection"]["c"][t]["chosen"])
            self.assertEqual({tuple(p[:2]) for p in spec["pairs"]}, {tuple(sorted(r["items"])) for r in self.pairs if r[f"pass_{t}"]})
            self.assertEqual(set(spec["items"]), set(self.meta["frequent_items"]))
            self.assertEqual(spec["checked_grades"], self.report["targets"][t]["grades"])
            m, known = scoring.Model(spec), fire_data.labelled(self.fires, t)
            mean = math.fsum(m.probability(f["basket"]) for f in known) / len(known)
            self.assertAlmostEqual(mean, spec["base_rate"], places=4)  # 배운 자료에서는 평균이 맞아야 한다

    def test_the_year_model_is_the_validated_method(self):
        """1년 위험이 검증한 방법 그대로이고, 전국 건물에서 더하면 실제 화재 수와 맞는다"""
        model, nation = load_json(scoring.MODEL_NAME), self.report["nation"]
        annual = scoring.load_annual()
        links = register.load_links()
        self.assertAlmostEqual(load_json("occurrence.json")["metadata"]["n_used"], math.fsum(links.registered_share(f) for f in self.fires if f["sido"]), delta=1)
        for t in TARGETS:
            some = fire_data.labelled(self.fires, t)[::25]
            self.assertEqual(model["annual"]["checked_grades"][t], nation["targets"][t]["grades"])
            observed = sum(fire_data.labels(some, t, self.meta["limits"])) / len(some)
            predicted = math.fsum(annual.average_rate(t, scoring.building_items(f["basket"]), False) for f in some) / len(some)
            self.assertAlmostEqual(predicted / observed, 1, delta=0.12)
            expected = [g["expected"] for g in nation["targets"][t]["grades"]]
            self.assertEqual(expected, sorted(expected, reverse=True))
            both, damage = nation["targets"][t]["ranking"]["both"], nation["targets"][t]["ranking"]["damage"]
            self.assertGreater(both["ci95"][0], damage["auc"])  # 발생률을 곱하면 확실히 나아진다

    def test_a_region_term_would_not_help_inside_a_region(self):
        """시도를 넣어도 같은 시도 안에서 건물을 가려내는 힘은 늘지 않는다 (넣지 않은 이유)"""
        for t in TARGETS:
            m = self.report["targets"][t]["methods"]
            self.assertGreater(m["with_region"]["auc"], m["map"]["auc"])
            self.assertLess(abs(m["with_region"]["auc_within_sido"] - m["map"]["auc_within_sido"]), 0.003)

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
        bench = load_json("lsh_benchmark.json")
        self.assertEqual(bench["n_fires"], len(self.fires))
        self.assertEqual((bench["chosen"]["bands"], bench["chosen"]["rows"]), (similar_fire_lsh.NUM_BANDS, similar_fire_lsh.ROWS))  # 기준으로 고른 구성을 실제로 쓴다
        for level in ("sido", "sgg"):
            self.assertEqual(sum(r["fires"] for r in self.regions[level]["rows"].values()) + self.regions["no_region"], len(self.fires))
        audit = load_json("audit.json")
        self.assertEqual((audit["repeated_ids"], audit["ids_in_train_and_test"], audit["after_fire_columns_used"]), (0, 0, []))
        self.assertEqual(audit["second_source"]["matched"], sum(bool(f["reach"]) for f in self.fires))
        self.assertLess(audit["second_source"]["missing_since_2021"] + audit["second_source"]["different_deaths"], 200)  # 두 원자료가 제대로 이어졌다
        self.assertTrue(all(load_json("submission_check.json")["reproduced"].values()))
        for question, t in (("prop_now", "prop"), ("cas", "cas"), ("burn", "burn")):
            self.assertEqual(load_json("comparison.json")["questions"][question]["rows"]["now"]["auc"], self.report["targets"][t]["methods"]["map"]["auc"])
        scenes = load_json("small_fires.json")["scenes"]  # 세 항목 조합. 두 알고리즘과 바로 센 값이 다르면 만들 때 멈춘다
        self.assertEqual(scenes["n"] + scenes["left_out"], len(self.fires))
        self.assertTrue(all(r["n"] >= scenes["min_count"] and abs(r["share"] - r["n"] / scenes["n"]) < 1e-4 for r in scenes["rows"]))
        issues = load_json("open_issues.json")
        self.assertEqual(issues["n_data"] + issues["n_method"], sum(len(g["rows"]) for g in issues["issues"]))
        self.assertTrue(all(all(r.values()) for g in issues["issues"] for r in g["rows"]))  # 원인·처리·해결 가운데 빈칸이 없다

    def test_places_add_up(self):
        """시도·시군구·읍면동의 건수와 건물 수가 원자료와 맞고, 건물 1만 동당 값이 바로 나눈 값과 같다"""
        stock, links = build_regions.read_stock(), register.load_links()
        used = {}
        for f in self.fires:
            region = regions.record_region(f["sido"], f["sgg"])
            for name in {region[0], " ".join(region).strip()} if region else ():
                used[name] = used.get(name, 0.0) + links.registered_share(f)
        for level in ("sido", "sgg"):
            rows = self.regions[level]["rows"]
            self.assertEqual(sum(r["homes"] for r in rows.values()), self.regions["nation"]["homes"])
            for name, r in rows.items():
                self.assertAlmostEqual(r["year"]["fires"], 1e4 * used[name] / 6 / stock[name]["건물"], places=2)
                self.assertAlmostEqual(r["per_million"], r["fires"] / 6 / (stock[name]["연면적"] / 1e6), places=2)
        self.assertAlmostEqual(sum(stock[s]["인구"] for s in self.regions["sido"]["rows"]), stock[""]["인구"])
        units = self.regions["emd"]
        found = register.load_fire_links()
        self.assertEqual(sum(r["fires"] for r in units["rows"]), sum(found.get(f["id"], (None, ()))[0] is not None for f in self.fires))
        self.assertEqual(sum(r["homes"] for r in units["rows"]), self.regions["nation"]["homes"])
        self.assertEqual(set(units["of"]), set(range(len(units["rows"]))))

    def test_sparse_places_are_pulled_to_their_district(self):
        """읍면동에 칠하는 값은 그곳의 비율과 시군구의 비율 사이에 있고, 화재가 적을수록 시군구에 가깝다"""
        units, districts = self.regions["emd"], self.regions["sgg"]["rows"]
        for t in TARGETS:
            for r in units["rows"]:
                own, usual = r[t]["rate"], districts[r["sgg"]][t]["rate"]
                if own is None:
                    self.assertAlmostEqual(r["shown"]["now"][t], usual, places=4)
                else:
                    self.assertTrue(min(own, usual) - 1e-3 <= r["shown"]["now"][t] <= max(own, usual) + 1e-3)
                    weight = r[t]["n"] / (r[t]["n"] + units["strength"]["now"][t])
                    self.assertAlmostEqual(r["shown"]["now"][t], usual + weight * (own - usual), places=3)

    def test_prediction_helper(self):
        """회귀의 예측 함수가 식과 같다"""
        self.assertAlmostEqual(logistic.predict([0.5, -1.0, 0.25], (0,)), 1 / (1 + math.exp(-0.75)))


if __name__ == "__main__":
    unittest.main()
