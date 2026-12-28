"""건물에 불이 얼마나 자주 나는가 (발생률). 분자는 소방청 화재 기록, 분모는 건축물대장에서 한 동씩 센 건물 수다.

화재 기록만 보면 '불이 난 건물'밖에 없어서 불이 날 가능성을 말할 수 없다. 건물 수로 나누면 '건물 1만 동에서 해마다 몇 건'이 나온다.

건물 수: 2026년 11월 건축물대장 표제부의 807만 동을 시도 × 용도 × 층수 × 연면적으로 직접 센다. 그사이 헐린 건물은
         국토교통부 연말 통계의 시도 × 용도 합계에 맞춰 채운다 (register.cells). 공식 통계의 층수별·면적별 표는 쓰지 않고 확인에만 쓴다.
화재 수: 대장에 있는 건물에서 난 몫만 센다. 컨테이너·비닐하우스·작은 가설 건물의 화재는 대장에 건물이 없어서, 그대로 나누면
         작은 건물의 발생률이 실제보다 높게 나온다 (register.Links.registered_share).
         공장과 축사의 화재에는 단지 전체의 연면적이 적힐 때가 많아서, 그 몫은 더 작은 건물에 나눠 넣는다 (register.Links.sizes).
         화재 기록의 장소는 불이 난 곳의 쓰임이고 대장의 용도는 건물의 용도라서, 이어 본 비율대로 대장의 용도에 나눠 넣는다 (register.Links.uses).
         이렇게 나눈 칸에 그 시도의 건물이 한 동도 없으면, 그 몫은 같은 화재의 나머지 칸에 놓는다. 놓을 칸이 하나도 없는 화재는 층수와 연면적이
         잘못 적힌 것으로 보고, 층수나 연면적이 빠진 화재처럼 다룬다. 옮긴 몫은 모두 적어 둔다 (Counted).
모형:    발생률 = 용도·층수·연면적이 같은 전국 건물의 발생률 × 시도 배수 × 세부 용도 배수 × 사용승인 연대 배수 × 골조 배수
         앞의 둘은 여기서 화재 수를 맞춰 구하고 (register.balance), 뒤의 셋은 화재와 건물을 이은 결과에서 온다 (link_buildings.py).
         화재가 적은 칸의 배수는 1 쪽으로 당긴다. 얼마나 당길지는 2020-2023년에서 한 해씩 빼 보고 고른다 (compare).
         용도·층수·연면적의 배수를 따로 곱하기만 하면 큰 공장은 실제보다 많게, 작은 창고와 축사는 적게 나온다. 연면적이 늘 때 화재가 느는 정도가
         점포와 공장에서 다르기 때문이라, 셋이 만나는 칸마다 전국의 발생률을 쓴다.
단위:    건물 한 동에서 한 해에 나리라 예상하는 화재의 수다. 한 건물에서 여러 번 날 수도 있으므로 '불이 날 확률'이 아니다. 화면에는 1만 동에 몇 건으로 적는다.
확인:    2020-2023년으로 만든 배수가 2024-2025년 화재 수를 맞히는지 잰다.
         실제로 불이 난 건물이 전국 건물 가운데 위쪽에 있는지는 validate_scores.py가 잰다.

한계
- 이 건물의 값이 아니라 조건이 같은 건물들의 평균이다. 관리 상태, 거주자, 소방시설은 들어 있지 않다.

실행: python scripts/occurrence.py   →  data/occurrence.json   (약 2분)
"""

from __future__ import annotations

import math
import sys
from calendar import isleap
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, register  # noqa: E402
from scripts.fire_data import SEASONS, TEST_YEARS, TIME_DAY, TIME_EVENING, TIME_NIGHT, TRAIN_YEARS  # noqa: E402
from scripts.register import AREAS, FLOORS, USES, YEARS, Cell, area_class, balance, floor_class, poisson_interval  # noqa: E402

OCCURRENCE_NAME = "occurrence.json"
TABLES = (("use", USES), ("floors", FLOORS), ("area", AREAS))
SIZES = tuple(len(labels) for _, labels in TABLES)



# ───────────── 화재 수 ─────────────
class Counted(NamedTuple):
    """대장의 건물에서 난 화재. table을 모두 더하면 total이다."""

    table: dict[str, dict[Cell, float]]  # 시도 → (용도, 층수, 연면적) → 화재 수. 그 기간에 건물이 있던 칸에만 들어 있다
    total: float  # 대장의 건물에서 난 몫의 합
    moved: float  # 그 시도에 건물이 없는 칸에 놓일 뻔해서 같은 화재의 다른 칸으로 옮긴 몫
    misfit: float  # 놓을 칸이 하나도 없어서 그 시도의 화재 전체에 고르게 나눠 넣은 몫
    no_size: float  # 층수나 연면적이 빠져서 그렇게 나눠 넣은 몫


def count_fires(fires: Iterable[dict[str, Any]], years: Sequence[int]) -> Counted:
    """화재를 대장의 건물 칸에 놓는다. 어느 칸인지 모르는 화재(1%)는 그 시도의 나머지 화재의 비율대로 나눠 넣는다."""
    links, homes = register.load_links(), register.cells(tuple(years))
    known: dict[str, dict[Cell, float]] = defaultdict(lambda: defaultdict(float))
    total: dict[str, float] = defaultdict(float)
    moved = misfit = no_size = 0.0
    for f in fires:
        if f["year"] not in years or not f["sido"]:
            continue
        sido, share, floors, area = f["sido"], links.registered_share(f), floor_class(f["floors"]), area_class(f["area"])
        total[sido] += share
        if floors is None or area is None:
            no_size += share
            continue
        spots = [((use, floors, size), p * q) for size, p in links.sizes(f) for use, q in links.uses(f, size)]
        real = [(cell, w) for cell, w in spots if cell in homes[sido]]
        if not real:
            misfit += share
            continue
        whole = math.fsum(w for _, w in real)
        moved += share * (1 - whole / math.fsum(w for _, w in spots))
        for cell, w in real:
            known[sido][cell] += share * w / whole
    table = {sido: {cell: n * total[sido] / whole for cell, n in cells.items()} for sido, cells in known.items() for whole in (math.fsum(cells.values()),)}
    return Counted(table, math.fsum(total.values()), moved, misfit, no_size)


def by_class(table: Mapping[Cell, float], d: int) -> list[float]:
    out = [0.0] * SIZES[d]
    for cell, n in table.items():
        out[cell[d]] += n
    return out


# ───────────── 발생률 구하기 ─────────────
NATIONAL = ((0, 2), (0, 1), (1, 2), (0, 1, 2))  # 전국에서 함께 보는 속성: 용도×연면적, 용도×층수, 층수×연면적, 셋 모두


class Occurrence:
    """조건이 같은 건물들의 연간 화재 발생률."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.table: list[list[list[float]]] = spec["nation"]  # 용도 → 층수 → 연면적 구간의 발생률 (시도 배수를 곱하기 전)
        self.factors: dict[str, list[list[float]]] = {s: [v[name] for name, _ in TABLES] for s, v in spec["sido"].items()}
        self.homes: dict[str, dict[Cell, float]] = {s: {(u, f, a): n for u, f, a, n in v["cells"]} for s, v in spec["sido"].items()}
        self.looks: dict[str, Any] = spec["looks"]
        self._memo: dict[tuple[str, tuple[int | None, ...]], float | None] = {}

    def exact(self, sido: str, cell: Cell) -> float:
        """세 속성을 모두 알 때 건물 한 동에서 한 해에 나는 화재 수 (세부 용도·연대·골조의 배수는 빼고)."""
        use, floors, area = cell
        by_use, by_floors, by_area = self.factors[sido]
        return self.table[use][floors][area] * by_use[use] * by_floors[floors] * by_area[area]

    def rate(self, sido: str, cell: tuple[int | None, ...]) -> float | None:
        """모르는 속성(None)이 있으면 나머지 조건이 같은 건물들의 평균 발생률. sido가 '전국'이면 전국 평균.

        아무것도 모르거나, 그런 건물이 전국에 한 동도 없으면 None. 0건이라는 뜻이 아니라 계산할 수 없다는 뜻이다.
        """
        if sido not in (*self.factors, "전국") or all(k is None for k in cell):
            return None
        key = (sido, tuple(cell))
        if key not in self._memo:
            if None not in cell and sido != "전국":
                self._memo[key] = self.exact(sido, cell)  # type: ignore[arg-type]
            else:
                for places in ([sido] if sido != "전국" else [], list(self.factors)):  # 그 시도에 그런 건물이 없으면 전국에서 찾는다
                    match = [(self.exact(s, c), n) for s in places for c, n in self.homes[s].items() if n > 0 and all(k is None or k == v for k, v in zip(cell, c))]
                    if match:
                        break
                self._memo[key] = math.fsum(r * n for r, n in match) / math.fsum(n for _, n in match) if match else None
        return self._memo[key]

    def look(self, use: str | None, detail: str = "", built_year: int | None = None, cell: tuple[int | None, ...] = (None, None, None), frame: str = "") -> list[tuple[str, float]]:
        """세부 용도, 사용승인 연대, 골조(register.frame_group)의 (이름, 배수). 세부 용도의 배수는 층수와 연면적에 따라 다르다. 모르거나 재지 못한 것(배수 1)은 빼고 준다."""
        name, era = register.use_name(use or "", detail), register.era(built_year)
        floors, area = (-1 if k is None else k for k in cell[1:])
        found = [(name, self.looks["use"][name][floors][area] if name in self.looks["use"] else 1.0), (era, self.looks["era"].get(era, 1.0)), (f"골조 {frame}", self.looks["frame"].get(frame, 1.0))]
        return [(label, v) for label, v in found if v != 1.0]


def estimate(fires: Iterable[dict[str, Any]], years: Sequence[int], together: Sequence[tuple[int, ...]] = NATIONAL, prior: float = register.PRIOR_FIRES) -> dict[str, Any]:
    """전국의 발생률 표와 시도 배수, 건물 수(해마다의 평균). together는 전국에서 함께 보는 속성이다."""
    counted, homes = count_fires(fires, years), register.cells(tuple(years))
    rows = [(sido, cell, weighted, counted.table.get(sido, {}).get(cell, 0.0)) for sido in sorted(homes) for cell, (_, weighted) in sorted(homes[sido].items())]
    keys = [*(lambda sido, cell, d=d: (sido, cell[d]) for d in range(3)), *(lambda sido, cell, part=part: tuple(cell[d] for d in part) for part in together)]
    mean, factors = balance([n for _, _, n, _ in rows], [y for _, _, _, y in rows], [[key(sido, cell) for sido, cell, _, _ in rows] for key in keys], prior=prior)
    local, national = factors[:3], factors[3:]
    table = [[[round(mean * math.prod(part.get(tuple((u, f, a)[d] for d in dims), 1.0) for dims, part in zip(together, national)), 10) for a in range(SIZES[2])] for f in range(SIZES[1])] for u in range(SIZES[0])]
    out = {
        sido: {
            **{name: [round(local[d].get((sido, k), 1.0), 6) for k in range(SIZES[d])] for d, (name, _) in enumerate(TABLES)},
            "cells": [[*cell, round(weighted / len(years), 2)] for cell, (_, weighted) in sorted(homes[sido].items())],
        }
        for sido in sorted(homes)
    }
    links = register.load_links()
    return {"sido": out, "nation": table, "looks": {"use": register.use_table(), "era": links.era, "frame": links.frame}, "counted": counted}


def use_averages() -> dict[str, float]:
    """세부 용도마다 100㎡ 이상 건물의 평균 배수 (문서에 적는 값)."""
    n, total = Counter(), Counter()
    for row in register.load_rows():
        table = register.use_table().get(name := register.use_name(row.use, row.detail))
        if table and None not in row.cell and row.cell[2]:
            n[name] += sum(row.n)
            total[name] += sum(row.n) * table[row.cell[1]][row.cell[2]]  # type: ignore[index, assignment]
    return {name: round(total[name] / n[name], 3) for name in sorted(n, key=lambda k: -total[k] / n[k])}


# ───────────── 바로 나눈 발생률 ─────────────
def direct_rates(fires: Sequence[dict[str, Any]], years: Sequence[int], sido: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """용도·층수·연면적 구간마다 화재 수 ÷ 건물·년. recorded는 대장에 없는 건물의 화재까지 넣은, 기록된 그대로의 화재 수다."""
    counts, homes = count_fires(fires, years).table, register.cells(tuple(years))
    kinds = (lambda f: register.use_of_fire(f["place"]), lambda f: floor_class(f["floors"]), lambda f: area_class(f["area"]))
    out = {}
    for d, ((name, labels), kind) in enumerate(zip(TABLES, kinds)):
        n, exposure = [0.0] * len(labels), [0.0] * len(labels)
        for s in [sido] if sido else homes:
            for cell, v in counts.get(s, {}).items():
                n[cell[d]] += v
            for cell, (v, _) in homes[s].items():
                exposure[cell[d]] += v
        recorded = Counter(kind(f) for f in fires if f["year"] in years and (sido is None or f["sido"] == sido))
        out[name] = [
            {"label": label, "recorded": recorded[k], "fires": round(n[k]), "buildings": round(exposure[k] / len(years)), "rate": round(1e4 * n[k] / exposure[k], 2), "ci95": [round(1e4 * v / exposure[k], 2) for v in poisson_interval(n[k])]}
            for k, label in enumerate(labels)
        ]
    return out


def by_use_and_area(fires: Sequence[dict[str, Any]], years: Sequence[int]) -> list[list[float | None]]:
    """전국에서 용도와 연면적이 같은 건물 1만 동에서 해마다 난 화재 수. 화재가 30건보다 적은 칸은 비운다."""
    counts, homes = count_fires(fires, years).table, register.cells(tuple(years))
    n, exposure = ([[0.0] * SIZES[2] for _ in USES] for _ in range(2))
    for sido, table in homes.items():
        for (use, _, area), (v, _) in table.items():
            exposure[use][area] += v
        for (use, _, area), v in counts.get(sido, {}).items():
            n[use][area] += v
    return [[round(1e4 * n[u][a] / exposure[u][a], 1) if n[u][a] >= register.MIN_FIRES else None for a in range(SIZES[2])] for u in range(SIZES[0])]


# ───────────── 확인 ─────────────
def check_official() -> dict[str, list[dict[str, Any]]]:
    """계산에 쓰지 않은 공식 통계(층수별·연면적별 동수, 2025년 말)와 대장에서 센 주건축물 수."""
    mine = fire_data.load_json(register.LINKS_NAME)["main_buildings"]["sizes"]
    out = {}
    for name, labels in TABLES[1:]:
        official = register.read_official(name)
        gaps = [math.log(counts[k] / official[(YEARS[-1], sido)][k]) for sido, counts in mine[name].items() for k in range(len(labels)) if official[(YEARS[-1], sido)][k] >= 100]
        out[name] = [
            {"label": label, "official": round(official[(YEARS[-1], "합계")][k]), "counted": n, "ratio": round(n / official[(YEARS[-1], "합계")][k], 3)}
            for k, label in enumerate(labels)
            for n in (sum(counts[k] for counts in mine[name].values()),)
        ]
        out[name + "_typical_error"] = round(math.exp(math.sqrt(sum(v * v for v in gaps) / len(gaps))) - 1, 3)  # type: ignore[assignment]
    return out


SHAPES = (("시도마다의 용도 × 층수 × 연면적 배수만", ()), ("전국의 두 속성씩 짝지은 배수를 더함", NATIONAL[:3]), ("전국의 세 속성이 만나는 칸마다", NATIONAL))
PRIORS = (1.0, 3.0, 10.0, 30.0)


def compare(fires: Sequence[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """속성을 어디까지 함께 볼지(SHAPES)와 화재가 적은 칸의 배수를 1 쪽으로 얼마나 당길지(PRIORS)를 고른 근거.

    배우지 않은 해의 화재가 어떤 건물에서 났는지를 얼마나 잘 짚는지(로그 가능도)를 견준다. chosen_on은 2020-2023년에서 한 해씩 빼고
    잰 값, confirmed_on은 2024-2025년의 값이고 둘 다 첫째 것과의 차이다. register.PRIOR_FIRES는 chosen_on이 가장 큰 값이다.
    ratio는 크게 어긋나는 두 가지 건물(1만㎡ 이상 공장, 100㎡ 미만 창고·축사 등)에서 2024-2025년의 예상 화재 수 ÷ 실제다.
    """

    def test(train: Sequence[int], years: Sequence[int], together: Sequence[tuple[int, ...]], prior: float) -> tuple[float, list[float]]:
        model, homes, counts = Occurrence(estimate(fires, train, together, prior)), register.cells(tuple(years)), count_fires(fires, years).table
        expected = {(sido, cell): model.exact(sido, cell) * n for sido, table in homes.items() for cell, (_, n) in table.items()}
        whole = math.fsum(expected.values())
        score = math.fsum(y * math.log(model.exact(sido, cell) / whole) for sido, table in counts.items() for cell, y in table.items())
        ratio = [
            sum(n for (_, cell), n in expected.items() if (cell[0], cell[2]) == kind) / sum(y for table in counts.values() for cell, y in table.items() if (cell[0], cell[2]) == kind)
            for kind in ((USES.index("공업용"), len(AREAS) - 1), (USES.index("기타"), 0))
        ]
        return score, [round(v, 2) for v in ratio]

    results = {}
    for together, prior in dict.fromkeys([*((together, register.PRIOR_FIRES) for _, together in SHAPES), *((NATIONAL, prior) for prior in PRIORS)]):
        within = math.fsum(test([y for y in TRAIN_YEARS if y != out], (out,), together, prior)[0] for out in TRAIN_YEARS)
        results[together, prior] = (within, *test(TRAIN_YEARS, TEST_YEARS, together, prior))

    def gains(keys: Sequence[tuple[Any, float]]) -> list[dict[str, float]]:
        return [{name: round(results[key][k] - results[keys[0]][k], 1) for k, name in enumerate(("chosen_on", "confirmed_on"))} for key in keys]

    by_shape, by_prior = [(together, register.PRIOR_FIRES) for _, together in SHAPES], [(NATIONAL, prior) for prior in PRIORS]
    shapes = [{"label": label, **gain, "ratio": results[key][2]} for (label, _), key, gain in zip(SHAPES, by_shape, gains(by_shape))]
    return shapes, [{"prior": prior, **gain} for prior, gain in zip(PRIORS, gains(by_prior))]


def check_future(fires: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """2020-2023년으로 만든 발생률이 2024-2025년 화재 수를 맞히나. 시도 × 구간마다 예상 건수와 실제 건수를 견준다."""
    past, homes, counts = Occurrence(estimate(fires, TRAIN_YEARS)), register.cells(TEST_YEARS), count_fires(fires, TEST_YEARS).table
    expected: Counter[tuple[int, str, int]] = Counter()
    actual: Counter[tuple[int, str, int]] = Counter()
    for sido, table in homes.items():
        for cell, (_, weighted) in table.items():
            for d, k in enumerate(cell):
                expected[(d, sido, k)] += past.exact(sido, cell) * weighted
        for cell, n in counts[sido].items():
            for d, k in enumerate(cell):
                actual[(d, sido, k)] += n
    out: dict[str, Any] = {"expected": round(sum(v for (d, _, _), v in expected.items() if d == 0)), "actual": round(sum(v for (d, _, _), v in actual.items() if d == 0))}
    out["ratio"] = round(out["expected"] / out["actual"], 3)
    for d, (name, _) in enumerate(TABLES):
        keys = [k for k in expected if k[0] == d]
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
    spec, links = estimate(fires, YEARS), register.load_links()
    counted: Counted = spec["counted"]
    outside: Counter[str] = Counter()
    for f in fires:
        outside[register.fire_group(f)] += 1 - links.registered_share(f)  # type: ignore[assignment]
    facts = direct_rates(fires, YEARS)
    by_year = {name: [[row["rate"] for row in direct_rates(fires, (y,))[name]] for y in YEARS] for name, _ in TABLES}
    official, future, (shapes, priors) = check_official(), check_future(fires), compare(fires)
    best = max(priors, key=lambda r: r["chosen_on"])["prior"]
    if best != register.PRIOR_FIRES:
        raise SystemExit(f"당기는 세기는 {best:g}건이 가장 낫습니다. register.PRIOR_FIRES를 고치세요.")
    total = sum(n for table in register.cells(YEARS).values() for n, _ in table.values())
    print(f"건축물 화재 {len(fires):,}건 가운데 대장의 건물에서 난 것 {counted.total:,.0f}건 ({counted.total / len(fires):.1%}). 나머지: " + ", ".join(f"{k} {v:,.0f}건" for k, v in outside.most_common()))
    print(f"  그 시도에 건물이 없는 칸에서 같은 화재의 다른 칸으로 옮긴 몫 {counted.moved:,.1f}건, 놓을 칸이 하나도 없는 몫 {counted.misfit:,.1f}건, 층수나 연면적이 없는 몫 {counted.no_size:,.1f}건")
    print(f"건물 해마다 평균 {total / len(YEARS):,.0f}동, 1만 동당 연간 {1e4 * counted.total / total:.1f}건 (기록된 화재를 모두 나누면 {1e4 * len(fires) / total:.1f}건)")
    for name, _ in TABLES:
        print("  1만 동당 연간 " + "  ".join(f"{r['label']} {r['rate']}" for r in facts[name]))
    print("계산에 쓰지 않은 공식 동수와의 비: " + " / ".join(", ".join(f"{r['label']} {r['ratio']}" for r in official[name]) for name in ("floors", "area")))
    print(f"2020-2023 → 2024-2025: 예상 {future['expected']:,}건, 실제 {future['actual']:,}건 ({future['ratio']}배)", {k: future[k] for k in ("use", "floors", "area")})
    print("속성을 함께 보기 (한 해씩 빼고 / 2024-2025년): " + ", ".join(f"{r['label']} {r['chosen_on']:+.1f} / {r['confirmed_on']:+.1f}" for r in shapes))
    print("화재가 적은 칸을 당기는 세기: " + ", ".join(f"{r['prior']:g}건 {r['chosen_on']:+.1f} / {r['confirmed_on']:+.1f}" for r in priors))
    fire_data.save_json(
        OCCURRENCE_NAME,
        {
            "metadata": {
                "method": "발생률 = 전국의 용도·층수·연면적 칸마다의 발생률 × 시도 배수 (반복비례맞춤) × 세부 용도 배수 × 사용승인 연대 배수 × 골조 배수 (이은 화재)",
                "unit": "nation은 [용도][층수][연면적] 칸의 건물 한 동에서 한 해에 예상되는 화재 수 (시도 배수를 곱하기 전). sido의 use·floors·area는 시도 배수, cells의 끝은 세부 용도·연대·골조의 배수를 곱한 건물 수",
                "years": [YEARS[0], YEARS[-1]],
                "n_building_fires": len(fires),
                "n_used": round(counted.total),
                "placed": {k: round(getattr(counted, k), 2) for k in ("total", "moved", "misfit", "no_size")},  # 화재를 대장의 칸에 놓을 때 옮긴 몫 (Counted)
                "outside": {k: round(v) for k, v in outside.most_common()},
                "building_years": round(total),
                "recorded_rate": round(1e4 * len(fires) / total, 2),
                "used_rate": round(1e4 * counted.total / total, 2),
                "stock_source": "국토교통부 건축물대장 표제부(2026년 11월)와 건축물통계 (data/stock/README.md)",
            },
            "labels": {name: list(labels) for name, labels in TABLES},
            "direct": facts,
            "by_use_and_area": by_use_and_area(fires, YEARS),
            "by_year": {"years": list(YEARS), **by_year},
            "official": official,
            "future": future,
            "shapes": shapes,
            "priors": priors,
            "hourly": hourly(fires, YEARS),
            "use_averages": use_averages(),
            "own_size": {group: [round(v, 4) for v in values] for group, values in links.own_size.items()},  # 적힌 연면적이 건물 하나의 것인 비율 (labels의 area 구간마다)
            "registered_share": [{"group": group, "floors": floors, "share": values} for (group, floors), values in links.share.items()],  # 연면적 50·100·200㎡에서 나눈 네 구간
        },
        {"looks": spec["looks"], "nation": spec["nation"], "sido": spec["sido"]},
    )
    print(f"저장: data/{OCCURRENCE_NAME}")


if __name__ == "__main__":
    main()
