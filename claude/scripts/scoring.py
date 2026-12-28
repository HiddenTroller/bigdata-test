"""'불이 났을 때'의 점수: 지금 조건에서 이 건물에 불이 나면 피해가 커질 가능성. 사람이 정한 배점·가중치를 쓰지 않는다.

  PCY 빈발 항목 + 본페로니를 통과한 조건 쌍  →  로지스틱 회귀(가중치를 자료로 추정)  →  예측 피해율  →  백분위 점수

여기에는 계산하는 방법만 있다. 가중치를 배우는 장바구니는 두 가지다.
  - 화재 기록에 적힌 조건: 이 방법이 맞는지 다른 방법들과 견줄 때 쓴다 (validate_scores.py, 보고서의 'PCY 점수')
  - 건축물대장에 적힌 조건: 지도의 건물은 대장의 조건으로 매기므로 지도의 가중치는 이렇게 배운다 (at_fire.py, '1년 동안'은 annual.py)

- 특징   = 건축물 화재의 1% 이상에 나온 항목(PCY의 L1)과, 그 피해의 검정을 통과한 쌍(L2 가운데 일부).
- 가중치 = 로지스틱 회귀의 계수. 규제 세기 C는 2020-2023년 연도별 교차검증으로 고른다 (validate_scores.py).
- 시도   = 넣지 않는다. 넣으면 전체 AUC는 오르지만 같은 시도 안에서 건물을 가려내는 힘은 그대로다. 오른 몫은 시도마다
           피해를 기록하는 방식이 다른 데서 온 것일 수 있다 (validate_scores.py가 둘 다 잰다).
- 점수   = 배운 화재 가운데 예측 피해율이 이보다 낮은 화재의 비율(%). 0~100의 백분위다.
- 등급   = 점수를 20점씩 5등분. A는 과거 화재 중 예측 피해율이 높은 쪽 20%.

지도에서 모르는 건물 속성은 '없는 것'으로 치지 않는다. 화재 기록에서 용도가 '기타'인 화재는 작은 부속건물이 많아
피해율이 평균의 3분의 1이라, 용도를 모르는 건물을 그렇게 다루면 점수가 근거 없이 낮아진다.
대신 나머지 조건이 같은 과거 화재에서 그 속성이 실제로 무엇이었는지의 비율대로 예측 피해율을 평균한다 (Combos).
두 방법의 차이는 validate_scores.py가 속성을 일부러 가려서 잰다.

이 계산은 static/score.js와 같다. tests/test_scoring.py가 두 결과를 맞춰 본다.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from typing import Any

from scripts import fire_data, logistic
from scripts.fire_data import ARRIVAL_ITEMS

MODEL_NAME = "score_model.json"  # 대장의 조건으로 배운 것. 지도가 쓴다
RECORD_NAME = "record_model.json"  # 화재 기록의 조건으로 배운 것. 구역 통계에서 그 지역 화재의 '조건으로 예상'을 구할 때 쓴다
GRADES = ("A", "B", "C", "D", "E")
N_CUTS = 1000
# 화면에 보이는 조건 이름 → 항목의 앞부분. 세부용도와 다섯용도는 대장에만 있다 (annual.py)
GROUPS = {
    "용도": ("장소대", "장소중", "건물용도", "세부용도", "다섯용도"),
    "구조": ("구조(기둥벽)",),
    "지붕": ("구조(지붕)",),
    "층수": ("건물규모",),
    "연면적": ("연면적",),
    "소방대 도착": ("동네",),
    "시간대": ("시간대",),
    "계절": ("계절",),
    "습도": ("습도",),
    "풍속": ("풍속",),
}
BUILDING_GROUPS = ("용도", "구조", "지붕", "층수", "연면적")
ENV_GROUPS = ("시간대", "계절", "습도", "풍속")
MIN_MATCH = 30  # 비율을 낼 최소 화재 수. 조건이 같은 과거 화재가 이보다 적으면 조건 하나를 덜 맞춰 본다
RANGE = (0.05, 0.95)  # 모르는 속성 때문에 생기는 점수 범위: 가능한 경우의 90%가 드는 구간

Parts = tuple[tuple[str, ...], ...]


def split_groups(basket: Iterable[str]) -> Parts:
    """장바구니를 건물 속성 다섯 칸으로 나눈다. 모르는 칸은 빈 튜플."""
    by_dimension: dict[str, list[str]] = {}
    for i in basket:
        by_dimension.setdefault(fire_data.dimension(i), []).append(i)
    return tuple(tuple(sorted(i for d in GROUPS[g] for i in by_dimension.get(d, ()))) for g in BUILDING_GROUPS)


class Combos:
    """실제로 있던 '용도·구조·지붕·층수·연면적' 조합과 그 횟수. 모르는 속성을 채우는 데 쓴다.

    blank이면 빈칸도 한 가지 값으로 친다. 대장의 건물로 만든 표에서는 '대장에도 적혀 있지 않은' 건물이 실제로 있기 때문이다 (at_fire.py, annual.py).
    """

    def __init__(self, counts: dict[Parts, float], blank: bool = False) -> None:
        self.counts, self.blank = counts, blank
        self._tables: dict[tuple[tuple[int, ...], tuple[int, ...]], dict[Parts, Counter[Parts]]] = {}
        self._memo: dict[tuple[Parts, int], list[tuple[tuple[str, ...], float]]] = {}

    @classmethod
    def from_fires(cls, fires: Iterable[dict[str, Any]]) -> Combos:
        return cls(Counter(split_groups(b) for b in (f["basket"] for f in fires)))

    @classmethod
    def from_json(cls, spec: dict[str, Any]) -> Combos:
        values = [[tuple(v) for v in column] for column in spec["values"]]
        return cls({tuple(values[k][i] for k, i in enumerate(row[:-1])): row[-1] for row in spec["rows"]}, spec["blank"])

    def to_json(self) -> dict[str, Any]:
        columns = [sorted({parts[k] for parts in self.counts}) for k in range(len(BUILDING_GROUPS))]
        index = [{v: i for i, v in enumerate(c)} for c in columns]
        rows = sorted([*(index[k][v] for k, v in enumerate(parts)), n] for parts, n in self.counts.items())
        return {"blank": self.blank, "groups": list(BUILDING_GROUPS), "values": [[list(v) for v in c] for c in columns], "rows": rows}

    def _matches(self, parts: Parts, known: tuple[int, ...], missing: tuple[int, ...]) -> Counter[Parts]:
        """known 칸이 같고 missing 칸이 모두 기록된 과거 화재에서, missing 칸의 값과 횟수."""
        table = self._tables.get((known, missing))
        if table is None:
            table = self._tables[(known, missing)] = {}
            for combo, n in self.counts.items():
                if self.blank or all(combo[k] for k in missing):
                    table.setdefault(tuple(combo[k] for k in known), Counter())[tuple(combo[k] for k in missing)] += n
        return table.get(tuple(parts[k] for k in known), Counter())

    def options(self, basket: Iterable[str], min_match: int = MIN_MATCH) -> list[tuple[tuple[str, ...], float]]:
        """모르는 칸에 들어갈 수 있는 값들과 비율. 모르는 칸이 없으면 [((), 1.0)]."""
        parts = split_groups(basket)
        if (parts, min_match) in self._memo:
            return self._memo[(parts, min_match)]
        missing = tuple(k for k, v in enumerate(parts) if not v)
        known = tuple(k for k, v in enumerate(parts) if v)
        result: list[tuple[tuple[str, ...], float]] = [((), 1.0)]
        if missing:
            found = self._matches(parts, known, missing)
            while sum(found.values()) < min_match and known:
                # 화재가 가장 많이 남는 쪽으로 조건 하나를 뺀다. 같으면 앞의 조건을 뺀다.
                fewer = [tuple(k for k in known if k != drop) for drop in known]
                known = max(fewer, key=lambda ks: sum(self._matches(parts, ks, missing).values()))
                found = self._matches(parts, known, missing)
            total = sum(found.values())
            result = [(tuple(i for v in values for i in v), n / total) for values, n in sorted(found.items())]
        self._memo[(parts, min_match)] = result
        return result


def with_arrival(options: list[tuple[tuple[str, ...], float]], known: Collection[str]) -> list[tuple[tuple[str, ...], float]]:
    """소방대가 얼마나 빨리 오는 동네인지 모르면 다섯 구간을 똑같이 섞는다. 화재 수가 같게 나눈 구간이라 과거 화재의 비율이 그렇다."""
    if any(i in known for i in ARRIVAL_ITEMS):
        return options
    return [((*extra, item), share / len(ARRIVAL_ITEMS)) for extra, share in options for item in ARRIVAL_ITEMS]


EnvMix = list[tuple[tuple[str, ...], float]]  # 시간대·계절·습도·풍속의 조합과 과거 화재에서의 비율


def is_env(item: str) -> bool:
    return fire_data.dimension(item) in fire_data.ENV_DIMENSIONS


def building_items(basket: Iterable[str]) -> frozenset[str]:
    return frozenset(i for i in basket if not is_env(i))


def env_mix(fires: Iterable[dict[str, Any]]) -> EnvMix:
    counts = Counter(tuple(sorted(filter(is_env, f["basket"]))) for f in fires)
    total = sum(counts.values())
    return [(items, n / total) for items, n in sorted(counts.items())]


class Model:
    """JSON으로 저장한 한 피해의 모형. 검증과 지도가 같은 반올림된 계수를 쓴다."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.spec = spec
        self.intercept: float = spec["intercept"]
        self.items: dict[str, float] = spec["items"]
        self.pairs: dict[tuple[str, str], float] = {(a, b): w for a, b, w in spec["pairs"]}
        self.cuts: list[float] = spec.get("cuts", [])
        self._memo: dict[frozenset[str], float] = {}
        self._inner: dict[tuple[str, ...], float] = {}

    def _sum(self, basket: frozenset[str]) -> float:
        """로그 오즈. 같은 장바구니는 한 번만 계산한다."""
        if basket not in self._memo:
            known = sorted(basket)
            terms = [self.intercept, *(self.items[i] for i in known if i in self.items)]
            terms += [self.pairs[(a, b)] for i, a in enumerate(known) for b in known[i + 1 :] if (a, b) in self.pairs]
            self._memo[basket] = math.fsum(terms)
        return self._memo[basket]

    def linear(self, basket: Collection[str]) -> float:
        return round(self._sum(basket if isinstance(basket, frozenset) else frozenset(basket)), 6)

    def probability(self, basket: Collection[str]) -> float:
        return sigmoid(self.linear(basket))

    def percentile(self, z: float) -> float:
        """0~100. 과거 화재의 몇 %보다 예측 피해율이 높은가."""
        return bisect_right(self.cuts, z) * 100 / N_CUTS

    def score(self, basket: Collection[str]) -> float:
        return self.percentile(self.linear(basket))

    def grade(self, basket: Collection[str]) -> str:
        return grade_of(self.score(basket))

    def cases(self, basket: Collection[str], combos: Combos, min_match: int = MIN_MATCH) -> list[tuple[float, float]]:
        """모르는 속성에 가능한 값을 하나씩 넣은 (로그 오즈, 비율). 이미 아는 조건끼리의 계산은 되풀이하지 않는다."""
        known = frozenset(basket)
        base, added, out = self._sum(known), {}, []
        for extra, share in with_arrival(combos.options(known, min_match), known):
            if extra not in self._inner:
                self._inner[extra] = math.fsum(self.pairs.get((a, b) if a < b else (b, a), 0.0) for k, a in enumerate(extra) for b in extra[k + 1 :])
            z = base + self._inner[extra]
            for i in extra:
                if i not in added:
                    added[i] = self.items.get(i, 0.0) + math.fsum(self.pairs.get((a, i) if a < i else (i, a), 0.0) for a in known)
                z += added[i]
            out.append((round(z, 6), share))
        return out

    def expected(self, basket: Collection[str], combos: Combos, min_match: int = MIN_MATCH) -> float:
        """예측 피해율. 모르는 건물 속성은 과거 화재의 비율대로 평균한다."""
        return math.fsum(share * sigmoid(z) for z, share in self.cases(basket, combos, min_match))

    def over_year(self, building: Collection[str], mix: EnvMix, options: Iterable[tuple[tuple[str, ...], float]] = (((), 1.0),)) -> float:
        """시간·날씨를 과거 화재의 비율대로 섞은 예측 피해율. options는 모르는 속성에 들어갈 값과 비율(Combos.options)."""
        out, env_items = 0.0, sorted({i for items, _ in mix for i in items})
        for extra, share in options:
            known = frozenset(building) | frozenset(extra)
            base = self._sum(known)
            added = {i: self.items.get(i, 0.0) + sum(self.pairs.get((a, i) if a < i else (i, a), 0.0) for a in known) for i in env_items}
            out += share * math.fsum(w * sigmoid(base + sum(map(added.__getitem__, items))) for items, w in mix)
        return out


def middle(cases: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """모르는 속성에 가능한 값마다의 (로그 오즈, 비율) → (평균 피해율의 로그 오즈, 평균 피해율). 점수를 매길 때와 경계를 정할 때 함께 쓴다."""
    p = math.fsum(share * sigmoid(z) for z, share in cases)
    return cases[0][0] if len(cases) == 1 else round(math.log(p / (1 - p)), 6), p


def evaluate(model: Model, combos: Combos, static_basket: Collection[str], env_items: Collection[str]) -> dict[str, Any] | None:
    """지도의 건물 하나를 '불이 났을 때'로 본 결과. static/score.js의 evaluate와 같은 계산이다."""
    if not any(split_groups(static_basket)):
        return None  # 확인된 건물 속성이 하나도 없으면 낮은 점수가 아니라 '판정 불가'
    known = frozenset(static_basket) | frozenset(env_items)
    cases = sorted(model.cases(known, combos))
    z, p = middle(cases)
    ends = []
    for at in RANGE:
        reached, value = 0.0, cases[-1][0]
        for case, share in cases:
            reached += share
            if reached >= at - 1e-9:
                value = case
                break
        ends.append(model.percentile(value))
    score = model.percentile(z)
    return {"score": score, "grade": grade_of(score), "probability": p, "low": min(ends[0], score), "high": max(ends[1], score)}


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z)) if z >= 0 else 1 - 1 / (1 + math.exp(z))


def grade_of(score: float) -> str:
    return GRADES[4 - min(4, int(score // 20))]


def feature_index(frequent_items: Collection[str], rules: Sequence[dict[str, Any]]) -> tuple[dict[str, int], dict[tuple[str, str], int]]:
    items = {name: k for k, name in enumerate(sorted(frequent_items))}
    pairs = {tuple(sorted(r["items"])): len(items) + k for k, r in enumerate(sorted(rules, key=lambda r: sorted(r["items"])))}
    return items, pairs  # type: ignore[return-value]


def encode(basket: Collection[str], items: dict[str, int], pairs: dict[tuple[str, str], int]) -> tuple[int, ...]:
    known = sorted(basket)
    out = [items[i] for i in known if i in items]
    if pairs:
        out += [pairs[(a, b)] for i, a in enumerate(known) for b in known[i + 1 :] if (a, b) in pairs]
    return tuple(out)


def fit_baskets(
    baskets: Sequence[frozenset[str]], labels: Sequence[bool], frequent_items: Collection[str], rules: Sequence[dict[str, Any]], c: float, start: list[float] | None = None, weights: Sequence[float] | None = None
) -> tuple[Model, list[float]]:
    """(모형, 계수). 계수는 다음 C의 시작값으로 다시 쓸 수 있다."""
    items, pairs = feature_index(frequent_items, rules)
    memo: dict[frozenset[str], tuple[int, ...]] = {}
    rows = []
    for b in baskets:
        if b not in memo:
            memo[b] = encode(b, items, pairs)
        rows.append(memo[b])
    w, _ = logistic.train(rows, labels, len(items) + len(pairs), c, start, weights)
    spec = {
        "c": c,
        "intercept": round(w[-1], 5),
        "items": {name: round(w[k], 5) for name, k in items.items()},
        "pairs": [[a, b, round(w[k], 5)] for (a, b), k in pairs.items()],
    }
    return Model(spec), w


def fit_model(
    fires: list[dict[str, Any]], labels: Sequence[bool], frequent_items: Sequence[str], rules: Sequence[dict[str, Any]], c: float, start: list[float] | None = None
) -> tuple[Model, list[float]]:
    return fit_baskets([f["basket"] for f in fires], labels, frequent_items, rules, c, start)


def attach_cuts(model: Model, fires: list[dict[str, Any]]) -> None:
    """기준 화재들의 예측값을 순서대로 놓고 0.1%마다 경계를 적어 둔다."""
    ordered = sorted(model.linear(f["basket"]) for f in fires)
    n = len(ordered)
    model.cuts = [ordered[min(n - 1, math.ceil(n * k / N_CUTS))] for k in range(1, N_CUTS)]
    model.spec["cuts"] = model.cuts


def load_models() -> tuple[dict[str, Model], Combos]:
    data = fire_data.load_json(MODEL_NAME)
    return {t: Model(spec) for t, spec in data["targets"].items()}, Combos.from_json(data["combos"])


def load_record_models() -> dict[str, Model]:
    return {t: Model(spec) for t, spec in fire_data.load_json(RECORD_NAME)["targets"].items()}
