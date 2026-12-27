"""연도 분리 시험의 모든 고유 입력을 JavaScript에서도 재채점한다. python -m tests.verify_map"""
import json
import math
import subprocess
from pathlib import Path

from scripts import fire_data as fd, map_validation as mv, scoring
from scripts.mine_pcy_bonferroni_rules import derive_rules, passed_rules


def payload(basket):
    static, env = mv.split(basket)
    humidity = {fd.HUM_DRY: 20, fd.HUM_MID: 40, fd.HUM_WET: 70}
    return [sorted(static), dict(time=next((i for i in env if i.startswith("시간대:")), None),
                                season=next((i for i in env if i.startswith("계절:")), None),
                                humidity=next((humidity[i] for i in env if i in humidity), None),
                                wind=6 if fd.WIND_ITEM in env else None)]


def main():
    data = fd.load_json(scoring.MODEL_NAME)
    audit = data["verification"]
    raw = fd.load_building_fires()[1]
    train, test = (mv.common(fd.by_years(raw, years)) for years in (fd.TRAIN_YEARS, fd.TEST_YEARS))
    limits = fd.damage_limits(train)
    rules, info = derive_rules(train, limits)
    combos = scoring.Combos.from_fires(train)
    spec = dict(targets={}, combos=combos.to_json(), min_match=scoring.MIN_MATCH, range=scoring.RANGE)
    unique = list(dict.fromkeys(f["basket"] for f in test))
    expected = {}
    for t in fd.TARGETS:
        model, _ = scoring.fit_model(train, fd.labels(train, t, limits), info["frequent_items"],
                                     passed_rules(rules, t), audit["c"][t])
        scoring.attach_cuts(model, train)
        spec["targets"][t] = model.spec
        results = mv.scored(model, combos, test)
        check = mv.summary(results, fd.labels(test, t, limits))
        assert check == audit["targets"][t]["common"], t
        assert check["grades"] == data["targets"][t]["checked_grades"], t
        by_basket = {f["basket"]: r for f, r in zip(test, results)}
        expected[t] = [by_basket[b] for b in unique]
    program = """
    const S = require('./static/score.js');
    const [spec,rows] = JSON.parse(require('fs').readFileSync(0,'utf8')), ready = S.prepare(spec);
    const values = S.TARGETS.map(t => rows.map(([b,e]) => {
      const r = S.evaluate(ready,t,b,e);
      return r && [r.grade,r.score,r.probability,r.low,r.high];
    }));
    process.stdout.write(JSON.stringify(values));
    """
    result = subprocess.run(["node", "-e", program], cwd=Path(__file__).resolve().parents[1],
                            input=json.dumps([spec, list(map(payload, unique))]), encoding="utf-8",
                            stdout=subprocess.PIPE, check=True)
    for t, rows in zip(fd.TARGETS, json.loads(result.stdout), strict=True):
        for i, (a, b) in enumerate(zip(expected[t], rows, strict=True)):
            if a is None or b is None:
                assert a is b, (t, i)
                continue
            assert a["grade"] == b[0], (t, i)
            for k, v in zip(("score", "probability", "low", "high"), b[1:], strict=True):
                assert math.isclose(a[k], v, rel_tol=0, abs_tol=1e-10), (t, i, k, a[k], v)
        print(t, len(test), "건 /", len(unique), "조합 일치")


if __name__ == "__main__":
    main()
