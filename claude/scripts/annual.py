"""'1년 동안'의 위험: 조건이 같은 건물 1만 동에서 해마다 피해가 큰 화재가 몇 건 나는가.

  발생률 (occurrence.py: 화재 수 ÷ 건축물대장에서 센 건물 수)  ×  피해율 (불이 났을 때 피해가 클 비율의 1년 평균)

- 피해율은 '불이 났을 때' 점수(at_fire.py)와 똑같이, 화재를 대장의 건물에 이어 놓고(register.spots) 대장에 적힌 조건으로 배운다.
  지도의 건물도 대장의 조건으로 매기므로 배울 때와 쓸 때가 같다.
- 조건은 '불이 났을 때'와 같은 항목과 규칙(PCY의 빈발 항목, 본페로니를 통과한 쌍)에 대장의 세부 용도와 사용승인 연대를 더한 것이다.
  시간·날씨는 넣지 않는다. 그래서 1년의 평균이 된다.
- 규제 세기 C는 2020-2023년에서 한 해씩 빼고 잰 로그 손실로 고른다 (validate_scores.py).
- 가장 위험하게 매긴 건물들에는 우연히 높게 매겨진 것이 섞여 있어서, 배우지 않은 해에는 매긴 값보다 덜 난다 (낮게 매긴 건물은 반대다).
  2020-2023년에서 한 해씩 빼고 그 정도를 재어(slope), 값을 그만큼 평균 쪽으로 당긴다. 순서는 바뀌지 않는다.
- 점수 = 전국 건물 가운데 이 값이 이보다 낮은 건물의 비율(%). 건축물대장의 807만 동에 모두 값을 매겨 구한다.
- 등급 = 위험이 건물 몇 %에 몰려 있어서 상위 1% · 5% · 20% · 50%에서 끊는다.

모르는 속성은 대장에서 나머지 조건이 같은 건물들의 비율대로 평균한다. 대장에 빈칸인 건물도 그 비율에 든다. 지도에서 받지 못한 속성(브이월드에는
지붕이 없다)이든, 전국 건물에 점수를 매길 때 대장이 비어 있는 속성이든 똑같이 한다. 그래서 등급의 경계와 성능(validate_scores.py)은 지도가 매기는
바로 그 값으로 구한 것이다. 빈칸을 '빈칸'이라는 값으로 두고 매기는 방법도 견줘 봤다. 2020-2023년에서 한 해씩 빼고 잰 로그 손실이 세 피해 모두 0.1%
안에서 같았다.
용도, 층수, 연면적을 하나도 모르거나 조건이 같은 건물이 전국에 없으면 값을 내지 않는다. 전국 건물의 순위에서도 뺀다. 0으로 치지 않는다.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Sequence
from copy import copy
from functools import lru_cache
from typing import Any

from scripts import fire_data, occurrence as occurrence_model, register, scoring
from scripts.occurrence import Occurrence
from scripts.scoring import BUILDING_GROUPS, GRADES, N_CUTS, Combos, Model, sigmoid

ANNUAL_NAME = "annual_model.json"
LEVELS = (99, 95, 80, 50)  # 등급 경계 (상위 1%, 5%, 20%, 50%)
LEAST = 0.005  # 6년 동안 화재가 이만큼도 예상되지 않는 건물 조합은 모르는 속성을 채우는 표에서 뺀다


def grade_of(score: float) -> str:
    return GRADES[next((k for k, level in enumerate(LEVELS) if score >= level), 4)]


# ───────────── 배우기 ─────────────
@lru_cache(maxsize=1)
def baskets() -> list[frozenset[str]]:
    """register.load_rows()의 줄마다의 항목."""
    shared: dict[frozenset[str], frozenset[str]] = {}
    return [shared.setdefault(b, b) for b in (r.full_basket() for r in register.load_rows())]


def place(fires: Sequence[dict[str, Any]], target: str, limits: dict[str, Any]) -> dict[tuple[int, int, bool], float]:
    """화재를 대장의 건물에 놓는다: (건물 조건의 줄 번호, 연대의 번호, 피해가 컸나) → 무게.

    피해가 큰 화재는 그렇지 않은 화재보다 덜 이어진다. 그래서 둘을 따로 놓아, 이어지지 않은 몫을 저마다 채운다.
    """
    known = fire_data.labelled(list(fires), target)
    flags = fire_data.labels(known, target, limits)
    out: dict[tuple[int, int, bool], float] = defaultdict(float)
    for hurt in (False, True):
        for _, i, col, weight in register.spots([f for f, y in zip(known, flags) if y == hurt]):
            out[(i, register.era_number(col), hurt)] += weight
    return out


def learn(placed: dict[tuple[int, int, bool], float], frequent_items: Collection[str], rules: Sequence[dict[str, Any]], c: float, start: list[float] | None = None) -> tuple[Model, list[float]]:
    """대장의 조건으로 피해율을 배운다."""
    rows, eras = baskets(), [register.era_item(name) for name in register.ERAS]
    seen = {(i, k): rows[i] | {eras[k]} for i, k, _ in placed}
    own = {i for b in seen.values() for i in b if fire_data.dimension(i) in register.OWN_DIMENSIONS}
    items = sorted({i for i in frequent_items if not scoring.is_env(i)} | own)
    pairs = [r for r in rules if not any(map(scoring.is_env, r["items"]))]
    return scoring.fit_baskets([seen[i, k] for i, k, _ in placed], [hurt for _, _, hurt in placed], items, pairs, c, start, list(placed.values()))


def log_loss(share: Callable[[int, int], float], placed: dict[tuple[int, int, bool], float]) -> float:
    """화재 한 건마다의 로그 손실. share는 (건물 조건의 줄 번호, 연대의 번호) → 피해율이다."""
    return -math.fsum(w * math.log(p if hurt else 1 - p) for (i, k, hurt), w in placed.items() for p in (share(i, k),)) / math.fsum(placed.values())


# ───────────── 평균 쪽으로 당기기 ─────────────
Bins = dict[int, tuple[float, float, float]]  # 값의 로그를 1/STEP로 나눈 눈금 → (건물·년, 예상 건수, 실제 건수)
STEP = 20


def compare_by_size(values: Values, target: str, hits: Sequence[dict[str, Any]], years: tuple[int, ...]) -> Bins:
    """건물들을 매긴 값의 크기로 나눠, 그 기간에 예상한 건수와 실제 건수를 견준다. hits는 피해가 컸던 화재다."""
    out: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for i, k, n in values.homes(years):
        v = values.yearly(target, i, k)
        cell = out[round(STEP * math.log(v))]
        cell[0] += n
        cell[1] += n * v
    for _, i, col, weight in register.spots(hits):
        if values.known(i):
            out[round(STEP * math.log(values.yearly(target, i, register.era_number(col))))][2] += weight
    return {k: (n, e, y) for k, (n, e, y) in out.items() if e}


def slope(folds: Sequence[Bins]) -> float:
    """배우지 않은 해의 실제 건수가 값의 몇 제곱에 비례하나. 1보다 작으면 큰 값이 부풀려진 것이다.

    해(fold)마다의 전체 건수는 따로 맞춘 포아송 회귀다: 실제 = 예상 × exp(해마다의 차이 + (기울기 − 1) × 값의 로그).
    """
    data = [(f, k / STEP, e, y) for f, bins in enumerate(folds) for k, (_, e, y) in bins.items()]
    middle = math.fsum(e * x for _, x, e, _ in data) / math.fsum(e for *_, e, _ in data)
    level, extra = [0.0] * len(folds), 0.0
    for _ in range(50):
        g, h, cross = ([0.0] * len(folds) for _ in range(3))
        gb = hb = 0.0
        for f, x, e, y in data:
            mu = e * math.exp(level[f] + extra * (x - middle))
            g[f] += y - mu
            h[f] += mu
            cross[f] += mu * (x - middle)
            gb += (y - mu) * (x - middle)
            hb += mu * (x - middle) ** 2
        step = (gb - sum(c * a / b for c, a, b in zip(cross, g, h))) / (hb - sum(c * c / b for c, b in zip(cross, h)))
        extra += step
        level = [v + (a - c * step) / b for v, a, b, c in zip(level, g, h, cross)]
        if abs(step) < 1e-10:
            break
    return 1 + extra


# ───────────── 전국 건물 ─────────────
def population(years: tuple[int, ...] | None = None) -> Iterable[tuple[int, int, float]]:
    """전국 건물을 (register.load_rows()의 줄 번호, 연대의 번호, 동수)로. years를 주면 그 기간의 건물·년이다."""
    each = register.exposure(years) if years else {}
    for i, row in enumerate(register.load_rows()):
        counts: dict[int, float] = {}
        for col, (n, weight) in enumerate(zip(row.n, each[(row.sido, row.cell[0])] if years else (1.0,) * len(row.n))):
            if n and weight:
                k = register.era_number(col)
                counts[k] = counts.get(k, 0.0) + n * weight
        for k, n in counts.items():
            yield i, k, n


def weighted_cuts(values: Iterable[tuple[float, float]]) -> list[float]:
    """(값, 무게)를 값의 순서로 놓고 무게의 0.1%마다 경계를 적는다."""
    ordered = sorted(values)
    total, reached, out = math.fsum(w for _, w in ordered), 0.0, []
    for value, weight in ordered:
        reached += weight
        while len(out) < N_CUTS - 1 and reached >= total * (len(out) + 1) / N_CUTS - 1e-9:
            out.append(value)
    return out


Pull = tuple[float, float]  # (곱하는 수, 제곱하는 수)


def tidy(value: float) -> float:
    """유효숫자 일곱 자리. 저장한 경계와 새로 계산한 값을 견줄 때 반올림 때문에 같은 건물의 등급이 달라지지 않게 한다."""
    return float(f"{value:.7g}")


def pull(value: float, by: Pull) -> float:
    return tidy(by[0] * value ** by[1])


def base_rates(occurrence: Occurrence, sido: str, cell: tuple[int | None, ...]) -> tuple[float, float] | None:
    """(조건이 같은 전국 건물의 발생률, 이 시도의 발생률). 세부 용도·연대·골조의 배수를 곱하기 전이다. 구할 수 없으면 None."""
    local = occurrence.rate(sido, cell)
    nation = occurrence.rate("전국", cell) if local else None
    return (nation, local) if nation and local else None


class Values:
    """전국 건물(register.load_rows()의 줄 × 연대)마다의 발생률과 피해율. 지도의 건물 하나를 매기는 Annual.result와 같은 함수로 구한다.

    models의 이름은 보통 피해의 종류이고, 설정을 고를 때는 (피해, 규제 세기)다.
    """

    def __init__(self, models: dict[Any, Model], occurrence: Occurrence) -> None:
        self.models, self.occurrence, self.items = models, occurrence, baskets()
        self.era = [occurrence.looks["era"].get(name, 1.0) for name in register.ERAS]
        self.base = self._base_of()
        parts = [scoring.split_groups(b) for b in self.items]
        self.full = [all(p) for p in parts]  # 다섯 속성을 모두 아는 줄. 나머지는 combos로 평균한다
        counts: dict[scoring.Parts, float] = defaultdict(float)
        for i, k, n in self.homes():  # 무게는 6년 동안 나리라 예상하는 화재 수
            counts[parts[i]] += len(register.YEARS) * n * self.rate(i, k)
        self.combos = Combos({p: round(n, 2) for p, n in counts.items() if n >= LEAST}, blank=True)
        self.linear = {t: [m.linear(b) if ok else 0.0 for b, ok in zip(self.items, self.full)] for t, m in models.items()}
        self.shift = {t: [m.items.get(register.era_item(name), 0.0) for name in register.ERAS] for t, m in models.items()}
        self.pulls: dict[str, Pull] = {}
        self._averaged: dict[tuple[Any, frozenset[str], int], float] = {}

    def _base_of(self, ledger: bool = True) -> list[float | None]:
        """줄마다, 연대의 배수를 곱하기 전의 발생률. 구할 수 없으면 None."""
        out: list[float | None] = []
        for r in register.load_rows():
            found = base_rates(self.occurrence, r.sido, r.cell)
            out.append(found and found[1] * math.prod(v for _, v in self.occurrence.look(r.use, r.known_detail(ledger), cell=r.cell, frame=r.frame)))
        return out

    def without_ledger(self) -> Values:
        """모든 건물을, 지도에서 건축물대장이 붙지 않은 건물처럼 매긴 것. 브이월드에는 지붕과 음식점인지가 없다. 나머지는 그대로다."""
        shared: dict[frozenset[str], frozenset[str]] = {}
        out = copy(self)
        out.items = [shared.setdefault(b, b) for b in (r.full_basket(ledger=False) for r in register.load_rows())]
        out.base, out.full, out._averaged = self._base_of(ledger=False), [False] * len(out.items), {}
        return out

    def known(self, i: int) -> bool:
        """값을 낼 수 있는 건물인가. 용도·층수·연면적을 하나도 모르면 낼 수 없다."""
        return self.base[i] is not None

    def homes(self, years: tuple[int, ...] | None = None) -> list[tuple[int, int, float]]:
        """값을 낼 수 있는 전국 건물 (population)."""
        return [(i, k, n) for i, k, n in population(years) if self.known(i)]

    def set_pulls(self, slopes: dict[str, float], homes: Sequence[tuple[int, int, float]]) -> None:
        """기울기대로 평균 쪽으로 당긴다. homes(전국 건물)에서 더한 건수는 그대로 두도록 곱하는 수를 정한다."""
        self.pulls = {}
        for t, b in slopes.items():
            whole, after = (math.fsum(n * self.yearly(t, i, k) ** power for i, k, n in homes) for power in (1.0, b))
            self.pulls[t] = (float(f"{whole / after:.6g}"), b)

    def rate(self, i: int, k: int) -> float:
        """건물 한 동에서 한 해에 나리라 예상하는 화재 수."""
        return tidy(self.base[i] * self.era[k])  # type: ignore[operator]

    def share(self, target: Any, i: int, k: int) -> float:
        """불이 났을 때 피해가 클 비율. 평균 쪽으로 당기기 전의 값이다."""
        if self.full[i]:
            return sigmoid(round(self.linear[target][i] + self.shift[target][k], 6))
        key = (target, self.items[i], k)
        if key not in self._averaged:
            self._averaged[key] = self.models[target].expected(self.items[i] | {register.era_item(register.ERAS[k])}, self.combos)
        return self._averaged[key]

    def as_blank(self, target: str, i: int, k: int) -> float:
        """share와 같지만, 대장에 빈칸인 속성을 평균하지 않고 빈칸으로 둔다. 두 방법을 견줄 때만 쓴다 (validate_scores.py)."""
        return self.models[target].probability(self.items[i] | {register.era_item(register.ERAS[k])})

    def yearly(self, target: str, i: int, k: int) -> float:
        """건물 한 동에서 한 해에 나리라 예상하는, 피해가 큰 화재의 수."""
        return pull(self.rate(i, k) * self.share(target, i, k), self.pulls.get(target, (1.0, 1.0)))


# ───────────── 지도의 건물 하나 ─────────────
class Annual:
    """조건이 같은 건물들에서 한 해 동안 나는 화재와, 그 가운데 피해가 큰 화재."""

    def __init__(self, models: dict[str, Model], combos: Combos, occurrence: Occurrence, cuts: dict[str, list[float]], pulls: dict[str, Pull]) -> None:
        self.models, self.combos, self.occurrence, self.cuts, self.pulls = models, combos, occurrence, cuts, pulls

    @classmethod
    def from_models(cls, models: dict[str, Model], occurrence: Occurrence, slopes: dict[str, float]) -> Annual:
        """전국 건물에 값을 매겨 점수의 경계와, 모르는 속성을 채울 표를 만든다."""
        values = Values(models, occurrence)
        homes = values.homes()
        values.set_pulls(slopes, homes)
        cuts = {"fires": weighted_cuts((values.rate(i, k), n) for i, k, n in homes)}
        for t in models:
            cuts[t] = weighted_cuts((values.yearly(t, i, k), n) for i, k, n in homes)
        return cls(models, values.combos, occurrence, cuts, values.pulls)

    def share(self, target: str, basket: Collection[str]) -> float:
        """불이 났을 때 피해가 클 비율 (1년 평균). 평균 쪽으로 당기기 전의 값이다."""
        return self.models[target].expected(basket, self.combos)

    def score(self, name: str, value: float) -> float:
        """전국 건물의 몇 %보다 위험한가."""
        return bisect_right(self.cuts[name], value) * 100 / N_CUTS

    def why_not(self, sido: str, cell: tuple[int | None, ...]) -> str:
        """값을 낼 수 없는 까닭. 낼 수 있으면 빈 글."""
        if all(k is None for k in cell):
            return "size"  # 용도, 층수, 연면적을 하나도 모른다
        if sido not in self.occurrence.factors:
            return "sido"  # 주소의 시도를 모른다
        return "" if base_rates(self.occurrence, sido, cell) else "alike"  # 조건이 같은 건물이 전국에 없다

    def result(self, static_basket: Collection[str], sido: str, cell: tuple[int | None, ...], use_name: str = "", built_year: int | None = None, frame: str = "") -> dict[str, Any] | None:
        """지도의 건물 하나를 '1년 동안'으로 본 결과. 건수는 모두 건물 1만 동에서 한 해에 예상되는 화재 수다. 낼 수 없으면 None (why_not)."""
        found = base_rates(self.occurrence, sido, cell)
        if not found:
            return None
        # 발생률이 어떻게 나왔나: 용도·층수·연면적이 같은 전국 건물의 1만 동당 건수 × 시도 배수 (× 세부 용도, 사용승인 연대, 골조의 배수)
        nation, local = found
        kind = " · ".join(labels[k] for (_, labels), k in zip(occurrence_model.TABLES, cell) if k is not None)
        look = self.occurrence.look(use_name, built_year=built_year, cell=cell, frame=frame)
        rate = tidy(local * math.prod(v for _, v in look))
        score = self.score("fires", rate)
        out: dict[str, Any] = {"fires": round(1e4 * rate, 2), "score": score, "grade": grade_of(score), "unknown": [name for name, k in zip(("용도", "층수", "연면적"), cell) if k is None]}
        out["parts"], out["looks"] = [[kind, round(1e4 * nation, 2)], [sido, round(local / nation, 3)]], [[name, v] for name, v in look]
        basket = {*static_basket, *register.register_items(use_name, cell[0]), register.era_item(register.era(built_year))}
        for t in self.models:
            value = pull(rate * self.share(t, basket), self.pulls[t])
            score = self.score(t, value)
            out[t] = {"count": round(1e4 * value, 3), "share": round(value / rate, 5), "score": score, "grade": grade_of(score)}
        return out


@lru_cache(maxsize=1)
def load() -> Annual:
    data = fire_data.load_json(ANNUAL_NAME)
    return Annual({t: Model(spec) for t, spec in data["targets"].items()}, Combos.from_json(data["combos"]), occurrence_model.load(), data["cuts"], {t: tuple(v) for t, v in data["pulls"].items()})


assert BUILDING_GROUPS[0] == "용도" and set(register.OWN_DIMENSIONS[:2]) <= set(scoring.GROUPS["용도"])
