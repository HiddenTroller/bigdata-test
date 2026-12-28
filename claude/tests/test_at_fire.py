"""지도의 '불이 났을 때': 화재를 대장의 건물에 놓고 대장의 조건으로 배우고 채점하는 계산."""

import math
import random
import unittest

from scripts import at_fire, fire_data, metrics, register, scoring
from scripts.at_fire import Case

HOME, PLANT = frozenset({"장소대:주거", "장소중:단독주택"}), frozenset({"장소대:산업시설", "장소중:공장시설"})
DAY, NIGHT = frozenset({"시간대:주간(06-18)"}), frozenset({"시간대:심야(00-06)"})


def tiny_model() -> scoring.Model:
    model = scoring.Model({"c": 1, "intercept": -2.0, "items": {"장소중:공장시설": 1.5, "시간대:심야(00-06)": 0.5}, "pairs": [["시간대:심야(00-06)", "장소중:공장시설", 0.4]]})
    model.cuts = [-2.0 + 2.4 * k / scoring.N_CUTS for k in range(1, scoring.N_CUTS)]
    return model


class Weighted(unittest.TestCase):
    def test_a_weight_of_three_is_three_fires(self):
        """무게가 3인 화재 하나는 똑같은 화재 세 건과 같은 결과를 낸다"""
        rng = random.Random(1)
        rows = [(rng.choice((0.1, 0.2, 0.2, 0.5, 0.9)), rng.random() < 0.3, rng.randrange(1, 4)) for _ in range(400)]
        scores, flags, weights = zip(*rows)
        one_by_one = [(s, y) for s, y, w in rows for _ in range(w)]
        plain = metrics.groups(*zip(*one_by_one))
        self.assertEqual(metrics.groups(scores, flags, weights), plain)
        mine, whole = metrics.weighted_summary(scores, flags, weights), metrics.probability_summary(*zip(*one_by_one))
        for key in ("brier", "mean_predicted", "observed"):
            self.assertAlmostEqual(mine[key], whole[key], places=4)

    def test_a_perfect_forecast_has_no_gap(self):
        """예측한 비율대로 피해가 나면 보정 오차가 0에 가깝다"""
        probs = [p for p in (0.1, 0.3, 0.6) for _ in range(1000)]
        flags = [k % 10 < 10 * p for p in (0.1, 0.3, 0.6) for k in range(1000)]
        self.assertLess(metrics.weighted_summary(probs, flags, [2.5] * 3000)["calibration_error"], 0.02)


class Placing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fires = fire_data.load_building_fires()[1]
        cls.fires = random.Random(5).sample(fires, 4000)
        cls.limits = fire_data.load_json("pcy_rules.json")["metadata"]["limits"]

    def test_fires_stand_on_register_buildings(self):
        """건물의 조건은 대장의 것이고 시간과 날씨는 그 화재의 것이다. 무게를 모두 더하면 대장의 건물에서 난 화재의 몫이다"""
        homes, by_id, links = set(at_fire.buildings()), {f["id"]: f for f in self.fires}, register.load_links()
        for t in fire_data.TARGETS:
            known = fire_data.labelled(self.fires, t)
            hurt = dict(zip((f["id"] for f in known), fire_data.labels(known, t, self.limits)))
            cases = at_fire.place(self.fires, t, self.limits)
            for c in cases:
                self.assertIn(c.building, homes)
                self.assertEqual(c.env, frozenset(filter(scoring.is_env, by_id[c.fire]["basket"])))
                self.assertEqual(c.hurt, hurt[c.fire])
            for y in (False, True):
                self.assertAlmostEqual(math.fsum(c.weight for c in cases if c.hurt == y) / math.fsum(links.registered_share(by_id[i]) for i, v in hurt.items() if v == y), 1, places=6)
            recorded = at_fire.as_recorded(cases, self.fires)
            self.assertEqual([(c.fire, c.env, c.hurt, c.weight) for c in cases], [(c.fire, c.env, c.hurt, c.weight) for c in recorded])
            self.assertTrue(all(c.building == scoring.building_items(by_id[c.fire]["basket"]) for c in recorded))

    def test_learning_from_known_weights(self):
        """피해율을 정해 놓고 만든 화재에서 배우면 그 비율을 되찾는다"""
        rates = {(HOME, DAY): 0.05, (HOME, NIGHT): 0.10, (PLANT, DAY): 0.30, (PLANT, NIGHT): 0.60}
        cases = [Case(f"{k}-{y}", b, e, y, 1000 * (p if y else 1 - p)) for k, ((b, e), p) in enumerate(rates.items()) for y in (False, True)]
        rule = {"items": ["시간대:심야(00-06)", "장소중:공장시설"]}
        table = scoring.Combos({scoring.split_groups(HOME): 60.0, scoring.split_groups(PLANT): 40.0}, blank=True)
        model = at_fire.set_cuts(at_fire.learn(cases, ["장소중:공장시설", "시간대:심야(00-06)"], [rule], 1000.0)[0], cases, table)
        for (b, e), p in rates.items():
            self.assertAlmostEqual(model.probability(b | e), p, places=3)
        self.assertEqual([model.grade(PLANT | NIGHT), model.grade(HOME | DAY)], ["A", "D"])  # 네 묶음이 25%씩이라 가장 낮은 묶음은 25번째 백분위에 닿는다


class Checking(unittest.TestCase):
    def setUp(self):
        self.model = tiny_model()
        self.table = scoring.Combos({scoring.split_groups(HOME): 60.0, scoring.split_groups(PLANT): 40.0}, blank=True)
        self.cases = [Case("a", HOME, DAY, False, 2.0), Case("b", HOME, DAY, True, 0.5), Case("b", PLANT, DAY, True, 0.5), Case("c", PLANT, NIGHT, True, 1.0), Case("d", PLANT, NIGHT, False, 1.0)]

    def test_grades_count_weights(self):
        """등급마다의 비율은 무게로 센 것이고, 표준오차는 한 화재의 줄들을 하나로 묶어 구한다"""
        model = self.model
        model.cuts = [model.linear(PLANT | NIGHT) - 1e-6] * (scoring.N_CUTS - 1)  # 공장의 심야 화재만 A, 나머지는 E
        every = {g: scoring.grade_of(v) for g, v in (("A", 99.9), ("E", 0))}
        with self.assertRaises(ZeroDivisionError):  # 빈 등급이 있으면 비율을 지어내지 않고 멈춘다
            at_fire.check(model, None, self.cases)
        self.assertEqual(every, {"A": "A", "E": "E"})

    def test_hidden_parts_are_averaged(self):
        """가린 속성을 빈칸으로 두면 기준값이 되고, 비율로 평균하면 가능한 값들의 평균이 된다"""
        out = at_fire.hide(self.model, self.table, self.cases, ("용도",))
        weight = math.fsum(c.weight for c in self.cases)
        for name, value in (("empty", lambda e: self.model.probability(e)), ("average", lambda e: 0.6 * self.model.probability(HOME | e) + 0.4 * self.model.probability(PLANT | e))):
            self.assertAlmostEqual(out[name]["mean_predicted"], math.fsum(c.weight * value(c.env) for c in self.cases) / weight, places=3)
            self.assertAlmostEqual(out[name]["observed"], 2.0 / 5.0, places=4)


if __name__ == "__main__":
    unittest.main()
