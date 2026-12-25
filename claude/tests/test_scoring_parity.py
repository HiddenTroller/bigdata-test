"""화면(static/scoring.js)과 검증(scripts/scoring.py)이 같은 점수를 내는지 실제 화재 조건으로 맞춰 본다. Node.js가 필요하다."""

import json
import random
import shutil
import subprocess
import unittest

from scripts import decision_tree, fire_data, scoring

SCRIPT = """
const S = require(process.argv[1] + "/static/scoring.js");
const rules = require(process.argv[1] + "/data/pcy_bonferroni_rules.json").rules;
const tree = require(process.argv[1] + "/data/casualty_tree.json").tree;
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = cases.map((c) => {
  const p = S.propertyScore(c, rules), l = S.casualtyLeaf(c, tree);
  return [p.score, p.grade, p.matched.map((r) => r.items), l.score, l.grade, l.n, l.pos, S.matchedRules(c, rules, "cas").length];
});
const env = [];
for (let h = 0; h < 24; h++) env.push(S.timeItem(h));
for (let m = 1; m <= 12; m++) env.push(S.seasonItem(m));
for (const h of [null, -999, 0, 1, 29.9, 30, 59.9, 60, 100, 996]) env.push(S.humidityItem(h));
for (const w of [null, 0, 4.9, 5, 20]) env.push(S.windItem(w));
for (const a of [null, 0, 99.9, 100, 329, 330, 999, 1000]) env.push(S.areaItem(a));
console.log(JSON.stringify({ out, env }));
"""


@unittest.skipUnless(shutil.which("node"), "Node.js가 없어 건너뜀")
class Parity(unittest.TestCase):
    def test_same_result(self):
        _, fires = fire_data.load_building_fires()
        sample = random.Random(7).sample(fires, 3000)
        cases = [sorted(decision_tree.casualty_basket(f)) for f in sample]
        run = subprocess.run(["node", "-e", SCRIPT, str(fire_data.ROOT_DIR)], input=json.dumps(cases), capture_output=True, text=True, encoding="utf-8", check=True)
        result = json.loads(run.stdout)
        rules = json.loads((fire_data.DATA_DIR / fire_data.RULES_NAME).read_text(encoding="utf-8"))["rules"]
        tree = json.loads((fire_data.DATA_DIR / fire_data.TREE_NAME).read_text(encoding="utf-8"))["tree"]
        prop, cas = scoring.index_rules(rules, "prop"), scoring.index_rules(rules, "cas")
        for case, js in zip(cases, result["out"]):
            score, grade = scoring.property_result(case, prop)
            node = tree
            while "item" in node:
                node = node["yes"] if node["item"] in case else node["no"]
            matched = scoring.matched_rules(case, prop, "prop")
            self.assertEqual(js[:2], [score, grade])
            self.assertCountEqual(js[2], [r["items"] for r in matched])
            self.assertEqual(js[3:7], [node["score"], node["grade"], node["n"], node["pos"]])
            self.assertEqual(js[7], len(scoring.matched_rules(case, cas, "cas")))
        want = [fire_data.time_item(h) for h in range(24)] + [fire_data.season_item(m) for m in range(1, 13)]
        want += [fire_data.humidity_item(h) for h in (None, -999, 0, 1, 29.9, 30, 59.9, 60, 100, 996)]
        want += [fire_data.wind_item(w) for w in (None, 0, 4.9, 5, 20)]
        want += [fire_data.area_item(a) for a in (None, 0, 99.9, 100, 329, 330, 999, 1000)]
        self.assertEqual(result["env"], want)


if __name__ == "__main__":
    unittest.main()
