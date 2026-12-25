"""소방청 2020-2025년(230,071건) 화재 데이터 기반 PCY + 본페로니(Bonferroni) 유의성 검증 규칙 추출 스크립트.

기존 `scripts/mine_pcy_rules.py`의 PCY (k=2) 후보 생성 파이프라인에
MMDS §1.2 본페로니 다중검정 보정(단측 초기하분포/피셔 정확검정, p < 0.05 / (2M))을 적용하여
타깃별 통과 규칙(data/jochiwon_pcy_bonferroni_rules.json)을 별도로 생성한다.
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

from scripts.mine_pcy_rules import (  # noqa: E402
    DATA_DIR,
    SKIP_VALUES,
    build_pre_fire_basket,
    col,
    is_valid_composite_rule,
    iter_nfds_rows,
    parse_dt,
    pcy,
    resolve_nfds_path,
    to_float,
)

RULES_BONF_OUT = DATA_DIR / "jochiwon_pcy_bonferroni_rules.json"

# 연면적 구간 (인명피해 결정 트리 전용 품목, PCY 규칙에는 쓰지 않는다). static/score.js predict()과 같은 경계
FLOOR_AREA_BANDS = (
    (100.0, "연면적:100㎡미만"),
    (330.0, "연면적:100-330㎡"),
    (1000.0, "연면적:330-1000㎡"),
)
FLOOR_AREA_TOP = "연면적:1000㎡이상"


def floor_area_item(gfa: float | None) -> str | None:
    if gfa is None or gfa <= 0:
        return None
    for upper, label in FLOOR_AREA_BANDS:
        if gfa < upper:
            return label
    return FLOOR_AREA_TOP


def log_comb(n: int, k: int) -> float:
    """로그 이항계수 ln(C(n, k))를 반환한다."""
    if k < 0 or k > n:
        return -math.inf
    return math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)


def fisher_one_sided_greater(k: int, k_tot: int, n_heavy: int, n_all: int) -> float:
    """단측 피셔 정확검정(초기하분포 우측 꼬리 확률 P(X >= k))을 로그 공간에서 합산한다. 극소 p는 부동소수점 변환 시 0이 될 수 있다."""
    if k <= 0:
        return 1.0
    denom = log_comb(n_all, k_tot)
    max_x = min(k_tot, n_heavy)
    if k > max_x:
        return 0.0
    logs = [
        log_comb(n_heavy, x) + log_comb(n_all - n_heavy, k_tot - x) - denom
        for x in range(k, max_x + 1)
    ]
    m = max(logs)
    return min(1.0, math.exp(m) * sum(math.exp(v - m) for v in logs))


def format_p_value(p: float) -> str:
    """p-value를 화면 표시용 문자열로 포맷한다."""
    if p < 1e-16:
        return "< 1e-16"
    if p < 0.001:
        return f"{p:.2e}"
    return f"{p:.4f}"


def load_building_records(nfds_path: Path, *, historical=False) -> tuple[list[tuple[int | None, float]], list[dict[str, Any]]]:
    """전체 화재의 (연도, 재산피해)와 건축물 화재 장바구니 레코드를 읽는다.

    연도는 시간 분할 검증(validate_scores.py)용, area_item은 인명피해 결정 트리용이다.
    """
    all_props: list[tuple[int | None, float]] = []
    building_records: list[dict[str, Any]] = []

    for row in iter_nfds_rows(nfds_path):
        prop_val = to_float(col(row, "PRPT_DAM_AMT", "재산피해소계(천원)")) or 0.0
        dt = parse_dt(col(row, "RCPT_DT", "접수일시"))
        year = dt.year if dt else None
        all_props.append((year, prop_val))

        place_l = col(row, "FCLT_PLC_LCLSF_NM", "장소대분류")
        place_m = col(row, "FCLT_PLC_MCLSF_NM", "장소중분류")
        if historical:
            if place_l in {"자동차,철도차량", "임야", ""} or place_m == "야외":
                continue
        elif row.get("FIRE_TYPE_NM", "").strip() != "건축,구조물":
            continue

        basket = build_pre_fire_basket(row)
        if not historical:
            basket = {i for i in basket if not i.startswith("출동도착:")}
        if len(basket) < (2 if historical else 3):
            continue

        cas_val = to_float(col(row, "HNL_DAM_CNT", "인명피해(명)소계")) or 0.0
        cause = col(row, "IGTN_DMNT_LCLSF_NM", "발화요인대분류")
        spread = col(row, "CMBS_EXPOBJ_LCLSF_NM", "연소확대물대분류")
        building_records.append(
            {
                "basket": basket,
                "prop": prop_val,
                "cas": cas_val,
                "cause": "" if cause in SKIP_VALUES else cause,
                "spread": "" if spread in SKIP_VALUES else spread,
                "year": year, "region": row.get("CTPV_NM"), "usage": place_m,
                "area_item": floor_area_item(to_float(col(row, "BLDG_GFA", "연면적(㎡)"))),
                "hum": to_float(col(row, "HR_UNIT_HUM", "습도")),
                "wind": to_float(col(row, "HR_UNIT_WSPD_INFO", "풍속")),
            }
        )
    return all_props, building_records


def p95_threshold(props: list[float]) -> float:
    """대형 재산피해 기준: 전체 화재(건축물 외 포함) 재산피해의 95백분위수."""
    ordered = sorted(props)
    return ordered[int(len(ordered) * 0.95)] if ordered else 0.0


def derive_bonferroni_rules(
    building_records: list[dict[str, Any]],
    p95_prop: float,
    alpha: float = 0.05,
    verbose: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """PCY (k=2) 후보 쌍 → 본페로니 보정 피셔 정확검정 → 용도별 균형 선택. (규칙, 통계)를 돌려준다."""
    log = print if verbose else (lambda *a, **k: None)
    n_building = len(building_records)
    flags_prop = [r["prop"] >= p95_prop and p95_prop > 0 for r in building_records]
    flags_cas = [r["cas"] > 0 for r in building_records]
    n_heavy_prop = sum(flags_prop)
    n_heavy_cas = sum(flags_cas)

    log(
        f"      건축물 화재 {n_building:,}건 "
        f"(대형 재산피해 >= {p95_prop:,.0f}천원: {n_heavy_prop:,}건, 인명피해: {n_heavy_cas:,}건)"
    )

    item_counts = Counter(i for r in building_records for i in r["basket"])
    vocab = sorted(i for i, c in item_counts.items() if c / n_building <= 0.85)
    idx_map = {name: k for k, name in enumerate(vocab)}

    encoded_baskets = [
        tuple(sorted(idx_map[i] for i in r["basket"] if i in idx_map))
        for r in building_records
    ]

    log("[2/4] PCY 단독 알고리즘 (k=2) 실행 ...")
    bench_min_count = max(2, math.ceil(n_building * 0.01))
    _, stats_p = pcy(encoded_baskets, bench_min_count, n_buckets=32_771)
    log(
        f"      L1={stats_p['l1_frequent_items']}개 -> 전체 쌍 {stats_p['naive_c2_pairs']:,} vs "
        f"PCY 비트맵 후 C2={stats_p['c2_candidates']:,} "
        f"(절감 {stats_p['c2_reduction']:.1%}), L2={stats_p['l2_frequent_pairs']:,}쌍"
    )

    # Labels play no role in generating the family. Count every supported pair
    # before looking at either outcome, including failed tests in the denominator.
    frequent, _ = pcy(encoded_baskets, 15)
    valid_cands = sorted(pair for pair in frequent if len(pair) == 2
                         and is_valid_composite_rule(tuple(vocab[i] for i in pair)))
    m_candidates = len(valid_cands)
    bonferroni_alpha = alpha / (2 * max(1, m_candidates))
    valid_cands = set(valid_cands)
    if not 0 < n_heavy_prop < n_building or not 0 < n_heavy_cas < n_building:
        raise ValueError("두 피해 유형 각각에 양성과 음성 사건이 필요합니다.")

    relevant_ids = {i for s in valid_cands for i in s}
    total_cnt: Counter[tuple[int, ...]] = Counter()
    prop_cnt: Counter[tuple[int, ...]] = Counter()
    cas_cnt: Counter[tuple[int, ...]] = Counter()
    cause_cnt: dict[tuple[int, ...], Counter[str]] = {}
    spread_cnt: dict[tuple[int, ...], Counter[str]] = {}

    for rec, b, is_p, is_c in zip(building_records, encoded_baskets, flags_prop, flags_cas):
        fb = [i for i in b if i in relevant_ids]
        if len(fb) < 2:
            continue
        c_val = rec["cause"]
        sp_val = rec["spread"]
        for comb in combinations(fb, 2):
            if comb in valid_cands:
                total_cnt[comb] += 1
                if is_p:
                    prop_cnt[comb] += 1
                if is_c:
                    cas_cnt[comb] += 1
                if c_val:
                    cause_cnt.setdefault(comb, Counter())[c_val] += 1
                if sp_val:
                    spread_cnt.setdefault(comb, Counter())[sp_val] += 1



    candidates = []
    for pair in sorted(valid_cands):
        n = total_cnt[pair]
        rule = {"items": [vocab[i] for i in pair], "total_fires": n}
        for field, counts in (("top_cause", cause_cnt), ("top_spread", spread_cnt)):
            common = counts.get(pair, Counter()).most_common(1)
            rule[field] = f"{common[0][0]} ({common[0][1] / n:.0%})" if common else "미상"
        for target, positives, hits in (("prop", n_heavy_prop, prop_cnt[pair]),
                                       ("cas", n_heavy_cas, cas_cnt[pair])):
            lift = (hits / n) / (positives / n_building)
            ratio = (hits / positives) / ((n - hits + 0.5) / (n_building - positives))
            p = fisher_one_sided_greater(hits, n, positives, n_building)
            rule.update({f"count_{target}": hits, f"lift_{target}": round(lift, 2),
                         f"ratio_{target}": round(ratio, 5), f"p_{target}": p,
                         f"pass_{target}": p < bonferroni_alpha and ratio >= 1.15 and hits >= 5})
        candidates.append(rule)
    # Keep every passing rule. Never use the opposite outcome for ranking or bonuses.
    final = [r for r in candidates if r["pass_prop"] or r["pass_cas"]]
    stats_p.pop("seconds", None)
    return final, dict(n_building=n_building, n_heavy_prop=n_heavy_prop,
                       n_heavy_cas=n_heavy_cas, m_candidates=m_candidates,
                       bonferroni_alpha=bonferroni_alpha, alpha=alpha,
                       stats_p=stats_p, bench_min_count=bench_min_count, candidates=candidates)


def mine_bonferroni_rules(alpha: float = 0.05) -> None:
    from scripts.decision_tree import encode, fit_tree, to_dict, casualty_basket
    all_props, records = load_building_records(resolve_nfds_path())
    threshold = p95_threshold([v for _, v in all_props])
    rules, info = derive_bonferroni_rules(records, threshold, alpha)
    candidates = info.pop("candidates")
    metadata = dict(info, version=2, n_total_fires=len(all_props), rule_count=len(rules),
                    p95_property_damage_thousand_krw=threshold, train_years=[2020, 2025])
    labels = [r["cas"] > 0 for r in records]
    vocab, features, bits, mask = encode([casualty_basket(r) for r in records], labels)
    tree = fit_tree(features, bits, mask, max_depth=6)
    rate = sum(labels) / len(records)
    model = dict(version=2, target="인명피해 1명 이상", train_years=[2020, 2025],
                 n_train=len(records), n_positive=sum(labels), base_rate=rate,
                 max_depth=6, min_leaf=300, tree=to_dict(tree, vocab, rate))
    for path, values in ((RULES_BONF_OUT, dict(metadata=metadata, rules=rules)),
                         (DATA_DIR / "casualty_tree.json", model),
                         (DATA_DIR / "candidates.json", candidates)):
        path.write_text(json.dumps(values, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("M", info["m_candidates"], "통과 쌍", len(rules),
          "재산", sum(r["pass_prop"] for r in rules), "인명", sum(r["pass_cas"] for r in rules))


if __name__ == "__main__":
    mine_bonferroni_rules()
