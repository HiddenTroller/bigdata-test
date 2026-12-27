"""시도·시군구별 건축물 화재 통계를 만든다. 지도를 축소했을 때 구역 색칠에 쓴다.

- 원자료에 시군구까지만 있다. 읍면동 칸이 없어 읍면동은 경계만 보여 주고 값은 넣지 않는다.
- '불이 났을 때' 값은 불이 난 건축물 가운데 피해가 컸던 비율이다. 재산피해는 시도마다의 기록 방식을 맞춘 뒤의 값이다 (fire_data.sido_ratios).
  지역마다 건물 구성이 달라 비율이 다를 수 있으므로, 점수 모형이 그 지역 화재의 조건으로 예상한 비율도 함께 적는다.
- '1년 동안' 값은 6년 평균 화재 수를 건축물 연면적과 인구로 나눈 발생률이다. 시군구의 건물 수는 공개된 표가 없어 연면적을 쓴다.
  분모는 2025년 말 값 하나뿐이라, 그사이 건물이 많이 늘어난 곳은 조금 낮게 나온다.
- 행정구역 이름은 regions.py로 맞춘다. 2023년에 대구로 옮긴 군위군은 대구에 넣는다.

경계 파일(static/geo/regions.topo.json)은 통계청 2018년 센서스 경계를 단순화한 것이다. 만드는 방법은 static/geo/README.md.
실행: python scripts/build_regions.py   →  data/regions.json
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics, regions, scoring  # noqa: E402
from scripts.fire_data import TARGETS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME  # noqa: E402

REGIONS_NAME = "regions.json"
BOUNDARY = ROOT_DIR / "static" / "geo" / "regions.topo.json"


def summarize(fires: list[dict[str, Any]], limits: dict[str, Any], models: dict[str, scoring.Model]) -> dict[str, Any]:
    out: dict[str, Any] = {"fires": len(fires)}
    for t in TARGETS:
        known = fire_data.labelled(fires, t)
        hits = sum(fire_data.labels(known, t, limits))
        low, high = metrics.wilson(hits, len(known))
        expected = math.fsum(models[t].probability(f["basket"]) for f in known) / len(known)
        out[t] = {"n": len(known), "hits": hits, "rate": round(hits / len(known), 4), "ci95": [round(low, 4), round(high, 4)], "expected": round(expected, 4)}
    return out


def read_stock() -> dict[str, dict[str, float]]:
    """구역 이름 → 2025년 말 인구, 건축물 연면적(㎡), 30년 이상 된 건축물의 연면적. 시도와 전국('')은 시군구를 더한 값이다."""
    out: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    with open(ROOT_DIR / "data" / "stock" / "sigungu_2025.csv", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            region = regions.record_region(r["시도"], r["시군구"])
            assert region is not None
            for name in {region[0], " ".join(region).strip(), ""}:
                for column in ("인구", "연면적", "30년 이상 연면적"):
                    out[name][column] += float(r[column])
    return out


def per_year(row: dict[str, Any], stock: dict[str, float], years: dict[str, int]) -> dict[str, Any]:
    """해마다의 발생률: 연면적 100만㎡당과 인구 10만 명당. years는 그 피해가 적혀 있는 해의 수."""
    million = stock["연면적"] / 1e6
    return {
        "year": {"fires": round(row["fires"] / years["cas"] / million, 3), **{t: round(row[t]["hits"] / years[t] / million, 3) for t in TARGETS}},
        "per_100k": round(row["fires"] / years["cas"] / (stock["인구"] / 1e5), 2),
        "old_share": round(stock["30년 이상 연면적"] / stock["연면적"], 4),
    }


def main() -> None:
    limits = fire_data.load_json(RULES_NAME)["metadata"]["limits"]
    models = scoring.load_models()[0]
    fires = fire_data.load_building_fires()[1]
    by_level: dict[str, dict[str, list[dict[str, Any]]]] = {"sido": {}, "sgg": {}}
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
    recorded = {t: len({f["year"] for f in fire_data.labelled(fires, t)}) for t in TARGETS}
    nation = summarize(fires, limits, models)
    out: dict[str, Any] = {"n_fires": len(fires), "no_region": skipped, "years": [years[0], years[-1]], "stock": "2025년 말 건축물 연면적과 주민등록 인구 (data/stock/README.md)", "nation": {**nation, **per_year(nation, stock[""], recorded)}}
    for level, members in by_level.items():
        names = {g["properties"][level] for g in shapes[level]["geometries"]}
        if names != set(members):
            sys.exit(f"{level}: 경계와 기록의 이름이 다릅니다. 경계에만 {sorted(names - set(members))}, 기록에만 {sorted(set(members) - names)}")
        if set(members) - set(stock):
            sys.exit(f"{level}: 건축물 통계에 없는 이름 {sorted(set(members) - set(stock))}")
        table = {name: summarize(part, limits, models) for name, part in sorted(members.items())}
        table = {name: {**row, **per_year(row, stock[name], recorded)} for name, row in table.items()}

        def fifths(values: list[float]) -> list[float]:
            return [sorted(values)[len(values) * k // 5] for k in range(1, 5)]  # 지역을 다섯 묶음으로 나누는 경계

        out[level] = {"cuts": {t: fifths([r[t]["rate"] for r in table.values()]) for t in TARGETS}, "year_cuts": {t: fifths([r["year"][t] for r in table.values()]) for t in TARGETS}, "rows": table}
        fires_in = [r["fires"] for r in table.values()]
        print(f"{level}: {len(table)}곳, 화재 {min(fires_in):,}~{max(fires_in):,}건, 재산피해 비율 {min(r['prop']['rate'] for r in table.values()):.1%}~{max(r['prop']['rate'] for r in table.values()):.1%}, 연면적 100만㎡당 연간 화재 {min(r['year']['fires'] for r in table.values()):.1f}~{max(r['year']['fires'] for r in table.values()):.1f}건")
    fire_data.save_json(REGIONS_NAME, out)
    print(f"저장: data/{REGIONS_NAME} (시도를 알 수 없는 화재 {skipped}건 제외)")


if __name__ == "__main__":
    main()
