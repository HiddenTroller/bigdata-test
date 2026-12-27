"""화재 원기록·결측 처리만 바꾼 대조군·지도 공통용도 학습을 분리해 시간 순서대로 검증한다.

실주소와 대장의 연결 정확도는 이 화재 이력만으로 측정할 수 없다.
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from statistics import mean

from scripts import building_codes, fire_data as fd, metrics, scoring
from scripts.mine_pcy_bonferroni_rules import derive_rules, passed_rules
from scripts.validate_scores import C_GRID, grade_table, retention

USES = {frozenset(v) for v in building_codes.USE_ITEMS.values()} | {frozenset()}
NEAR = frozenset([fd.NEIGHBORHOOD_ITEM])
OLD_USES = USES | {NEAR | frozenset(building_codes.RESTAURANT_ITEMS)}


def use_of(b):
    return frozenset(x for x in b if fd.dimension(x) in fd.USE_DIMENSIONS)


def project(b):
    """지도와 공유 가능한 분류만 남긴다. 근린생활시설은 업종으로 나누지 않는다."""
    use = use_of(b)
    if fd.NEIGHBORHOOD_ITEM in use:
        return (b - use) | NEAR
    return b if use in USES else b - use


def common(fires, edges=fd.AREA_EDGES):
    memo = {}
    out = []
    for f in fires:
        b = f["basket"]
        if b not in memo:
            memo[b] = project(b)
        new = memo[b]
        if tuple(edges) != fd.AREA_EDGES:
            # 연도별 시험 내부에서만 쓰는 순서형 구간. 실제 경계는 결과에 따로 기록한다.
            new = new.difference(fd.AREA_ITEMS)
            if f["area"] and f["area"] > 0:
                new = new | {fd.AREA_ITEMS[sum(f["area"] >= v for v in edges)]}
        out.append(dict(f, basket=new))
    return out


def split(b):
    env = frozenset(i for i in b if fd.dimension(i) in fd.ENV_DIMENSIONS)
    return b - env, env


def scored(model, combos, test):
    memo = {}
    for f in test:
        b = f["basket"]
        if b not in memo:
            memo[b] = scoring.evaluate(model, combos, *split(b))
    return [memo[f["basket"]] for f in test]


def summary(results, labels):
    keep = [(r, y) for r, y in zip(results, labels, strict=True) if r is not None]
    p = [r["probability"] for r, _ in keep]
    y = [v for _, v in keep]
    return dict(n=len(y), held=len(labels)-len(y), held_hits=sum(labels)-sum(y),
                grades=grade_table([r["grade"] for r, _ in keep], y),
                score_auc=round(metrics.roc_auc(metrics.groups([r["score"] for r, _ in keep], y)), 4),
                **metrics.rank_summary(p, y), **metrics.probability_summary(p, y))


def annual(year):
    """연도별 내부·외부 평가 후보를 모두 계산하고 rolling에서 과거 결과만으로 선택한다."""
    raw = fd.load_building_fires()[1]
    train = [f for f in raw if f["year"] < year]
    areas = sorted(f["area"] for f in train if f["area"])
    edges = tuple(round(areas[len(areas)*i//4]) for i in (1, 2, 3))
    train = common(train, edges)
    test = common([f for f in raw if f["year"] == year], edges)
    limits = fd.damage_limits(train)
    rules, info = derive_rules(train, limits)
    combos = scoring.Combos.from_fires(train)
    result = {}
    for t in fd.TARGETS:
        y_train = fd.labels(train, t, limits)
        y = fd.labels(test, t, limits)
        start, curve = None, {}
        for c in C_GRID:
            m, start = scoring.fit_model(train, y_train, info["frequent_items"], passed_rules(rules, t), c, start)
            scoring.attach_cuts(m, train)
            rows = scored(m, combos, test)
            valid = [(r["probability"], v) for r, v in zip(rows, y) if r]
            probs, flags = zip(*valid)
            curve[c] = dict(auc=metrics.roc_auc(metrics.groups(probs, flags)), held=len(y)-len(flags))
        result[t] = curve
    print("연도별 계산 완료", year, edges, flush=True)
    return dict(year=year, edges=edges, curves=result)


def rolling():
    with ProcessPoolExecutor(max_workers=3) as pool:
        folds = list(pool.map(annual, range(2021, 2026)))

    def choose(t, end):
        auc = {c: mean(f["curves"][t][c]["auc"] for f in folds if f["year"] <= end) for c in C_GRID}
        return max(C_GRID, key=lambda c: (auc[c], -c))

    history = []
    for f in folds[1:]:
        end = f["year"] - 1
        row = dict(test_year=end+1, train_end=end, selection_end=end, area_end=end, edges=f["edges"], targets={})
        for t in fd.TARGETS:
            c = choose(t, end)
            values = f["curves"][t][c]
            row["targets"][t] = dict(c=c, auc=round(values["auc"], 4), held=values["held"])
        history.append(row)
    return dict(yearly=history, c={t: choose(t, 2023) for t in fd.TARGETS},
                cv={t: {str(c): round(mean(f["curves"][t][c]["auc"] for f in folds[:3]), 7)
                        for c in C_GRID} for t in fd.TARGETS})


def evaluate(raw, selection, original):
    train, test = (fd.by_years(raw, years) for years in (fd.TRAIN_YEARS, fd.TEST_YEARS))
    limits = fd.damage_limits(train)
    projected = common(test)
    uses = Counter(use_of(f["basket"]) for f in test)
    report = dict(**selection, train_n=len(train), test_n=len(test), limits=limits,
                  unsupported_before=sum(n for k, n in uses.items() if k not in OLD_USES),
                  unsupported_after=sum(use_of(f["basket"]) not in USES for f in projected),
                  dropped_use=sum(bool(use_of(a["basket"])) and not use_of(b["basket"]) for a, b in zip(test, projected)),
                  unknown_use=sum(not use_of(f["basket"]) for f in projected), targets={})
    near = [i for i, f in enumerate(test) if fd.NEIGHBORHOOD_ITEM in f["basket"] and "장소중:음식점" not in f["basket"]]
    for legacy in (True, False):
        learn, check = (train, test) if legacy else (common(train), projected)
        rules, info = derive_rules(learn, limits)
        combos = scoring.Combos.from_fires(learn)
        for t in fd.TARGETS:
            c = original["selection"]["c"][t]["chosen"] if legacy else selection["c"][t]
            m, _ = scoring.fit_model(learn, fd.labels(learn,t,limits), info["frequent_items"], passed_rules(rules,t), c)
            scoring.attach_cuts(m, learn)
            y = fd.labels(check, t, limits)
            rows = scored(m, combos, check)
            out = report["targets"].setdefault(t, {})
            if legacy:
                baseline = [dict(grade=m.grade(f["basket"]), probability=m.probability(f["basket"]),
                                 score=m.score(f["basket"])) if r else None for f,r in zip(check,rows)]
                out["raw"] = summary(baseline,y)
                out["imputed"] = summary(rows,y)
                out["changed"] = sum(a["grade"] != b["grade"] for a,b in zip(baseline,rows) if a)
                out["near"] = dict(n=len(near), observed=mean(y[i] for i in near),
                                  old=mean(rows[i]["probability"] for i in near),
                                  stripped=mean(scoring.evaluate(m,combos,*split(projected[i]["basket"]))["probability"] for i in near))
            else:
                out["common"] = summary(rows,y)
                out["near"]["new"] = mean(rows[i]["probability"] for i in near)
                out["retention"] = retention(rules, check, t, limits)
                out["coverage"] = []
                for n in range(6):
                    ids = [i for i,f in enumerate(check) if sum(map(bool,scoring.split_groups(f["basket"]))) == n]
                    if ids:
                        out["coverage"].append(dict(known=n, n=len(ids), hits=sum(y[i] for i in ids),
                            predicted=mean(rows[i]["probability"] for i in ids) if n else None))
                print(t, out["changed"], out["common"]["score_auc"], out["near"], flush=True)
    return report
