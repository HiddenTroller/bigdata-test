"""그 동네에 소방대가 보통 얼마나 빨리 오나. 건물의 법정동에서 읍면동 구역을 찾고, 구역마다의 평균을 돌려준다.

평균은 2020-2023년 화재의 접수부터 도착까지 걸린 시간이다 (link_buildings.py). 불이 나기 전에 아는 값이라 점수에 쓴다.
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from typing import Any

from scripts import fire_data, regions

NAMES = ("bdong.csv", "emd_units.csv")
# 시도의 이름이 바뀌며 앞 두 자리만 달라진 번호. 지도 자료에 옛 번호가 남아 있을 수 있다
RENUMBERED = {"42": "51", "45": "52"}


@lru_cache(maxsize=1)
def _tables() -> tuple[dict[str, int], dict[tuple[str, str], int], dict[int, tuple[float, int]]]:
    codes: dict[str, int] = {}
    names: dict[tuple[str, str], int] = {}
    for r in fire_data.read_stock(NAMES[0]):
        if r["코드"]:
            codes.setdefault(r["코드"], int(r["구역"]))
        names[(r["시군구"].replace(" ", ""), r["읍면동"])] = int(r["구역"])
    return codes, names, fire_data.read_arrivals()


def find(numbers: Iterable[str], sido: str = "", sigungu: str = "", town: str = "") -> dict[str, Any] | None:
    """필지 번호(앞 여덟 자리가 읍면동)로 찾고, 없으면 주소의 이름으로 찾는다. 어느 쪽으로도 모르면 None."""
    codes, names, minutes = _tables()
    unit = next((codes[c] for n in numbers for c in (n[:8], RENUMBERED.get(n[:2], "") + n[2:8]) if c in codes), None)
    if unit is None and town:
        name = regions.address_sido(sido)
        region = regions.record_region(name, sigungu) if name else None
        unit = names.get(("".join(region).replace(" ", ""), town)) if region else None
    if unit is None:
        return None
    mean, k = minutes[unit]
    return {"minutes": mean, "item": fire_data.ARRIVAL_ITEMS[k]}
