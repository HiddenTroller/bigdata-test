"""소방청 2020-2025년(230,071건) 화재 데이터 기반 PCY + 본페로니(Bonferroni) 유의성 검증 규칙 추출 스크립트.

기존 `scripts/mine_pcy_rules.py`의 PCY (k=2) 후보 생성 파이프라인에
MMDS §1.2 본페로니 다중검정 보정(단측 초기하분포/피셔 정확검정, p < 0.05 / M)을 적용하여
표본 부족이나 우연에 의한 가짜 패턴을 제거한 검증 규칙(data/jochiwon_pcy_bonferroni_rules.json)을 별도로 생성한다.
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
    TARGET_USAGES,
    build_checklist,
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
UNFILTERED_RULES_PATH = DATA_DIR / "jochiwon_pcy_rules.json"

# 연면적 구간 (인명피해 결정 트리 전용 품목, PCY 규칙에는 쓰지 않는다). app_lsh.js floorAreaItem()과 같은 경계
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
    """단측 피셔 정확검정(초기하분포 우측 꼬리 확률 P(X >= k))을 언더플로 없이 계산한다."""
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


def _build_reject_reason(tot: int, p_val: float, bonf_alpha: float) -> str:
    if p_val >= 0.05:
        return f"단일 유의성 미달 (p={p_val:.4f} >= 0.05)"
    if tot < 100:
        return f"표본 부족({tot}건) 및 보정 기준 미달 (p={p_val:.4f})"
    return f"본페로니 보정 기준 미달 (p={p_val:.4f} >= {bonf_alpha:.6f})"


def load_building_records(nfds_path: Path) -> tuple[list[tuple[int | None, float]], list[dict[str, Any]]]:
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
        if place_l in {"자동차,철도차량", "임야", ""} or place_m == "야외":
            continue

        basket = build_pre_fire_basket(row)
        if len(basket) < 2:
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
                "year": year,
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
    bench_min_count = max(2, int(n_building * 0.01))
    _, stats_p = pcy(encoded_baskets, bench_min_count, n_buckets=32_771)
    log(
        f"      L1={stats_p['l1_frequent_items']}개 -> 전체 쌍 {stats_p['naive_c2_pairs']:,} vs "
        f"PCY 비트맵 후 C2={stats_p['c2_candidates']:,} "
        f"(절감 {stats_p['c2_reduction']:.1%}), L2={stats_p['l2_frequent_pairs']:,}쌍"
    )

    log("[3/4] PCY k=2 후보 수집 및 본페로니(Bonferroni) 유의성 검증 ...")
    candidate_itemsets: set[tuple[int, ...]] = set()
    heavy_prop_baskets = [b for b, f in zip(encoded_baskets, flags_prop) if f]
    heavy_cas_baskets = [b for b, f in zip(encoded_baskets, flags_cas) if f]

    freq_gp, _ = pcy(heavy_prop_baskets, max(15, int(n_heavy_prop * 0.005)))
    freq_gc, _ = pcy(heavy_cas_baskets, max(15, int(n_heavy_cas * 0.005)))
    candidate_itemsets.update(s for s in freq_gp if len(s) == 2)
    candidate_itemsets.update(s for s in freq_gc if len(s) == 2)

    for usage in TARGET_USAGES:
        usage_item = f"장소중:{usage}"
        if usage_item not in idx_map:
            continue
        u_idx = idx_map[usage_item]
        sub_prop = [b for b, f in zip(encoded_baskets, flags_prop) if f and u_idx in b]
        sub_cas = [b for b, f in zip(encoded_baskets, flags_cas) if f and u_idx in b]
        if len(sub_prop) >= 10:
            fp_u, _ = pcy(sub_prop, max(5, int(len(sub_prop) * 0.03)))
            candidate_itemsets.update(s for s in fp_u if len(s) == 2 and u_idx in s)
        if len(sub_cas) >= 10:
            fc_u, _ = pcy(sub_cas, max(5, int(len(sub_cas) * 0.03)))
            candidate_itemsets.update(s for s in fc_u if len(s) == 2 and u_idx in s)

    valid_cands = {
        s
        for s in candidate_itemsets
        if is_valid_composite_rule(tuple(vocab[i] for i in s))
    }
    m_candidates = len(valid_cands)
    bonferroni_alpha = alpha / m_candidates if m_candidates else alpha
    bonferroni_strict_2target = alpha / (m_candidates * 2) if m_candidates else alpha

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

    n_rest_prop = n_building - n_heavy_prop
    n_rest_cas = n_building - n_heavy_cas

    raw_lift_passed = 0
    bonferroni_passed_pool = 0
    bonferroni_strict_passed_pool = 0
    scored_rules: list[dict[str, Any]] = []
    rejected_pool: list[dict[str, Any]] = []

    for comb in valid_cands:
        tot = total_cnt[comb]
        cp = prop_cnt[comb]
        cc = cas_cnt[comb]
        if tot < 15 or max(cp, cc) < 5:
            continue

        sup_p = cp / n_heavy_prop
        sup_rp = (tot - cp + 0.5) / n_rest_prop
        ratio_prop = sup_p / sup_rp

        sup_c = cc / n_heavy_cas
        sup_rc = (tot - cc + 0.5) / n_rest_cas
        ratio_cas = sup_c / sup_rc

        max_ratio = max(ratio_prop, ratio_cas)
        # 향상도(Lift) = 신뢰도 / 기본 비율 = P(대형피해 | 조건 쌍) / P(대형피해).
        # ratio_*는 (대형피해 화재 안 비율) / (나머지 화재 안 비율)로 향상도와 다른 값이다.
        # 후보 선별(1.15 이상)은 기존대로 ratio로 하고, 화면 표시와 점수는 향상도를 쓴다.
        lift_prop = (cp / tot) / (n_heavy_prop / n_building)
        lift_cas = (cc / tot) / (n_heavy_cas / n_building)
        if max_ratio < 1.15:
            continue

        raw_lift_passed += 1
        p_prop = fisher_one_sided_greater(cp, tot, n_heavy_prop, n_building) if ratio_prop > 1.0 else 1.0
        p_cas = fisher_one_sided_greater(cc, tot, n_heavy_cas, n_building) if ratio_cas > 1.0 else 1.0
        p_min = min(p_prop, p_cas)

        items = [vocab[i] for i in comb]
        primary_target = "대형 재산피해" if ratio_prop >= ratio_cas else "인명피해"

        if p_min < bonferroni_strict_2target:
            bonferroni_strict_passed_pool += 1

        if p_min >= bonferroni_alpha:
            rejected_pool.append(
                {
                    "items": items,
                    "total_fires": tot,
                    "count_prop": cp,
                    "ratio_prop": round(ratio_prop, 2),
                    "count_cas": cc,
                    "ratio_cas": round(ratio_cas, 2),
                    "max_ratio": round(max_ratio, 2),
                    "primary_target": primary_target,
                    "p_value": p_min,
                    "p_display": format_p_value(p_min),
                    "reject_reason": _build_reject_reason(tot, p_min, bonferroni_alpha),
                }
            )
            continue

        bonferroni_passed_pool += 1

        top_cause_str = "미상"
        if comb in cause_cnt and cause_cnt[comb]:
            cname, cnum = cause_cnt[comb].most_common(1)[0]
            top_cause_str = f"{cname} ({round(cnum / tot * 100)}%)"

        top_spread_str = "미상"
        if comb in spread_cnt and spread_cnt[comb]:
            sname, snum = spread_cnt[comb].most_common(1)[0]
            top_spread_str = f"{sname} ({round(snum / tot * 100)}%)"

        audit_label = "본페로니 검증 핵심 패턴" if max_ratio >= 2.0 else "본페로니 검증 주의 패턴"
        checklist = build_checklist(items, top_cause_str, top_spread_str, primary_target)

        scored_rules.append(
            {
                "items": items,
                "k": len(items),
                "total_fires": tot,
                "count_prop": cp,
                "sup_prop": round(sup_p, 4),
                "ratio_prop": round(ratio_prop, 2),
                "count_cas": cc,
                "sup_cas": round(sup_c, 4),
                "ratio_cas": round(ratio_cas, 2),
                "max_ratio": round(max_ratio, 2),
                "lift_prop": round(lift_prop, 2),
                "lift_cas": round(lift_cas, 2),
                "max_lift": round(max(lift_prop, lift_cas), 2),
                "primary_target": primary_target,
                "top_cause": top_cause_str,
                "top_spread": top_spread_str,
                "audit_label": audit_label,
                "checklist": checklist,
                "p_prop": p_prop,
                "p_cas": p_cas,
                "p_value": p_min,
                "p_display": format_p_value(p_min),
                "bonferroni_pass": True,
            }
        )

    # 용도별 균형 확보 + 전체 상위 고위험 규칙 병합 (중복 제거)
    selected_map: dict[tuple[str, ...], dict[str, Any]] = {}
    for usage in TARGET_USAGES:
        u_tag = f"장소중:{usage}"
        u_rules = [r for r in scored_rules if u_tag in r["items"]]
        u_prop = sorted(u_rules, key=lambda r: (-r["ratio_prop"], -r["count_prop"]))[:16]
        u_cas = sorted(u_rules, key=lambda r: (-r["ratio_cas"], -r["count_cas"]))[:12]
        for r in u_prop + u_cas:
            selected_map[tuple(r["items"])] = r

    global_top = sorted(scored_rules, key=lambda r: (-r["max_ratio"], -r["total_fires"]))[:80]
    for r in global_top:
        selected_map[tuple(r["items"])] = r

    final_rules = sorted(
        selected_map.values(),
        key=lambda r: (-r["max_ratio"], -max(r["count_prop"], r["count_cas"])),
    )

    info = {
        "n_building": n_building,
        "n_heavy_prop": n_heavy_prop,
        "n_heavy_cas": n_heavy_cas,
        "vocab_size": len(vocab),
        "bench_min_count": bench_min_count,
        "stats_p": stats_p,
        "m_candidates": m_candidates,
        "bonferroni_alpha": bonferroni_alpha,
        "bonferroni_strict_2target": bonferroni_strict_2target,
        "raw_lift_passed": raw_lift_passed,
        "bonferroni_passed_pool": bonferroni_passed_pool,
        "bonferroni_strict_passed_pool": bonferroni_strict_passed_pool,
        "rejected_pool": rejected_pool,
    }
    return final_rules, info


def mine_bonferroni_rules(alpha: float = 0.05) -> None:
    """PCY (k=2) 후보 쌍을 추출한 뒤 본페로니 보정 피셔 정확검정으로 검증된 규칙만 저장한다."""
    nfds_path = resolve_nfds_path()
    print(f"[1/4] 소방청 데이터 로딩 중: {nfds_path}")
    all_props, building_records = load_building_records(nfds_path)
    n_total_fires = len(all_props)
    p95_prop = p95_threshold([p for _, p in all_props])
    print(f"      전체 화재 {n_total_fires:,}건")
    final_rules, info = derive_bonferroni_rules(building_records, p95_prop, alpha)
    n_building = info["n_building"]
    n_heavy_prop = info["n_heavy_prop"]
    n_heavy_cas = info["n_heavy_cas"]
    bench_min_count = info["bench_min_count"]
    stats_p = info["stats_p"]
    m_candidates = info["m_candidates"]
    bonferroni_alpha = info["bonferroni_alpha"]
    bonferroni_strict_2target = info["bonferroni_strict_2target"]
    raw_lift_passed = info["raw_lift_passed"]
    bonferroni_passed_pool = info["bonferroni_passed_pool"]
    bonferroni_strict_passed_pool = info["bonferroni_strict_passed_pool"]
    rejected_pool = info["rejected_pool"]
    vocab_size = info["vocab_size"]

    # 기존 무검정 규칙(jochiwon_pcy_rules.json) 중 본페로니에서 탈락한 규칙 집계 (읽기 전용 비교)
    prev_selected_count = 0
    rejected_from_unfiltered: list[dict[str, Any]] = []
    if UNFILTERED_RULES_PATH.exists():
        prev_data = json.loads(UNFILTERED_RULES_PATH.read_text(encoding="utf-8"))
        prev_rules = prev_data.get("rules", [])
        prev_selected_count = len(prev_rules)
        rejected_lookup = {tuple(r["items"]): r for r in rejected_pool}
        for pr in prev_rules:
            key = tuple(pr.get("items", []))
            if key in rejected_lookup:
                rejected_from_unfiltered.append(rejected_lookup[key])
        rejected_from_unfiltered.sort(key=lambda r: (-r["max_ratio"], -r["p_value"]))
    elif RULES_BONF_OUT.exists():
        # 1217 폴더에는 기존 무검정 규칙 파일이 없다. 다시 돌려도 지난 비교 결과(137개 중 14개 기각)를 지우지 않게 이어 쓴다.
        old_bonf = json.loads(RULES_BONF_OUT.read_text(encoding="utf-8")).get("metadata", {}).get("bonferroni", {})
        prev_selected_count = int(old_bonf.get("prev_selected_count", 0))
        rejected_from_unfiltered = list(old_bonf.get("rejected_from_unfiltered_rules", []))

    print(
        f"      유효 후보 M={m_candidates}쌍 | Lift>=1.15={raw_lift_passed}쌍 -> "
        f"본페로니(p<{bonferroni_alpha:.6f}) 통과={bonferroni_passed_pool}쌍 "
        f"(기각={len(rejected_pool)}쌍) | 기존 선택분 중 기각={len(rejected_from_unfiltered)}/{prev_selected_count}개"
    )

    output = {
        "metadata": {
            "algorithm": "PCY + Bonferroni",
            "max_k": 2,
            "source_dataset": nfds_path.name,
            "n_total_fires": n_total_fires,
            "n_building_fires": n_building,
            "p95_property_damage_krw": round(p95_prop),
            "n_heavy_property": n_heavy_prop,
            "n_casualty": n_heavy_cas,
            "vocab_size": vocab_size,
            "lift_note": "lift_* = P(피해|조건 쌍) / P(피해) (향상도). ratio_* = (피해 화재 안 비율) / (나머지 화재 안 비율), 후보 선별(1.15 이상)에만 사용.",
            "benchmark": {
                "min_support": 0.01,
                "min_count": bench_min_count,
                "n_buckets": stats_p["n_buckets"],
                "naive_c2_pairs": stats_p["naive_c2_pairs"],
                "c2_reduction": stats_p["c2_reduction"],
                "pcy": stats_p,
            },
            "bonferroni": {
                "method": "One-sided exact Fisher/hypergeometric test with Bonferroni correction",
                "alpha": alpha,
                "m_candidates": m_candidates,
                "bonferroni_alpha": bonferroni_alpha,
                "bonferroni_strict_2target": bonferroni_strict_2target,
                "raw_lift_passed": raw_lift_passed,
                "bonferroni_passed_pool": bonferroni_passed_pool,
                "bonferroni_strict_passed_pool": bonferroni_strict_passed_pool,
                "bonferroni_rejected_pool": len(rejected_pool),
                "prev_selected_count": prev_selected_count,
                "prev_selected_rejected_count": len(rejected_from_unfiltered),
                "rejected_from_unfiltered_rules": rejected_from_unfiltered[:14],
            },
            "rule_count": len(final_rules),
        },
        "rules": final_rules,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RULES_BONF_OUT.write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"[4/4] 저장 완료: {RULES_BONF_OUT} (최종 본페로니 검증 규칙 {len(final_rules)}개)")


if __name__ == "__main__":
    mine_bonferroni_rules()
