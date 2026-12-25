"""PCY(k=2)로 찾은 빈발 쌍을 본페로니 보정 피셔 정확검정으로 걸러 지도용 규칙을 만든다.

순서
1. 건축물 화재 전체에서 PCY로 최소 지지도 1% 이상인 쌍을 찾는다.
   피해 여부는 보지 않고 '얼마나 자주 나오나'만으로 고르므로, 뒤의 검정에 유리한 후보를 미리 고르는 일이 없다.
2. 규칙이 될 수 있는 쌍만 남긴다 (fire_data.is_valid_pair).
3. 쌍마다 '대형 재산피해'와 '인명피해' 두 가지를 단측 피셔 정확검정으로 검정한다.
   검정 횟수 = 쌍 수 × 2 이고, 유의수준은 0.05 / 검정 횟수다.
4. 향상도(Lift) > 1 이면서 검정을 통과한 규칙은 하나도 빼지 않고 모두 쓴다.
   재산피해 점수에는 재산피해 검정을 통과한 규칙만, 인명피해 근거에는 인명피해 검정을 통과한 규칙만 쓴다.

향상도 = P(피해 | 조건 쌍) / P(피해)

실행: python scripts/mine_pcy_bonferroni_rules.py   →  data/pcy_bonferroni_rules.json
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, mining, scoring  # noqa: E402

MIN_SUPPORT = 0.01
ALPHA = 0.05
# scripts/benchmark_mining.py에서 2회차 메모리(비트맵 + 후보 쌍 표)가 가장 작았던 버킷 수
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


def _top_share(counter: Counter[str], total: int) -> str:
    if not counter:
        return "미상"
    name, n = min(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    return f"{name} ({round(100 * n / total)}%)"


def derive_rules(fires: list[dict[str, Any]], threshold: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(통과 규칙 목록, 통계). 시간 분할 검증도 이 함수를 그대로 쓴다."""
    n = len(fires)
    is_prop = [f["prop"] >= threshold for f in fires]
    is_cas = [f["cas"] > 0 for f in fires]
    n_prop, n_cas = sum(is_prop), sum(is_cas)

    vocab, baskets = mining.encode_baskets(f["basket"] for f in fires)
    min_count = math.ceil(n * MIN_SUPPORT)
    frequent, pcy_stats = mining.pcy(baskets, min_count, n_buckets=N_BUCKETS)
    pairs = {s for s in frequent if len(s) == 2 and fire_data.is_valid_pair(vocab[s[0]], vocab[s[1]])}
    n_tests = 2 * len(pairs)
    alpha_adj = ALPHA / n_tests

    prop_cnt: Counter[mining.Itemset] = Counter()
    cas_cnt: Counter[mining.Itemset] = Counter()
    cause_cnt: dict[mining.Itemset, Counter[str]] = {p: Counter() for p in pairs}
    spread_cnt: dict[mining.Itemset, Counter[str]] = {p: Counter() for p in pairs}
    for f, b, p_flag, c_flag in zip(fires, baskets, is_prop, is_cas):
        for pair in combinations(b, 2):
            if pair not in pairs:
                continue
            prop_cnt[pair] += p_flag
            cas_cnt[pair] += c_flag
            if f["cause"]:
                cause_cnt[pair][f["cause"]] += 1
            if f["spread"]:
                spread_cnt[pair][f["spread"]] += 1

    tests: list[dict[str, Any]] = []
    for pair in sorted(pairs):
        total = frequent[pair]
        r: dict[str, Any] = {"items": [vocab[i] for i in pair], "total_fires": total}
        for key, cnt, positives in (("prop", prop_cnt[pair], n_prop), ("cas", cas_cnt[pair], n_cas)):
            lift = (cnt / total) / (positives / n)
            p = fisher_greater(cnt, total, positives, n)
            r[f"count_{key}"] = cnt
            r[f"rate_{key}"] = round(cnt / total, 4)
            r[f"lift_{key}"] = round(lift, 4)
            r[f"p_{key}"] = p
            r[f"pass_{key}"] = lift > 1 and p < alpha_adj
        r["top_cause"] = _top_share(cause_cnt[pair], total)
        r["top_spread"] = _top_share(spread_cnt[pair], total)
        tests.append(r)

    rules = [r for r in tests if r["pass_prop"] or r["pass_cas"]]
    rules.sort(key=lambda r: (-max(r["lift_prop"] if r["pass_prop"] else 0, r["lift_cas"] if r["pass_cas"] else 0), r["items"]))

    def tally(key: str) -> dict[str, int]:
        above = [r for r in tests if r[f"lift_{key}"] > 1]
        passed = sum(r[f"pass_{key}"] for r in tests)
        return {"pairs_tested": len(tests), "lift_above_1": len(above), "passed": passed, "rejected": len(above) - passed}

    info = {
        "n_building_fires": n,
        "large_damage_threshold_thousand_krw": round(threshold),
        "n_large_damage": n_prop,
        "large_damage_rate": round(n_prop / n, 4),
        "n_casualty": n_cas,
        "casualty_rate": round(n_cas / n, 4),
        "min_support": MIN_SUPPORT,
        "min_count": min_count,
        "pcy": pcy_stats,
        "bonferroni": {
            "test": "단측 피셔 정확검정",
            "alpha": ALPHA,
            "n_pairs": len(pairs),
            "n_targets": 2,
            "n_tests": n_tests,
            "alpha_adjusted": alpha_adj,
            "prop": tally("prop"),
            "cas": tally("cas"),
            "rules_adopted": len(rules),
            "rules_passing_both": sum(r["pass_prop"] and r["pass_cas"] for r in rules),
        },
        "tests": tests,
    }
    return rules, info


def main() -> None:
    path = fire_data.fire_csv_path()
    print(f"[1/3] 원자료 읽기: {path.name}")
    total, fires = fire_data.load_building_fires(path)
    threshold = fire_data.large_damage_threshold(fires)
    print(f"      전체 화재 {total:,}건 중 건축물 화재 {len(fires):,}건")

    print("[2/3] PCY → 본페로니 보정 피셔 정확검정")
    rules, info = derive_rules(fires, threshold)
    tests = info.pop("tests")
    b, p = info["bonferroni"], info["pcy"]
    print(
        f"      대형 재산피해 {threshold:,.0f}천원 이상 {info['n_large_damage']:,}건({info['large_damage_rate']:.2%}), "
        f"인명피해 {info['n_casualty']:,}건({info['casualty_rate']:.2%})"
    )
    naive = p["l1_frequent_items"] * (p["l1_frequent_items"] - 1) // 2
    print(f"      빈발 항목 {p['l1_frequent_items']}개 → 가능한 쌍 {naive:,} → PCY 후보 {p['c2_candidates']:,} → 빈발 쌍 {p['l2_frequent_pairs']:,}")
    print(f"      검정 {b['n_pairs']}쌍 × 2 = {b['n_tests']}회, 유의수준 {b['alpha_adjusted']:.3g}")
    for key, name in (("prop", "재산"), ("cas", "인명")):
        t = b[key]
        print(f"      {name}: 향상도>1 {t['lift_above_1']}쌍 → 통과 {t['passed']} / 기각 {t['rejected']}")

    # 평균보다 높아 보이지만 우연을 배제하지 못해 쓰지 않는 쌍
    rejected = [
        {"target": key, "items": t["items"], "total_fires": t["total_fires"], "count": t[f"count_{key}"], "lift": t[f"lift_{key}"], "p": t[f"p_{key}"]}
        for key in scoring.TARGETS
        for t in sorted(tests, key=lambda t: -t[f"lift_{key}"])
        if t[f"lift_{key}"] > 1 and not t[f"pass_{key}"]
    ]
    score_info = scoring.attach_property_scores(rules, [f["basket"] for f in fires])
    out = {
        "metadata": {
            "algorithm": "PCY (k=2) + Bonferroni",
            "source_dataset": path.name,
            "years": [min(f["year"] for f in fires), max(f["year"] for f in fires)],
            "n_total_fires": total,
            "building_fire_definition": f"FIRE_TYPE_NM = '{fire_data.BUILDING_FIRE_TYPE}'",
            "time_basis": "시간대·계절은 신고 접수 시각 기준",
            "lift_definition": "P(피해 | 조건 쌍) / P(피해)",
            **info,
            "score": score_info,
        },
        "rules": rules,
        "rejected": rejected,
    }
    dest = fire_data.DATA_DIR / fire_data.RULES_NAME
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"[3/3] 저장: data/{dest.name} (규칙 {len(rules)}개)")


if __name__ == "__main__":
    main()
