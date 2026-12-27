"""설정값을 바꾸면 결과가 얼마나 달라지나 (민감도 분석).

2020-2023년에서 한 해씩 빼고 만든 뒤 뺀 해를 채점한 값의 평균이다. 시험 기간(2024-2025년)은 쓰지 않는다.
따라서 여기 나온 가장 좋은 값을 골라 시험 성능을 올리는 일은 없다. 확산은 번진 범위가 적힌 2021-2023년만 채점한다.

1. 연구팀의 예전 배점: PCY와 구조의 비중, 로그 계수 23, 겹침 가산 3점, 상한 60점
2. 지금 방식:         최소 지지도, 유의수준, 보정 여부
3. 피해 기준:         상위 5%를 10%·1%로 바꿨을 때 순위와 등급이 얼마나 유지되나
4. 물리 배점 30점:    화재 기록에 없는 노후도·밀집도·업소 점수가 등급을 얼마나 흔들 수 있나
5. 조건:              시도를 넣거나, 습도·풍속을 빼거나, 시간·날씨를 모두 빼거나, 소방대 도착 시간을 빼거나, 연면적을 공식 통계의 구간 대신 사분위수로 나눴을 때

실행: python scripts/sensitivity.py   →  data/sensitivity.json   (약 5분)
"""

from __future__ import annotations

import os
import sys
from bisect import bisect_right
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import baselines, fire_data, metrics, scoring  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, TRAIN_YEARS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, MIN_SUPPORT, derive_rules, passed_rules  # noqa: E402

SENSITIVITY_NAME = "sensitivity.json"
PCY_WEIGHTS = (0.0, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0)
LOG_COEFS = (10.0, 15.0, 23.0, 30.0, 40.0)
BONUSES = (0.0, 3.0, 6.0)
CAPS = (40.0, 60.0, 80.0, 1000.0)
SUPPORTS = (0.005, 0.01, 0.02, 0.05)
ALPHAS = (0.01, 0.05, 0.10)
SHARES = (0.10, 0.05, 0.01)
OLD_CUTS = (30, 45, 60, 75)  # 예전 등급 경계 (E/D/C/B/A)
LEFT_OUT = {"습도·풍속을 뺌": {"습도", "풍속"}, "시간·날씨를 모두 뺌": fire_data.ENV_DIMENSIONS, "소방대 도착을 뺌": {"동네"}}
CONDITIONS = ("시도를 더함", *LEFT_OUT, "연면적을 사분위수로 나눔")


def changed(fires: list[dict[str, Any]], train: list[dict[str, Any]], how: str) -> list[dict[str, Any]]:
    """조건을 바꾼 화재 목록. 사분위수는 배우는 해(train)에서만 구한다."""
    if how == "시도를 더함":
        return [{**f, "basket": f["basket"] | {"시도:" + f["sido"]}} if f["sido"] else f for f in fires]
    if how == "연면적을 사분위수로 나눔":
        areas = sorted(f["area"] for f in train if f["area"])
        edges = [areas[len(areas) * k // 4] for k in (1, 2, 3)]
        return [{**f, "basket": frozenset(i for i in f["basket"] if not i.startswith("연면적:")) | ({f"연면적:Q{bisect_right(edges, f['area']) + 1}"} if f["area"] else set())} for f in fires]
    return [{**f, "basket": frozenset(i for i in f["basket"] if fire_data.dimension(i) not in LEFT_OUT[how])} for f in fires]


def auc(scores: list[float], y: list[bool]) -> float:
    return metrics.roc_auc(metrics.groups(scores, y))


def with_alpha(tests: list[dict[str, Any]], target: str, limit: float, stratified: bool = True) -> list[dict[str, Any]]:
    return [r for r in tests if r[f"lift_{target}"] > 1 and r[f"p_{target}"] < limit and (not stratified or r[f"p_same_{target}"] < limit)]


def one_year(held_out: int) -> dict[str, Any]:
    fires = fire_data.load_building_fires()[1]
    train = fire_data.by_years(fires, [y for y in TRAIN_YEARS if y != held_out])
    valid = fire_data.by_years(fires, [held_out])
    limits = fire_data.damage_limits(train)
    chosen = fire_data.load_json("validation_report.json")["selection"]["c"]
    by_support = {s: derive_rules(train, limits, min_support=s) for s in SUPPORTS}
    variants = {how: (changed(train, train, how), changed(valid, train, how)) for how in CONDITIONS}
    variant_rules = {how: derive_rules(a, limits) for how, (a, _) in variants.items() if how != "시도를 더함"}
    tests, info = by_support[MIN_SUPPORT]
    out: dict[str, Any] = {}
    everyone, every_valid = train, valid
    for t in TARGETS:
        train, valid = fire_data.labelled(everyone, t), fire_data.labelled(every_valid, t)
        if not valid:
            continue
        y_train, y = fire_data.labels(train, t, limits), fire_data.labels(valid, t, limits)
        c = chosen[t]["chosen"]

        def fitted(rules: list[dict[str, Any]], frequent: list[str], flags: list[bool] = y_train, train: list[dict[str, Any]] = train) -> scoring.Model:
            model, _ = scoring.fit_model(train, flags, frequent, rules, c)
            scoring.attach_cuts(model, everyone)
            return model

        base = fitted(passed_rules(tests, t), info["frequent_items"])
        linear = [base.linear(f["basket"]) for f in valid]
        grades = [base.grade(f["basket"]) for f in valid]
        r: dict[str, Any] = {"now": auc(linear, y)}

        # 1. 예전 배점
        table = baselines.RuleTable(passed_rules(tests, t), t)
        wall = [baselines.old_structure_points(f["basket"]) for f in valid]

        def old(coef: float = baselines.OLD_LOG_COEF, bonus: float = 3.0, cap: float = baselines.OLD_CAP) -> list[float]:
            return [table.old_points(f["basket"], coef, bonus, cap) for f in valid]

        points = old()
        r["weight"] = {w: auc([w * p / 60 + (1 - w) * s / 10 for p, s in zip(points, wall)], y) for w in PCY_WEIGHTS}
        r["coef"] = {k: auc(old(coef=k), y) for k in LOG_COEFS}
        r["bonus"] = {k: auc(old(bonus=k), y) for k in BONUSES}
        r["cap"] = {k: auc(old(cap=k), y) for k in CAPS}

        # 2. 지금 방식
        r["support"], r["support_rules"] = {}, {}
        for s, (tests_s, info_s) in by_support.items():
            rules = passed_rules(tests_s, t)
            model = base if s == MIN_SUPPORT else fitted(rules, info_s["frequent_items"])
            r["support"][s], r["support_rules"][s] = auc([model.linear(f["basket"]) for f in valid], y), len(rules)
        r["alpha"], r["alpha_rules"] = {}, {}
        levels = {**{f"본페로니 {a:g}": (a / info["n_tests"], True) for a in ALPHAS}, "층화 검정 없이": (ALPHA / info["n_tests"], False), "보정 없음 0.05": (ALPHA, True), "검정 없음": (2.0, False)}
        for name, (limit, stratified) in levels.items():
            rules = with_alpha(tests, t, limit, stratified)
            model = fitted(rules, info["frequent_items"])
            r["alpha"][name], r["alpha_rules"][name] = auc([model.linear(f["basket"]) for f in valid], y), len(rules)

        # 3. 피해 기준
        if t == "prop":
            r["share"] = {}
            for share in SHARES:
                cut = fire_data.damage_limits(train, share)
                tests_s, info_s = (tests, info) if share == 0.05 else derive_rules(train, cut)
                flags = fire_data.labels(train, t, cut)
                model = base if share == 0.05 else fitted(passed_rules(tests_s, t), info_s["frequent_items"], flags)
                other = [model.linear(f["basket"]) for f in valid]
                own = fire_data.labels(valid, t, cut)
                moved = Counter(abs(scoring.GRADES.index(a) - scoring.GRADES.index(model.grade(f["basket"]))) for a, f in zip(grades, valid))
                r["share"][share] = {
                    "limit": cut[t],
                    "auc_own": auc(other, own),
                    "auc_of_5pct_model": auc(linear, own),
                    "spearman": metrics.spearman(linear, other),
                    "same_grade": moved[0] / len(valid),
                    "within_one": (moved[0] + moved[1]) / len(valid),
                }

        # 5. 조건을 넣고 뺐을 때. 시도는 쌍 없이 하나씩만 더하고, 나머지는 규칙부터 다시 만든다
        r["conditions"], r["conditions_within_sido"] = {"지금": r["now"]}, {"지금": metrics.within_auc(linear, y, [f["sido"] for f in valid])}
        for how, (a, b) in variants.items():
            a, b = fire_data.labelled(a, t), fire_data.labelled(b, t)
            if how in variant_rules:
                frequent, rules = variant_rules[how][1]["frequent_items"], passed_rules(variant_rules[how][0], t)
            else:
                frequent, rules = [*info["frequent_items"], *sorted({"시도:" + f["sido"] for f in train if f["sido"]})], passed_rules(tests, t)
            model, _ = scoring.fit_model(a, y_train, frequent, rules, c)
            values = [model.linear(f["basket"]) for f in b]
            r["conditions"][how], r["conditions_within_sido"][how] = auc(values, y), metrics.within_auc(values, y, [f["sido"] for f in valid])

        # 4. 화재 기록에 값이 없는 물리 배점 30점이 등급에 주는 여지
        if t == "prop":
            known = [min(100, p + s) for p, s in zip(points, wall)]
            jump = Counter(sum(k < c <= k + 30 for c in OLD_CUTS) for k in known)
            r["unverified_30"] = {"changes_grade": 1 - jump[0] / len(known), "two_or_more": sum(n for j, n in jump.items() if j >= 2) / len(known)}
        out[t] = r
    return out


def average(folds: list[Any]) -> Any:
    first = folds[0]
    if isinstance(first, dict):
        return {str(k): average([f[k] for f in folds]) for k in first}
    return round(sum(folds) / len(folds), 4)


def main() -> None:
    with ProcessPoolExecutor(max_workers=min(len(TRAIN_YEARS), os.cpu_count() or 1)) as pool:
        folds = list(pool.map(one_year, TRAIN_YEARS))
    out = {"method": "2020-2023년에서 한 해씩 빼고 잰 값의 평균", "targets": {t: average([f[t] for f in folds if t in f]) for t in TARGETS}}
    for t in TARGETS:
        r = out["targets"][t]
        print(f"[{TARGET_NAMES[t]}] 지금 방식 AUC {r['now']:.4f}")
        for key, label in (("conditions", "조건"), ("conditions_within_sido", "조건 (같은 시도 안)"), ("weight", "PCY 비중"), ("coef", "로그 계수"), ("bonus", "겹침 가산"), ("cap", "상한"), ("support", "최소 지지도"), ("alpha", "유의수준")):
            print(f"  {label}: " + "  ".join(f"{k}={v:.4f}" for k, v in r[key].items()))
        for share, s in r.get("share", {}).items():
            print(f"  상위 {float(share):.0%} 기준: 자기 기준 AUC {s['auc_own']:.4f}, 5% 모형으로 재면 {s['auc_of_5pct_model']:.4f}, 순위 상관 {s['spearman']:.3f}, 같은 등급 {s['same_grade']:.1%}, 한 등급 안 {s['within_one']:.1%}")
        if "unverified_30" in r:
            print(f"  확인할 수 없는 30점으로 등급이 바뀔 수 있는 화재 {r['unverified_30']['changes_grade']:.1%}, 두 등급 이상 {r['unverified_30']['two_or_more']:.1%}")
    fire_data.save_json(SENSITIVITY_NAME, out)
    print(f"저장: data/{SENSITIVITY_NAME}")


if __name__ == "__main__":
    main()
