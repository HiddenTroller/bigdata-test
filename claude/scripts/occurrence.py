"""건물에 불이 얼마나 자주 나는가 (발생률). 분자는 소방청 화재 기록, 분모는 국토교통부 건축물통계의 공식 건물 수다.

화재 기록만 보면 '불이 난 건물'밖에 없어서 불이 날 가능성을 말할 수 없다. 공식 건물 수로 나누면 '건물 1만 동에서 해마다 몇 건'이 나온다.

문제: 화재 기록에는 용도·층수·연면적이 함께 적혀 있지만, 공식 건물 수는 시도마다 용도별·층수별·면적별 표가 따로 있고 셋을 함께 나눈 표가 없다.
방법: 시도 안에서 발생률 = 용도 × 층수 배수 × 면적 배수라고 보고, 화재를 발생률로 나눠 되돌린 건물 수가
      세 공식 표의 모든 칸과 맞을 때까지 배수를 번갈아 고친다 (반복비례조정, raking. Deming-Stephan 1940).
확인: 계산에 쓰지 않은 공식 수치(시도별 아파트·연립다세대·단독주택 동수)를 이 방법이 얼마나 맞히는지 잰다.
      2020-2023년으로 만든 배수가 2024-2025년 화재 수를 맞히는지도 잰다.

한계
- 화재 기록의 용도는 불이 난 곳의 용도이고 건물 수의 용도는 건물에서 가장 넓은 용도라서 완전히 같은 뜻은 아니다.
- 대장에 없는 시설(주거용 비닐하우스·컨테이너)과 용도를 대응시킬 수 없는 화재(기타 건축물, 작업장)는 뺐다. 그만큼 실제보다 조금 낮게 나온다.
- 용도·층수·면적 말고 다른 차이(노후도, 관리 상태, 거주자)는 들어 있지 않다. 건물 한 동의 확률이 아니라 조건이 같은 건물들의 평균이다.

실행: python scripts/occurrence.py   →  data/occurrence.json   (약 10초)
"""

from __future__ import annotations

import csv
import math
import sys
from bisect import bisect_right
from calendar import isleap
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import building_codes, fire_data, regions  # noqa: E402
from scripts.fire_data import AREA_EDGES, SEASONS, TEST_YEARS, TIME_DAY, TIME_EVENING, TIME_NIGHT, TRAIN_YEARS  # noqa: E402

OCCURRENCE_NAME = "occurrence.json"
STOCK_DIR = ROOT_DIR / "data" / "stock"
YEARS = (*TRAIN_YEARS, *TEST_YEARS)

USES = ("주거용", "상업용", "공업용", "교육·사회용", "기타")
FLOOR_EDGES = (2, 5, 6, 11, 21)
FLOORS = ("1층", "2-4층", "5층", "6-10층", "11-20층", "21층이상")  # 공식 표의 21-30층과 31층 이상은 화재가 적은 시도가 있어 합친다
AREAS = ("100㎡미만", "100-200㎡", "200-300㎡", "300-500㎡", "500-1000㎡", "1000-3000㎡", "3000-10000㎡", "10000㎡이상")
TABLES = (("use", USES), ("floors", FLOORS), ("area", AREAS))
MIN_FIRES = 30  # 화재가 이보다 적은 구간은 그 시도의 배수를 믿기 어려워 전국 배수를 쓴다

Cell = tuple[int, int, int]  # (용도, 층수, 면적) 구간 번호


# ───────────── 분류 맞추기 ─────────────
# 화재 기록에서 진료소·약국·목욕장은 의료,복지시설이지만 건축법에서는 근린생활시설이다.
CLINICS = frozenset({"의원", "한의원", "치과병원", "약국", "동물병원", "산후조리원"})
LARGE_USE = {"주거": 0, "생활서비스": 1, "운수자동차시설": 1, "집합시설": 3, "교육시설": 3}
MIDDLE_USE = {"공장시설": 2, "창고시설": 4, "동식물시설": 4, "발전시설": 4, "위생시설": 4, "공공기관": 4, "교정시설": 4, "군사시설": 4, "청소년시설": 3, "건강시설": 1}
NOT_REGISTERED = frozenset({"비닐하우스", "컨테이너(주거용)"})


def use_of_fire(place: Sequence[str]) -> int | None:
    """화재 기록의 장소 (대, 중, 소분류) → 공식 통계의 다섯 용도. 대응하는 용도가 없으면 None."""
    large, middle, small = place
    if small in NOT_REGISTERED:
        return None
    if small in ("납골당", "화장시설"):
        return 3  # 묘지 관련 시설
    if middle in MIDDLE_USE:
        return MIDDLE_USE[middle]
    if large == "판매,업무시설":
        return 1
    if large == "의료,복지시설":
        return 1 if small in CLINICS else 3
    return LARGE_USE.get(large)  # 작업장, 지중시설, 기타 건축물, 문화재는 여기에 없다


REGISTER_USE = {
    **dict.fromkeys(("단독주택", "공동주택"), 0),
    **dict.fromkeys(("제1종근린생활시설", "제2종근린생활시설", "근린생활시설", "판매시설", "운수시설", "업무시설", "숙박시설", "위락시설", "위험물저장및처리시설", "자동차관련시설", "야영장시설"), 1),
    "공장": 2,
    **dict.fromkeys(("문화및집회시설", "종교시설", "의료시설", "교육연구시설", "노유자시설", "수련시설", "운동시설", "묘지관련시설", "관광휴게시설", "장례시설"), 3),
    **dict.fromkeys(("창고시설", "동물및식물관련시설", "자원순환관련시설", "교정및군사시설", "방송통신시설", "발전시설"), 4),
}
assert set(REGISTER_USE) == set(building_codes.USE_CODES.values())


def use_of_building(use: str | None, code: str | None = None) -> int | None:
    """건축물대장의 용도 → 공식 통계의 다섯 용도."""
    if (code or "").strip().startswith("141"):  # 업무시설 가운데 공공업무시설은 '기타'로 센다
        return 4
    return REGISTER_USE.get(use or "")


def floor_class(floors: float | None) -> int | None:
    return None if floors is None or floors < 1 else bisect_right(FLOOR_EDGES, floors)


def area_class(area: float | None) -> int | None:
    return None if area is None or area <= 0 else bisect_right(AREA_EDGES, area)


def cell_of_fire(f: dict[str, Any]) -> Cell | None:
    cell = (use_of_fire(f["place"]), floor_class(f["floors"]), area_class(f["area"]))
    return cell if f["sido"] and None not in cell else None  # type: ignore[return-value]


# ───────────── 공식 건물 수 ─────────────
def read_stock(name: str) -> dict[tuple[int, str], list[int]]:
    """(연도, 시도) → 구간별 연말 건물 수. 시도 '합계'는 전국이다."""
    out = {}
    with open(STOCK_DIR / f"{name}.csv", encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            if row[0] == "연도":
                continue
            total, *counts = map(int, row[2:])
            if sum(counts) != total:
                raise ValueError(f"{name}.csv {row[0]} {row[1]}: 구간의 합이 전체와 다릅니다.")
            if name == "floors":  # 21-30층과 31층 이상을 합치고, 층수 기록이 없는 0.25%는 비율대로 나눈다
                known, blank = [*counts[:5], counts[5] + counts[6]], counts[7]
                counts = [c * (1 + blank / sum(known)) for c in known]  # type: ignore[assignment]
            out[(int(row[0]), "합계" if row[1] == "합계" else regions.SIDO[row[1]])] = counts
    return out


def building_years(stock: dict[tuple[int, str], list[int]], sido: str, years: Iterable[int]) -> list[float]:
    """기간 동안의 건물·년. 한 해의 건물 수는 그 전해 말과 그해 말의 평균으로 본다."""
    return [sum((stock[(y - 1, sido)][k] + stock[(y, sido)][k]) / 2 for y in years) for k in range(len(stock[(2025, sido)]))]


# ───────────── 반복비례조정 ─────────────
def rake(counts: Counter[Cell], targets: Sequence[Sequence[float]], start: Sequence[Sequence[float]] | None = None, tol: float = 1e-4) -> list[list[float]] | None:
    """화재 수(counts)를 어떤 값으로 나누면 공식 건물 수(targets)의 모든 칸과 맞나 (오차 0.01% 이하). 구간마다의 발생률 요인 셋을 돌려준다.

    화재가 한 건도 없는 구간은 고칠 수 없으므로 start의 값을 그대로 두고, 나머지 구간의 합이 세 표에서 같도록 맞춘다.
    화재가 너무 적어 세 표를 동시에 맞출 수 없으면 None.
    """
    factors = [list(f) for f in start] if start else [[1.0] * len(t) for t in targets]
    seen = [sorted({cell[d] for cell in counts}) for d in range(3)]
    sums = [sum(target[k] for k in ks) for target, ks in zip(targets, seen)]
    goals = [[v * min(sums) / s for v in target] for target, s in zip(targets, sums)]
    for _ in range(1_000):
        worst = 0.0
        for d, goal in enumerate(goals):
            restored = [0.0] * len(goal)
            for cell, n in counts.items():
                restored[cell[d]] += n / math.prod(factors[k][cell[k]] for k in range(3))
            for k in seen[d]:
                factors[d][k] *= restored[k] / goal[k]
                worst = max(worst, abs(restored[k] / goal[k] - 1))
        if worst < tol:
            return factors
    return None


def use_only(counts: Counter[Cell], target: Sequence[float], usual: list[list[float]]) -> list[list[float]]:
    """화재가 적어 세 표를 함께 맞출 수 없을 때: 층수와 면적의 배수는 전국 값을 쓰고 용도의 발생률만 공식 동수에 맞춘다."""
    restored = [0.0] * len(target)
    for (u, f, a), n in counts.items():
        restored[u] += n / (usual[1][f] * usual[2][a])
    return [[have / goal if have else usual[0][k] for k, (have, goal) in enumerate(zip(restored, target))], list(usual[1]), list(usual[2])]


def against_first(factors: list[list[float]], counts: Counter[Cell], usual: list[list[float]] | None = None) -> list[list[float]]:
    """층수와 면적은 첫 구간(1층, 100㎡ 미만)을 1로 한 배수로 고쳐 쓰고, 나머지 크기는 용도에 몰아 넣는다. 화재가 드문 구간은 전국 배수를 쓴다."""
    use, floors, area = factors
    out = [[u * floors[0] * area[0] for u in use]]
    for d, values in ((1, floors), (2, area)):
        fires = Counter()
        for c, n in counts.items():
            fires[c[d]] += n
        out.append([v / values[0] if usual is None or fires[k] >= MIN_FIRES else usual[d][k] for k, v in enumerate(values)])
    return out


class Occurrence:
    """조건이 같은 건물들의 연간 화재 발생률."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.factors: dict[str, list[list[float]]] = {s: [v[name] for name, _ in TABLES] for s, v in spec["sido"].items()}
        self.fires: dict[str, dict[Cell, int]] = {s: {(u, f, a): n for u, f, a, n in v["cells"]} for s, v in spec["sido"].items()}
        self._memo: dict[tuple[str, tuple[int | None, ...]], float | None] = {}

    def exact(self, sido: str, cell: Cell) -> float:
        """세 속성을 모두 알 때 건물 한 동에서 한 해에 나는 화재 수."""
        return math.prod(self.factors[sido][d][k] for d, k in enumerate(cell))

    def buildings(self, sido: str, cell: Cell) -> float:
        """그 시도에서 이 조건인 건물·년의 추정값."""
        return self.fires[sido].get(cell, 0) / self.exact(sido, cell)

    def rate(self, sido: str, cell: tuple[int | None, ...]) -> float | None:
        """모르는 속성(None)이 있으면 나머지 조건이 같은 건물들의 평균 발생률. 아무것도 모르면 None."""
        if sido not in self.factors or all(k is None for k in cell):
            return None
        key = (sido, tuple(cell))
        if key not in self._memo:
            if None not in cell:
                self._memo[key] = self.exact(sido, cell)  # type: ignore[arg-type]
            else:
                for places in ([sido], list(self.factors)):
                    match = [(s, c, n) for s in places for c, n in self.fires[s].items() if all(k is None or k == v for k, v in zip(cell, c))]
                    fires = sum(n for _, _, n in match)
                    if fires >= MIN_FIRES:
                        break
                self._memo[key] = fires / sum(self.buildings(s, c) for s, c, _ in match) if match else None
        return self._memo[key]


def estimate(fires: Iterable[dict[str, Any]], years: Sequence[int]) -> dict[str, Any]:
    """시도마다의 요인과, 계산에 쓴 화재 수. fallback은 화재가 적어 용도만 맞춘 시도다 (6년치를 모두 쓰면 한 곳도 없다)."""
    counts: dict[str, Counter[Cell]] = defaultdict(Counter)
    for f in fires:
        cell = cell_of_fire(f)
        if cell and f["year"] in years:
            counts[f["sido"]][cell] += 1
    stocks = [read_stock(name) for name, _ in TABLES]
    names = sorted({s for _, s in stocks[0] if s != "합계"})
    nation: Counter[Cell] = Counter()
    for c in counts.values():
        nation.update(c)
    whole = rake(nation, [building_years(s, "합계", years) for s in stocks])
    if whole is None:
        raise ValueError("전국 화재 수가 너무 적어 발생률을 구할 수 없습니다.")
    usual = against_first(whole, nation)
    out: dict[str, Any] = {}
    fallback = []
    for sido in names:
        targets = [building_years(s, sido, years) for s in stocks]
        found = rake(counts[sido], targets, whole)
        if found is None:
            fallback.append(sido)
        factors = use_only(counts[sido], targets[0], usual) if found is None else against_first(found, counts[sido], usual)
        out[sido] = {
            **{name: [round(v, 10) for v in f] for (name, _), f in zip(TABLES, factors)},
            "cells": [[*c, n] for c, n in sorted(counts[sido].items())],
        }
    return {"sido": out, "nation": {name: [round(v, 10) for v in f] for (name, _), f in zip(TABLES, usual)}, "n_used": sum(nation.values()), "fallback": fallback}


# ───────────── 공식 표만으로 바로 나눈 발생률 ─────────────
def poisson_interval(n: int) -> tuple[float, float]:
    """사건 수의 95% 구간 (Byar 근사)."""
    low = n * (1 - 1 / (9 * n) - 1.96 / (3 * math.sqrt(n))) ** 3 if n else 0.0
    m = n + 1
    return low, m * (1 - 1 / (9 * m) + 1.96 / (3 * math.sqrt(m))) ** 3


def direct_rates(fires: Sequence[dict[str, Any]], years: Sequence[int], sido: str = "합계") -> dict[str, list[dict[str, Any]]]:
    """용도·층수·면적 구간마다 화재 수 ÷ 건물·년. 가정이 하나도 들어가지 않은 값이다."""
    kinds = (lambda f: use_of_fire(f["place"]), lambda f: floor_class(f["floors"]), lambda f: area_class(f["area"]))
    mine = [f for f in fires if f["year"] in years and (sido == "합계" or f["sido"] == sido)]
    out = {}
    for (name, labels), kind in zip(TABLES, kinds):
        n, exposure = Counter(map(kind, mine)), building_years(read_stock(name), sido, years)
        out[name] = [
            {"label": label, "fires": n[k], "buildings": round(exposure[k] / len(years)), "rate": round(1e4 * n[k] / exposure[k], 2), "ci95": [round(1e4 * v / exposure[k], 2) for v in poisson_interval(n[k])]}
            for k, label in enumerate(labels)
        ]
    return out


# ───────────── 확인 ─────────────
HOMES = (("단독주택", ("단독주택", "다중주택", "다가구주택")), ("아파트", ("아파트",)), ("연립·다세대", ("연립주택", "다세대주택")))


def check_homes(fires: Iterable[dict[str, Any]], occurrence: Occurrence, years: Sequence[int]) -> list[dict[str, Any]]:
    """계산에 쓰지 않은 시도별 주거용 세부 동수와 견준다. 공식 값은 2025년 말, 추정값은 기간 평균이다."""
    with open(STOCK_DIR / "homes_2025.csv", encoding="utf-8", newline="") as f:
        official = {regions.SIDO[r["시도"]]: {name: sum(int(r[c]) for c in columns) for name, columns in HOMES} for r in csv.DictReader(f)}
    restored: Counter[tuple[str, str]] = Counter()
    for f in fires:
        cell = cell_of_fire(f)
        if cell and f["year"] in years:
            _, middle, small = f["place"]
            kind = "단독주택" if middle == "단독주택" else {"아파트": "아파트", "주상복합아파트": "아파트", "연립주택": "연립·다세대", "다세대주택": "연립·다세대"}.get(small)
            if kind:
                restored[(f["sido"], kind)] += 1 / occurrence.exact(f["sido"], cell) / len(years)
    rows = []
    for name, _ in HOMES:
        logs = [math.log(restored[(s, name)] / official[s][name]) for s in official]
        rows.append(
            {
                "kind": name,
                "official": sum(v[name] for v in official.values()),
                "estimated": round(sum(restored[(s, name)] for s in official)),
                "ratio": round(sum(restored[(s, name)] for s in official) / sum(v[name] for v in official.values()), 3),
                "sido_typical_error": round(math.exp(math.sqrt(sum(v * v for v in logs) / len(logs))) - 1, 3),  # 시도 17곳에서 보통 몇 %나 어긋나나
            }
        )
    return rows


def check_future(fires: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """2020-2023년으로 만든 발생률이 2024-2025년 화재 수를 맞히나. 시도 × 구간마다 예상 건수와 실제 건수를 견준다."""
    past = Occurrence(estimate(fires, TRAIN_YEARS))
    recent = Occurrence(estimate(fires, TEST_YEARS))  # 시험 기간의 조건별 건물 수를 얻는 데만 쓴다
    expected: Counter[tuple[int, str, int]] = Counter()
    actual: Counter[tuple[int, str, int]] = Counter()
    for sido, cells in recent.fires.items():
        for cell, n in cells.items():
            guess = past.exact(sido, cell) * recent.buildings(sido, cell)
            for d, k in enumerate(cell):
                expected[(d, sido, k)] += guess
                actual[(d, sido, k)] += n
    out: dict[str, Any] = {"expected": round(sum(v for (d, _, _), v in expected.items() if d == 0)), "actual": sum(v for (d, _, _), v in actual.items() if d == 0)}
    out["ratio"] = round(out["expected"] / out["actual"], 3)
    for d, (name, _) in enumerate(TABLES):
        keys = [k for k in actual if k[0] == d]
        total = sum(actual[k] for k in keys)
        out[name] = {"cells": len(keys), "mean_error": round(sum(abs(expected[k] - actual[k]) for k in keys) / total, 3), "chance_error": round(sum(math.sqrt(2 * actual[k] / math.pi) for k in keys) / total, 3)}
    return out


# ───────────── 시간대와 계절 ─────────────
def hourly(fires: Sequence[dict[str, Any]], years: Sequence[int]) -> dict[str, dict[str, float]]:
    """시간대 × 계절마다 한 시간에 나는 건축물 화재가 평균의 몇 배인가. 시간의 길이는 달력으로 정확히 안다."""
    hours, length = Counter(), {TIME_NIGHT: 6, TIME_DAY: 12, TIME_EVENING: 6}
    for y in years:
        for season, days in zip(SEASONS, (92, 92, 91, 91 if isleap(y) else 90)):
            for t, h in length.items():
                hours[(t, season)] += days * h
    n = Counter((fire_data.time_item(f["hour"]), fire_data.season_item(f["month"])) for f in fires if f["year"] in years and f["hour"] is not None)
    mean = sum(n.values()) / sum(hours.values())
    return {t: {s: round(n[(t, s)] / hours[(t, s)] / mean, 3) for s in SEASONS} for t in length}


def load() -> Occurrence:
    return Occurrence(fire_data.load_json(OCCURRENCE_NAME))


def main() -> None:
    _, fires = fire_data.load_building_fires()
    spec = estimate(fires, YEARS)
    occurrence = Occurrence(spec)
    left_out = Counter()
    for f in fires:
        if cell_of_fire(f) is None:
            use = use_of_fire(f["place"])
            left_out["대장에 없는 시설 (주거용 비닐하우스·컨테이너)" if f["place"][2] in NOT_REGISTERED else "용도를 대응시킬 수 없음 (기타 건축물, 작업장 등)" if use is None else "층수나 연면적 기록이 없음"] += 1
    facts = direct_rates(fires, YEARS)
    by_year = {name: [[row["rate"] for row in direct_rates(fires, (y,))[name]] for y in YEARS] for name, _ in TABLES}
    homes, future = check_homes(fires, occurrence, YEARS), check_future(fires)
    stock = read_stock("use")
    total = sum(building_years(stock, "합계", YEARS))
    print(f"건축물 화재 {len(fires):,}건 가운데 {spec['n_used']:,}건 사용. 뺀 화재: " + ", ".join(f"{k} {v:,}건" for k, v in left_out.most_common()))
    for name, _ in TABLES:
        print("  1만 동당 연간 " + "  ".join(f"{r['label']} {r['rate']}" for r in facts[name]))
    print("계산에 쓰지 않은 공식 동수: " + ", ".join(f"{h['kind']} {h['ratio']}배 (시도별 오차 {h['sido_typical_error']:.0%})" for h in homes))
    print(f"2020-2023 → 2024-2025: 예상 {future['expected']:,}건, 실제 {future['actual']:,}건 ({future['ratio']}배)", {k: future[k] for k in ("use", "floors", "area")})
    fire_data.save_json(
        OCCURRENCE_NAME,
        {
            "metadata": {
                "method": "반복비례조정(raking): 발생률 = 시도별 용도 × 층수 배수 × 면적 배수",
                "unit": "sido의 use는 1층·100㎡ 미만 건물 한 동의 연간 화재 수, floors와 area는 배수",
                "years": [YEARS[0], YEARS[-1]],
                "n_building_fires": len(fires),
                "n_used": spec["n_used"],
                "left_out": dict(left_out.most_common()),
                "building_years": round(total),
                "mean_rate": round(1e4 * len(fires) / total, 2),
                "used_rate": round(1e4 * spec["n_used"] / total, 2),
                "use_only": spec["fallback"],
                "stock_source": "국토교통부 건축물통계 (data/stock/README.md)",
            },
            "labels": {name: list(labels) for name, labels in TABLES},
            "direct": facts,
            "by_year": {"years": list(YEARS), **by_year},
            "homes": homes,
            "future": future,
            "hourly": hourly(fires, YEARS),
            "nation": spec["nation"],
        },
        {"sido": spec["sido"]},
    )
    print(f"저장: data/{OCCURRENCE_NAME}")


if __name__ == "__main__":
    main()
