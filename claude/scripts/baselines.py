"""새 점수와 견줄 방법들. 지도에는 쓰지 않는다.

- 조건 하나:   건물에 있는 항목 가운데 향상도가 가장 큰 것 (쌍을 쓰지 않는 가장 단순한 기준)
- 규칙 하나:   걸린 통과 규칙 가운데 향상도가 가장 큰 것
- 연구팀 배점: 고치기 전 점수식. PCY 60점(log2 향상도 × 23 + 겹침 3·6점) + 구조 10점.
               나머지 30점(노후도 10·밀집도 8·업소 12)은 화재 기록에 값이 없어 넣지 못한다.
- 공식 기준:   official_criteria.py의 요건 가운데 해당하는 수 (0~4). 공식 점수가 아니라 비교하려고 센 값이다.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Sequence
from typing import Any

# 고치기 전 점수식의 상수. 근거를 찾지 못해 지금은 비교에만 쓴다.
OLD_LOG_COEF, OLD_CAP = 23.0, 60
OLD_BONUS = {0: 0, 1: 0, 2: 3}  # 3개 이상은 6점
OLD_STRUCTURE = {"목조": 10, "샌드위치패널조": 9, "철골조": 5, "벽돌조": 3, "철근콘크리트조": 1}
OLD_STRUCTURE_DEFAULT = 3


def single_lifts(fires: list[dict[str, Any]], labels: Sequence[bool], min_support: float = 0.01) -> dict[str, float]:
    base = sum(labels) / len(labels)
    total: Counter[str] = Counter()
    hits: Counter[str] = Counter()
    for f, y in zip(fires, labels):
        total.update(f["basket"])
        if y:
            hits.update(f["basket"])
    return {i: hits[i] / n / base for i, n in total.items() if n >= min_support * len(fires)}


def best_single(basket: Collection[str], lifts: dict[str, float]) -> float:
    return max((lifts[i] for i in basket if i in lifts), default=0.0)


class RuleTable:
    def __init__(self, rules: Sequence[dict[str, Any]], target: str) -> None:
        self.lift = {tuple(sorted(r["items"])): r[f"lift_{target}"] for r in rules}

    def matched(self, basket: Collection[str]) -> list[float]:
        known = sorted(basket)
        return sorted((self.lift[(a, b)] for i, a in enumerate(known) for b in known[i + 1 :] if (a, b) in self.lift), reverse=True)

    def best(self, basket: Collection[str]) -> float:
        return next(iter(self.matched(basket)), 0.0)

    def old_points(self, basket: Collection[str], coef: float = OLD_LOG_COEF, bonus: float = 3, cap: float = OLD_CAP) -> float:
        lifts = self.matched(basket)
        if not lifts or lifts[0] <= 1:
            return 0.0
        return float(max(0, min(cap, math.floor(math.log2(lifts[0]) * coef + bonus * min(2, len(lifts) - 1) + 0.5))))


def old_structure_points(basket: Collection[str]) -> int:
    wall = next((i.split(":", 1)[1] for i in basket if i.startswith("구조(기둥벽):")), "")
    return OLD_STRUCTURE.get(wall, OLD_STRUCTURE_DEFAULT)


def isotonic(scores: Sequence[float], labels: Sequence[bool]) -> list[tuple[float, float]]:
    """점수 → 피해율의 단조 증가 대응표 (PAV). 확률이 아닌 점수를 확률로 바꿔 Brier 점수를 잴 때 쓴다."""
    total, hits = Counter(scores), Counter(s for s, y in zip(scores, labels) if y)
    blocks: list[list[float]] = []  # [구간의 가장 큰 점수, 피해 수, 건수]
    for s in sorted(total):
        blocks.append([s, hits[s], total[s]])
        while len(blocks) > 1 and blocks[-2][1] * blocks[-1][2] >= blocks[-1][1] * blocks[-2][2]:
            top, k, n = blocks.pop()
            blocks[-1] = [top, blocks[-1][1] + k, blocks[-1][2] + n]
    return [(top, k / n) for top, k, n in blocks]


def calibrated(table: list[tuple[float, float]], score: float) -> float:
    return next((rate for top, rate in table if score <= top), table[-1][1])
