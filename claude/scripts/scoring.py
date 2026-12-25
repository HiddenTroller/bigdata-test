"""지도 점수 계산 (static/scoring.js와 같은 계산. tests/test_scoring_parity.py가 두 구현의 결과를 맞춰 본다).

사람이 정한 배점·가중치·등급 경계를 쓰지 않는다.
- 재산피해 값  = 건물에 걸린 '대형 재산피해' 통과 규칙 중 가장 큰 향상도. 걸린 규칙이 없으면 규칙 없음.
- 인명피해 값  = 결정 트리에서 건물이 도착한 잎의 인명피해 비율.
- 점수(0~100) = 과거 건축물 화재 가운데 이 값보다 낮은 화재의 비율(%). 즉 백분위.
- 등급        = 재산: 규칙에 걸린 화재를 향상도 순으로 4등분해 A~D, 규칙이 없으면 E.
                인명: 모든 화재를 잎 비율 순으로 5등분해 A~E. 같은 잎의 화재는 그 묶음의 가운데 순위로 정한다.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import Any, Iterable, Sequence

GRADES = ("A", "B", "C", "D", "E")
TARGETS = ("prop", "cas")


def index_rules(rules: Iterable[dict[str, Any]], target: str) -> dict[tuple[str, str], dict[str, Any]]:
    """해당 피해 종류의 검정을 통과한 규칙만 (항목, 항목) → 규칙으로 정리한다."""
    return {tuple(sorted(r["items"])): r for r in rules if r[f"pass_{target}"]}  # type: ignore[misc]


def matched_rules(basket: Iterable[str], indexed: dict[tuple[str, str], dict[str, Any]], target: str) -> list[dict[str, Any]]:
    items = sorted(basket)
    found = [
        indexed[(a, b)] for i, a in enumerate(items) for b in items[i + 1 :] if (a, b) in indexed
    ]
    found.sort(key=lambda r: (-r[f"lift_{target}"], -r["total_fires"], r["items"]))
    return found


def best_lift(basket: Iterable[str], indexed: dict[tuple[str, str], dict[str, Any]], target: str) -> float | None:
    found = matched_rules(basket, indexed, target)
    return found[0][f"lift_{target}"] if found else None


def percentile(value: float, ordered: Sequence[float]) -> float:
    """ordered(오름차순)에서 value보다 작은 값의 비율(%)."""
    return 100.0 * bisect_left(ordered, value) / len(ordered)


def quintile_grade(value: float, ordered: Sequence[float]) -> str:
    """동점 묶음의 가운데 순위로 5등분한 등급 (A = 상위 20%)."""
    mid = (bisect_left(ordered, value) + bisect_right(ordered, value)) / 2 / len(ordered)
    return GRADES[4 - min(4, int(5 * mid))]


def attach_property_scores(rules: list[dict[str, Any]], baskets: Sequence[Iterable[str]]) -> dict[str, Any]:
    """기준 화재(baskets)의 분포로 통과 규칙마다 점수와 등급을 매긴다."""
    indexed = index_rules(rules, "prop")
    cache: dict[frozenset[str], float | None] = {}
    values: list[float | None] = []
    for b in baskets:
        key = frozenset(b)
        if key not in cache:
            cache[key] = best_lift(key, indexed, "prop")
        values.append(cache[key])
    matched = sorted(v for v in values if v is not None)
    n_unmatched = len(values) - len(matched)
    for r in rules:
        if not r["pass_prop"]:
            r["score_prop"], r["grade_prop"] = None, None
            continue
        below = bisect_left(matched, r["lift_prop"])
        r["score_prop"] = round(100.0 * (n_unmatched + below) / len(values), 1)
        r["grade_prop"] = GRADES[3 - min(3, int(4 * below / len(matched)))]
    return {
        "n_reference_fires": len(values),
        "n_unmatched": n_unmatched,
        "unmatched_share": round(n_unmatched / len(values), 4),
        "score_definition": "과거 건축물 화재 중 최고 향상도가 이 규칙보다 낮은 화재의 비율(%)",
        "grade_definition": "규칙에 걸린 화재를 향상도 순으로 4등분해 A~D, 걸린 규칙이 없으면 E",
    }


def property_result(basket: Iterable[str], indexed: dict[tuple[str, str], dict[str, Any]]) -> tuple[float, str]:
    found = matched_rules(basket, indexed, "prop")
    if not found:
        return 0.0, "E"
    return found[0]["score_prop"], found[0]["grade_prop"]
