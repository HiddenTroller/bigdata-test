"""점수: 파이썬과 화면(static/score.js)이 같은가, 모르는 속성을 어떻게 다루나."""

import json
import random
import shutil
import subprocess
import unittest

from scripts import at_fire, fire_data, official_criteria, scoring

NODE = r"""
const S = require("./static/score.js"), fs = require("fs");
const ready = S.prepare(JSON.parse(fs.readFileSync("data/score_model.json", "utf8")));
const out = JSON.parse(fs.readFileSync(0, "utf8")).map(q => S.TARGETS.map(t => S.evaluate(ready, t, q.basket, q.env)));
process.stdout.write(JSON.stringify(out));
"""


class Parity(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js가 없어 건너뜀")
    def test_page_and_python_agree(self):
        """화면과 파이썬의 확률·점수·등급·범위가 대장의 건물 900가지와 화재 300건 × 피해 3종에서 같다"""
        models, combos = scoring.load_models()
        rng = random.Random(7)
        questions, wanted = [], []
        for known in (*rng.sample(at_fire.buildings(), 900), *(f["basket"] for f in rng.sample(fire_data.load_building_fires()[1], 300))):
            hidden = {d for g in rng.sample(scoring.BUILDING_GROUPS, rng.choice((0, 0, 1, 2, 3, 5))) for d in scoring.GROUPS[g]}
            basket = [i for i in known if fire_data.dimension(i) not in hidden | fire_data.ENV_DIMENSIONS]
            env = {"time": fire_data.time_item(rng.randrange(24)), "season": fire_data.season_item(rng.randrange(1, 13)), "humidity": rng.choice((None, 0, 29.9, 30, 59, 60, 100, 101)), "wind": rng.choice((None, 0, 4.9, 5, 12.5))}
            items = [i for i in (env["time"], env["season"], fire_data.humidity_item(env["humidity"]), fire_data.wind_item(env["wind"])) if i]
            questions.append({"basket": basket, "env": env})
            wanted.append([scoring.evaluate(models[t], combos, basket, items) for t in fire_data.TARGETS])
        run = subprocess.run(["node", "-e", NODE], input=json.dumps(questions), capture_output=True, text=True, encoding="utf-8", cwd=fire_data.ROOT_DIR, check=True)
        for q, got, want in zip(questions, json.loads(run.stdout), wanted, strict=True):
            for g, w in zip(got, want):
                if w is None:
                    self.assertIsNone(g, q)
                    continue
                self.assertAlmostEqual(g["probability"], w["probability"], places=10)
                for key in ("score", "grade", "low", "high"):
                    self.assertEqual(g[key], w[key], (key, q))


class Unknown(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models, cls.combos = scoring.load_models()

    def test_shares_add_up_and_never_contradict_what_is_known(self):
        """모르는 속성의 비율은 더해서 1이고, 아는 속성과 어긋나지 않는다"""
        for basket in (["장소대:산업시설", "장소중:공장시설"], ["건물규모:고층(6+)"], ["장소대:주거", "장소중:단독주택", "구조(기둥벽):목조"]):
            options = self.combos.options(basket)
            self.assertAlmostEqual(sum(share for _, share in options), 1.0, places=9)
            known = {g for g, v in zip(scoring.BUILDING_GROUPS, scoring.split_groups(basket)) if v}
            for extra, _ in options:
                groups = {g for g in scoring.BUILDING_GROUPS for i in extra if fire_data.dimension(i) in scoring.GROUPS[g]}
                self.assertFalse(groups & known)
            self.assertGreater(max(len({g for g in scoring.BUILDING_GROUPS for i in extra if fire_data.dimension(i) in scoring.GROUPS[g]} | known) for extra, _ in options), 4)  # 다섯 칸이 모두 채워지는 경우가 있다

    def test_a_missing_use_is_not_treated_as_a_shed(self):
        """용도를 모른다고 점수가 낮아지면 안 된다. 예측은 가능한 용도들의 예측 사이에 있어야 한다."""
        rest = ["구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡"]
        m = self.models["prop"]
        each = [m.probability([*rest, *extra]) for extra, _ in self.combos.options(rest)]
        self.assertTrue(min(each) < m.expected(rest, self.combos) < max(each))
        self.assertGreater(m.expected(rest, self.combos), m.probability(rest))

    def test_nothing_known_is_not_scored(self):
        """확인된 속성이 하나도 없으면 점수를 내지 않는다"""
        self.assertIsNone(scoring.evaluate(self.models["prop"], self.combos, [], ["시간대:심야(00-06)"]))

    def test_combinations_survive_saving(self):
        """속성 조합표를 저장했다 읽어도 같다"""
        self.assertEqual(scoring.Combos.from_json(self.combos.to_json()).counts, self.combos.counts)


class Official(unittest.TestCase):
    def states(self, items, floors=None, area=None, year=None):
        return [r["state"] for r in official_criteria.check(items, floors, area, year)]

    def test_requirements(self):
        """공식 기준의 층수·연면적·용도·연수를 바르게 대조한다"""
        yes, no, unknown = official_criteria.YES, official_criteria.NO, official_criteria.UNKNOWN
        factory = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조"]
        self.assertEqual(self.states(factory, 11, 3000, 1980), [yes, yes, yes, no, yes])
        self.assertEqual(self.states(factory, 2, 3000, 2020), [no, no, yes, no, no])
        self.assertEqual(self.states(["장소대:의료,복지시설", "장소중:의료시설", "구조(기둥벽):벽돌조"], 3, 700, None), [no, yes, no, yes, unknown])
        self.assertEqual(self.states([], None, None, None), [unknown] * 5)
        flats = ["장소대:주거", "장소중:공동주택", "구조(기둥벽):철근콘크리트조"]
        self.assertEqual(self.states(flats, 29, 200_000)[0], no)  # 아파트는 층수만 본다
        self.assertEqual(self.states(flats, 30, 1_000)[0], yes)

    def test_an_unknown_use_is_not_judged(self):
        """용도를 모르면 규모가 어느 용도의 기준에도 못 미칠 때만 '해당 없음'이라고 한다"""
        no, unknown = official_criteria.NO, official_criteria.UNKNOWN
        concrete = ["구조(기둥벽):철근콘크리트조"]
        self.assertEqual(self.states(concrete, 12, 6_000)[:2], [unknown, unknown])  # 아파트면 2급, 다른 용도면 1급
        self.assertEqual(self.states(concrete, 3, 6_000)[:2], [no, unknown])  # 판매시설이면 스프링클러 대상, 공장이면 아님
        self.assertEqual(self.states(concrete, 3, 500)[:2], [no, no])
        self.assertEqual(self.states(concrete, 3, None)[:2], [unknown, unknown])

    def test_it_never_calls_itself_a_grade(self):
        """공식 기준 대조 결과에 '등급'이라는 말을 쓰지 않는다"""
        for r in official_criteria.check(["장소대:주거"], 2, 80):
            self.assertNotIn("등급", r["name"] + r["reason"])


if __name__ == "__main__":
    unittest.main()
