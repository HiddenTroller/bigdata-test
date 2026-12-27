"""조건 쌍의 화재를 '둘 다 맞음 / 첫째만 맞음 / 둘째만 맞음'으로 나눈다. 규칙의 피해율을 조건 하나일 때와 견주는 데 쓴다."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from scripts import fire_data
from scripts.fire_data import TARGETS, dimension
from scripts.scoring import GROUPS

GROUP_OF = {d: g for g, dims in GROUPS.items() for d in dims}


class ItemIndex:
    """항목마다 어떤 화재에 있었는지 미리 모아 둔다."""

    def __init__(self, fires: Sequence[dict[str, Any]], limits: dict[str, Any]) -> None:
        self.fires = fires
        self.with_item: dict[str, set[int]] = {}
        # 그 속성이 기록된 화재. 기록이 없는 화재를 '아닌 것'으로 세지 않기 위해서다. 풍속은 항목이 없으면 5m/s 미만이라는 뜻이라 모두 넣는다.
        self.with_group: dict[str, set[int]] = {g: set() for g in GROUPS}
        self.with_group["풍속"] = set(range(len(fires)))
        for i, f in enumerate(fires):
            for item in f["basket"]:
                self.with_item.setdefault(item, set()).add(i)
                self.with_group[GROUP_OF[dimension(item)]].add(i)
        flags = {t: fire_data.labels(list(fires), t, limits) for t in TARGETS}
        self.hurt = {t: {i for i, y in enumerate(v) if y} for t, v in flags.items()}
        self.seen = {t: {i for i, y in enumerate(v) if y is not None} for t, v in flags.items()}  # 그 피해가 컸는지 알 수 있는 화재

    def split(self, a: str, b: str) -> tuple[set[int], set[int], set[int]]:
        """(둘 다, a만, b만)."""
        has_a, has_b = self.with_item.get(a, set()), self.with_item.get(b, set())
        both = has_a & has_b
        return both, (has_a - both) & self.with_group[GROUP_OF[dimension(b)]], (has_b - both) & self.with_group[GROUP_OF[dimension(a)]]

    def rates(self, groups: Sequence[set[int]], target: str) -> list[float | None]:
        known = [g & self.seen[target] for g in groups]
        return [round(len(g & self.hurt[target]) / len(g), 4) if g else None for g in known]
