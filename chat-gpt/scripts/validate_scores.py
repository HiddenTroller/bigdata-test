"""2020–23 학습, 2024–25 시험. 이미 발생한 화재의 조건부 피해 순위만 검증한다."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.evaluation import groups, paired_top_interval, retention
from scripts.decision_tree import casualty_basket, fit_tree, predict  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import (  # noqa: E402
    DATA_DIR,
    derive_bonferroni_rules,
    load_building_records,
    p95_threshold,
)
from scripts.mine_pcy_rules import resolve_nfds_path  # noqa: E402

TRAIN_YEARS = (2020, 2021, 2022, 2023)
TEST_YEARS = (2024, 2025)
# 섞는 비율을 고를 때: 2020-2022로 규칙 → 2023으로 채점
TUNE_TRAIN_YEARS = (2020, 2021, 2022)
TUNE_VALID_YEARS = (2023,)

REPORT_OUT = DATA_DIR / "validation_report.json"
DOC_OUT = ROOT_DIR / "docs" / "validation.md"

# app_lsh.js와 같은 상수
PCY_LOG_COEF_LIFT = 23.0  # 향상도 기준 (현재)
# vworld_service.compute_static_score의 구조 가연성 점수 (목조 10 · 샌드위치패널 9 · 철골 5 · 벽돌 3 · RC 1, 그 밖 3)
STRUCT_POINTS = {
    "구조(기둥벽):목조": 10,
    "구조(기둥벽):샌드위치패널조": 9,
    "구조(기둥벽):철골조": 5,
    "구조(기둥벽):벽돌조": 3,
    "구조(기둥벽):철근콘크리트조": 1,
}
STRUCT_DEFAULT = 3
WEIGHT_GRID = [round(i / 10, 1) for i in range(11)]
CURRENT_WEIGHT = 0.6  # 지도의 PCY 60 : 물리·공간 40


# ───────────────────── 평가 지표 ─────────────────────
def roc_auc(scores: list[float], labels: list[bool]) -> float:
    """Mann-Whitney 순위합 AUC. 동점은 평균 순위."""
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    n_pos = sum(labels)
    n_neg = len(labels) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    rank_sum = sum(r for r, y in zip(ranks, labels) if y)
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def auc_ci95(auc: float, n_pos: int, n_neg: int) -> tuple[float, float]:
    """Hanley-McNeil(1982) 근사 95% 구간."""
    q1 = auc / (2 - auc)
    q2 = 2 * auc * auc / (1 + auc)
    var = (auc * (1 - auc) + (n_pos - 1) * (q1 - auc * auc) + (n_neg - 1) * (q2 - auc * auc)) / (n_pos * n_neg)
    se = math.sqrt(max(var, 0.0))
    return auc - 1.96 * se, auc + 1.96 * se


def top_share_hit_rate(scores: list[float], labels: list[bool], share: float = 0.10) -> float:
    """점수 상위 share 화재 중 실제 피해 비율. 경계의 동점 묶음은 비율만큼 나눠 센다."""
    n_take = len(scores) * share
    pairs = sorted(zip(scores, labels), key=lambda t: -t[0])
    taken = hits = 0.0
    i = 0
    while i < len(pairs) and taken < n_take:
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        group = pairs[i : j + 1]
        g_hits = sum(1 for _, y in group if y)
        room = n_take - taken
        if len(group) <= room:
            taken += len(group)
            hits += g_hits
        else:
            hits += g_hits * room / len(group)
            taken = n_take
        i = j + 1
    return hits / n_take if n_take else 0.0


def summarize(scores: list[float], labels: list[bool]) -> dict[str, Any]:
    n_pos = sum(labels)
    base = n_pos / len(labels)
    auc = roc_auc(scores, labels)
    lo, hi = auc_ci95(auc, n_pos, len(labels) - n_pos)
    hit10 = top_share_hit_rate(scores, labels, 0.10)
    return {
        "auc": round(auc, 4),
        "auc_ci95": [round(lo, 4), round(hi, 4)],
        "top10_hit_rate": round(hit10, 4),
        "top10_vs_base": round(hit10 / base, 2) if base else 0.0,
        "distinct_scores": len(set(scores)),
    }


# ───────────────────── 점수 (지도와 같은 공식) ─────────────────────
def pcy_points(basket: set[str], rules: list[dict[str, Any]], key: str, coef: float) -> float:
    """app_lsh.js evaluateBuilding의 PCY 부분: log2(최고 규칙) × 계수 + 규칙 2개 +3 / 3개 이상 +6, 0-60점."""
    target = key.split("_")[-1]
    matched = [r for r in rules if r["pass_" + target] and all(it in basket for it in r["items"])]
    if not matched:
        return 0.0
    top = max(r[key] for r in matched)
    if top <= 1.0:
        return 0.0
    boost = 6 if len(matched) >= 3 else 3 if len(matched) == 2 else 0
    return float(max(0, min(60, math.floor(math.log2(top) * coef + boost + .5))))


def struct_points(basket: set[str]) -> float:
    for item, pts in STRUCT_POINTS.items():
        if item in basket:
            return float(pts)
    return float(STRUCT_DEFAULT)


def weather_delta(hum: float | None, wind: float | None, basket: set[str]) -> float:
    """app_lsh.js computeWeatherDelta (인접 동수는 화재 기록에 없어 가연성 구조 가중만 반영)."""
    delta = 0.0
    if hum is not None and hum > 0:
        if hum < 45:
            delta += (45 - hum) * 0.14
        elif hum > 65:
            delta -= (hum - 65) * 0.12
    if wind is not None and wind > 4:
        delta += (wind - 4) * 0.75
    if delta > 0 and ("구조(기둥벽):목조" in basket or "구조(기둥벽):샌드위치패널조" in basket):
        delta *= 1.15
    return float(math.floor(delta + .5))


def single_item_lifts(records: list[dict[str, Any]], flags: list[bool]) -> dict[str, float]:
    base = sum(flags) / len(flags)
    tot: dict[str, int] = {}
    pos: dict[str, int] = {}
    for r, f in zip(records, flags):
        for it in r["basket"]:
            tot[it] = tot.get(it, 0) + 1
            if f:
                pos[it] = pos.get(it, 0) + 1
    return {it: (pos.get(it, 0) / n) / base for it, n in tot.items() if n >= 15}


def train_tree(baskets: list[set[str]], labels: list[bool], depth: int) -> tuple[Any, list[str]]:
    vocab = sorted({i for b in baskets for i in b})
    index = {item: k for k, item in enumerate(vocab)}
    feature_bits = [0] * len(vocab)
    label_bits = 0
    for row_i, (b, y) in enumerate(zip(baskets, labels)):
        bit = 1 << row_i
        for item in b:
            feature_bits[index[item]] |= bit
        if y:
            label_bits |= bit
    tree = fit_tree(feature_bits, label_bits, (1 << len(baskets)) - 1, max_depth=depth)
    return tree, vocab


def zscale(xs: list[float], upper: float) -> list[float]:
    return [x / upper for x in xs]


# ───────────────────── 실행 ─────────────────────
def split(records: list[dict[str, Any]], years: tuple[int, ...]) -> list[dict[str, Any]]:
    return [r for r in records if r["year"] in years]


def main() -> None:
    nfds_path = resolve_nfds_path()
    print(f"[1/5] 소방청 데이터 로딩: {nfds_path.name}")
    all_props, records = load_building_records(nfds_path)

    def p95_for(years: tuple[int, ...]) -> float:
        return p95_threshold([p for y, p in all_props if y in years])

    # ── 섞는 비율 고르기 (2020-2022 → 2023) ──
    print("[2/5] 섞는 비율 고르기: 2020-2022 규칙 → 2023 화재")
    tune_train, tune_valid = split(records, TUNE_TRAIN_YEARS), split(records, TUNE_VALID_YEARS)
    p95_tune = p95_for(TUNE_TRAIN_YEARS)
    tune_rules, _ = derive_bonferroni_rules(tune_train, p95_tune, verbose=False)
    y_tune = [r["prop"] >= p95_tune for r in tune_valid]
    pcy_tune = zscale([pcy_points(r["basket"], tune_rules, "lift_prop", PCY_LOG_COEF_LIFT) for r in tune_valid], 60)
    st_tune = zscale([struct_points(r["basket"]) for r in tune_valid], 10)
    tune_curve = {w: roc_auc([w * a + (1 - w) * b for a, b in zip(pcy_tune, st_tune)], y_tune) for w in WEIGHT_GRID}
    best_w = max(WEIGHT_GRID, key=lambda w: (round(tune_curve[w], 4), w))
    print("      " + " ".join(f"w={w}:{tune_curve[w]:.3f}" for w in WEIGHT_GRID) + f" → 고른 w={best_w}")

    # ── 본 검증 (2020-2023 → 2024-2025) ──
    print("[3/5] 2020-2023 화재로 규칙 다시 만들기")
    train, test = split(records, TRAIN_YEARS), split(records, TEST_YEARS)
    p95 = p95_for(TRAIN_YEARS)
    rules, info = derive_bonferroni_rules(train, p95, verbose=False)
    print(f"      학습 {len(train):,}건 / 시험 {len(test):,}건, 대형 재산피해 기준 {p95:,.0f}천원, 규칙 {len(rules)}개")

    labels = {
        "property": [r["prop"] >= p95 for r in test],
        "casualty": [r["cas"] > 0 for r in test],
    }
    train_labels = {
        "property": [r["prop"] >= p95 for r in train],
        "casualty": [r["cas"] > 0 for r in train],
    }

    print("[4/5] 시험 기간 점수 계산")
    struct = [struct_points(r["basket"]) for r in test]
    night = [1.0 if "시간대:심야(00-06)" in r["basket"] else 0.0 for r in test]
    wdelta = [weather_delta(r.get("hum"), r.get("wind"), r["basket"]) for r in test]


    scores: dict[str, dict[str, Any]] = {}
    for key in ("property", "casualty"):
        y = labels[key]
        singles = single_item_lifts(train, train_labels[key])
        single_best = [max((singles.get(it, 1.0) for it in r["basket"]), default=1.0) for r in test]
        lift_key = "lift_prop" if key == "property" else "lift_cas"
        pcy_target = [pcy_points(r["basket"], rules, lift_key, PCY_LOG_COEF_LIFT) for r in test]

        pcy_scaled, st_scaled = zscale(pcy_target, 60), zscale(struct, 10)
        if key == "property":
            comparison = paired_top_interval(pcy_target, single_best, y)
            coverage = sum(v > 0 for v in pcy_target) / len(test)
        if key == "casualty":
            tr_b, te_b, depth = [casualty_basket(r) for r in train], [casualty_basket(r) for r in test], 6
        else:
            tr_b, te_b, depth = [r["basket"] for r in train], [r["basket"] for r in test], 4
        tree, vocab = train_tree(tr_b, train_labels[key], depth)
        tree_scores = [predict(tree, b, vocab) for b in te_b]

        candidates: list[tuple[str, str, list[float]]] = [
            ("pcy_target_only", "PCY 점수 (이 피해 종류의 향상도만)", pcy_target),
            ("pcy_plus_weather", "PCY 점수 + 기상 보정", [a + b for a, b in zip(pcy_target, wdelta)]),
            ("mix_current", f"PCY {int(CURRENT_WEIGHT * 100)} : 구조 {int(round((1 - CURRENT_WEIGHT) * 100))}",
             [CURRENT_WEIGHT * a + (1 - CURRENT_WEIGHT) * b for a, b in zip(pcy_scaled, st_scaled)]),
            ("mix_tuned", f"PCY {int(best_w * 100)} : 구조 {int(round((1 - best_w) * 100))} (2023으로 고른 비율)",
             [best_w * a + (1 - best_w) * b for a, b in zip(pcy_scaled, st_scaled)]),
            ("baseline_struct", "단순 기준: 구조 가연성 점수만", struct),
            ("baseline_night", "단순 기준: 심야(00-06) 화재냐", night),
            ("baseline_single_item", "단순 기준: 단일 품목 최고 향상도 (쌍 없이)", single_best),
            ("tree", f"결정 트리 (깊이 {depth}{', 연면적 포함' if key == 'casualty' else ''})", tree_scores),
        ]
        scores[key] = {
            "name": "대형 재산피해" if key == "property" else "인명피해",
            "n_test_positive": sum(y),
            "base_rate_test": round(sum(y) / len(y), 4),
            "groups": groups(test, y, pcy_target if key == "property" else tree_scores, summarize),
            "methods": {cid: {"label": label, **summarize(vals, y)} for cid, label, vals in candidates},
        }
        if key == "casualty":
            # The UI displays rounded lift and rescales it to 0–100.
            base = sum(train_labels[key]) / len(train)
            displayed = [min(100, math.floor(round(v / base, 2) / 3 * 100 + .5)) for v in tree_scores]
            scores[key]["methods"]["display"] = dict(label="인명 표시 점수 (3배에서 상한)", **summarize(displayed, y))
        print(f"      [{scores[key]['name']}] 기본 비율 {sum(y) / len(y):.1%}")
        for cid, label, _ in candidates:
            m = scores[key]["methods"][cid]
            print(f"        {label:<40} AUC {m['auc']:.3f} ({m['auc_ci95'][0]:.3f}-{m['auc_ci95'][1]:.3f})  상위10% {m['top10_hit_rate']:.1%}")

    print("[5/5] 저장")
    report = {
        "method": "시간 분할 검증: 2020-2023 화재로 규칙·트리를 만들고 2024-2025 건축물 화재에서 대형 피해를 맞히는지 측정",
        "train_years": list(TRAIN_YEARS),
        "test_years": list(TEST_YEARS),
        "n_train": len(train),
        "n_test": len(test),
        "p95_property_damage_thousand_krw_train": round(p95),
        "rule_count_train": len(rules),
        "pcy_matched_share_test": round(coverage, 4),
        "candidate_count": info["m_candidates"],
        "top10_prop_minus_single": comparison,
        "weight_tuning": {
            "train_years": list(TUNE_TRAIN_YEARS),
            "valid_years": list(TUNE_VALID_YEARS),
            "auc_by_pcy_weight": {str(w): round(a, 4) for w, a in tune_curve.items()},
            "chosen_pcy_weight": best_w,
        },
        "not_validated": "지도 물리·공간 40점 중 노후도·20m 인접 밀집도·입점 화기 업소(30점)는 화재 기록에 값이 없어 검증하지 못함",
        "metrics_note": "AUC 0.5는 무작위, 1.0은 완벽. 구간은 Hanley-McNeil 95%. 상위 10% 적중률은 점수 상위 10% 화재 중 실제 피해 비율",
        "targets": scores,
    }
    stability = {str(year): retention(info["candidates"], split(test, (year,)), p95) for year in TEST_YEARS}
    stability["combined"] = retention(info["candidates"], test, p95)
    (DATA_DIR / "holdout.json").write_text(json.dumps(dict(train_candidates=info["candidates"], results=stability),
                                                       ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    report["retention"] = {k: {target: {x: y for x, y in v.items() if x != "rules"}
                                       for target, v in t.items()} for k, t in stability.items()}
    REPORT_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    DOC_OUT.parent.mkdir(parents=True, exist_ok=True)
    DOC_OUT.write_text(render_markdown(report), encoding="utf-8")
    print(f"      {REPORT_OUT.relative_to(ROOT_DIR)}, {DOC_OUT.relative_to(ROOT_DIR)}")


def render_markdown(rep: dict[str, Any]) -> str:
    lines = [
        "# 점수 검증 (시간 분할)",
        "",
        "> `python scripts/validate_scores.py`가 만든 문서입니다. 숫자를 손으로 고치지 말고 스크립트를 다시 돌리세요.",
        "",
        f"- 학습: {rep['train_years'][0]}-{rep['train_years'][-1]}년 건축물 화재 {rep['n_train']:,}건으로 PCY + 본페로니 규칙 {rep['rule_count_train']}개를 다시 만듦",
        f"- 시험: {rep['test_years'][0]}-{rep['test_years'][-1]}년 건축물 화재 {rep['n_test']:,}건 (학습에 안 쓴 미래 화재)",
        f"- 대형 재산피해 기준: 학습 기간 전체 화재의 95백분위수 {rep['p95_property_damage_thousand_krw_train']:,}천원 이상",
        f"- 시험 화재 중 재산 규칙이 하나라도 걸린 비율: {rep['pcy_matched_share_test']:.1%}",
        "- AUC: 0.5는 동전 던지기, 1.0은 완벽. 괄호는 95% 구간. 상위 10% 적중률: 점수 상위 10% 화재 중 실제로 피해가 난 비율",
        "",
    ]
    for key, t in rep["targets"].items():
        lines += [
            f"## {t['name']} (시험 기본 비율 {t['base_rate_test']:.1%}, {t['n_test_positive']:,}건)",
            "",
            "| 점수 | AUC (95% 구간) | 상위 10% 적중률 | 평균 대비 | 점수 종류 수 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for m in t["methods"].values():
            lo, hi = m["auc_ci95"]
            lines.append(
                f"| {m['label']} | {m['auc']:.3f} ({lo:.3f}-{hi:.3f}) | {m['top10_hit_rate']:.1%} | {m['top10_vs_base']:.2f}배 | {m['distinct_scores']} |"
            )
        lines.append("")
    d = rep["top10_prop_minus_single"]
    lines.extend(["## 상위 10% 재산피해율 차이", "",
                  f"PCY − 단일 품목 {d['difference']*100:+.2f}%p. 동일 사건 대응 부트스트랩 {d['repeats']}회 95% 구간 {d['ci95'][0]*100:+.2f} ~ {d['ci95'][1]*100:+.2f}%p.",
                  "동점은 비례 배분한다. 사건 단위 재표집으로 지역·시간 군집 상관은 반영하지 않는다.", "",
                  "## 학습 규칙의 시험 Lift ≥ 1.15 유지 건수", "",
                  f"학습 후보 {rep['candidate_count']}쌍. 시험 미출현은 미유지로 센다. 미래 유의성 재검정과 구분한다.", ""])
    for period, r in rep["retention"].items():
        label = "두 해 합산" if period == "combined" else period
        lines.append(f"- {label} 재산 {r['prop']['maintained']}/{r['prop']['total']}, 인명 {r['cas']['maintained']}/{r['cas']['total']}")
    lines.extend(["", "연도·시도·용도별 결과는 [검증 JSON](../data/validation_report.json)의 groups에 있다. 300건 이상이고 양성·음성 각각 10건 이상인 집단만 싣는다. 재산 PCY와 인명 CART 기준이다.", ""])
    wt = rep["weight_tuning"]
    lines += [
        "## PCY : 구조 섞는 비율",
        "",
        f"{wt['train_years'][0]}-{wt['train_years'][-1]}년으로 규칙을 만들고 {wt['valid_years'][0]}년 화재로 대형 재산피해 AUC를 잰 결과입니다 (시험 기간은 쓰지 않음).",
        "",
        "| PCY 비중 | " + " | ".join(wt["auc_by_pcy_weight"].keys()) + " |",
        "| --- | " + " | ".join("---" for _ in wt["auc_by_pcy_weight"]) + " |",
        "| AUC | " + " | ".join(f"{v:.3f}" for v in wt["auc_by_pcy_weight"].values()) + " |",
        "",
        f"고른 비율: PCY {wt['chosen_pcy_weight']}. PCY는 60, 구조는 10으로 나눴습니다. 재산 기준으로 고른 비중이며 인명 표의 혼합은 참고용입니다.",
        "",
        "## 검증하지 못한 것",
        "",
        f"- {rep['not_validated']}.",
        "- 피해 순위 평가입니다. 발생 확률, 공식 안전 등급 또는 전체 100점의 보정 성능을 평가하지 않았습니다.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
