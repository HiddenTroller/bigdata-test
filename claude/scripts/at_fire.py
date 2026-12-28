"""'불이 났을 때'의 점수를 건축물대장의 조건으로 배우고 확인한다. 지도가 쓰는 모형이다.

지도의 건물은 대장에 적힌 용도, 구조, 지붕, 층수, 연면적으로 매긴다. 그런데 같은 건물도 화재 기록에는 다르게 적힌 때가 많다. 대장의
제2종근린생활시설이 화재 기록에는 음식점이나 공동주택으로 적히는 식이다. 그래서 화재 기록으로 배운 가중치를 대장의 조건에 그대로 쓰면,
등급마다의 실제 비율이 화재 기록으로 잰 것과 달라진다 (validate_scores.py가 두 방법을 견준다).
여기서는 화재를 대장의 건물에 이어 놓고(register.spots) 대장의 조건과 불이 난 때의 시간, 날씨로 배운다. 배울 때와 쓸 때가 같다.
항목과 규칙은 PCY와 본페로니로 고른 것 그대로이고(scoring.py), 규제 세기 C만 따로 고른다.

- 점수: 대장의 건물에서 난 과거 화재 가운데 예측 피해율이 이보다 낮은 화재의 비율(%)
- 모르는 속성: 그 화재들이 난 건물에서 나머지 조건이 같은 것의 비율대로 평균한다. 대장에도 빈칸인 건물이 그 비율에 든다.
  점수의 경계를 정할 때와 채점할 때도 지도와 똑같이 평균한다 (set_cuts, check)

무게: 이어지지 않은 화재의 몫은 조건이 비슷한 이어진 화재가 대신한다 (register.stand_in). 피해가 큰 화재는 덜 이어져서, 피해가 큰 것과 그렇지 않은 것을
따로 채운다. 그러지 않으면 전체의 피해율부터 실제보다 낮아진다. 채우는 방법에 따라 등급마다의 비율이 달라지므로 다른 방법으로 잰 값도 함께 적는다 (WAYS).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Sequence
from functools import lru_cache
from typing import Any, NamedTuple

from scripts import fire_data, metrics, register, scoring
from scripts.annual import weighted_cuts
from scripts.scoring import Combos, Model


class Case(NamedTuple):
    """대장의 건물에 놓은 화재. 조건이 똑같은 건물이 여럿이면 한 화재가 무게를 나눠 여러 줄이 된다."""

    fire: str
    building: frozenset[str]
    env: frozenset[str]
    hurt: bool
    weight: float


@lru_cache(maxsize=1)
def buildings() -> list[frozenset[str]]:
    """register.load_rows()의 줄마다, 지도에서 그 건물을 눌렀을 때와 같은 항목."""
    shared: dict[frozenset[str], frozenset[str]] = {}
    return [shared.setdefault(b, b) for b in (r.basket() for r in register.load_rows())]


# 이어지지 않은 화재의 몫을 채우는 방법. 지도에는 첫째 것을 쓴다
WAYS = {
    "apart": "피해가 큰 화재와 그렇지 않은 화재를 따로 채움 (지도)",
    "together": "피해를 구별하지 않고 채움",
    "linked": "채우지 않고 이어진 화재만 하나씩 셈",
    "one": "그 가운데 어느 건물인지 하나로 가려진 화재만 셈",
}


def place(fires: Sequence[dict[str, Any]], target: str, limits: dict[str, Any], way: str = "apart") -> list[Case]:
    """그 피해를 아는 화재를 대장의 건물에 놓는다."""
    known = fire_data.labelled(list(fires), target)
    hurt, homes, shared = dict(zip((f["id"] for f in known), fire_data.labels(known, target, limits))), buildings(), {}
    if way == "apart":
        parts = [[f for f in known if hurt[f["id"]] == y] for y in (False, True)]
    else:
        parts = [[f for f in known if f["id"] in register.one_home()] if way == "one" else known]
    out = []
    for part in parts:
        for f, i, _, weight in register.spots(part, alike=way in ("apart", "together")):
            env = frozenset(filter(scoring.is_env, f["basket"]))
            out.append(Case(f["id"], homes[i], shared.setdefault(env, env), hurt[f["id"]], weight))
    return out


def registered_rate(fires: Sequence[dict[str, Any]], target: str, limits: dict[str, Any]) -> float:
    """대장의 건물에서 난 화재의 피해율. 어느 건물인지 몰라도 셀 수 있는 값이라, 채우는 방법(WAYS)이 맞는지 견주는 기준이 된다."""
    known, links = fire_data.labelled(list(fires), target), register.load_links()
    share = [links.registered_share(f) for f in known]
    return math.fsum(s for s, y in zip(share, fire_data.labels(known, target, limits)) if y) / math.fsum(share)


def fold(cases: Iterable[Case]) -> dict[tuple[frozenset[str], frozenset[str], bool], float]:
    out: dict[tuple[frozenset[str], frozenset[str], bool], float] = defaultdict(float)
    for c in cases:
        out[(c.building, c.env, c.hurt)] += c.weight
    return out


def learn(cases: Iterable[Case], frequent_items: Collection[str], rules: Sequence[dict[str, Any]], c: float, start: list[float] | None = None) -> tuple[Model, list[float]]:
    """(모형, 계수). 점수의 경계는 set_cuts로 따로 정한다."""
    lines = fold(cases)
    return scoring.fit_baskets([b | e for b, e, _ in lines], [hurt for _, _, hurt in lines], frequent_items, rules, c, start, list(lines.values()))


def set_cuts(model: Model, cases: Iterable[Case], table: Combos) -> Model:
    """점수의 경계를 배운 화재들의 예측값에서 정한다. 대장에 빈칸인 속성은 지도와 똑같이 비율대로 평균한다."""
    total: dict[tuple[frozenset[str], frozenset[str]], float] = defaultdict(float)
    for c in cases:
        total[(c.building, c.env)] += c.weight
    model.cuts = model.spec["cuts"] = weighted_cuts((scoring.middle(sorted(model.cases(b | e, table)))[0], w) for (b, e), w in total.items() if any(scoring.split_groups(b)))
    return model


def log_loss(model: Model, cases: Iterable[Case], table: Combos | None = None) -> float:
    """화재 한 건마다의 로그 손실. table을 주면 대장에 빈칸인 속성을 비율대로 평균하고, 주지 않으면 빈칸으로 둔다."""
    lines = fold(cases)
    memo = {key: model.expected(key[0] | key[1], table) if table else model.probability(key[0] | key[1]) for key in {(b, e) for b, e, _ in lines}}
    return -math.fsum(w * math.log(memo[(b, e)] if hurt else 1 - memo[(b, e)]) for (b, e, hurt), w in lines.items()) / math.fsum(lines.values())


def combos(fires: Sequence[dict[str, Any]]) -> Combos:
    """화재가 난 대장 건물의 '용도·구조·지붕·층수·연면적' 조합과 화재 수."""
    counts: Counter[scoring.Parts] = Counter()
    homes = [scoring.split_groups(b) for b in buildings()]
    for _, i, _, weight in register.spots(fires):
        counts[homes[i]] += weight
    return Combos({parts: round(n, 2) for parts, n in counts.items() if n >= 0.005}, blank=True)


def base_rate(cases: Iterable[Case]) -> float:
    lines = fold(cases)
    return math.fsum(w for (_, _, hurt), w in lines.items() if hurt) / math.fsum(lines.values())


# ───────────── 배우지 않은 화재로 확인하기 ─────────────
def as_recorded(cases: Iterable[Case], fires: Sequence[dict[str, Any]]) -> list[Case]:
    """같은 화재를 같은 무게로 세되, 건물의 조건을 화재 기록에 적힌 것으로 바꾼다."""
    written = {f["id"]: scoring.building_items(f["basket"]) for f in fires}
    return [c._replace(building=written[c.fire]) for c in cases]


def check(model: Model, table: Combos | None, cases: Sequence[Case]) -> dict[str, Any]:
    """지도와 똑같이 매겨서(scoring.evaluate) 순위와 등급마다의 실제 비율을 잰다. table이 None이면 빈칸을 채우지 않는다 (화재 기록의 조건).

    등급의 n은 무게의 합(대신하는 화재까지 친 추정 건수), fires는 실제로 이어진 화재 수다. 여러 등급에 걸친 화재는 무게만큼 나눠 센다.
    error는 비율의 표준오차다. 한 화재의 줄들을 하나로 묶어 구한다 (이어지지 않은 몫을 대신하는 화재는 무게가 크다).
    """
    def score(building: frozenset[str], env: frozenset[str]) -> dict[str, Any] | None:
        basket = building | env
        return scoring.evaluate(model, table, building, env) if table else {"grade": model.grade(basket), "probability": model.probability(basket)}

    memo = {key: score(*key) for key in {(c.building, c.env) for c in cases}}
    known = [(c, r) for c in cases if (r := memo[(c.building, c.env)])]
    probs, flags, weights = [r["probability"] for _, r in known], [c.hurt for c, _ in known], [c.weight for c, _ in known]
    ranked = metrics.groups([round(p, 9) for p in probs], flags, weights)
    whole, grades, of_fire = math.fsum(weights), [], defaultdict(float)
    for c, _ in known:
        of_fire[c.fire] += c.weight
    for g in scoring.GRADES:
        mine = [(c, r) for c, r in known if r["grade"] == g]
        total = math.fsum(c.weight for c, _ in mine)
        rate = math.fsum(c.weight for c, _ in mine if c.hurt) / total
        off: dict[str, float] = defaultdict(float)
        for c, _ in mine:
            off[c.fire] += c.weight * (c.hurt - rate)
        grades.append({"grade": g, "share": round(total / whole, 4), "n": round(total), "fires": round(math.fsum(c.weight / of_fire[c.fire] for c, _ in mine)), "rate": round(rate, 4), "error": round(math.sqrt(math.fsum(v * v for v in off.values())) / total, 4), "predicted": round(math.fsum(c.weight * r["probability"] for c, r in mine) / total, 4)})
    return {"n": len(of_fire), "weight": round(whole), "auc": round(metrics.roc_auc(ranked), 4), "top10_rate": round(metrics.top_rate(ranked), 4), **metrics.weighted_summary(probs, flags, weights), "grades": grades}


def hide(model: Model, table: Combos, cases: Sequence[Case], groups: Sequence[str]) -> dict[str, dict[str, float]]:
    """속성을 일부러 가리고 두 방법으로 매긴다. empty: 빈칸으로 둔다. average: 조건이 같은 건물에서 난 화재의 비율대로 평균한다 (지도가 쓰는 방법)."""
    dimensions = {d for g in groups for d in scoring.GROUPS[g]}
    seen = {b: frozenset(i for i in b if fire_data.dimension(i) not in dimensions) for b in {c.building for c in cases}}
    flags, weights, out = [c.hurt for c in cases], [c.weight for c in cases], {}
    for name in ("empty", "average"):
        memo = {(b, e): model.probability(b | e) if name == "empty" else model.expected(b | e, table) for b, e in {(seen[c.building], c.env) for c in cases}}
        probs = [memo[(seen[c.building], c.env)] for c in cases]
        out[name] = {"auc": round(metrics.roc_auc(metrics.groups([round(p, 9) for p in probs], flags, weights)), 4), **metrics.weighted_summary(probs, flags, weights)}
    return out
