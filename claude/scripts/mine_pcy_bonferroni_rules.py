"""PCY(k=2)로 찾은 빈발 쌍을 본페로니 보정 피셔 정확검정으로 거른다.

순서
1. 건축물 화재 전체에서 PCY로 최소 지지도 1% 이상인 쌍을 찾는다.
   피해 여부는 보지 않고 '얼마나 자주 나오나'만으로 고르므로, 뒤의 검정에 유리한 후보를 미리 고르는 일이 없다.
2. 규칙이 될 수 있는 쌍만 남긴다 (fire_data.is_valid_pair).
3. 쌍마다 재산피해·인명피해·확산을 검정한다. 검정 횟수 = 쌍 수 × 3, 유의수준 = 0.05 / 검정 횟수. 두 가지를 모두 통과해야 한다.
   - 단측 피셔 정확검정: 전체 화재의 평균보다 피해가 잦은가
   - 층화 검정: 같은 해, 같은 시도의 화재끼리 견줘도 잦은가. 시도마다 건물 종류와 피해율이 함께 달라서,
     전체를 한데 놓고 보면 지역 차이만으로도 통과하는 쌍이 생긴다 (scripts/pair_checks.py의 무작위 대조에서 평균 44쌍).
4. 향상도(Lift) > 1 이면서 검정을 통과한 규칙은 하나도 빼지 않고 모두 쓴다. 피해 종류마다 그 검정을 통과한 규칙만 쓴다.

향상도 = P(피해 | 조건 쌍) / P(피해)
확산은 번진 범위가 적힌 2021년 이후의 화재로만 센다. 그래서 쌍마다 피해별로 센 화재 수(n_*)를 따로 적는다.

실행: python scripts/mine_pcy_bonferroni_rules.py   →  data/pcy_rules.json (검정한 쌍 전부. pass_*가 통과 여부)
"""

from __future__ import annotations

import math
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, mining, pair_groups  # noqa: E402
from scripts.fire_data import TARGET_DEFS, TARGET_NAMES, TARGETS  # noqa: E402

RULES_NAME = "pcy_rules.json"
MIN_SUPPORT = 0.01
ALPHA = 0.05
# scripts/compare_mining.py에서 2회차 메모리(비트맵 + 후보 쌍 표)가 가장 작았던 버킷 수
N_BUCKETS = 4_099


def _log_comb(n: int, k: int) -> float:
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_greater(k: int, drawn: int, positives: int, n: int) -> float:
    """단측 피셔 정확검정 P(X ≥ k). 전체 n건 중 positives건이 피해일 때, 조건에 맞는 drawn건 중 피해가 k건 이상일 확률."""
    lo, hi = max(0, drawn + positives - n), min(drawn, positives)
    if k <= lo:
        return 1.0
    if k > hi:
        return 0.0

    def chance(x: int) -> float:
        return math.exp(_log_comb(positives, x) + _log_comb(n - positives, drawn - x) - _log_comb(n, drawn))

    # 이웃한 두 확률의 비를 곱해 가며 더한다. 평균에서 먼 쪽 꼬리는 금방 작아져서 몇백 번이면 끝난다.
    rest = n - positives - drawn
    term = total = 1.0
    if k > drawn * positives / n:
        for x in range(k, hi):
            term *= (positives - x) * (drawn - x) / ((x + 1) * (rest + x + 1))
            total += term
            if term < total * 1e-17:
                break
        return min(1.0, chance(k) * total)
    for x in range(k - 1, lo, -1):
        term *= x * (rest + x) / ((positives - x + 1) * (drawn - x + 1))
        total += term
        if term < total * 1e-17:
            break
    return max(0.0, 1.0 - chance(k - 1) * total)


def stratified_greater(k: int, drawn: Counter[int], strata: Counter[int], positives: Counter[int]) -> tuple[float, float]:
    """(기대 건수, P(X ≥ k)). 층(같은 해·같은 시도) 안에서는 피해가 조건과 상관없이 일어난다고 할 때의 값.

    코크란-맨틀-헨젤 검정과 귀무가설이 같다. X는 층마다의 초기하분포를 더한 것인데, 그 꼬리확률은 바로 구하기 어려워
    초기하분포를 분산이 조금 더 큰 이항분포로 바꾸고 안장점 근사(Lugannani-Rice)로 구한다. p값이 실제보다 조금 크게 나와 규칙을 덜 통과시키는 쪽이다.
    """
    expected, parts = 0.0, []
    for s in sorted(drawn):
        n, total, hurt = drawn[s], strata[s], positives[s]
        if hurt:
            expected += n * hurt / total
            p, q = hurt / total, n / total
            parts.append((n, p) if n * p * (1 - p) <= hurt * q * (1 - q) else (hurt, q))
    if k <= expected:
        return expected, 1.0
    if k > sum(m for m, p in parts):
        return expected, 0.0
    t = math.log(k / expected)
    for _ in range(50):  # K'(t) = k 를 뉴턴법으로 푼다
        grown = [(m, p * math.exp(t) / (1 - p + p * math.exp(t))) for m, p in parts]
        gap, curve = sum(m * p for m, p in grown) - k, sum(m * p * (1 - p) for m, p in grown)
        if abs(gap) < 1e-9 * k or curve <= 0:
            break
        t -= max(-1.0, min(1.0, gap / curve))
    log_growth = sum(m * math.log1p(p * math.expm1(t)) for m, p in parts)
    w = math.sqrt(max(0.0, 2 * (t * k - log_growth)))
    u = -math.expm1(-t) * math.sqrt(curve)
    if w < 1e-6 or u <= 0:
        return expected, 0.5
    return expected, min(1.0, max(0.0, 0.5 * math.erfc(w / math.sqrt(2)) + math.exp(-w * w / 2) / math.sqrt(2 * math.pi) * (1 / u - 1 / w)))


def _most_common(counter: Counter[str], total: int) -> str:
    if not counter:
        return "미상"
    name, n = min(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return f"{name} ({round(100 * n / total)}%)"


def derive_rules(
    fires: list[dict[str, Any]], limits: dict[str, Any], *, min_support: float = MIN_SUPPORT, alpha: float = ALPHA, targets: tuple[str, ...] = TARGETS
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(검정한 쌍 전부, 통계). 지도용 규칙과 시간 분할 검증이 모두 이 함수를 쓴다."""
    n = len(fires)
    flags = {t: fire_data.labels(fires, t, limits) for t in targets}
    seen = {t: {i for i, y in enumerate(v) if y is not None} for t, v in flags.items()}  # 그 피해가 컸는지 알 수 있는 화재
    positives = {t: sum(1 for y in v if y) for t, v in flags.items()}

    vocab, baskets = mining.encode_baskets(f["basket"] for f in fires)
    min_count = math.ceil(n * min_support)
    frequent, stats = mining.pcy(baskets, min_count, n_buckets=N_BUCKETS)
    stats = {k: v for k, v in stats.items() if not k.endswith("seconds")}
    pairs = {s for s in frequent if len(s) == 2 and fire_data.is_valid_pair(vocab[s[0]], vocab[s[1]])}
    n_tests = len(targets) * len(pairs)

    # 장바구니와 피해가 모두 같은 화재를 묶어서 센다.
    number = {place: i for i, place in enumerate(sorted({(f["year"], f["sido"]) for f in fires}))}
    where = [number[(f["year"], f["sido"])] for f in fires]
    strata = {t: Counter(where[i] for i in seen[t]) for t in targets}
    hurt_in = {t: Counter(s for s, y in zip(where, flags[t]) if y) for t in targets}
    hits: dict[str, Counter[mining.Itemset]] = {t: Counter() for t in targets}
    causes: dict[mining.Itemset, Counter[str]] = {p: Counter() for p in pairs}
    for (b, cause, *ys), count in Counter(zip(baskets, (f["cause"] for f in fires), *(flags[t] for t in targets))).items():
        for pair in combinations(b, 2):
            if pair in pairs:
                for t, y in zip(targets, ys):
                    if y:
                        hits[t][pair] += count
                if cause:
                    causes[pair][cause] += count
    with_item: dict[int, set[int]] = {}
    for i, b in enumerate(baskets):
        for item in b:
            with_item.setdefault(item, set()).add(i)

    tests: list[dict[str, Any]] = []
    for pair in sorted(pairs):
        both = with_item[pair[0]] & with_item[pair[1]]
        r: dict[str, Any] = {"items": [vocab[i] for i in pair], "total_fires": frequent[pair]}
        for t in targets:
            mine = both if len(seen[t]) == n else both & seen[t]
            total, places = len(mine), Counter(map(where.__getitem__, mine))  # 해·시도마다 이 쌍이 나온 화재 수
            k = hits[t][pair]
            lift = (k / total) / (positives[t] / len(seen[t]))
            p = fisher_greater(k, total, positives[t], len(seen[t]))
            expected, p_same = stratified_greater(k, places, strata[t], hurt_in[t])
            r |= {
                f"n_{t}": total,
                f"count_{t}": k,
                f"rate_{t}": round(k / total, 4),
                f"lift_{t}": round(lift, 4),
                f"p_{t}": p,
                f"lift_same_{t}": round(k / expected, 4) if expected else 0.0,  # 같은 해·시도의 평균과 견준 향상도
                f"p_same_{t}": p_same,
                f"pass_{t}": lift > 1 and p < alpha / n_tests and p_same < alpha / n_tests,
            }
        r["top_cause"] = _most_common(causes[pair], frequent[pair])
        tests.append(r)

    def tally(t: str) -> dict[str, int]:
        above, passed = sum(r[f"lift_{t}"] > 1 for r in tests), sum(r[f"pass_{t}"] for r in tests)
        fisher_only = sum(r[f"lift_{t}"] > 1 and r[f"p_{t}"] < alpha / n_tests and not r[f"pass_{t}"] for r in tests)
        return {"lift_above_1": above, "passed": passed, "rejected": above - passed, "only_by_region": fisher_only}

    return tests, {
        "n_fires": n,
        "limits": limits,
        "n_known": {t: len(v) for t, v in seen.items()},
        "positives": positives,
        "base_rates": {t: round(positives[t] / len(seen[t]), 6) for t in targets},
        "min_support": min_support,
        "min_count": min_count,
        "pcy": stats,
        "alpha": alpha,
        "n_pairs": len(pairs),
        "n_tests": n_tests,
        "alpha_adjusted": alpha / n_tests,
        "tally": {t: tally(t) for t in targets},
        "rules_adopted": sum(any(r[f"pass_{t}"] for t in targets) for r in tests),
        "frequent_items": sorted(vocab[s[0]] for s in frequent if len(s) == 1),
    }


def passed_rules(tests: list[dict[str, Any]], target: str) -> list[dict[str, Any]]:
    """그 피해의 검정을 통과한 규칙. 향상도가 큰 순."""
    return sorted((r for r in tests if r[f"pass_{target}"]), key=lambda r: (-r[f"lift_{target}"], r["items"]))


def add_alone_rates(tests: list[dict[str, Any]], fires: list[dict[str, Any]], limits: dict[str, Any], alpha: float = ALPHA) -> float:
    """규칙마다 조건 하나만 맞는 화재의 피해율(alone_*)과, 두 조건이 함께일 때 각각보다도 잦은지(above_each_*)를 적는다. 유의수준을 돌려준다."""
    level = alpha / max(1, sum(r[f"pass_{t}"] for r in tests for t in TARGETS))
    index = pair_groups.ItemIndex(fires, limits)
    for r in tests:
        groups = index.split(*r["items"])
        for t in TARGETS:
            n, k = [len(g & index.seen[t]) for g in groups], [len(g & index.hurt[t]) for g in groups]
            r[f"alone_{t}"] = index.rates(groups[1:], t)
            r[f"above_each_{t}"] = r[f"pass_{t}"] and all(n[j] and fisher_greater(k[0], n[0], k[0] + k[j], n[0] + n[j]) < level for j in (1, 2))
    return level


def main() -> None:
    print("[1/3] 원자료 읽기")
    total, fires = fire_data.load_building_fires()
    limits = fire_data.damage_limits(fires)
    print(f"      전체 화재 {total:,}건 중 건축물 화재 {len(fires):,}건")
    print("[2/3] PCY → 본페로니 보정 피셔 정확검정")
    tests, info = derive_rules(fires, limits)
    p = info["pcy"]
    items = p["l1_frequent_items"]
    print(f"      빈발 항목 {items}개 → 가능한 쌍 {items * (items - 1) // 2:,} → PCY 후보 {p['c2_candidates']:,} → 빈발 쌍 {p['l2_frequent_pairs']:,}")
    print(f"      검정 {info['n_pairs']}쌍 × {len(TARGETS)} = {info['n_tests']:,}회, 유의수준 {info['alpha_adjusted']:.3g}")
    for t in TARGETS:
        c = info["tally"][t]
        print(f"      {TARGET_NAMES[t]}({TARGET_DEFS[t]}, {info['positives'][t]:,}건): 향상도>1 {c['lift_above_1']}쌍 → 통과 {c['passed']} / 기각 {c['rejected']} (그중 지역 차이로만 높았던 것 {c['only_by_region']})")
    level = add_alone_rates(tests, fires, limits)
    for t in TARGETS:
        info["tally"][t]["above_each"] = sum(r[f"above_each_{t}"] for r in tests)
        print(f"      {TARGET_NAMES[t]}: 조건 하나일 때보다도 높은 규칙 {info['tally'][t]['above_each']}개")
    fire_data.save_json(
        RULES_NAME,
        {
            "metadata": {
                "method": "PCY (k=2) + 본페로니 보정 단측 피셔 정확검정과 층화 검정(같은 해·시도)",
                "above_each": f"조건 하나만 맞는 두 묶음과 각각 견준 단측 피셔 검정이 모두 {level:.3g} 미만",
                "years": [min(f["year"] for f in fires), max(f["year"] for f in fires)],
                "n_all_fires": total,
                "building_fire": f"화재유형이 '{fire_data.BUILDING_FIRE_TYPE}'인 화재",
                "lift": "P(피해 | 조건 쌍) / P(피해)",
                "targets": {t: {"name": TARGET_NAMES[t], "definition": TARGET_DEFS[t]} for t in TARGETS},
                **info,
            },
            "pairs": tests,
        },
    )
    print(f"[3/3] 저장: data/{RULES_NAME} (검정한 쌍 {len(tests)}개, 하나 이상 통과 {info['rules_adopted']}개)")


if __name__ == "__main__":
    main()
