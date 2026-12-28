"""시도·시군구·읍면동별 건축물 화재 통계를 만든다. 지도를 축소했을 때 구역 색칠에 쓴다.

- '불이 났을 때' 값은 불이 난 건축물 가운데 피해가 컸던 비율이다. 재산피해는 시도마다의 기록 방식을 맞춘 뒤의 값이다 (fire_data.sido_ratios).
  지역마다 건물 구성이 달라 비율이 다를 수 있으므로, 점수 모형이 그 지역 화재의 조건으로 예상한 비율도 함께 적는다.
- '1년 동안' 값은 대장의 건물에서 난 화재 수를 건축물대장의 건물 수(2026년 11월)로 나눈, 건물 1만 동당 해마다의 건수다.
  시도와 시군구에는 건축물 연면적 100만㎡당, 인구 10만 명당 값도 함께 적는다.
- 읍면동은 원자료에 없는 칸이다. 2020-2023년 화재는 소방청의 다른 API와 이어서 얻었고, 그 뒤의 화재는 출동한 119안전센터와 거리,
  값이 같은 건물이 있는 곳으로 구역마다의 확률을 구해 그만큼씩 나눠 센다 (link_buildings.py, find_unit.py). 그래서 화재 수에 소수가 생긴다.
  화재 기록과 대장의 읍면동은 법정동이고 지도의 경계는 행정동이라, 둘로 똑같이 나뉘는 가장 작은 구역으로 묶었다.
  화재가 적은 구역은 비율이 우연히 크게 흔들려서, 칠하는 값(shown)은 화재가 적을수록 그 시군구의 값에 가깝게 당긴다.
  당기는 세기는 구역들이 시군구의 값에서 실제로 얼마나 흩어져 있는지로 정한다 (metrics.pull_strength). 적힌 건수와 비율은 그대로다.
  화재 기록이 하나도 없는 구역은 칠하지 않고, 대장에 건물이 한 동도 없는 구역에는 1년 값을 내지 않는다. 시군구의 값을 그 구역의 값처럼 보여 주지 않는다.
  비율의 95% 구간에는 화재를 확률만큼 나눠 센 데서 오는 흔들림도 넣는다 (metrics.shared_wilson). 배분을 되풀이해 다시 뽑은 구간과 맞는지 확인한다 (redraw).
- 행정구역 이름은 regions.py로 맞춘다. 2023년에 대구로 옮긴 군위군은 대구에 넣는다.

경계 파일(static/geo/regions.topo.json)은 통계청 2018년 센서스 경계를 단순화한 것이다. 만드는 방법은 static/geo/README.md.
실행: python scripts/build_regions.py   →  data/regions.json
"""

from __future__ import annotations

import csv
import json
import math
import random
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics, regions, register, scoring  # noqa: E402
from scripts.fire_data import TARGETS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME  # noqa: E402

REGIONS_NAME = "regions.json"
BOUNDARY = ROOT_DIR / "static" / "geo" / "regions.topo.json"
Fire = dict[str, Any]


def summarize(fires: list[Fire], limits: dict[str, Any], models: dict[str, scoring.Model], weights: list[float] | None = None) -> dict[str, Any]:
    """화재 수와, 피해마다 컸던 비율. weights를 주면 화재 한 건을 그 무게로 센다."""
    pairs = list(zip(fires, weights or [1] * len(fires)))
    out: dict[str, Any] = {"fires": round(sum(w for _, w in pairs), 2) if weights else len(fires)}
    for t in TARGETS:
        known = [(f, w) for f, w in pairs if t != "burn" or f["reach"]]
        flags = fire_data.labels([f for f, _ in known], t, limits)
        n, hits = sum(w for _, w in known), sum(w for (_, w), y in zip(known, flags) if y)
        low, high = metrics.shared_wilson(flags, [w for _, w in known]) if n else (0.0, 1.0)
        expected = math.fsum(w * models[t].probability(f["basket"]) for f, w in known) / n if n else None
        out[t] = {"n": round(n, 2) if weights else n, "hits": round(hits, 2) if weights else hits, "rate": round(hits / n, 4) if n else None, "ci95": [round(low, 4), round(high, 4)], "expected": None if expected is None else round(expected, 4)}
    return out


def read_stock() -> dict[str, dict[str, float]]:
    """구역 이름 → 2025년 말 인구와 건축물 연면적(㎡), 2026년 11월 건물 수. 시도와 전국('')은 시군구를 더한 값이다."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    def add(region: tuple[str, str], values: dict[str, float]) -> None:
        for name in {region[0], " ".join(region).strip(), ""}:
            for column, v in values.items():
                out[name][column] += v

    with open(register.STOCK_DIR / "sigungu_2025.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            region = regions.record_region(r["시도"], r["시군구"])
            assert region is not None
            add(region, {k: float(r[k]) for k in ("인구", "연면적")})
    for r in read_units():
        sido, _, sgg = r["시군구"].partition(" ")
        add((sido, sgg), {k: float(r[k]) for k in ("건물", "사용승인 연도 있음", OLD)})
    return out


OLD = f"{register.OLD_YEAR}년 이전"


def read_units() -> list[dict[str, str]]:
    with open(register.STOCK_DIR / register.UNITS_NAME, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def yearly(fires: list[Fire], homes: float, limits: dict[str, Any], share: dict[str, float]) -> dict[str, float]:
    """대장의 건물 1만 동에서 해마다 난 건수. 피해마다 기록이 있는 해의 수로 나눈다."""
    out = {}
    for name in ("fires", *TARGETS):
        part = fires if name == "fires" else fire_data.labelled(fires, name)
        hits = [True] * len(part) if name == "fires" else fire_data.labels(part, name, limits)
        out[name] = 1e4 * sum(share[f["id"]] for f, hit in zip(part, hits) if hit) / homes / YEARS_OF[name] if homes else 0.0
    return out


YEARS_OF: dict[str, int] = {}  # 피해마다 기록이 있는 해의 수. main에서 채운다


def usual_arrival(fires: list[Fire]) -> float:
    """화재가 난 동네들의 소방대 도착 시간(분)의 평균."""
    minutes = fire_data.read_arrivals()
    each = [sum(n * minutes[unit][0] for unit, n in f["units"]) / sum(n for _, n in f["units"]) for f in fires if f["units"]]
    return round(math.fsum(each) / len(each), 2)


def describe_region(row: dict[str, Any], fires: list[Fire], stock: dict[str, float], limits: dict[str, Any], share: dict[str, float]) -> dict[str, Any]:
    each = yearly(fires, stock["건물"], limits, share)
    return {
        **row,
        "homes": round(stock["건물"]),
        "year": {k: round(v, 3) for k, v in each.items()},
        "per_100k": round(row["fires"] / YEARS_OF["fires"] / (stock["인구"] / 1e5), 2),
        "per_million": round(row["fires"] / YEARS_OF["fires"] / (stock["연면적"] / 1e6), 2),
        "old_share": round(stock[OLD] / stock["사용승인 연도 있음"], 4),
        "arrive": usual_arrival(fires),
    }


def fifths(values: list[float | None]) -> list[float]:
    """지역을 다섯 묶음으로 나누는 경계. 값이 없는 지역은 뺀다."""
    known = sorted(v for v in values if v is not None)
    return [known[len(known) * k // 5] for k in range(1, 5)]


# ───────────── 읍면동 ─────────────
def unit_names(shapes: list[dict[str, str]], unit_of: list[int], legal: dict[int, list[str]], homes: dict[int, float]) -> dict[int, dict[str, Any]]:
    """구역마다의 이름. 경계가 하나면 그 이름, 여럿이면 거기 든 법정동의 이름."""
    members: dict[int, list[dict[str, str]]] = defaultdict(list)
    for shape, unit in zip(shapes, unit_of):
        members[unit].append(shape)
    out = {}
    for unit, inside in members.items():
        towns = legal.get(unit, [])
        if len(inside) == 1:
            name = inside[0]["name"]
        else:
            name = "·".join(towns[:3]) + (f" 외 {len(towns) - 3}곳" if len(towns) > 3 else "")
        out[unit] = {"name": name, "sgg": inside[0]["sgg"], "shapes": len(inside), "towns": len(towns)}
    return out


def read_towns() -> dict[int, list[str]]:
    """구역 → 지금 쓰는 법정동 이름들."""
    out: dict[int, list[str]] = defaultdict(list)
    seen = set()
    with open(register.STOCK_DIR / "bdong.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["코드"] and r["코드"] not in seen:  # 같은 코드의 뒷줄은 옛 이름이다
                seen.add(r["코드"])
                if r["읍면동"] not in out[int(r["구역"])]:
                    out[int(r["구역"])].append(r["읍면동"])
    return out


def pull(pairs: list[tuple[float, float]], strength: float, base: list[float]) -> list[float]:
    """(건수, 분모)를 base 쪽으로 당긴 비율. strength는 base를 뒷받침하는 가상의 분모다."""
    return [(hits + strength * b) / (n + strength) for (hits, n), b in zip(pairs, base)]


REDRAWS, REDRAWN = 2_000, 200  # 배분을 다시 뽑는 횟수, 확인할 구역의 수


def redraw(members: list[tuple[list[bool], list[float]]]) -> dict[str, Any]:
    """화재를 확률로 나눠 센 탓에 95% 구간이 몇 배로 넓어지나. 배분을 되풀이해 다시 뽑은 것(drawn)과 계산식(formula, metrics.shared_wilson)을 견준다.

    되풀이마다 화재가 이 구역의 것인지 확률대로 새로 정하고, 이 구역의 것이 된 화재로 비율의 사후분포(베타)에서 하나를 뽑는다. 넓어진 정도는 화재를 나눠 센 건수
    그대로 두고 뽑은 구간과 견준 것이다. members는 (화재마다 피해가 컸나, 이 구역일 확률)이다.
    """
    rng, drawn, formula = random.Random(77), [], []

    def spread(sample: Callable[[], tuple[float, float]]) -> float:
        rates = sorted(rng.betavariate(k + 0.5, n - k + 0.5) for n, k in (sample() for _ in range(REDRAWS)))
        return rates[int(0.975 * REDRAWS)] - rates[int(0.025 * REDRAWS)]

    for flags, weights in members:
        shared, sure = [(y, w) for y, w in zip(flags, weights) if w < 1], [y for y, w in zip(flags, weights) if w >= 1]
        fixed = math.fsum(weights), math.fsum(w for y, w in zip(flags, weights) if y)

        def again() -> tuple[float, float]:
            mine = [y for y, w in shared if rng.random() < w]  # noqa: B023
            return len(sure) + len(mine), sum(sure) + sum(mine)  # noqa: B023

        drawn.append(spread(again) / spread(lambda: fixed))  # noqa: B023
        (a, b), (c, d) = metrics.shared_wilson(flags, weights), metrics.wilson(fixed[1], fixed[0])
        formula.append((b - a) / (d - c))
    return {"units": len(members), "draws": REDRAWS, "drawn": round(math.fsum(drawn) / len(drawn), 3), "formula": round(math.fsum(formula) / len(formula), 3)}


def build_units(fires: list[Fire], shapes: list[dict[str, str]], sgg_rows: dict[str, dict[str, Any]], limits: dict[str, Any], models: dict[str, scoring.Model], share: dict[str, float]) -> dict[str, Any]:
    unit_of: list[int] = json.loads((register.STOCK_DIR / "emd_shapes.json").read_text(encoding="utf-8"))
    homes: dict[int, float] = defaultdict(float)
    old: dict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
    arrive: dict[int, float] = {}
    for r in read_units():
        unit = int(r["구역"])
        homes[unit] += float(r["건물"])
        old[unit][0] += float(r[OLD])
        old[unit][1] += float(r["사용승인 연도 있음"])
        arrive[unit] = float(r["도착(분)"])
    members: dict[int, tuple[list[Fire], list[float]]] = defaultdict(lambda: ([], []))
    for f in fires:
        whole = sum(n for _, n in f["units"])
        for unit, n in f["units"]:
            members[unit][0].append(f)
            members[unit][1].append(n / whole)
    names, years = unit_names(shapes, unit_of, read_towns(), homes), YEARS_OF
    rows, drawn = [], []
    for unit in range(max(unit_of) + 1):
        (part, weights), info = members[unit], names[unit]
        row = {**info, **summarize(part, limits, models, weights), "homes": round(homes[unit]), "old_share": round(old[unit][0] / old[unit][1], 4) if old[unit][1] else None, "arrive": arrive.get(unit)}
        flags = {"fires": [True] * len(part), **{t: fire_data.labels(part, t, limits) for t in TARGETS}}
        row["count"] = {k: sum(share[f["id"]] * w for f, w, hit in zip(part, weights, hits) if hit) for k, hits in flags.items()}
        row["year"] = {k: round(1e4 * v / years[k] / homes[unit], 3) if homes[unit] else None for k, v in row["count"].items()}
        rows.append(row)
        if row["fires"] >= 10:
            drawn.append((flags["prop"], weights))
    strengths: dict[str, dict[str, float]] = {"now": {}, "year": {}}
    shown: list[dict[str, dict[str, float | None]]] = [{"now": {}, "year": {}} for _ in rows]
    for t in TARGETS:
        now = [(r[t]["hits"], r[t]["n"]) for r in rows]
        base = [sgg_rows[r["sgg"]][t]["rate"] for r in rows]
        strengths["now"][t] = k = metrics.pull_strength(now, base)
        for s, r, v in zip(shown, rows, pull(now, k, base)):
            s["now"][t] = round(v, 4) if r[t]["n"] else None  # 화재 기록이 없으면 시군구의 값만 남으므로 칠하지 않는다
        each = [(r["count"][t], homes[u] * years[t] / 1e4) for u, r in enumerate(rows)]
        usual = [sgg_rows[r["sgg"]]["year"][t] for r in rows]
        strengths["year"][t] = k = metrics.pull_strength(each, usual, rate=True)
        for s, r, v in zip(shown, rows, pull(each, k, usual)):
            s["year"][t] = round(v, 3) if r["homes"] and r["fires"] else None
    for r, s in zip(rows, shown):
        del r["count"]
        r["shown"] = s
    inside = round(sum(sum(weights) for _, weights in members.values()))
    blank = {"no_fires": sum(not r["fires"] for r in rows), "no_homes": sum(not r["homes"] for r in rows)}
    interval = redraw(random.Random(5).sample(drawn, REDRAWN))
    print(f"읍면동에서 칠하지 않는 곳: 화재 기록이 없는 구역 {blank['no_fires']}곳, 대장에 건물이 없는 구역 {blank['no_homes']}곳. 화재를 확률로 나눠 센 탓에 95% 구간이 넓어지는 정도: 배분을 {REDRAWS:,}번 다시 뽑으면 {interval['drawn']:.3f}배, 계산식으로 {interval['formula']:.3f}배")
    print(f"읍면동: {len(rows):,}구역 (경계 {len(shapes):,}곳), 화재 {inside:,}건, 화재가 30건보다 적은 구역 {sum(r['fires'] < 30 for r in rows):,}곳. 당기는 세기 " + ", ".join(f"{t} {strengths['now'][t]:g}건 / {strengths['year'][t]:g}만 동·년" for t in TARGETS))
    return {
        "n_fires": inside,
        "strength": strengths,
        "blank": blank,
        "interval": interval,
        "cuts": {t: fifths([s["now"][t] for s in shown]) for t in TARGETS},
        "year_cuts": {t: fifths([s["year"][t] for s in shown]) for t in TARGETS},
        "of": unit_of,
        "rows": rows,
    }


def main() -> None:
    limits = fire_data.load_json(RULES_NAME)["metadata"]["limits"]
    models = scoring.load_record_models()
    fires = fire_data.load_building_fires()[1]
    links = register.load_links()
    share = {f["id"]: links.registered_share(f) for f in fires}
    by_level: dict[str, dict[str, list[Fire]]] = {"sido": {}, "sgg": {}}
    skipped = 0
    for f in fires:
        region = regions.record_region(f["sido"], f["sgg"])
        if region is None:
            skipped += 1
            continue
        by_level["sido"].setdefault(region[0], []).append(f)
        by_level["sgg"].setdefault(" ".join(region).strip(), []).append(f)

    shapes = json.loads(BOUNDARY.read_text(encoding="utf-8"))["objects"]
    years, stock = sorted({f["year"] for f in fires}), read_stock()
    YEARS_OF.update({"fires": len(years), **{t: len({f["year"] for f in fire_data.labelled(fires, t)}) for t in TARGETS}})
    nation = summarize(fires, limits, models)
    out: dict[str, Any] = {
        "n_fires": len(fires),
        "no_region": skipped,
        "years": [years[0], years[-1]],
        "stock": "건축물대장 표제부(2026년 11월)의 건물 수, 2025년 말 건축물 연면적과 주민등록 인구 (data/stock/README.md)",
        "nation": describe_region(nation, fires, stock[""], limits, share),
    }
    for level, members in by_level.items():
        names = {g["properties"][level] for g in shapes[level]["geometries"]}
        if names != set(members):
            sys.exit(f"{level}: 경계와 기록의 이름이 다릅니다. 경계에만 {sorted(names - set(members))}, 기록에만 {sorted(set(members) - names)}")
        if set(members) - {name for name, v in stock.items() if v["건물"] and v["인구"]}:
            sys.exit(f"{level}: 건축물 통계에 없는 이름 {sorted(set(members) - set(stock))}")
        table = {name: describe_region(summarize(part, limits, models), part, stock[name], limits, share) for name, part in sorted(members.items())}
        out[level] = {"cuts": {t: fifths([r[t]["rate"] for r in table.values()]) for t in TARGETS}, "year_cuts": {t: fifths([r["year"][t] for r in table.values()]) for t in TARGETS}, "rows": table}
        fires_in = [r["fires"] for r in table.values()]
        print(f"{level}: {len(table)}곳, 화재 {min(fires_in):,}~{max(fires_in):,}건, 재산피해 비율 {min(r['prop']['rate'] for r in table.values()):.1%}~{max(r['prop']['rate'] for r in table.values()):.1%}, 건물 1만 동당 연간 화재 {min(r['year']['fires'] for r in table.values()):.1f}~{max(r['year']['fires'] for r in table.values()):.1f}건")
    emd = build_units(fires, [g["properties"] for g in shapes["emd"]["geometries"]], out["sgg"]["rows"], limits, models, share)
    fire_data.save_json(REGIONS_NAME, out, {"emd": emd})
    print(f"저장: data/{REGIONS_NAME} (시도를 알 수 없는 화재 {skipped}건 제외)")


if __name__ == "__main__":
    main()
