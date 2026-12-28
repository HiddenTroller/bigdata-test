"""data/의 결과 파일이 원자료와 맞고 서로 어긋나지 않는지 본다."""

import math
import unittest

from scripts import annual, at_fire, build_docs, build_regions, fire_data, logistic, regions, register, scope as scope_page, scoring, shown, similar_fire_lsh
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
                self.assertAlmostEqual(r[f"rate_{t}"], r[f"count_{t}"] / r[f"n_{t}"], delta=6e-5)

    def test_damage_means_the_same_everywhere(self):
        """재산피해의 기준을 정하는 방법을 시험 기간을 보지 않고 골랐고, 맞춘 뒤 해와 시도의 차이가 줄었다"""
        c = load_json("limits_check.json")
        self.assertEqual(c["best"], "matched")  # 지금 쓰는 방법
        self.assertFalse(set(c["chosen_on_years"]) & set(TEST_YEARS))
        self.assertEqual(min(c["methods"], key=lambda m: c["methods"][m]["chosen_on"]["mean"]), c["best"])
        for when in ("chosen_on", "confirmed_on"):
            now, before = c["methods"]["matched"][when], c["methods"]["recorded"][when]
            self.assertLess(now["all"] - 1, 0.5 * (before["all"] - 1))
            self.assertGreater(now["rank_60"], max(before["rank_60"], c["methods"]["own"][when]["rank_60"]))
        self.assertLess(c["map"]["after"]["all"] - 1, 0.2 * (c["map"]["before"]["all"] - 1))  # 지도에 쓰는 배율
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
            spec, chosen, checked = model["targets"][t], self.report["selection"]["map_c"][t], self.report["map"]["targets"][t]
            self.assertEqual((spec["c"], checked["c"]), (chosen["chosen"],) * 2)
            self.assertEqual(min(chosen["curve"].values()), chosen["curve"][str(chosen["chosen"])])
            self.assertLess(min(chosen["curve"].values()), chosen["recorded"])  # 화재 기록으로 배운 가중치를 그대로 쓰는 것보다 낫다
            self.assertEqual({tuple(p[:2]) for p in spec["pairs"]}, {tuple(sorted(r["items"])) for r in self.pairs if r[f"pass_{t}"]})
            self.assertEqual(set(spec["items"]), set(self.meta["frequent_items"]))
            self.assertEqual(spec["checked_grades"], checked["grades"])
            m, cases = scoring.Model(spec), at_fire.fold(at_fire.place(self.fires, t, self.meta["limits"]))
            mean = math.fsum(w * m.probability(b | e) for (b, e, _), w in cases.items()) / math.fsum(cases.values())
            self.assertAlmostEqual(mean, spec["base_rate"], places=4)  # 배운 자료에서는 평균이 맞아야 한다
            for g in "ABCDE":  # 점수가 백분위라서 등급마다 배운 화재의 20%씩 든다
                share = math.fsum(w for (b, e, _), w in cases.items() if m.grade(b | e) == g) / math.fsum(cases.values())
                self.assertAlmostEqual(share, 0.2, delta=0.01)

    def test_the_legend_tells_what_the_map_does(self):
        """범례의 실제 비율은 지도처럼 대장의 조건으로 매겨서 잰 것이다. 화재 기록의 가중치를 옮겨 쓸 때보다 재산피해와 확산의 예상이 덜 어긋나고 인명피해는 비슷하다"""
        for t in TARGETS:
            now = self.report["map"]["targets"][t]
            predicted = [g["predicted"] for g in now["grades"]]
            self.assertEqual(predicted, sorted(predicted, reverse=True))
            self.assertTrue(all(high["rate"] > low["rate"] - 2 * math.hypot(high["error"], low["error"]) for high, low in zip(now["grades"], now["grades"][1:])))  # 순서가 뒤바뀐 곳은 우연히 흔들리는 폭 안이다
            self.assertLessEqual(now["brier"], now["recorded"]["brier"])
            self.assertLess(now["calibration_error"], now["recorded"]["calibration_error"] * (1.1 if t == "cas" else 0.7))
            self.assertAlmostEqual(math.fsum(g["share"] * g["rate"] for g in now["grades"]), now["observed"], places=3)

    def test_the_record_model_is_the_validated_method(self):
        """구역의 '조건으로 예상'을 구하는 모형은 PCY 점수와 같은 방법이고, 배운 화재에서 평균이 맞는다"""
        for t, m in scoring.load_record_models().items():
            self.assertEqual(m.spec["c"], self.report["selection"]["c"][t]["chosen"])
            known = fire_data.labelled(self.fires, t)
            self.assertAlmostEqual(math.fsum(m.probability(f["basket"]) for f in known) / len(known), self.meta["base_rates"][t], places=4)

    def test_the_year_model_is_the_validated_method(self):
        """1년 위험이 검증한 방법 그대로이고, 전국 건물에서 더하면 실제 화재 수와 맞는다"""
        nation, chosen, links, yearly = self.report["nation"], self.report["selection"]["year_c"], register.load_links(), annual.load()
        self.assertAlmostEqual(load_json("occurrence.json")["metadata"]["n_used"], math.fsum(links.registered_share(f) for f in self.fires if f["sido"]), delta=1)
        for t in TARGETS:
            self.assertEqual(yearly.models[t].spec["c"], chosen[t]["chosen"])
            self.assertEqual(min(chosen[t]["curve"].values()), chosen[t]["curve"][str(chosen[t]["chosen"])])
            self.assertLess(min(chosen[t]["curve"].values()), chosen[t]["recorded"])  # 화재 기록으로 배운 계수를 그대로 쓰는 것보다 낫다
            self.assertFalse(any(map(scoring.is_env, yearly.models[t].items)))
            self.assertEqual({tuple(p[:2]) for p in yearly.models[t].spec["pairs"]}, {tuple(sorted(r["items"])) for r in self.pairs if r[f"pass_{t}"] and not any(map(scoring.is_env, r["items"]))})
            self.assertEqual(load_json(scoring.MODEL_NAME)["annual"]["checked_grades"][t], nation["targets"][t]["grades"])
            expected = [g["expected"] for g in nation["targets"][t]["grades"]]
            self.assertEqual(expected, sorted(expected, reverse=True))
            both, damage = nation["targets"][t]["ranking"]["both"], nation["targets"][t]["ranking"]["damage"]
            self.assertGreater(both["ci95"][0], damage["auc"])  # 발생률을 곱하면 확실히 나아진다

    def test_a_region_term_would_not_help_inside_a_region(self):
        """시도를 넣어도 같은 시도 안에서 건물을 가려내는 힘은 늘지 않는다 (넣지 않은 이유)"""
        for t in TARGETS:
            m = self.report["targets"][t]["methods"]
            self.assertGreater(m["with_region"]["auc"], m["pcy"]["auc"])
            self.assertLess(abs(m["with_region"]["auc_within_sido"] - m["pcy"]["auc_within_sido"]), 0.003)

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
        self.assertLess(audit["third_source"]["missing_since_2021"], 200)
        early, ended = load_json("small_fires.json")["self_out"], fire_data.read_self_out()
        known = [ended[f["id"]] for f in self.fires if f["reach"] and f["id"] in ended]
        self.assertEqual((early["n"], early["damage"]["self"]["n"]), (len(known), sum(known)))
        self.assertTrue(all(load_json("submission_check.json")["reproduced"].values()))
        for question, t in (("prop_now", "prop"), ("cas", "cas"), ("burn", "burn")):
            self.assertEqual(load_json("comparison.json")["questions"][question]["rows"]["now"]["auc"], self.report["targets"][t]["methods"]["pcy"]["auc"])
        scenes = load_json("small_fires.json")["scenes"]  # 세 항목 조합. 두 알고리즘과 바로 센 값이 다르면 만들 때 멈춘다
        self.assertEqual(scenes["n"] + scenes["left_out"], len(self.fires))
        self.assertTrue(all(r["n"] >= scenes["min_count"] and abs(r["share"] - r["n"] / scenes["n"]) < 1e-4 for r in scenes["rows"]))
        scope = load_json("scope.json")
        for part in ("removed", "beyond", "reading"):
            self.assertTrue(scope[part] and all(all(r.values()) for r in scope[part]))  # 빈칸이 없다
        more, sens = load_json("more_conditions.json"), load_json("sensitivity.json")
        for t in TARGETS:
            self.assertEqual(more["targets"][t][0]["auc"], sens["targets"][t]["conditions"]["지금"])  # 두 실험의 출발점이 같다
        self.assertEqual(sum(r["fires"] for r in more["arrival"]), sum(any(i in fire_data.ARRIVAL_ITEMS for i in f["basket"]) for f in self.fires))

    def test_documents_say_what_the_results_say(self):
        """docs의 문서가 지금의 결과 파일로 만든 것과 한 글자도 다르지 않고, 숫자를 보고서 화면(toFixed)과 똑같이 반올림한다"""
        for name, make in build_docs.DOCUMENTS:
            self.assertEqual((build_docs.DOCS / name).read_text(encoding="utf-8"), make(), f"docs/{name}이 옛것이다. python scripts/build_docs.py")
        self.assertEqual(load_json("scope.json")["review"], scope_page.reviewed())
        for value, spec, screen in ((0.8125, ".3f", "0.813"), (2.5, ".0f", "3"), (1.005, ".2f", "1.00"), (0.125, ".2%", "12.50%"), (-0.0625, "+.3f", "-0.063"), (1234567.125, ",.2f", "1,234,567.13")):
            self.assertEqual(shown.num(value, spec), screen)
        error = shown.Shown(0.0025)
        self.assertEqual((f"{100 * error:.1f}", f"{error * 100 - 0:.1f}", f"{sum([error, error]) * 50:.1f}"), ("0.3", "0.3", "0.3"))  # 계산한 값도 그렇다
        self.assertEqual((shown.pct(0.0625, 1), shown.ro("0.813"), shown.ro("0.828")), ("6.3%", "0.813으로", "0.828로"))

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
        self.assertAlmostEqual(sum(r["fires"] for r in units["rows"]) / sum(bool(f["units"]) for f in self.fires), 1, places=3)  # 확률로 나눠 세어도 전체 건수는 그대로다
        self.assertEqual(sum(r["homes"] for r in units["rows"]), self.regions["nation"]["homes"])
        self.assertEqual(set(units["of"]), set(range(len(units["rows"]))))

    def test_sparse_places_are_pulled_to_their_district(self):
        """읍면동에 칠하는 값은 그곳의 비율과 시군구의 비율 사이에 있고, 화재가 적을수록 시군구에 가깝다"""
        units, districts = self.regions["emd"], self.regions["sgg"]["rows"]
        for t in TARGETS:
            for r in units["rows"]:
                own, usual, now = r[t]["rate"], districts[r["sgg"]][t]["rate"], r["shown"]["now"][t]
                n, strength = r[t]["n"], units["strength"]["now"][t]
                if not n:  # 화재 기록이 없는 구역은 시군구의 값을 그곳의 값처럼 칠하지 않는다
                    self.assertIsNone(now)
                    continue
                self.assertAlmostEqual(now, (r[t]["hits"] + strength * usual) / (n + strength), delta=1e-4)  # 적힌 건수로 다시 계산해도 같다
                if own is not None:
                    self.assertTrue(min(own, usual) - 1e-3 <= now <= max(own, usual) + 1e-3)

    def test_prediction_helper(self):
        """회귀의 예측 함수가 식과 같다"""
        self.assertAlmostEqual(logistic.predict([0.5, -1.0, 0.25], (0,)), 1 / (1 + math.exp(-0.75)))


if __name__ == "__main__":
    unittest.main()
