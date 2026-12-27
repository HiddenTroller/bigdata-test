"""지도 점수가 '본 적 없는 미래 화재'에서도 맞는지 시간 분할로 검증한다.

절차 (시험 기간 2024-2025년의 정보는 어떤 결정에도 쓰지 않는다. 물가는 화재 기록이 아니라 공식 지수로 맞춘다)
1. 고르기: 로지스틱 회귀의 규제 세기 C, 비교용 트리의 깊이, 모르는 속성을 다루는 방법을 2020-2023년 안에서 고른다.
   한 해를 빼고 나머지 세 해로 기준·규칙·모형을 만들어 뺀 해를 채점하기를 네 번 되풀이한다.
2. 본 검증: 2020-2023년 화재로 피해 기준·규칙·모형·점수표를 만들고 2024-2025년 화재에 그대로 적용한다.
   규칙(derive_rules)과 점수(scoring.Model)는 지도에 쓰는 것과 같은 함수다.
3. 비교: 조건 하나, 규칙 하나, 결정 트리, 연구팀의 예전 배점, 공식 기준과 같은 화재에서 견준다.
4. 전국 건물: 건축물대장의 건물 전체를 위험 순서로 놓고, 2024-2025년에 실제로 피해가 컸던 건물이 얼마나 위쪽에 있는지 본다.
   점수는 화재 기록이 아니라 지도처럼 대장에 적힌 값으로 매긴다. 불이 났을 때의 피해율만 쓴 순위와, 발생률까지 곱한 순위('1년 동안')를 견준다.
   피해율의 보정(scoring.Annual.learn_correction)은 2020-2023년 화재로만 정하고, 보정하기 전의 결과도 함께 적는다.
5. 해마다: 2020년부터 전해까지 배워 다음 해를 맞히는 일을 2022~2025년에 되풀이한다. 기준·규칙·모형을 해마다 새로 만든다.
   C는 1에서 고른 값을, 대장에 있는 건물의 몫과 세부 용도·연대의 배수는 2020-2023년 화재로 정한 값을 그대로 쓴다 (link_buildings.py).
확산은 번진 범위가 적힌 2021년 이후의 화재로만 배우고 채점한다 (fire_data.labelled).

결과: data/validation_report.json   (문서는 scripts/build_docs.py가 만든다)
실행: python scripts/validate_scores.py   (표준 라이브러리만 사용, 약 6분)
"""

from __future__ import annotations

import os
import sys
import time
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import baselines, decision_tree, fire_data, metrics, occurrence as occurrence_model, official_criteria, register, scoring  # noqa: E402
from scripts.fire_data import TARGET_DEFS, TARGET_NAMES, TARGETS, TEST_YEARS, TRAIN_YEARS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, derive_rules, fisher_greater, passed_rules  # noqa: E402

REPORT_NAME = "validation_report.json"
C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0)
DEPTHS = range(2, 11)
MIN_GROUP, MIN_GROUP_HITS = 300, 30

_FIRES: list[dict[str, Any]] = []


def _load() -> list[dict[str, Any]]:
    if not _FIRES:
        _FIRES.extend(fire_data.load_building_fires()[1])
    return _FIRES


# ───────────── 1. 고르기 ─────────────
def cross_validate(held_out: int) -> dict[str, Any]:
    """한 해를 빼고 만든 모형으로 그 해를 채점한다. 피해마다 C별·깊이별 AUC. 2020년에는 번진 범위가 없어 확산을 채점하지 못한다."""
    fires = _load()
    train = fire_data.by_years(fires, [y for y in TRAIN_YEARS if y != held_out])
    valid = fire_data.by_years(fires, [held_out])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    out: dict[str, Any] = {}
    for t in TARGETS:
        learn, check = fire_data.labelled(train, t), fire_data.labelled(valid, t)
        if not check:
            continue
        y_train, y_valid = fire_data.labels(learn, t, limits), fire_data.labels(check, t, limits)
        rules, start = passed_rules(tests, t), None
        by_c = {}
        for c in C_GRID:
            model, start = scoring.fit_model(learn, y_train, info["frequent_items"], rules, c, start)
            by_c[c] = metrics.roc_auc(metrics.groups([model.linear(f["basket"]) for f in check], y_valid))
        tree = decision_tree.train([f["basket"] for f in learn], y_train, max(DEPTHS))
        paths = [decision_tree.rates_by_depth(tree, f["basket"]) for f in check]
        by_depth = {d: metrics.roc_auc(metrics.groups([p[min(d, len(p) - 1)] for p in paths], y_valid)) for d in DEPTHS}
        out[t] = {"c": by_c, "depth": by_depth}
    return out


# 지도에서는 건축물대장이 비어 있어 모르는 속성이 있다. 속성을 일부러 가리고 두 방법으로 계산해 견준다.
HIDDEN = (("용도",), ("구조",), ("지붕",), ("층수",), ("연면적",), ("용도", "구조", "지붕"))


def without(basket: frozenset[str], groups: tuple[str, ...]) -> frozenset[str]:
    dimensions = {d for g in groups for d in scoring.GROUPS[g]}
    return frozenset(i for i in basket if fire_data.dimension(i) not in dimensions)


def hide_and_score(models: dict[str, scoring.Model], train: list[dict[str, Any]], valid: list[dict[str, Any]], limits: dict[str, Any]) -> dict[str, Any]:
    """empty: 가린 속성을 '없음'으로 둔다. average: 조건이 같은 과거 화재의 비율대로 평균한다 (지도가 쓰는 방법)."""
    known = {t: part for t in models if (part := fire_data.labelled(valid, t))}
    out: dict[str, Any] = {t: {} for t in known}
    distinct = {f["basket"] for f in (*train, *valid)}
    for groups in HIDDEN:
        # 원래 기록에 없던 칸은 모르는 것이 아니라 '기타·미상'이라는 값이다. 가린 칸만 채우도록 표시해 둔다.
        marked = {}
        for b in distinct:
            blank = [scoring.GROUPS[g][0] + ":(기록 없음)" for g, v in zip(scoring.BUILDING_GROUPS, scoring.split_groups(b)) if not v and g not in groups]
            marked[b] = b | frozenset(blank)
        combos = scoring.Combos(Counter(scoring.split_groups(marked[f["basket"]]) for f in train))
        seen = {f["basket"]: without(marked[f["basket"]], groups) for f in valid}
        for t, part in known.items():
            model, y = models[t], fire_data.labels(part, t, limits)
            rows = {}
            for name in ("empty", "average"):
                memo = {b: model.probability(b) if name == "empty" else model.expected(b, combos) for b in set(seen.values())}
                probs = [memo[seen[f["basket"]]] for f in part]
                summary = metrics.probability_summary(probs, y)
                rows[name] = {"auc": round(metrics.roc_auc(metrics.groups(probs, y)), 4), **{m: summary[m] for m in ("brier", "calibration_error", "mean_predicted", "observed")}}
            out[t]["·".join(groups)] = rows
    return out


def hide_one_year(job: tuple[int, dict[str, float]]) -> dict[str, Any]:
    held_out, c = job
    fires = _load()
    train = fire_data.by_years(fires, [y for y in TRAIN_YEARS if y != held_out])
    valid = fire_data.by_years(fires, [held_out])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    models = {t: scoring.fit_model(part, fire_data.labels(part, t, limits), info["frequent_items"], passed_rules(tests, t), c[t])[0] for t in TARGETS for part in (fire_data.labelled(train, t),)}
    return hide_and_score(models, train, valid, limits)


def choose() -> dict[str, Any]:
    chosen: dict[str, Any] = {"method": "2020-2023년에서 한 해씩 빼고 잰 AUC의 평균이 가장 큰 값. 같으면 더 단순한 쪽"}
    with ProcessPoolExecutor(max_workers=min(len(TRAIN_YEARS), os.cpu_count() or 1)) as pool:
        folds = list(pool.map(cross_validate, TRAIN_YEARS))
        for kind, grid in (("c", C_GRID), ("depth", tuple(DEPTHS))):
            chosen[kind] = {}
            for t in TARGETS:
                mine = [f[t] for f in folds if t in f]
                curve = {g: round(sum(f[kind][g] for f in mine) / len(mine), 4) for g in grid}
                chosen[kind][t] = {"curve": {str(g): v for g, v in curve.items()}, "chosen": max(grid, key=lambda g: (curve[g], -g))}
                print(f"      {TARGET_NAMES[t]} {kind}: " + " ".join(f"{g}={v:.4f}" for g, v in curve.items()) + f" → {chosen[kind][t]['chosen']}")
        c = {t: chosen["c"][t]["chosen"] for t in TARGETS}
        hidden = list(pool.map(hide_one_year, [(y, c) for y in TRAIN_YEARS]))
    chosen["unknown"] = {}
    for t in TARGETS:
        mine = [f[t] for f in hidden if t in f]
        rows = {
            key: {m: {k: round(sum(f[key][m][k] for f in mine) / len(mine), 5) for k in ("auc", "brier", "calibration_error")} for m in ("empty", "average")}
            for key in mine[0]
        }
        better = sum(r["average"]["brier"] < r["empty"]["brier"] for r in rows.values())
        chosen["unknown"][t] = {"rows": rows, "average_better": better, "of": len(rows)}
        print(f"      {TARGET_NAMES[t]} 모르는 속성: 비율 평균이 '없음'으로 두기보다 Brier가 작은 경우 {better}/{len(rows)}")
    return chosen


# ───────────── 3. 규칙이 미래에도 유지되나 ─────────────
def retention(tests: list[dict[str, Any]], fires: list[dict[str, Any]], target: str, limits: dict[str, Any], years: tuple[int, ...] = TEST_YEARS) -> dict[str, Any]:
    fires = fire_data.labelled(fires, target)
    y = fire_data.labels(fires, target, limits)
    n, base = len(fires), sum(y) / len(fires)
    groups = {
        "passed": [r for r in tests if r[f"pass_{target}"]],
        "rejected": [r for r in tests if r[f"lift_{target}"] > 1 and not r[f"pass_{target}"]],
    }
    wanted = {tuple(sorted(r["items"])) for g in groups.values() for r in g}
    total: Counter[tuple] = Counter()
    hits: Counter[tuple] = Counter()
    n_year: Counter[int] = Counter(f["year"] for f in fires)
    y_year: Counter[int] = Counter(f["year"] for f, flag in zip(fires, y) if flag)
    for f, flag in zip(fires, y):
        known = sorted(f["basket"])
        for i, a in enumerate(known):
            for b in known[i + 1 :]:
                if (a, b) in wanted:
                    for key in ((a, b), (a, b, f["year"])):
                        total[key] += 1
                        hits[key] += flag
    out: dict[str, Any] = {}
    for name, group in groups.items():
        future, again, each_year = [], 0, 0
        for r in group:
            pair = tuple(sorted(r["items"]))
            future.append(hits[pair] / total[pair] / base if total[pair] else 0.0)
            again += fisher_greater(hits[pair], total[pair], sum(y), n) < ALPHA / len(group)
            each_year += all(total[(*pair, v)] and hits[(*pair, v)] / total[(*pair, v)] > y_year[v] / n_year[v] for v in years)
        out[name] = {
            "n": len(group),
            "lift_above_1": sum(v > 1 for v in future),
            "above_1_each_year": each_year,
            "significant_again": again,
            "mean_lift_train": round(sum(r[f"lift_{target}"] for r in group) / max(1, len(group)), 2),
            "mean_lift_test": round(sum(future) / max(1, len(future)), 2),
        }
    return out


def grade_table(grades: list[str], y: list[bool]) -> list[dict[str, Any]]:
    base = sum(y) / len(y)
    n, k = Counter(grades), Counter(g for g, flag in zip(grades, y) if flag)
    rows = []
    for g in scoring.GRADES:
        lo, hi = metrics.wilson(k[g], n[g])
        rows.append({"grade": g, "n": n[g], "hits": k[g], "rate": round(k[g] / n[g], 4), "ci95": [round(lo, 4), round(hi, 4)], "vs_base": round(k[g] / n[g] / base, 2)})
    return rows


def official_cross(counts: list[int], grades: list[str], y: list[bool]) -> list[dict[str, Any]]:
    """공식 기준에 해당하는 개수와 지도 등급을 엇갈려 센다. 두 평가가 어디에서 갈리는지 보려는 것이다."""
    n, k = Counter(zip(counts, grades)), Counter((c, g) for c, g, flag in zip(counts, grades, y) if flag)
    return [{"count": c, "n": sum(n[(c, g)] for g in scoring.GRADES), "cells": {g: {"n": n[(c, g)], "hits": k[(c, g)]} for g in scoring.GRADES}} for c in sorted(set(counts))]


def by_group(fires: list[dict[str, Any]], scores: list[float], y: list[bool]) -> dict[str, list[dict[str, Any]]]:
    """연도·시도·용도마다 따로 잰 AUC. 자료가 적은 묶음은 빼고, 몇 개를 뺐는지 남긴다."""
    def use(f: dict[str, Any]) -> str:
        return next((i.split(":", 1)[1] for i in f["basket"] if i.startswith("장소중:")), "그 밖·미상")

    out: dict[str, Any] = {}
    for name, key in (("year", lambda f: str(f["year"])), ("sido", lambda f: f["sido"]), ("use", use)):
        members: dict[str, list[int]] = {}
        for i, f in enumerate(fires):
            members.setdefault(key(f), []).append(i)
        rows, skipped = [], 0
        for label, idx in members.items():
            flags = [y[i] for i in idx]
            if len(idx) < MIN_GROUP or min(sum(flags), len(idx) - sum(flags)) < MIN_GROUP_HITS:
                skipped += 1
                continue
            rows.append({"group": label, "n": len(idx), "hits": sum(flags), "auc": round(metrics.roc_auc(metrics.groups([scores[i] for i in idx], flags)), 4)})
        out[name] = {"rows": sorted(rows, key=lambda r: -r["n"]), "skipped": skipped}
    return out


# ───────────── 4. 전국 건물 전체에 놓고 보기 ─────────────
RANKINGS = {"rate": "발생률만 (불이 얼마나 자주 나나)", "damage": "피해율만 (불이 났을 때 피해가 클 비율)", "both": "발생률 × 피해율 (지도의 '1년 동안')"}


def nation_wide(train: list[dict[str, Any]], test: list[dict[str, Any]], years: tuple[tuple[int, ...], tuple[int, ...]], models: dict[str, scoring.Model], limits: dict[str, Any]) -> dict[str, Any]:
    """건축물대장의 건물 전체를 위험 순서로 놓고, 시험 기간에 실제로 피해가 컸던 건물이 어디에 있는지 본다.

    발생률과 피해율, 보정은 모두 학습 기간으로 만든 것이다. 점수는 지도처럼 대장에 적힌 값으로 매기고, 화재는 대장의 건물에 놓는다 (register.spots).
    """
    annual = scoring.Annual(models, scoring.Combos.from_fires(train), occurrence_model.Occurrence(occurrence_model.estimate(train, years[0])), scoring.env_mix(train))
    annual.learn_correction(train, limits)
    rates, raw = annual.values()
    era, found = annual.by_era(), register.load_fire_links()
    homes = list(scoring.population(era, years[1]))
    whole = sum(n for _, _, n in homes)

    def rank(cases: list[tuple], value: Callable[[int, float], float]) -> dict[str, Any]:
        return metrics.population_rank([(value(i, era[col]), w) for _, i, col, w in cases], [(value(i, e), n) for i, e, n in homes], [f["sido"] + f["sgg"] for f, _, _, _ in cases])

    def by_grade(cases: list[tuple], value: Callable[[int, float], float]) -> list[dict[str, Any]]:
        """전국 건물을 value의 순서로 다섯 등급으로 나눠, 등급마다 예상한 건수와 실제 건수."""
        cuts = scoring.weighted_cuts((value(i, e), n) for i, e, n in homes)
        level = lambda v: scoring.annual_grade(bisect_right(cuts, v) * 100 / scoring.N_CUTS)  # noqa: E731
        inside, expected, hits = Counter(), Counter(), Counter()
        for i, e, n in homes:
            v = value(i, e)
            g = level(v)
            inside[g] += n
            expected[g] += v * n
        for _, i, col, w in cases:
            hits[level(value(i, era[col]))] += w
        total = sum(hits.values())
        return [
            {"grade": g, "building_share": round(inside[g] / whole, 4), "hits": round(hits[g]), "hit_share": round(hits[g] / total, 4), "expected": round(1e4 * expected[g] / inside[g], 2), "observed": round(1e4 * hits[g] / inside[g], 2)}
            for g in scoring.GRADES
        ]

    def yearly(t: str) -> Callable[[int, float], float]:
        """건물 한 동에서 한 해에 나는, 피해가 큰 화재의 수 (보정한 값)."""
        return lru_cache(maxsize=None)(lambda i, e: rates[i] * e * annual.correct(t, raw[t][i], rates[i] * e))

    everyone = register.spots(test)
    is_linked = lambda f: bool(found.get(f["id"], (None, ()))[1])  # noqa: E731
    out: dict[str, Any] = {
        "n_test": len(test),
        "n_linked": sum(map(is_linked, test)),
        "n_registered": round(sum(w for _, _, _, w in everyone)),
        "buildings": round(whole / len(years[1])),
        "expected_fires": round(sum(rates[i] * e * n for i, e, n in homes)),
        "every_fire": rank(everyone, lambda i, e: rates[i] * e),
        "targets": {},
    }
    for t in models:
        known = fire_data.labelled(test, t)
        hits = [f for f, y in zip(known, fire_data.labels(known, t, limits)) if y]
        cases, both, plain = register.spots(hits), yearly(t), (lambda i, e: rates[i] * e * raw[t][i])  # noqa: B023
        ranked = {"rate": rank(cases, lambda i, e: rates[i] * e), "damage": rank(cases, lambda i, e: raw[t][i]), "both": rank(cases, both)}  # noqa: B023
        total = sum(w for _, _, _, w in cases)
        out["targets"][t] = {
            "n_hits": len(hits),
            "n_linked": sum(map(is_linked, hits)),
            "registered_hits": round(total),
            "expected_hits": round(sum(both(i, e) * n for i, e, n in homes)),
            "mean": round(1e4 * total / whole, 2),
            "ranking": ranked,
            "grades": by_grade(cases, both),
            "linked_only": {k: r[k] for r in (rank(register.spots(hits, alike=False), both),) for k in ("auc", "capture")},
            "correction": {
                "weights": annual.correction[t],
                "before": {"auc": rank(cases, plain)["auc"], "expected_hits": round(sum(plain(i, e) * n for i, e, n in homes)), "grades": by_grade(cases, plain)},
            },
        }
    return out


# ───────────── 5. 해마다 다시 배우기 ─────────────
def next_year(job: tuple[int, dict[str, float]]) -> dict[str, Any]:
    """2020년부터 전해까지 배워 그해를 채점한다."""
    year, c = job
    fires = _load()
    train, test = fire_data.by_years(fires, range(TRAIN_YEARS[0], year)), fire_data.by_years(fires, [year])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    out: dict[str, Any] = {"train_years": [TRAIN_YEARS[0], year - 1], "test_year": year, "n_train": len(train), "n_test": len(test), "limits": limits, "targets": {}}
    models: dict[str, scoring.Model] = {}
    for t in TARGETS:
        learn, check = fire_data.labelled(train, t), fire_data.labelled(test, t)
        y_train, y = fire_data.labels(learn, t, limits), fire_data.labels(check, t, limits)
        rules = passed_rules(tests, t)
        models[t] = model = scoring.fit_model(learn, y_train, info["frequent_items"], rules, c[t])[0]
        lifts, table = baselines.single_lifts(learn, y_train), baselines.RuleTable(rules, t)
        scores = {
            "map": [model.linear(f["basket"]) for f in check],
            "single": [baselines.best_single(f["basket"], lifts) for f in check],
            "team": [table.old_points(f["basket"]) + baselines.old_structure_points(f["basket"]) for f in check],
        }
        kept = retention(tests, test, t, limits, (year,))["passed"]
        out["targets"][t] = {
            "base_rate": round(sum(y) / len(y), 4),
            **{k: {m: v for m, v in metrics.rank_summary(s, y).items() if m in ("auc", "top10_rate")} for k, s in scores.items()},
            "rules": {k: kept[k] for k in ("n", "lift_above_1", "significant_again")},
        }
    nation = nation_wide(train, test, (tuple(range(TRAIN_YEARS[0], year)), (year,)), models, limits)
    for t in TARGETS:
        out["targets"][t]["nation"] = {k: {"auc": r["auc"], "capture_10%": r["capture"]["10%"]} for k, r in nation["targets"][t]["ranking"].items()}
    return out


# ───────────── 실행 ─────────────
def evaluate(train: list[dict[str, Any]], test: list[dict[str, Any]], chosen: dict[str, Any]) -> dict[str, Any]:
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    report: dict[str, Any] = {"limits": limits, "rules": {k: info[k] for k in ("n_pairs", "n_tests", "alpha_adjusted", "min_count", "tally")}, "targets": {}}
    models: dict[str, scoring.Model] = {}
    everyone, every_test = train, test
    for t in TARGETS:
        started = time.perf_counter()
        train, test = fire_data.labelled(everyone, t), fire_data.labelled(every_test, t)
        y_train, y = fire_data.labels(train, t, limits), fire_data.labels(test, t, limits)
        official = {name: [official_criteria.count_met(f["basket"], f["floors"], f["area"]) for f in part] for name, part in (("train", train), ("test", test))}
        regions = [(f["sido"], f["sgg"]) for f in test]
        majors = [i for i, f in enumerate(test) if fire_data.is_official_major(f)]
        rules, c = passed_rules(tests, t), chosen["c"][t]["chosen"]
        model, _ = scoring.fit_model(train, y_train, info["frequent_items"], rules, c)
        scoring.attach_cuts(model, everyone)
        models[t] = model
        plain, _ = scoring.fit_model(train, y_train, info["frequent_items"], [], c)
        with_region = [{**f, "basket": f["basket"] | {"시도:" + f["sido"]}} for f in train], [f["basket"] | {"시도:" + f["sido"]} for f in test]
        regional, _ = scoring.fit_model(with_region[0], y_train, [*info["frequent_items"], *sorted({"시도:" + f["sido"] for f in train})], rules, c)
        depth = chosen["depth"][t]["chosen"]
        tree = decision_tree.train([f["basket"] for f in train], y_train, depth)
        lifts, table = baselines.single_lifts(train, y_train), baselines.RuleTable(rules, t)

        def team(b: frozenset[str]) -> float:
            return table.old_points(b) + baselines.old_structure_points(b)

        methods: dict[str, tuple[str, list[float], list[float]]] = {
            "map": ("지도 점수: PCY 항목 + 통과 규칙, 로지스틱 회귀", [model.linear(f["basket"]) for f in train], [model.linear(f["basket"]) for f in test]),
            "with_region": ("지도 점수에 시도를 더한 것", [regional.linear(f["basket"]) for f in with_region[0]], [regional.linear(b) for b in with_region[1]]),
            "items_only": ("규칙을 뺀 지도 점수 (항목만)", [plain.linear(f["basket"]) for f in train], [plain.linear(f["basket"]) for f in test]),
            "tree": (f"결정 트리 (깊이 {depth})", [decision_tree.predict(tree, f["basket"]) for f in train], [decision_tree.predict(tree, f["basket"]) for f in test]),
            "best_rule": ("걸린 규칙 가운데 가장 큰 향상도", [table.best(f["basket"]) for f in train], [table.best(f["basket"]) for f in test]),
            "single": ("조건 하나의 가장 큰 향상도", [baselines.best_single(f["basket"], lifts) for f in train], [baselines.best_single(f["basket"], lifts) for f in test]),
            "team": ("연구팀의 예전 배점 (PCY 60 + 구조 10)", [team(f["basket"]) for f in train], [team(f["basket"]) for f in test]),
            "official": ("공식 기준 해당 개수 (0~4)", official["train"], official["test"]),
        }
        rows, probs = {}, {}
        for key, (label, on_train, on_test) in methods.items():
            if key in ("map", "with_region", "items_only"):
                probs[key] = [scoring.sigmoid(z) for z in on_test]
            elif key == "tree":
                probs[key] = on_test
            else:  # 확률이 아닌 점수는 학습 기간의 피해율로 바꾼다
                steps = baselines.isotonic(on_train, y_train)
                memo = {s: baselines.calibrated(steps, s) for s in set(on_test)}
                probs[key] = [memo[s] for s in on_test]
            rows[key] = {"label": label, **metrics.rank_summary(on_test, y), "auc_within_sido": round(metrics.within_auc(on_test, y, [f["sido"] for f in test]), 4), "train_auc": round(metrics.roc_auc(metrics.groups(on_train, y_train)), 4), **metrics.probability_summary(probs[key], y)}
        scores = methods["map"][2]
        grades = [model.grade(f["basket"]) for f in test]
        report["targets"][t] = {
            "name": TARGET_NAMES[t],
            "definition": TARGET_DEFS[t],
            "n_train": len(train),
            "n_test": len(test),
            "n_test_hits": sum(y),
            "base_rate_test": round(sum(y) / len(y), 4),
            "base_rate_train": round(sum(y_train) / len(y_train), 4),
            "c": c,
            "tree_depth": depth,
            "n_features": len(model.items) + len(model.pairs),
            "methods": rows,
            "spearman": {k: round(metrics.spearman(scores, methods[k][2]), 3) for k in methods if k != "map"},
            "difference": {
                k: {"by_fire": metrics.compare(scores, methods[k][2], y), "by_region": metrics.compare(scores, methods[k][2], y, regions)} for k in ("with_region", "items_only", "tree", "single", "team")
            },
            "grades": grade_table(grades, y),
            "groups": by_group(test, scores, y),
            "retention": retention(tests, test, t, limits),
            "by_official_count": official_cross(official["test"], grades, y),
            "official_major": {"n": len(majors), "by_grade": {g: sum(grades[i] == g for i in majors) for g in scoring.GRADES}},
        }
        print(f"      [{TARGET_NAMES[t]}] 시험 기간 비율 {sum(y) / len(y):.2%}, 특징 {len(model.items) + len(model.pairs)}개, C={c} ({time.perf_counter() - started:.0f}초)")
        for r in rows.values():
            print(f"        {r['label']:<36} AUC {r['auc']:.4f} (학습 {r['train_auc']:.4f}, 같은 시도 안 {r['auc_within_sido']:.4f})  PR {r['pr_auc']:.4f}  상위10% {r['top10_rate']:.1%}  Brier {r['brier']:.5f}")
        print("        등급별 실제 비율: " + "  ".join(f"{g['grade']} {g['rate']:.1%}" for g in report["targets"][t]["grades"]))
    for t, rows in hide_and_score(models, everyone, every_test, limits).items():
        report["targets"][t]["hidden"] = rows
        print(f"      [{TARGET_NAMES[t]}] 속성을 가렸을 때 AUC (없음으로 두기 → 비율 평균): " + "  ".join(f"{k} {r['empty']['auc']:.3f}→{r['average']['auc']:.3f}" for k, r in rows.items()))
    report["nation"] = nation = nation_wide(everyone, every_test, (TRAIN_YEARS, TEST_YEARS), models, limits)
    print(f"      건축물대장 {nation['buildings']:,}동 속의 순위. 모든 화재: AUC {nation['every_fire']['auc']:.4f}, 상위 10% 건물이 담은 화재 {nation['every_fire']['capture']['10%']:.1%}")
    for t, row in nation["targets"].items():
        print(f"      [{TARGET_NAMES[t]}] 전국 건물 AUC / 상위 10% 건물이 담은 피해: " + "  ".join(f"{RANKINGS[k].split(' (')[0]} {r['auc']:.4f} / {r['capture']['10%']:.1%}" for k, r in row["ranking"].items()) + f"  (대장에 이어진 화재 {row['n_linked']:,}/{row['n_hits']:,}건)")
        print("        1만 동당 연간 예상 → 실제: " + "  ".join(f"{g['grade']} {g['expected']} → {g['observed']} (피해의 {g['hit_share']:.0%})" for g in row["grades"]))
    return report


def main() -> None:
    print("[1/4] 원자료 읽기")
    fires = _load()
    train, test = fire_data.by_years(fires, TRAIN_YEARS), fire_data.by_years(fires, TEST_YEARS)
    print("[2/4] C, 트리 깊이, 모르는 속성을 다루는 방법 고르기 (2020-2023년 연도별 교차검증)")
    chosen = choose()
    print(f"[3/4] 2020-2023년 {len(train):,}건 → 2024-2025년 {len(test):,}건")
    report = {
        "train_years": list(TRAIN_YEARS),
        "test_years": list(TEST_YEARS),
        "n_train": len(train),
        "n_test": len(test),
        "selection": chosen,
        **evaluate(train, test, chosen),
        "notes": {
            "intervals": "by_fire는 화재를 서로 독립으로 본 DeLong 구간, by_region은 같은 시군구 화재의 닮음을 반영한 구간",
            "group_minimum": f"{MIN_GROUP}건 이상이고 피해·비피해가 각각 {MIN_GROUP_HITS}건 이상인 묶음만",
        },
    }
    print("[4/4] 전해까지 배워 다음 해 맞히기")
    c = {t: chosen["c"][t]["chosen"] for t in TARGETS}
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        report["yearly"] = list(pool.map(next_year, [(year, c) for year in range(TRAIN_YEARS[0] + 2, TEST_YEARS[-1] + 1)]))
    for row in report["yearly"]:
        print(f"      {row['train_years'][0]}-{row['train_years'][1]} → {row['test_year']}: " + "  ".join(f"{TARGET_NAMES[t]} AUC {v['map']['auc']:.4f} 상위10% {v['map']['top10_rate']:.1%} 규칙 {v['rules']['lift_above_1']}/{v['rules']['n']}" for t, v in row["targets"].items()))
    fire_data.save_json(REPORT_NAME, report)
    print(f"저장: data/{REPORT_NAME}")


if __name__ == "__main__":
    main()
