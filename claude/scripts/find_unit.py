"""읍면동이 적히지 않은 화재(2024년부터)가 어느 구역에서 났는지를 확률로 구한다.

소방청이 읍면동을 공개한 화재는 2020-2023년뿐이다. 그 뒤의 화재에는 아래 셋이 적혀 있어, 베이즈 정리로 곱해 구역마다의 확률을 낸다.
1. 출동한 119안전센터: 그 센터가 앞선 해에 어느 구역으로 몇 번 나갔나
2. 센터와 소방서에서 현장까지의 거리: 그 구역의 화재에 적혀 있던 거리와 비슷한가
3. 건물의 층수·연면적·건축면적: 값이 똑같은 건물이 그 구역에 있나 (찾는 일은 link_buildings.py가 한다)

거리와 건물을 얼마나 믿을지(Trust)는 2020-2021년으로 배워 2022-2023년을 맞혀 보고 고른다. 고르는 데 쓴 화재로 맞은 비율을 재면
실제보다 좋게 나오므로, 2022년은 2023년으로 고른 값으로, 2023년은 2022년으로 고른 값으로 채점한다 (link_buildings.py).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from itertools import product
from typing import Any, NamedTuple

OTHER = 2.0  # 센터가 처음 나가는 구역일 가능성: 시군구의 화재 이만큼을 더해 둔다
SMOOTH = 4.0  # 구역의 화재가 적으면 거리의 분포를 전국의 분포로 이만큼 채운다
FAR = 60  # 이보다 먼 거리(km)는 잘못 적힌 값으로 본다


class Call(NamedTuple):
    """화재 한 건의 출동 기록."""

    region: str  # 시군구
    center: str  # 119안전센터
    from_center: float | None  # km
    from_station: float | None


class Trust(NamedTuple):
    station: float  # 소방서 거리의 무게. 센터 거리와 겹치는 정보라 1보다 작게 둔다
    size: float  # 층수·연면적이 같은 건물이 정말 그 건물일 비율에 곱하는 수
    exact: float  # 건축면적까지 같은 건물이 정말 그 건물일 비율


CHOICES = [Trust(*t) for t in product((0.3, 0.5, 0.8), (0.6, 0.8, 1.0), (0.85, 0.9, 0.95))]


def step(km: float) -> int:
    """거리의 구간. 가까운 곳은 1km마다, 20km부터는 3km마다."""
    return int(km) if km < 20 else 20 + int((km - 20) // 3)


class Distances:
    """묶음마다의 거리 분포."""

    def __init__(self) -> None:
        self.of: dict[Any, Counter[int]] = defaultdict(Counter)
        self.all: Counter[int] = Counter()

    def add(self, key: Any, km: float | None) -> None:
        if km is not None and 0 <= km < FAR:
            self.of[key][step(km)] += 1
            self.all[step(km)] += 1

    def likelihood(self, key: Any, km: float | None) -> float:
        """그 묶음의 화재에 이런 거리가 적힐 확률. 한 칸 옆의 값도 절반씩 쳐 준다."""
        if km is None or not 0 <= km < FAR:
            return 1.0
        seen, at = self.of.get(key, Counter()), step(km)
        near = 0.5 * seen[at] + 0.25 * (seen[at - 1] + seen[at + 1])
        return (near + SMOOTH * (self.all[at] + 1) / (self.all.total() + FAR)) / (seen.total() + SMOOTH)


Homes = dict[int, float]  # 구역 → 값이 같은 건물의 수 (장소와 구조가 맞는 정도로 무게를 둔 것)


class Clue(NamedTuple):
    """구역마다의 근거. 배열의 순서는 units와 같다."""

    units: tuple[int, ...]
    center: tuple[float, ...]  # 그 센터가 출동한 화재가 구역마다 몇 할이었나
    near: tuple[float, ...]  # 센터에서 온 거리가 그 구역의 화재들과 맞는 정도
    station: tuple[float, ...]  # 소방서에서 온 거리가 맞는 정도
    size: tuple[float, ...] | None  # 층수·연면적이 같은 건물이 시군구 평균의 몇 배인가. 같은 건물이 시군구에 없으면 None
    exact: tuple[float, ...] | None  # 건축면적까지 같은 건물
    sure: float  # 층수·연면적이 우연이 아니라 정말 같을 비율


class Atlas:
    """구역을 아는 화재에서 배운 센터와 거리의 분포."""

    def __init__(self, calls: Iterable[tuple[Call, int]], homes: Homes) -> None:
        self.homes = homes  # 구역 → 건물 수
        self.center: dict[tuple[str, str], Counter[int]] = defaultdict(Counter)
        self.region: dict[str, Counter[int]] = defaultdict(Counter)
        self.from_center, self.from_station = Distances(), Distances()
        for call, unit in calls:
            self.center[(call.region, call.center)][unit] += 1
            self.region[call.region][unit] += 1
            self.from_center.add((call.region, call.center, unit), call.from_center)
            self.from_station.add((call.region, unit), call.from_station)

    def clue(self, call: Call, same_size: Homes, same_foot: Homes, sure: float) -> Clue | None:
        """same_size와 same_foot은 이 화재와 값이 같은 건물이 구역마다 몇 동인가."""
        here, known = self.region.get(call.region), self.center.get((call.region, call.center), Counter())
        if not here:
            return None
        units = tuple(sorted(here))
        whole, seen = here.total(), known.total()
        center = tuple((known[u] + OTHER * here[u] / whole) / (seen + OTHER) for u in units)
        near = tuple(self.from_center.likelihood((call.region, call.center, u), call.from_center) for u in units)
        total = math.fsum(self.homes.get(u, 0.0) for u in units)

        def times(found: Homes) -> tuple[float, ...] | None:
            every = math.fsum(found.get(u, 0.0) for u in units)
            return tuple(found.get(u, 0.0) / every * total / max(1.0, self.homes.get(u, 0.0)) for u in units) if every else None

        return Clue(units, center, near, tuple(self.from_station.likelihood((call.region, u), call.from_station) for u in units), times(same_size), times(same_foot), sure)


def chances(clue: Clue, trust: Trust, homes: bool = True) -> dict[int, float]:
    """구역마다의 확률. homes가 아니면 건물은 보지 않고 센터와 거리로만 구한다."""
    found, share = (clue.exact, trust.exact) if clue.exact else (clue.size, trust.size * clue.sure)
    out = []
    for k, (a, near, b) in enumerate(zip(clue.center, clue.near, clue.station)):
        p = a * near * b**trust.station
        out.append(p * (1 - share + share * found[k]) if homes and found else p)
    total = math.fsum(out)
    return {u: p / total for u, p in zip(clue.units, out)}


Guess = tuple[dict[int, float], int]  # (구역마다의 확률, 진짜 구역)


def check(guesses: Sequence[Guess]) -> dict[str, float]:
    """진짜 구역을 아는 화재로 잰다. log는 진짜 구역에 준 확률의 로그 평균, right는 가장 높은 구역이 맞은 비율, sure는 거기에 준 확률의 평균."""
    log = right = sure = 0.0
    for p, unit in guesses:
        best = max(p, key=p.__getitem__)
        log += math.log(max(p.get(unit, 0.0), 1e-4))
        right += best == unit
        sure += p[best]
    n = len(guesses)
    return {"log": round(log / n, 4), "right": round(right / n, 4), "sure": round(sure / n, 4)}


def choose(clues: Sequence[tuple[Clue, int]], sample: int = 4) -> Trust:
    """로그 확률이 가장 큰 Trust. 빨리 끝내려고 sample건마다 하나씩만 쓴다."""
    part = clues[::sample]
    return max(CHOICES, key=lambda t: check([(chances(clue, t), unit) for clue, unit in part])["log"])


def by_confidence(guesses: Sequence[Guess], edges: Sequence[float] = (0.5, 0.7, 0.9)) -> list[dict[str, Any]]:
    """가장 높은 구역에 준 확률마다, 실제로 맞은 비율."""
    rows: list[list[tuple[float, bool]]] = [[] for _ in range(len(edges) + 1)]
    for p, unit in guesses:
        best = max(p, key=p.__getitem__)
        rows[sum(p[best] >= e for e in edges)].append((p[best], best == unit))
    names = [f"{lo:.0%}–{hi:.0%}" for lo, hi in zip((0, *edges), (*edges, 1))]
    return [{"label": name, "n": len(r), "sure": round(math.fsum(p for p, _ in r) / len(r), 4), "right": round(sum(ok for _, ok in r) / len(r), 4)} for name, r in zip(names, rows) if r]


SIZES = ((0, "0건"), (1, "1–4건"), (5, "5–9건"), (10, "10–19건"), (20, "20건 이상"))  # 구역에서 실제로 난 화재 수의 구간


def count_error(guesses: Sequence[Guess]) -> dict[str, Any]:
    """구역마다 확률을 더한 건수가 실제 건수와 얼마나 맞나: 상관과, 실제 건수의 구간마다 보통 몇 건, 몇 % 어긋나는지(중앙값)."""
    guess: dict[int, float] = defaultdict(float)
    real: Counter[int] = Counter()
    for chance, unit in guesses:
        real[unit] += 1
        for u, p in chance.items():
            guess[u] += p
    units = sorted({*guess, *real})
    x, y = [guess[u] for u in units], [float(real[u]) for u in units]
    mx, my = math.fsum(x) / len(x), math.fsum(y) / len(y)
    top = math.fsum((a - mx) * (b - my) for a, b in zip(x, y))
    r = top / math.sqrt(math.fsum((a - mx) ** 2 for a in x) * math.fsum((b - my) ** 2 for b in y))
    middle = lambda values: sorted(values)[len(values) // 2]  # noqa: E731
    rows = []
    for (low, label), (high, _) in zip(SIZES, (*SIZES[1:], (10**9, ""))):
        inside = [u for u in units if low <= real[u] < high]
        if inside:
            gaps = [abs(guess[u] - real[u]) for u in inside]
            rows.append({"label": label, "units": len(inside), "fires": sum(real[u] for u in inside), "off": round(middle(gaps), 2), "off_share": round(middle([g / real[u] for g, u in zip(gaps, inside)]), 4) if low else None})
    return {"correlation": round(r, 4), "units": len(units), "by_size": rows}
