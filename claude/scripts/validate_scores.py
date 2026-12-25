"""지도 점수가 '본 적 없는 미래 화재'에서도 맞는지 시간 분할로 검증한다.

절차 (시험 기간 정보는 어떤 결정에도 쓰지 않는다)
1. 결정 트리 깊이 고르기: 2020-2023년 안에서 한 해를 빼고 학습 → 뺀 해로 채점하기를 네 번 되풀이해 평균 AUC로 고른다.
2. 본 검증: 2020-2023년 건축물 화재로 대형 재산피해 기준·규칙·점수표·트리를 만들고
   2024-2025년 건축물 화재에 그대로 적용한다.
   규칙 생성(derive_rules)과 점수 계산(scoring)은 지도에 쓰는 함수와 같은 함수다.
3. 규칙이 미래에도 유지되는지 센다 (본페로니 통과군과 기각군을 따로).

결과: data/validation_report.json, docs/validation.md
실행: python scripts/validate_scores.py   (표준 라이브러리만 사용)
"""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import decision_tree, fire_data, scoring  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, derive_rules, fisher_greater  # noqa: E402

TRAIN_YEARS, TEST_YEARS = (2020, 2021, 2022, 2023), (2024, 2025)
DEPTHS = range(2, 11)
BOOTSTRAP = 1000
SEED = 20261225
NAMES = {"prop": "대형 재산피해", "cas": "인명피해"}
DOC_OUT = ROOT_DIR / "docs" / "validation.md"


# ───────────── 평가 지표 ─────────────
def _groups(scores: Sequence[float], labels: Sequence[bool]) -> list[tuple[float, int, int]]:
    """점수 내림차순 (점수, 피해 수, 비피해 수). 같은 점수는 한 묶음."""
    pos: Counter[float] = Counter()
    neg: Counter[float] = Counter()
    for s, y in zip(scores, labels):
        if y:
            pos[s] += 1
        else:
            neg[s] += 1
    return [(s, pos[s], neg[s]) for s in sorted(pos.keys() | neg.keys(), reverse=True)]


def auc_from_groups(groups: Sequence[tuple[float, int, int]]) -> float:
    n_pos, n_neg = sum(g[1] for g in groups), sum(g[2] for g in groups)
    wins, neg_seen = 0.0, 0
    for _, p, q in groups:
        wins += p * (n_neg - neg_seen - q) + 0.5 * p * q
        neg_seen += q
    return wins / (n_pos * n_neg)


def average_precision(groups: Sequence[tuple[float, int, int]]) -> float:
    n_pos = sum(g[1] for g in groups)
    tp = seen = 0
    ap = 0.0
    for _, p, q in groups:
        tp += p
        seen += p + q
        ap += (p / n_pos) * (tp / seen)
    return ap


def top_rate(groups: Sequence[tuple[float, int, int]], share: float = 0.10) -> float:
    """점수 상위 share 화재 중 실제 피해 비율. 경계에 걸친 동점 묶음은 필요한 만큼만 비례로 센다."""
    want = share * sum(g[1] + g[2] for g in groups)
    taken = hits = 0.0
    for _, p, q in groups:
        size = p + q
        use = min(size, want - taken)
        hits += p * use / size
        taken += use
        if taken >= want:
            break
    return hits / want


def summarize(scores: Sequence[float], labels: Sequence[bool]) -> dict[str, Any]:
    g = _groups(scores, labels)
    base = sum(labels) / len(labels)
    top = top_rate(g)
    return {
        "auc": round(auc_from_groups(g), 4),
        "pr_auc": round(average_precision(g), 4),
        "top10_rate": round(top, 4),
        "top10_vs_base": round(top / base, 2),
        "distinct_scores": len(g),
    }


def bootstrap_diff(a: Sequence[float], b: Sequence[float], labels: Sequence[bool], rounds: int = BOOTSTRAP) -> dict[str, Any]:
    """같은 화재를 다시 뽑아 가며 잰 점수 a의 AUC, 그리고 (a − b) 차이의 95% 구간."""
    cells = Counter(zip(a, b, labels))
    keys = list(cells)
    weights = [cells[k] for k in keys]
    n = len(labels)
    rng = random.Random(SEED)
    cum = []
    total = 0
    for w in weights:
        total += w
        cum.append(total)

    def groups(draw: Counter[int], idx: int) -> list[tuple[float, int, int]]:
        pos: Counter[float] = Counter()
        neg: Counter[float] = Counter()
        for k, c in draw.items():
            key = keys[k]
            (pos if key[2] else neg)[key[idx]] += c
        return [(s, pos[s], neg[s]) for s in sorted(pos.keys() | neg.keys(), reverse=True)]

    aucs, d_auc, d_top = [], [], []
    for _ in range(rounds):
        draw = Counter(rng.choices(range(len(keys)), cum_weights=cum, k=n))
        ga, gb = groups(draw, 0), groups(draw, 1)
        auc_a = auc_from_groups(ga)
        aucs.append(auc_a)
        d_auc.append(auc_a - auc_from_groups(gb))
        d_top.append(top_rate(ga) - top_rate(gb))

    def ci(xs: list[float]) -> list[float]:
        xs = sorted(xs)
        return [round(xs[int(0.025 * rounds)], 4), round(xs[int(0.975 * rounds) - 1], 4)]

    return {"auc_ci95": ci(aucs), "auc_diff_ci95": ci(d_auc), "top10_diff_ci95": ci(d_top)}


# ───────────── 비교 기준 ─────────────
def single_item_lifts(fires: list[dict[str, Any]], labels: Sequence[bool]) -> dict[str, float]:
    base = sum(labels) / len(labels)
    total: Counter[str] = Counter()
    pos: Counter[str] = Counter()
    for f, y in zip(fires, labels):
        total.update(f["basket"])
        if y:
            pos.update(f["basket"])
    floor = 0.01 * len(fires)
    return {it: (pos[it] / n) / base for it, n in total.items() if n >= floor}


def by_years(fires: list[dict[str, Any]], years: tuple[int, ...]) -> list[dict[str, Any]]:
    return [f for f in fires if f["year"] in years]


def labels_for(fires: list[dict[str, Any]], key: str, threshold: float) -> list[bool]:
    return [f["prop"] >= threshold for f in fires] if key == "prop" else [f["cas"] > 0 for f in fires]


def tree_input(fires: list[dict[str, Any]], key: str) -> list[set[str]]:
    return [decision_tree.casualty_basket(f) for f in fires] if key == "cas" else [set(f["basket"]) for f in fires]


# ───────────── 규칙이 미래에도 유지되나 ─────────────
def retention(tests: list[dict[str, Any]], test_fires: list[dict[str, Any]], key: str, threshold: float) -> dict[str, Any]:
    n = len(test_fires)
    y = labels_for(test_fires, key, threshold)
    base = sum(y) / n
    year_base = {yr: sum(v for v, f in zip(y, test_fires) if f["year"] == yr) / sum(f["year"] == yr for f in test_fires) for yr in TEST_YEARS}
    groups = {
        "passed": [t for t in tests if t[f"pass_{key}"]],
        "rejected": [t for t in tests if t[f"lift_{key}"] > 1 and not t[f"pass_{key}"]],
    }
    wanted = {tuple(sorted(t["items"])) for g in groups.values() for t in g}
    total: Counter[tuple] = Counter()
    pos: Counter[tuple] = Counter()
    for f, flag in zip(test_fires, y):
        items = sorted(f["basket"])
        for i, a in enumerate(items):
            for b in items[i + 1 :]:
                if (a, b) in wanted:
                    for k in ((a, b), (a, b, f["year"])):
                        total[k] += 1
                        pos[k] += flag
    out: dict[str, Any] = {}
    for name, group in groups.items():
        lifts, again, each_year = [], 0, 0
        for t in group:
            pair = tuple(sorted(t["items"]))
            lifts.append((t[f"lift_{key}"], pos[pair] / total[pair] / base if total[pair] else 0.0))
            again += fisher_greater(pos[pair], total[pair], sum(y), n) < ALPHA / len(group)
            each_year += all(
                total[(*pair, yr)] and pos[(*pair, yr)] / total[(*pair, yr)] > year_base[yr] for yr in TEST_YEARS
            )
        out[name] = {
            "n": len(group),
            "future_lift_above_1": sum(b > 1 for _, b in lifts),
            "future_lift_above_1_each_year": each_year,
            "future_significant_again": again,
            "mean_lift_train": round(sum(a for a, _ in lifts) / len(lifts), 2) if lifts else None,
            "mean_lift_future": round(sum(b for _, b in lifts) / len(lifts), 2) if lifts else None,
        }
    return out


def grade_table(grades: Sequence[str], labels: Sequence[bool]) -> list[dict[str, Any]]:
    base = sum(labels) / len(labels)
    n, pos = Counter(grades), Counter(g for g, y in zip(grades, labels) if y)
    return [
        {"grade": g, "n": n[g], "share": round(n[g] / len(grades), 4), "rate": round(pos[g] / n[g], 4), "vs_base": round(pos[g] / n[g] / base, 2)}
        for g in scoring.GRADES
        if n[g]
    ]


# ───────────── 실행 ─────────────
def choose_depths(fires: list[dict[str, Any]]) -> dict[str, Any]:
    """학습 기간 안에서만 연도별 교차검증을 해서 깊이를 고른다. 평균이 같으면 얕은 쪽."""
    sums = {key: dict.fromkeys(DEPTHS, 0.0) for key in scoring.TARGETS}
    for held_out in TRAIN_YEARS:
        tr = by_years(fires, tuple(y for y in TRAIN_YEARS if y != held_out))
        va = by_years(fires, (held_out,))
        threshold = fire_data.large_damage_threshold(tr)
        for key in scoring.TARGETS:
            yva = labels_for(va, key, threshold)
            tree, vocab = decision_tree.train(tree_input(tr, key), labels_for(tr, key, threshold), max(DEPTHS))
            paths = [decision_tree.rates_by_depth(tree, b, vocab) for b in tree_input(va, key)]
            for d in DEPTHS:
                sums[key][d] += auc_from_groups(_groups([p[min(d, len(p) - 1)] for p in paths], yva))
    out: dict[str, Any] = {"method": "2020-2023년 연도별 교차검증 평균 AUC", "auc_by_depth": {}, "chosen": {}}
    for key in scoring.TARGETS:
        curve = {d: round(v / len(TRAIN_YEARS), 4) for d, v in sums[key].items()}
        out["auc_by_depth"][key] = curve
        out["chosen"][key] = max(DEPTHS, key=lambda d: (curve[d], -d))
        print(f"      {NAMES[key]} 트리: " + " ".join(f"깊이{d}={a:.4f}" for d, a in curve.items()) + f" → {out['chosen'][key]}")
    return out


def main() -> None:
    print("[1/4] 원자료 읽기")
    _, fires = fire_data.load_building_fires()
    print("[2/4] 트리 깊이 고르기 (2020-2023 연도별 교차검증)")
    depths = choose_depths(fires)

    print("[3/4] 2020-2023 규칙·점수표·트리 → 2024-2025 화재")
    train, test = by_years(fires, TRAIN_YEARS), by_years(fires, TEST_YEARS)
    threshold = fire_data.large_damage_threshold(train)
    rules, info = derive_rules(train, threshold)
    tests = info.pop("tests")
    scoring.attach_property_scores(rules, [f["basket"] for f in train])
    print(f"      학습 {len(train):,}건 / 시험 {len(test):,}건, 대형 재산피해 {threshold:,.0f}천원 이상, 규칙 {len(rules)}개")

    report: dict[str, Any] = {
        "train_years": list(TRAIN_YEARS),
        "test_years": list(TEST_YEARS),
        "n_train": len(train),
        "n_test": len(test),
        "large_damage_threshold_thousand_krw": round(threshold),
        "bonferroni_train": info["bonferroni"],
        "tree_depth": depths,
        "bootstrap_rounds": BOOTSTRAP,
        "targets": {},
    }
    no_weather = [r for r in rules if not any(fire_data.dimension(i) in ("습도", "풍속") for i in r["items"])]
    for key in scoring.TARGETS:
        ytr, y = labels_for(train, key, threshold), labels_for(test, key, threshold)
        indexed = scoring.index_rules(rules, key)
        indexed_nw = scoring.index_rules(no_weather, key)
        singles = single_item_lifts(train, ytr)
        depth = depths["chosen"][key]
        tree, vocab = decision_tree.train(tree_input(train, key), ytr, depth)
        xte = tree_input(test, key)
        tree_scores = [decision_tree.predict(tree, b, vocab) for b in xte]
        rule_scores = [scoring.best_lift(f["basket"], indexed, key) or 0.0 for f in test]
        if key == "prop":
            results = [scoring.property_result(f["basket"], indexed) for f in test]
            map_scores, grades = [s for s, _ in results], [g for _, g in results]
        else:
            ordered = sorted(decision_tree.predict(tree, b, vocab) for b in tree_input(train, key))
            map_scores, grades = tree_scores, [scoring.quintile_grade(v, ordered) for v in tree_scores]
        single_scores = [max((singles.get(it, 0.0) for it in f["basket"]), default=0.0) for f in test]
        methods = {
            "map": ("지도 점수", map_scores),
            "rules": ("PCY + 본페로니 규칙의 최고 향상도", rule_scores),
            "rules_no_weather": ("PCY + 본페로니 규칙에서 습도·풍속 규칙을 뺀 것", [scoring.best_lift(f["basket"], indexed_nw, key) or 0.0 for f in test]),
            "single": ("단순 기준: 조건 하나의 최고 향상도 (쌍 없음)", single_scores),
            "tree": (f"결정 트리 (깊이 {depth}{', 연면적 포함' if key == 'cas' else ''})", tree_scores),
        }
        if key == "cas":  # 피해 종류마다 점수를 따로 두는 까닭
            by_prop = scoring.index_rules(rules, "prop")
            methods["other_target"] = ("재산피해 점수를 인명피해에 그대로 쓰면", [scoring.property_result(f["basket"], by_prop)[0] for f in test])
        res = {k: {"label": label, **summarize(v, y)} for k, (label, v) in methods.items()}
        res["map"].update(bootstrap_diff(map_scores, single_scores, y))
        report["targets"][key] = {
            "name": NAMES[key],
            "map_method": "rules" if key == "prop" else "tree",
            "n_positive": sum(y),
            "base_rate": round(sum(y) / len(y), 4),
            "methods": res,
            "grades": grade_table(grades, y),
            "retention": retention(tests, test, key, threshold),
        }
        print(f"      [{NAMES[key]}] 기본 비율 {sum(y) / len(y):.2%}")
        for m in res.values():
            print(f"        {m['label']:<38} AUC {m['auc']:.4f}  PR-AUC {m['pr_auc']:.4f}  상위10% {m['top10_rate']:.1%} ({m['top10_vs_base']}배)")
        print(f"        지도 - 단순 기준: AUC 차이 95% 구간 {res['map']['auc_diff_ci95']}, 상위10% 차이 {res['map']['top10_diff_ci95']}")
        print("        등급별 실제 피해: " + " ".join(f"{g['grade']}={g['rate']:.1%}" for g in report["targets"][key]["grades"]))
        for g, r in report["targets"][key]["retention"].items():
            print(f"        {g}: {r}")

    print("[4/4] 저장")
    dest = fire_data.DATA_DIR / fire_data.VALIDATION_NAME
    dest.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    DOC_OUT.parent.mkdir(exist_ok=True)
    DOC_OUT.write_text(render_markdown(report), encoding="utf-8")
    print(f"      data/{dest.name}, docs/{DOC_OUT.name}")


def render_markdown(rep: dict[str, Any]) -> str:
    b = rep["bonferroni_train"]
    lines = [
        "# 시간 분할 검증 결과",
        "",
        "> `python scripts/validate_scores.py`가 만든 문서입니다. 손으로 고치지 말고 스크립트를 다시 돌리세요.",
        "",
        f"- 학습: {rep['train_years'][0]}-{rep['train_years'][-1]}년 건축물 화재 {rep['n_train']:,}건",
        f"- 시험: {rep['test_years'][0]}-{rep['test_years'][-1]}년 건축물 화재 {rep['n_test']:,}건 (학습·기준 선택에 쓰지 않음)",
        f"- 대형 재산피해: {rep['large_damage_threshold_thousand_krw']:,}천원 이상 (학습 기간 건축물 화재의 상위 5% 경계)",
        f"- 본페로니: {b['n_pairs']}쌍 × 2종 = {b['n_tests']}회 검정, 유의수준 {b['alpha_adjusted']:.3g}",
        "- 점수는 '불이 났을 때 큰 피해로 번질 가능성'의 순위이며, 불이 날 확률이 아닙니다.",
        "",
    ]
    for t in rep["targets"].values():
        m = t["methods"]["map"]
        lines += [
            f"## {t['name']} (시험 기간 기본 비율 {t['base_rate']:.2%}, {t['n_positive']:,}건)",
            "",
            "| 방법 | ROC-AUC | PR-AUC | 상위 10% 실제 피해 비율 | 평균 대비 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for r in t["methods"].values():
            lines.append(f"| {r['label']} | {r['auc']:.4f} | {r['pr_auc']:.4f} | {r['top10_rate']:.1%} | {r['top10_vs_base']:.2f}배 |")
        lines += [
            "",
            f"- 지도 점수 AUC의 95% 구간: {m['auc_ci95'][0]:.3f}–{m['auc_ci95'][1]:.3f} (부트스트랩 {rep['bootstrap_rounds']:,}회)",
            f"- 단순 기준과의 차이 95% 구간: AUC {m['auc_diff_ci95'][0]:+.4f} ~ {m['auc_diff_ci95'][1]:+.4f}, 상위 10% 비율 {m['top10_diff_ci95'][0]:+.1%} ~ {m['top10_diff_ci95'][1]:+.1%}",
            "",
            "| 등급 | 시험 화재 수 | 실제 피해 비율 | 평균 대비 |",
            "| --- | --- | --- | --- |",
        ]
        lines += [f"| {g['grade']} | {g['n']:,} | {g['rate']:.2%} | {g['vs_base']:.2f}배 |" for g in t["grades"]]
        lines += [
            "",
            "| 규칙 묶음 (학습 기간) | 규칙 수 | 미래에도 향상도 > 1 | 두 해 각각 > 1 | 미래 자료로 다시 유의 | 평균 향상도 학습 → 미래 |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for key, label in (("passed", "본페로니 통과"), ("rejected", "본페로니 기각 (향상도 > 1)")):
            r = t["retention"][key]
            lines.append(
                f"| {label} | {r['n']} | {r['future_lift_above_1']} ({r['future_lift_above_1'] / r['n']:.1%}) | {r['future_lift_above_1_each_year']} "
                f"| {r['future_significant_again']} | {r['mean_lift_train']} → {r['mean_lift_future']} |"
            )
        lines.append("")
    d = rep["tree_depth"]
    lines += ["## 결정 트리 깊이", "", "2020-2023년 가운데 한 해를 빼고 학습해 그 해로 채점하기를 네 번 되풀이한 평균 AUC가 가장 높은 깊이를 골랐습니다.", ""]
    depth_keys = list(d["auc_by_depth"]["prop"])
    lines += ["| 깊이 | " + " | ".join(str(k) for k in depth_keys) + " | 고른 값 |", "| --- |" + " --- |" * (len(depth_keys) + 1)]
    for key in scoring.TARGETS:
        lines.append(f"| {NAMES[key]} | " + " | ".join(f"{v:.4f}" for v in d["auc_by_depth"][key].values()) + f" | {d['chosen'][key]} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
