"""PCY(k=2)로 찾은 빈발 쌍을 본페로니 보정 피셔 정확검정으로 거른다.

순서
1. 건축물 화재 전체에서 PCY로 최소 지지도 1% 이상인 쌍을 찾는다.
   피해 여부는 보지 않고 '얼마나 자주 나오나'만으로 고르므로, 뒤의 검정에 유리한 후보를 미리 고르는 일이 없다.
2. 규칙이 될 수 있는 쌍만 남긴다 (fire_data.is_valid_pair).
3. 쌍마다 재산피해·인명피해·확산을 단측 피셔 정확검정으로 검정한다. 검정 횟수 = 쌍 수 × 3, 유의수준 = 0.05 / 검정 횟수.
4. 향상도(Lift) > 1 이면서 검정을 통과한 규칙은 하나도 빼지 않고 모두 쓴다. 피해 종류마다 그 검정을 통과한 규칙만 쓴다.

향상도 = P(피해 | 조건 쌍) / P(피해)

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

from scripts import fire_data, mining  # noqa: E402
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
    denom = _log_comb(n, drawn)
    logs = [_log_comb(positives, x) + _log_comb(n - positives, drawn - x) - denom for x in range(k, hi + 1)]
    top = max(logs)
    return min(1.0, math.exp(top) * math.fsum(math.exp(v - top) for v in logs))


def _most_common(counter: Counter[str], total: int) -> str:
    if not counter:
        return "미상"
    name, n = min(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return f"{name} ({round(100 * n / total)}%)"


def derive_rules(
    fires: list[dict[str, Any]], limits: dict[str, float], *, min_support: float = MIN_SUPPORT, alpha: float = ALPHA, targets: tuple[str, ...] = TARGETS
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(검정한 쌍 전부, 통계). 지도용 규칙과 시간 분할 검증이 모두 이 함수를 쓴다."""
    n = len(fires)
    flags = {t: fire_data.labels(fires, t, limits) for t in targets}
    positives = {t: sum(v) for t, v in flags.items()}

    vocab, baskets = mining.encode_baskets(f["basket"] for f in fires)
    min_count = math.ceil(n * min_support)
    frequent, stats = mining.pcy(baskets, min_count, n_buckets=N_BUCKETS)
    stats = {k: v for k, v in stats.items() if not k.endswith("seconds")}
    pairs = {s for s in frequent if len(s) == 2 and fire_data.is_valid_pair(vocab[s[0]], vocab[s[1]])}
    n_tests = len(targets) * len(pairs)

    # 장바구니와 피해가 모두 같은 화재를 묶어서 센다.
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

    tests: list[dict[str, Any]] = []
    for pair in sorted(pairs):
        total = frequent[pair]
        r: dict[str, Any] = {"items": [vocab[i] for i in pair], "total_fires": total}
        for t in targets:
            k, lift = hits[t][pair], (hits[t][pair] / total) / (positives[t] / n)
            p = fisher_greater(k, total, positives[t], n)
            r |= {f"count_{t}": k, f"rate_{t}": round(k / total, 4), f"lift_{t}": round(lift, 4), f"p_{t}": p, f"pass_{t}": lift > 1 and p < alpha / n_tests}
        r["top_cause"] = _most_common(causes[pair], total)
        tests.append(r)

    def tally(t: str) -> dict[str, int]:
        above, passed = sum(r[f"lift_{t}"] > 1 for r in tests), sum(r[f"pass_{t}"] for r in tests)
        return {"lift_above_1": above, "passed": passed, "rejected": above - passed}

    return tests, {
        "n_fires": n,
        "limits": {t: limits[t] for t in targets},
        "positives": positives,
        "base_rates": {t: round(positives[t] / n, 6) for t in targets},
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
        print(f"      {TARGET_NAMES[t]}({TARGET_DEFS[t]}, {info['positives'][t]:,}건): 향상도>1 {c['lift_above_1']}쌍 → 통과 {c['passed']} / 기각 {c['rejected']}")
    fire_data.save_json(
        RULES_NAME,
        {
            "metadata": {
                "method": "PCY (k=2) + 본페로니 보정 단측 피셔 정확검정",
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
