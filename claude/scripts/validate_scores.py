"""지도 점수가 '본 적 없는 미래 화재'에서도 맞는지 시간 분할로 검증한다.

절차 (시험 기간 2024-2025년의 정보는 어떤 결정에도 쓰지 않는다. 물가는 화재 기록이 아니라 공식 지수로 맞춘다)
1. 고르기: 로지스틱 회귀의 규제 세기 C, 비교용 트리의 깊이, 모르는 속성을 다루는 방법을 2020-2023년 안에서 고른다.
   한 해를 빼고 나머지 세 해로 기준·규칙·모형을 만들어 뺀 해를 채점하기를 네 번 되풀이한다.
   지도에 쓰는 두 모형('불이 났을 때'는 at_fire.py, '1년 동안'은 annual.py)은 비율 자체가 맞아야 하므로 순위(AUC)가 아니라 로그 손실로
   고른다. 화재 기록으로 배운 계수를 대장의 조건에 그대로 쓴 것과도 견준다. 높게 매긴 건물의 1년 값이 배우지 않은 해에 얼마나
   부풀려져 있는지(annual.slope)도 여기서 잰다.
2. 본 검증: 2020-2023년 화재로 피해 기준·규칙·모형·점수표를 만들고 2024-2025년 화재에 그대로 적용한다. 규칙은 derive_rules로 만든다.
   'PCY 점수'(pcy)는 화재 기록의 조건으로 배우고 채점한다. 방법끼리는 이렇게 같은 화재 기록에서 견준다: 조건 하나, 규칙 하나,
   결정 트리, 연구팀의 예전 배점, 공식 기준.
3. 지도의 점수 (map): 화재를 대장의 건물에 놓고 대장의 조건으로 배운 모형을, 대장에 이어진 시험 기간 화재로 채점한다.
   지도의 범례에 적는 등급마다의 실제 비율이 이 결과다. PCY 점수의 계수를 대장의 조건에 그대로 쓴 결과(recorded)와,
   같은 화재를 화재 기록의 조건으로 매긴 결과(by_record)도 함께 적는다.
4. 전국 건물: 건축물대장의 건물 전체를 위험 순서로 놓고, 2024-2025년에 실제로 피해가 컸던 건물이 얼마나 위쪽에 있는지 본다.
   점수는 화재 기록이 아니라 지도처럼 대장에 적힌 값으로 매긴다. 불이 났을 때의 피해율만 쓴 순위와, 발생률까지 곱한 순위('1년 동안')를 견준다.
   피해율은 2020-2023년에 난 화재를 대장의 건물에 이어 배운 것이다. 화재 기록으로 배운 계수를 그대로 쓴 결과도 함께 적는다 (recorded).
5. 해마다: 2020년부터 전해까지 배워 다음 해를 맞히는 일을 2022~2025년에 되풀이한다. 기준·규칙·모형을 해마다 새로 만든다.
   C는 1에서 고른 값을, 대장에 있는 건물의 몫과 세부 용도·연대의 배수, 동네의 소방대 도착 시간은 2020-2023년 화재로 정한 값을 그대로 쓴다
   (link_buildings.py). 그래서 2022년과 2023년은 한 번도 보지 않은 해가 아니다. 결과에 tuned로 표시한다.
확산은 번진 범위가 적힌 2021년 이후의 화재로만 배우고 채점한다 (fire_data.labelled).

결과: data/validation_report.json   (문서는 scripts/build_docs.py가 만든다)
실행: python scripts/validate_scores.py   (표준 라이브러리만 사용, 약 12분)
"""

from __future__ import annotations

import math
import os
import sys
import time
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import annual, at_fire, baselines, decision_tree, fire_data, metrics, occurrence as occurrence_model, official_criteria, register, scoring  # noqa: E402
from scripts.fire_data import TARGET_DEFS, TARGET_NAMES, TARGETS, TEST_YEARS, TRAIN_YEARS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, derive_rules, fisher_greater, passed_rules  # noqa: E402

REPORT_NAME = "validation_report.json"
C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0)
MAP_C_GRID = (0.003, 0.01, 0.03, 0.1, 0.3)  # 지도의 '불이 났을 때'
YEAR_C_GRID = (0.003, 0.01, 0.03, 0.1)  # 지도의 '1년 동안'
DEPTHS = range(2, 11)
MIN_GROUP, MIN_GROUP_HITS = 300, 30

_FIRES: list[dict[str, Any]] = []


def _load() -> list[dict[str, Any]]:
    if not _FIRES:
        _FIRES.extend(fire_data.load_building_fires()[1])
    return _FIRES


# ───────────── 1. 고르기 ─────────────
def recorded_shares(model: scoring.Model, train: list[dict[str, Any]]) -> Callable[[int], float]:
    """화재 기록으로 배운 모형을 대장의 조건에 그대로 써서, 시간·날씨를 과거 화재의 비율로 평균한 피해율."""
    combos, mix, rows, memo = scoring.Combos.from_fires(train), scoring.env_mix(train), register.load_rows(), {}

    def share(i: int) -> float:
        basket = rows[i].basket()
        if basket not in memo:
            memo[basket] = model.over_year(basket, mix, combos.options(basket))
        return memo[basket]

    return share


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
        by_c, models = {}, {}
        for c in C_GRID:
            models[c], start = scoring.fit_model(learn, y_train, info["frequent_items"], rules, c, start)
            by_c[c] = metrics.roc_auc(metrics.groups([models[c].linear(f["basket"]) for f in check], y_valid))
        placed, seen, start, by_year_c = annual.place(train, t, limits), annual.place(valid, t, limits), None, {}
        for c in YEAR_C_GRID:
            model, start = annual.learn(placed, info["frequent_items"], rules, c, start)
            by_year_c[c] = annual.log_loss(model, seen)
        share = recorded_shares(models[max(by_c, key=by_c.__getitem__)], train)
        recorded = -math.fsum(w * math.log(share(i) if hurt else 1 - share(i)) for (i, _, hurt), w in seen.items()) / math.fsum(seen.values())
        learned, met, start, by_map_c = at_fire.place(train, t, limits), at_fire.place(valid, t, limits), None, {}
        for c in MAP_C_GRID:
            model, start = at_fire.learn(learned, info["frequent_items"], rules, c, start)
            by_map_c[c] = at_fire.log_loss(model, met)
        tree = decision_tree.train([f["basket"] for f in learn], y_train, max(DEPTHS))
        paths = [decision_tree.rates_by_depth(tree, f["basket"]) for f in check]
        by_depth = {d: metrics.roc_auc(metrics.groups([p[min(d, len(p) - 1)] for p in paths], y_valid)) for d in DEPTHS}
        out[t] = {"c": by_c, "depth": by_depth, "map_c": by_map_c, "map_recorded": at_fire.log_loss(models[max(by_c, key=by_c.__getitem__)], met, scoring.Combos.from_fires(train)), "year_c": by_year_c, "year_recorded": recorded}
    return out


# 지도에서는 건축물대장이 비어 있어 모르는 속성이 있다. 속성을 일부러 가리고 두 방법으로 계산해 견준다.
HIDDEN = (("용도",), ("구조",), ("지붕",), ("층수",), ("연면적",), ("용도", "구조", "지붕"))


def hide_and_score(model: scoring.Model, combos: scoring.Combos, cases: list[at_fire.Case]) -> dict[str, Any]:
    return {"·".join(groups): at_fire.hide(model, combos, cases, groups) for groups in HIDDEN}


def check_one_year(job: tuple[int, dict[str, float], dict[str, float]]) -> tuple[dict[str, Any], dict[str, annual.Bins]]:
    """고른 C로 한 해를 다시 채점한다: (속성을 가렸을 때의 결과, '1년 동안'의 값마다 예상한 건수와 실제 건수)."""
    held_out, map_c, year_c = job
    fires = _load()
    years = tuple(y for y in TRAIN_YEARS if y != held_out)
    train, valid = fire_data.by_years(fires, years), fire_data.by_years(fires, [held_out])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    combos = at_fire.combos(train)
    values = annual.Values(learn_yearly(train, limits, tests, info, year_c), occurrence_model.Occurrence(occurrence_model.estimate(train, years)))
    hidden, bins = {}, {}
    for t in TARGETS:
        if not (known := fire_data.labelled(valid, t)):
            continue
        hidden[t] = hide_and_score(at_fire.learn(at_fire.place(train, t, limits), info["frequent_items"], passed_rules(tests, t), map_c[t])[0], combos, at_fire.place(valid, t, limits))
        bins[t] = annual.compare_by_size(values, t, [f for f, y in zip(known, fire_data.labels(known, t, limits)) if y], (held_out,))
    return hidden, bins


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
        for kind, grid, label in (("map", MAP_C_GRID, "지도의 '불이 났을 때'"), ("year", YEAR_C_GRID, "지도의 '1년 동안'")):
            chosen[f"{kind}_c"] = {"method": "같은 방법으로 잰 로그 손실의 평균이 가장 작은 값"}
            for t in TARGETS:
                mine = [f[t] for f in folds if t in f]
                curve = {g: round(sum(f[f"{kind}_c"][g] for f in mine) / len(mine), 5) for g in grid}
                chosen[f"{kind}_c"][t] = one = {"curve": {str(g): v for g, v in curve.items()}, "chosen": min(grid, key=lambda g: (curve[g], g)), "recorded": round(sum(f[f"{kind}_recorded"] for f in mine) / len(mine), 5)}
                print(f"      {TARGET_NAMES[t]} {label}: " + " ".join(f"{g}={v:.5f}" for g, v in curve.items()) + f" → {one['chosen']} (화재 기록의 계수를 그대로 쓰면 {one['recorded']:.5f})")
        map_c, year_c = ({t: chosen[kind][t]["chosen"] for t in TARGETS} for kind in ("map_c", "year_c"))
        hidden, bins = zip(*pool.map(check_one_year, [(y, map_c, year_c) for y in TRAIN_YEARS]))
    for t in TARGETS:
        chosen["year_c"][t]["slope"] = round(annual.slope([b[t] for b in bins if t in b]), 4)
    print("      1년 동안의 값이 배우지 않은 해에 부풀려진 정도 (1이면 부풀려지지 않음): " + ", ".join(f"{TARGET_NAMES[t]} {chosen['year_c'][t]['slope']:.3f}" for t in TARGETS))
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


def nation_wide(
    train: list[dict[str, Any]], test: list[dict[str, Any]], years: tuple[tuple[int, ...], tuple[int, ...]], learned: dict[str, scoring.Model], slopes: dict[str, float], limits: dict[str, Any],
    recorded: dict[str, scoring.Model] | None = None,
) -> dict[str, Any]:
    """건축물대장의 건물 전체를 위험 순서로 놓고, 시험 기간에 실제로 피해가 컸던 건물이 어디에 있는지 본다.

    발생률과 피해율(learned)은 모두 학습 기간으로 만든 것이다. 점수는 지도처럼 대장에 적힌 값으로 매기고, 화재는 대장의 건물에 놓는다 (register.spots).
    slopes는 값을 평균 쪽으로 당기는 정도다 (annual.slope). recorded는 화재 기록으로 배운 모형이다. 주면 그 계수를 대장의 조건에 그대로 쓴 결과도 적는다.
    """
    values = annual.Values(learned, occurrence_model.Occurrence(occurrence_model.estimate(train, years[0])))
    values.set_pulls(slopes, list(annual.population(years[0])))
    found, homes = register.load_fire_links(), list(annual.population(years[1]))
    whole = sum(n for _, _, n in homes)

    def rank(cases: list[tuple], value: Callable[[int, int], float]) -> dict[str, Any]:
        return metrics.population_rank([(value(i, register.era_number(col)), w) for _, i, col, w in cases], [(value(i, k), n) for i, k, n in homes], [f["sido"] + f["sgg"] for f, _, _, _ in cases])

    def by_grade(cases: list[tuple], value: Callable[[int, int], float]) -> list[dict[str, Any]]:
        """전국 건물을 value의 순서로 다섯 등급으로 나눠, 등급마다 예상한 건수와 실제 건수.
        error는 실제 건수의 표준오차다. 화재 한 건이 놓인 무게의 제곱을 더해 구한다 (이어지지 않은 몫을 대신하는 화재는 무게가 크다)."""
        cuts = annual.weighted_cuts((value(i, k), n) for i, k, n in homes)
        level = lambda v: annual.grade_of(bisect_right(cuts, v) * 100 / scoring.N_CUTS)  # noqa: E731
        inside, expected, hits, each = Counter(), Counter(), Counter(), Counter()
        for i, k, n in homes:
            v = value(i, k)
            g = level(v)
            inside[g] += n
            expected[g] += v * n
        for f, i, col, w in cases:
            each[(level(value(i, register.era_number(col))), f["id"])] += w
        spread: Counter[str] = Counter()
        for (g, _), w in each.items():
            hits[g] += w
            spread[g] += w * w
        total = sum(hits.values())
        return [
            {"grade": g, "building_share": round(inside[g] / whole, 4), "hits": round(hits[g]), "hit_share": round(hits[g] / total, 4), "expected": round(1e4 * expected[g] / inside[g], 2), "observed": round(1e4 * hits[g] / inside[g], 2), "error": round(1e4 * math.sqrt(spread[g]) / inside[g], 2)}
            for g in scoring.GRADES
        ]

    everyone = register.spots(test)
    out: dict[str, Any] = {
        "n_test": len(test),
        "n_linked": sum(bool(found.get(f["id"])) for f in test),
        "n_registered": round(sum(w for _, _, _, w in everyone)),
        "buildings": round(whole / len(years[1])),
        "expected_fires": round(sum(values.rate(i, k) * n for i, k, n in homes)),
        "every_fire": rank(everyone, values.rate),
        "targets": {},
    }
    for t in learned:
        known = fire_data.labelled(test, t)
        hits = [f for f, y in zip(known, fire_data.labels(known, t, limits)) if y]
        cases, both = register.spots(hits), partial(values.yearly, t)
        ranked = {"rate": rank(cases, values.rate), "damage": rank(cases, partial(values.share, t)), "both": rank(cases, both)}
        total = sum(w for _, _, _, w in cases)
        out["targets"][t] = {
            "n_hits": len(hits),
            "n_linked": sum(bool(found.get(f["id"])) for f in hits),
            "registered_hits": round(total),
            "expected_hits": round(sum(both(i, k) * n for i, k, n in homes)),
            "mean": round(1e4 * total / whole, 2),
            "ranking": ranked,
            "grades": by_grade(cases, both),
            "linked_only": {k: r[k] for r in (rank(register.spots(hits, alike=False), both),) for k in ("auc", "capture")},
        }
        if recorded:
            share = recorded_shares(recorded[t], train)
            plain = lambda i, k: values.rate(i, k) * share(i)  # noqa: B023, E731
            out["targets"][t]["recorded"] = {"auc": rank(cases, plain)["auc"], "expected_hits": round(sum(plain(i, k) * n for i, k, n in homes)), "grades": by_grade(cases, plain)}
    return out


def learn_yearly(train: list[dict[str, Any]], limits: dict[str, Any], tests: list[dict[str, Any]], info: dict[str, Any], c: dict[str, float]) -> dict[str, scoring.Model]:
    """'1년 동안'의 피해율 모형."""
    return {t: annual.learn(annual.place(train, t, limits), info["frequent_items"], passed_rules(tests, t), c[t])[0] for t in TARGETS}


# ───────────── 5. 해마다 다시 배우기 ─────────────
def next_year(job: tuple[int, dict[str, float], dict[str, float], dict[str, float], dict[str, float]]) -> dict[str, Any]:
    """2020년부터 전해까지 배워 그해를 채점한다."""
    year, c, map_c, year_c, slopes = job
    fires = _load()
    train, test = fire_data.by_years(fires, range(TRAIN_YEARS[0], year)), fire_data.by_years(fires, [year])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    out: dict[str, Any] = {"train_years": [TRAIN_YEARS[0], year - 1], "test_year": year, "tuned": year in TRAIN_YEARS, "n_train": len(train), "n_test": len(test), "limits": limits, "targets": {}}
    combos = at_fire.combos(train)
    for t in TARGETS:
        learn, check = fire_data.labelled(train, t), fire_data.labelled(test, t)
        y_train, y = fire_data.labels(learn, t, limits), fire_data.labels(check, t, limits)
        rules = passed_rules(tests, t)
        model = scoring.fit_model(learn, y_train, info["frequent_items"], rules, c[t])[0]
        lifts, table = baselines.single_lifts(learn, y_train), baselines.RuleTable(rules, t)
        scores = {
            "pcy": [model.linear(f["basket"]) for f in check],
            "single": [baselines.best_single(f["basket"], lifts) for f in check],
            "team": [table.old_points(f["basket"]) + baselines.old_structure_points(f["basket"]) for f in check],
        }
        kept = retention(tests, test, t, limits, (year,))["passed"]
        on_map = at_fire.check(at_fire.learn(at_fire.place(train, t, limits), info["frequent_items"], rules, map_c[t])[0], combos, at_fire.place(test, t, limits))
        out["targets"][t] = {
            "base_rate": round(sum(y) / len(y), 4),
            **{k: {m: v for m, v in metrics.rank_summary(s, y).items() if m in ("auc", "top10_rate")} for k, s in scores.items()},
            "map": {k: on_map[k] for k in ("auc", "top10_rate", "grades")},
            "rules": {k: kept[k] for k in ("n", "lift_above_1", "significant_again")},
        }
    nation = nation_wide(train, test, (tuple(range(TRAIN_YEARS[0], year)), (year,)), learn_yearly(train, limits, tests, info, year_c), slopes, limits)["targets"]
    for t in TARGETS:
        out["targets"][t]["nation"] = {k: {"auc": r["auc"], "capture_10%": r["capture"]["10%"]} for k, r in nation[t]["ranking"].items()}
        out["targets"][t]["nation"]["top"] = {k: nation[t]["grades"][0][k] for k in ("expected", "observed", "error")}
        out["targets"][t]["nation"]["total"] = {k: nation[t][k] for k in ("expected_hits", "registered_hits")}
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
            "pcy": ("PCY 점수: 빈발 항목 + 통과 규칙, 로지스틱 회귀", [model.linear(f["basket"]) for f in train], [model.linear(f["basket"]) for f in test]),
            "with_region": ("PCY 점수에 시도를 더한 것", [regional.linear(f["basket"]) for f in with_region[0]], [regional.linear(b) for b in with_region[1]]),
            "items_only": ("규칙을 뺀 PCY 점수 (항목만)", [plain.linear(f["basket"]) for f in train], [plain.linear(f["basket"]) for f in test]),
            "tree": (f"결정 트리 (깊이 {depth})", [decision_tree.predict(tree, f["basket"]) for f in train], [decision_tree.predict(tree, f["basket"]) for f in test]),
            "best_rule": ("걸린 규칙 가운데 가장 큰 향상도", [table.best(f["basket"]) for f in train], [table.best(f["basket"]) for f in test]),
            "single": ("조건 하나의 가장 큰 향상도", [baselines.best_single(f["basket"], lifts) for f in train], [baselines.best_single(f["basket"], lifts) for f in test]),
            "team": ("연구팀의 예전 배점 (PCY 60 + 구조 10)", [team(f["basket"]) for f in train], [team(f["basket"]) for f in test]),
            "official": ("공식 기준 해당 개수 (0~4)", official["train"], official["test"]),
        }
        rows, probs = {}, {}
        for key, (label, on_train, on_test) in methods.items():
            if key in ("pcy", "with_region", "items_only"):
                probs[key] = [scoring.sigmoid(z) for z in on_test]
            elif key == "tree":
                probs[key] = on_test
            else:  # 확률이 아닌 점수는 학습 기간의 피해율로 바꾼다
                steps = baselines.isotonic(on_train, y_train)
                memo = {s: baselines.calibrated(steps, s) for s in set(on_test)}
                probs[key] = [memo[s] for s in on_test]
            rows[key] = {"label": label, **metrics.rank_summary(on_test, y), "auc_within_sido": round(metrics.within_auc(on_test, y, [f["sido"] for f in test]), 4), "train_auc": round(metrics.roc_auc(metrics.groups(on_train, y_train)), 4), **metrics.probability_summary(probs[key], y)}
        scores = methods["pcy"][2]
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
            "spearman": {k: round(metrics.spearman(scores, methods[k][2]), 3) for k in methods if k != "pcy"},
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
    combos, recorded_combos = at_fire.combos(everyone), scoring.Combos.from_fires(everyone)
    report["map"] = {"targets": {}}
    for t in TARGETS:
        rules, cases = passed_rules(tests, t), at_fire.place(every_test, t, limits)
        model = at_fire.learn(at_fire.place(everyone, t, limits), info["frequent_items"], rules, chosen["map_c"][t]["chosen"])[0]
        others = {"recorded": at_fire.check(models[t], recorded_combos, cases), "by_record": at_fire.check(models[t], None, at_fire.as_recorded(cases, every_test))}
        report["map"]["targets"][t] = now = {
            "c": model.spec["c"],
            **at_fire.check(model, combos, cases),
            **{name: {k: r[k] for k in ("auc", "top10_rate", "brier", "calibration_error", "mean_predicted", "grades")} for name, r in others.items()},
            "hidden": hide_and_score(model, combos, cases),
        }
        for label, r in (("대장의 조건으로 배움", now), ("화재 기록의 계수를 그대로", others["recorded"]), ("같은 화재를 화재 기록의 조건으로", others["by_record"])):
            print(f"      [{TARGET_NAMES[t]}] 지도 점수, {label}: AUC {r['auc']:.4f}  Brier {r['brier']:.5f}  등급별 예측 → 실제: " + "  ".join(f"{g['grade']} {g['predicted']:.1%} → {g['rate']:.1%}±{g['error']:.1%}" for g in r["grades"]))
        print("        속성을 가렸을 때 AUC (빈칸으로 두기 → 비율 평균): " + "  ".join(f"{k} {r['empty']['auc']:.3f}→{r['average']['auc']:.3f}" for k, r in now["hidden"].items()))
    yearly = learn_yearly(everyone, limits, tests, info, {t: chosen["year_c"][t]["chosen"] for t in TARGETS})
    report["nation"] = nation = nation_wide(everyone, every_test, (TRAIN_YEARS, TEST_YEARS), yearly, {t: chosen["year_c"][t]["slope"] for t in TARGETS}, limits, models)
    print(f"      건축물대장 {nation['buildings']:,}동 속의 순위. 모든 화재: AUC {nation['every_fire']['auc']:.4f}, 상위 10% 건물이 담은 화재 {nation['every_fire']['capture']['10%']:.1%}")
    for t, row in nation["targets"].items():
        print(f"      [{TARGET_NAMES[t]}] 전국 건물 AUC / 상위 10% 건물이 담은 피해: " + "  ".join(f"{RANKINGS[k].split(' (')[0]} {r['auc']:.4f} / {r['capture']['10%']:.1%}" for k, r in row["ranking"].items()) + f"  (대장에 이어진 화재 {row['n_linked']:,}/{row['n_hits']:,}건)")
        for name, part in (("", row), ("화재 기록의 계수를 그대로 쓰면 ", row["recorded"])):
            print(f"        {name}1만 동당 연간 예상 → 실제: " + "  ".join(f"{g['grade']} {g['expected']} → {g['observed']} (피해의 {g['hit_share']:.0%})" for g in part["grades"]))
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
    settings = tuple({t: chosen[kind][t][name] for t in TARGETS} for kind, name in (("c", "chosen"), ("map_c", "chosen"), ("year_c", "chosen"), ("year_c", "slope")))
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        report["yearly"] = list(pool.map(next_year, [(year, *settings) for year in range(TRAIN_YEARS[0] + 2, TEST_YEARS[-1] + 1)]))
    for row in report["yearly"]:
        print(f"      {row['train_years'][0]}-{row['train_years'][1]} → {row['test_year']}: " + "  ".join(f"{TARGET_NAMES[t]} AUC {v['pcy']['auc']:.4f} (지도 {v['map']['auc']:.4f}) 상위10% {v['pcy']['top10_rate']:.1%} 규칙 {v['rules']['lift_above_1']}/{v['rules']['n']}" for t, v in row["targets"].items()))
    fire_data.save_json(REPORT_NAME, report)
    print(f"저장: data/{REPORT_NAME}")


if __name__ == "__main__":
    main()
