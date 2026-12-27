"""통과한 규칙이 정말 '두 조건이 함께라서' 위험한 것인지, 우연히 통과한 것은 아닌지 따진다. 점수에는 쓰지 않는다.

1. 연도·시도·연면적·용도를 맞춘 비교
   규칙의 향상도는 전체 평균과 견준 값이다. 한 조건만으로 이미 위험하면 그 조건이 든 쌍도 높게 나온다.
   그래서 규칙을 만들 때 두 조건이 모두 맞는 화재를 '첫째만 맞는 화재', '둘째만 맞는 화재'와도 견줬다 (pcy_rules.json의 above_each).
   여기서는 같은 해, 같은 시도, 같은 연면적 구간, 같은 용도(대분류)끼리 견준 결과를 맨틀-헨젤 위험비로 합쳐 다시 본다. 규칙에 든 속성은 맞추지 않는다.
2. 무작위 대조
   같은 해·같은 시도 안에서 화재의 피해를 무작위로 바꿔 놓고 똑같은 검정을 1,000번 되풀이한다.
   건물 조건과 피해가 관계없는 자료에서 규칙이 몇 개나 통과하는지 보면, 진짜 자료의 통과 수가 우연인지 알 수 있다.

두 검증의 뼈대는 팀원의 저장소 seenos/fire-damage-analysis에서 가져와 우리 규칙 전체에 적용했다.

실행: python scripts/pair_checks.py   →  data/pair_checks.json   (약 2분)
"""

from __future__ import annotations

import math
import random
import sys
import time
from collections import Counter
from collections.abc import Callable, Sequence
from itertools import chain
from pathlib import Path
from statistics import NormalDist
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, dimension  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, RULES_NAME, fisher_greater, stratified_greater  # noqa: E402
from scripts.pair_groups import GROUP_OF, ItemIndex  # noqa: E402

CHECKS_NAME = "pair_checks.json"
REPEATS, SEED = 1_000, 20261225


# ───────────── 1. 조건을 맞춘 비교 ─────────────
def matched_strata(fires: Sequence[dict[str, Any]], skip_area: bool, skip_use: bool) -> list[int]:
    """화재마다 '같은 해·시도·연면적 구간·용도'의 번호."""
    number: dict[Any, int] = {}
    codes = []
    for f in fires:
        area = "" if skip_area else next((i for i in f["basket"] if i.startswith("연면적:")), "")
        use = "" if skip_use else next((i for i in f["basket"] if i.startswith("장소대:")), "")
        codes.append(number.setdefault((f["year"], f["sido"], area, use), len(number)))
    return codes


def mantel_haenszel(first: tuple[Counter[int], Counter[int]], second: tuple[Counter[int], Counter[int]]) -> tuple[float, float] | None:
    """(위험비, 로그 위험비의 표준오차). 각 인자는 (층마다의 화재 수, 층마다의 피해 수). 분산은 Greenland-Robins(1985)."""
    (n1, h1), (n0, h0) = first, second
    up = down = spread = 0.0
    for s in sorted(n1.keys() & n0.keys()):
        n = n1[s] + n0[s]
        up += h1[s] * n0[s] / n
        down += h0[s] * n1[s] / n
        spread += ((h1[s] + h0[s]) * n1[s] * n0[s] - h1[s] * h0[s] * n) / (n * n)
    if up <= 0 or down <= 0:
        return None
    return up / down, math.sqrt(spread / (up * down))


def match_rules(index: ItemIndex, rules: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    level = ALPHA / sum(r[f"pass_{t}"] for r in rules for t in TARGETS)
    z95, z_strict = NormalDist().inv_cdf(0.975), NormalDist().inv_cdf(1 - level)
    strata = {(a, u): matched_strata(index.fires, a, u) for a in (False, True) for u in (False, True)}
    rows = []
    for r in rules:
        passed = [t for t in TARGETS if r[f"pass_{t}"]]
        if not passed:
            continue
        a, b = r["items"]
        own = {GROUP_OF[dimension(a)], GROUP_OF[dimension(b)]}
        code = strata[("연면적" in own, "용도" in own)].__getitem__
        groups = index.split(a, b)
        for t in passed:
            tables = [(Counter(map(code, g & index.seen[t])), Counter(map(code, g & index.hurt[t]))) for g in groups]
            matched = [mantel_haenszel(tables[0], tables[j]) for j in (1, 2)]
            rows.append(
                {
                    "items": [a, b],
                    "target": t,
                    "matched": [None if m is None else {"ratio": round(m[0], 3), "ci95": [round(m[0] * math.exp(s * z95 * m[1]), 3) for s in (-1, 1)]} for m in matched],
                    "above_each_matched": r[f"above_each_{t}"] and all(m is not None and m[0] * math.exp(-z_strict * m[1]) > 1 for m in matched),
                }
            )
    summary = {}
    for t in TARGETS:
        mine = [x for x in rows if x["target"] == t]
        summary[t] = {
            "rules": len(mine),
            "above_each": sum(r[f"above_each_{t}"] for r in rules),
            "above_each_matched": sum(x["above_each_matched"] for x in mine),
            "not_above_one": sum(any(m is None or m["ratio"] <= 1 for m in x["matched"]) for x in mine),
        }
    return rows, {"level": level, "targets": summary}


# ───────────── 2. 무작위 대조 ─────────────
def smallest_passing(start: float, top: int, passes: Callable[[int], bool]) -> int:
    """검정을 통과하는 가장 작은 피해 건수. 피해를 섞어도 해·시도마다의 화재 수와 피해 수는 그대로라 쌍마다 한 번만 구하면 된다."""
    k = max(1, round(start))
    while k <= top and not passes(k):
        k += 1
    while k > 1 and passes(k - 1):
        k -= 1
    return k


def shuffle_test(index: ItemIndex, meta: dict[str, Any], pairs: Sequence[dict[str, Any]], repeats: int = REPEATS, seed: int = SEED) -> dict[str, Any]:
    """피해를 같은 해·같은 시도 안에서 섞고 규칙 검정을 되풀이한다. 한 화재의 세 피해는 함께 움직인다.
    번진 범위가 적힌 화재와 적히지 않은 화재(2020년)는 따로 섞는다."""
    fires, level = index.fires, meta["alpha_adjusted"]
    order = {tuple(r["items"]): k for k, r in enumerate(pairs)}
    of_basket: dict[frozenset[str], tuple[int, ...]] = {}
    for f in fires:
        if f["basket"] not in of_basket:
            items = sorted(f["basket"])
            of_basket[f["basket"]] = tuple(order[(a, b)] for i, a in enumerate(items) for b in items[i + 1 :] if (a, b) in order)
    pairs_of = [of_basket[f["basket"]] for f in fires]

    number = {place: i for i, place in enumerate(sorted({(f["year"], f["sido"]) for f in fires}))}
    where = [number[(f["year"], f["sido"])] for f in fires]
    z = NormalDist().inv_cdf(1 - level)
    need: dict[str, dict[str, list[int]]] = {"fisher": {}, "both": {}}
    for t in TARGETS:
        n, positives, hurt_in, strata = meta["n_known"][t], meta["positives"][t], Counter(where[i] for i in index.hurt[t]), Counter(where[i] for i in index.seen[t])
        need["fisher"][t], need["both"][t] = [], []
        for r in pairs:
            total, places = r[f"n_{t}"], Counter(map(where.__getitem__, index.split(*r["items"])[0] & index.seen[t]))
            mean, top = total * positives / n, min(total, positives)
            by_mean = smallest_passing(mean + z * math.sqrt(mean), top, lambda k: k > mean and fisher_greater(k, total, positives, n) < level)
            expected = stratified_greater(0, places, strata, hurt_in)[0]
            by_place = smallest_passing(expected + z * math.sqrt(expected), top, lambda k: stratified_greater(k, places, strata, hurt_in)[1] < level)
            need["fisher"][t].append(by_mean)
            need["both"][t].append(max(by_mean, by_place))

    def passing(hits: Counter[int], least: list[int]) -> int:
        return sum(hits[k] >= m for k, m in enumerate(least))

    real = {t: Counter(chain.from_iterable(pairs_of[i] for i in index.hurt[t])) for t in TARGETS}
    observed = {kind: {t: passing(real[t], need[kind][t]) for t in TARGETS} for kind in need}
    if observed["both"] != {t: sum(r[f"pass_{t}"] for r in pairs) for t in TARGETS}:
        raise RuntimeError("섞지 않은 자료의 통과 수가 규칙 파일과 다릅니다.")

    blocks: dict[tuple[int, bool], tuple[list[int], list[int]]] = {}
    for i, place in enumerate(where):
        members, marks = blocks.setdefault((place, i in index.seen["burn"]), ([], []))
        members.append(i)
        mark = sum(1 << bit for bit, t in enumerate(TARGETS) if i in index.hurt[t])
        if mark:
            marks.append(mark)
    rng = random.Random(seed)
    counts: dict[str, dict[str, list[int]]] = {kind: {t: [] for t in TARGETS} for kind in need}
    for _ in range(repeats):
        chosen = [x for members, marks in blocks.values() for x in zip(rng.sample(members, len(marks)), marks)]
        for bit, t in enumerate(TARGETS):
            hits = Counter(chain.from_iterable(pairs_of[i] for i, mark in chosen if mark >> bit & 1))
            for kind in need:
                counts[kind][t].append(passing(hits, need[kind][t]))

    def describe(values: list[int]) -> dict[str, Any]:
        return {"mean": round(sum(values) / repeats, 3), "max": max(values), "share_with_any": round(sum(v > 0 for v in values) / repeats, 4)}

    return {
        "repeats": repeats,
        "seed": seed,
        "strata": len(number),
        **{
            kind: {
                "targets": {t: {"observed": observed[kind][t], **describe(counts[kind][t])} for t in TARGETS},
                "all": describe([sum(c) for c in zip(*counts[kind].values())]),
            }
            for kind in need
        },
    }


def main() -> None:
    saved = fire_data.load_json(RULES_NAME)
    meta, pairs = saved["metadata"], saved["pairs"]
    _, fires = fire_data.load_building_fires()
    index = ItemIndex(fires, meta["limits"])
    started = time.perf_counter()
    rows, info = match_rules(index, pairs)
    for t, s in info["targets"].items():
        print(f"      [{TARGET_NAMES[t]}] 규칙 {s['rules']}개 → 조건 하나일 때 각각보다도 높음 {s['above_each']}개 → 연도·시도·연면적·용도를 맞춰도 높음 {s['above_each_matched']}개 ({time.perf_counter() - started:.0f}초)")
    shuffled = shuffle_test(index, meta, pairs)
    for kind, name in (("fisher", "피셔 검정만"), ("both", "피셔 + 층화 검정")):
        for t, s in shuffled[kind]["targets"].items():
            print(f"      {name} [{TARGET_NAMES[t]}] 실제 {s['observed']}개 통과. 섞은 자료 {shuffled['repeats']:,}번: 평균 {s['mean']}개, 최대 {s['max']}개, 하나라도 통과 {s['share_with_any']:.1%}")
        print(f"      {name} 세 피해를 합쳐 하나라도 통과 {shuffled[kind]['all']['share_with_any']:.1%} ({time.perf_counter() - started:.0f}초)")
    fire_data.save_json(CHECKS_NAME, {"matched": info, "shuffled": shuffled}, {"rules": rows})
    print(f"저장: data/{CHECKS_NAME}")


if __name__ == "__main__":
    main()
