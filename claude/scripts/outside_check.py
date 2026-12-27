"""지도를 만드는 데 한 번도 쓰지 않은 바깥 자료로 확인한다.

2024-2025년 화재는 시험에만 썼지만 여러 판을 견주느라 되풀이해 봤다. 그래서 만드는 동안 본 적이 없는 자료 두 가지로 다시 잰다.

1. 2015년 전국 화재: 4년 반에서 9년 뒤의 화재로 배운 것이 그 전에도 맞나.
   이 자료에는 건물의 구조와 면적이 없고 장소와 읍면동만 있다. 그래서 장소와 동네의 소방대 도착 시간만으로 모형을 만들어,
   똑같은 조건만 준 2024-2025년의 결과와 견준다.
2. 경상남도의 대지마다 불이 났는지를 적은 자료 (2014년 1월-2018년 12월): 번지까지 아는 자료에서도 발생률이 맞나.
   불이 난 대지는 모두, 나지 않은 대지는 일부만 들어 있어서, 연면적이 늘 때 불이 몇 배로 잦아지는지와 순위(AUC)를 견준다.
   건물이 하나뿐인 대지만 쓴다. 여러 동이 있으면 연면적이 단지 전체의 것이다.

입력 (저장소에 넣지 않았다. 다시 나눠 줄 수 있는 자료가 아니다)
  --fires2015 화재.csv   R 패키지 datatoys의 fire (소방청 2015년 화재 44,435건)를 CSV로 바꾼 것
  --gyeongnam 폴더       LH COMPAS '김해시 화재 예측' 경진대회의 PJT002_train.csv와 PJT002_validation.csv
실행: python scripts/outside_check.py --fires2015 화재.csv --gyeongnam 폴더   →  data/outside_check.json   (약 1분)
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import arrival, fire_data, metrics, occurrence, regions, register, scoring  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TEST_YEARS, TRAIN_YEARS, to_float  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import derive_rules, passed_rules  # noqa: E402

OUTSIDE_NAME = "outside_check.json"
SEEN = frozenset({"장소대", "장소중", "동네"})  # 2015년 자료에서 알 수 있는 조건
NOT_BUILDINGS = frozenset({"자동차,철도차량", "임야", "선박,항공기", "위험물,가스제조소", "기타"})
SIDO = "경상남도"
USE_NAMES = {"동.식물 관련시설": "동물및식물관련시설", "분뇨.쓰레기처리시설": "자원순환관련시설", "시장": "판매시설", "장례식장": "장례시설", "파출소": "제1종근린생활시설"}  # 경진대회 자료의 표기 → 대장의 이름


# ───────────── 1. 2015년 전국 화재 ─────────────
def read_2015(path: Path, places: set[tuple[str, str]]) -> list[dict[str, Any]]:
    """건물에서 난 화재. 지금 자료의 건축물 화재에 나오는 장소만 쓴다."""
    out = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            large, middle = r["장소대분류"].strip(), r["장소중분류"].strip()
            if large in NOT_BUILDINGS or (large, middle) not in places:
                continue
            items = {i for i in (f"장소대:{large}" if large in fire_data.PLACE_LARGE else None, f"장소중:{fire_data.PLACE_MIDDLE[middle]}" if middle in fire_data.PLACE_MIDDLE else None) if i}
            crew = arrival.find((), r["시도"].strip(), r["시군구"].strip(), r["읍면동"].strip())
            out.append({"basket": frozenset(items | ({crew["item"]} if crew else set())), "sido": regions.SIDO.get(r["시도"].strip(), ""), "real": to_float(r["재산피해소계"]) or 0.0, "cas": to_float(r["인명피해.명.소계"]) or 0.0, "found": crew is not None})
    return out


def check_2015(path: Path, fires: list[dict[str, Any]]) -> dict[str, Any]:
    some = [{**f, "basket": frozenset(i for i in f["basket"] if fire_data.dimension(i) in SEEN)} for f in fires]
    train, test = fire_data.by_years(some, TRAIN_YEARS), fire_data.by_years(some, TEST_YEARS)
    before = read_2015(path, {f["place"][:2] for f in fires})
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    chosen = fire_data.load_json("validation_report.json")["selection"]["c"]
    out: dict[str, Any] = {"fires": len(before), "found_town": round(sum(f["found"] for f in before) / len(before), 4), "conditions": ["장소", "소방대 도착"], "targets": {}}
    for t in ("prop", "cas"):  # 번진 범위는 2015년 자료에 없다
        model, _ = scoring.fit_model(train, fire_data.labels(train, t, limits), info["frequent_items"], passed_rules(tests, t), chosen[t]["chosen"])
        row = {}
        for name, part in (("later", test), ("before", before)):
            # 상위 5%의 금액은 그 자료 안에서 정한다. 2015년의 물가는 지금과 다르고, 한 해 안에서는 물가를 맞출 필요가 없다
            edge = fire_data.top_share_limit(fire_data.usual_amount(f, limits) for f in part)
            y = [fire_data.usual_amount(f, limits) >= edge if t == "prop" else f["cas"] >= 1 for f in part]
            scores = [model.linear(f["basket"]) for f in part]
            low, high = metrics.auc_interval(scores, y)
            row[name] = {"fires": len(part), "rate": round(sum(y) / len(y), 4), "auc": round(metrics.roc_auc(metrics.groups(scores, y)), 4), "ci95": [round(low, 4), round(high, 4)]}
        out["targets"][t] = row
        print(f"2015년 {TARGET_NAMES[t]}: 장소와 소방대 도착만으로 AUC {row['before']['auc']} {row['before']['ci95']} (2024-2025년 {row['later']['auc']} {row['later']['ci95']}), 비율 {row['before']['rate']:.1%} (2024-2025년 {row['later']['rate']:.1%})")
    return out


# ───────────── 2. 경상남도의 대지 ─────────────
def read_lots(folder: Path) -> list[dict[str, Any]]:
    """용도를 아는 대지. fire는 그 대지에 불이 난 적이 있는지다."""
    out = []
    for name in ("PJT002_train.csv", "PJT002_validation.csv"):
        with open(folder / name, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                use = USE_NAMES.get(r["bldng_us"], r["bldng_us"])
                if not use:
                    continue
                year = r["dt_of_athrztn"][:4]
                out.append({"use": use, "floors": to_float(r["ttl_grnd_flr"]), "area": to_float(r["ttl_ar"]), "year": int(year) if year.isdigit() and 1900 < int(year) < 2020 else None, "count": to_float(r["bldng_cnt"]) or 0, "fire": r["fr_yn"] == "Y"})
    return out


def check_lots(folder: Path) -> dict[str, Any]:
    model, lots = occurrence.load(), read_lots(folder)
    unknown = {lot["use"] for lot in lots} - set(register.REGISTER_USE)
    if unknown:
        sys.exit(f"대장의 용도에 없는 이름: {sorted(unknown)}")
    rows = []
    for lot in lots:
        cell = (register.REGISTER_USE[lot["use"]], register.floor_class(lot["floors"]), register.area_class(lot["area"]))
        rate = model.rate(SIDO, cell)
        if rate and cell[2] is not None and lot["count"] <= 1:
            rows.append((rate * math.prod(v for _, v in model.look(lot["use"], built_year=lot["year"], cell=cell)), cell, lot["area"], lot["fire"]))
    fires, calm = sum(y for *_, y in rows), sum(not y for *_, y in rows)
    usual = sum(rate for rate, _, _, y in rows if not y) / calm
    by_area = []
    for k, label in enumerate(register.AREAS):
        part = [(rate, y) for rate, cell, _, y in rows if cell[2] == k]
        n, quiet = sum(y for _, y in part), sum(not y for _, y in part)
        by_area.append({"label": label, "fires": n, "calm": quiet, "actual": round(n / quiet / (fires / calm), 2), "expected": round(sum(rate for rate, y in part if not y) / quiet / usual, 2)})
    auc = lambda values: round(metrics.roc_auc(metrics.groups(values, [y for *_, y in rows])), 4)  # noqa: E731
    by_use = {}
    for u, name in enumerate(register.USES):
        part = [(rate, y) for rate, cell, _, y in rows if cell[0] == u]
        by_use[name] = {"fires": sum(y for _, y in part), "calm": sum(not y for _, y in part), "auc": round(metrics.roc_auc(metrics.groups([r for r, _ in part], [y for _, y in part])), 4)}
    out = {"lots": len(lots), "single": len(rows), "fires": fires, "calm": calm, "auc": auc([rate for rate, *_ in rows]), "auc_area_only": auc([area for _, _, area, _ in rows]), "by_area": by_area, "by_use": by_use, "years": yearly_fires(lots, model)}
    print(f"경상남도: 건물이 하나뿐인 대지 {len(rows):,}곳 (불이 난 곳 {fires:,}). 발생률의 AUC {out['auc']} (연면적만 {out['auc_area_only']})")
    print("  연면적마다 불이 난 정도, 평균의 몇 배 (실제 / 예상): " + ", ".join(f"{r['label']} {r['actual']}/{r['expected']}" for r in by_area))
    print(f"  해마다의 화재 (2014-2018년 실제 / 2020-2025년 발생률로 예상): {out['years']['actual']:,} / {out['years']['expected']:,}")
    return out


def yearly_fires(lots: list[dict[str, Any]], model: occurrence.Occurrence) -> dict[str, Any]:
    """용도마다 한 해에 불이 난 대지의 수와, 그때까지 지은 건물에서 우리 발생률로 예상한 화재 수."""
    seen: Counter[int] = Counter()
    for lot in lots:
        if lot["fire"]:
            seen[register.REGISTER_USE[lot["use"]]] += 1
    expected: dict[int, float] = defaultdict(float)
    for row in register.load_rows():
        if row.sido == SIDO and row.cell[0] is not None and (rate := model.rate(SIDO, row.cell)):
            rate *= math.prod(v for _, v in model.look(row.use, row.detail, cell=row.cell))
            expected[row.cell[0]] += rate * sum(n * model.looks["era"].get(register.era_of(col), 1.0) for col, n in enumerate(row.n) if not register.COLUMNS[col].isdigit())  # 2019년까지 지은 건물
    by_use = [{"label": name, "actual": round(seen[u] / 5), "expected": round(expected[u])} for u, name in enumerate(register.USES)]
    return {"actual": sum(r["actual"] for r in by_use), "expected": sum(r["expected"] for r in by_use), "by_use": by_use}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fires2015", type=Path, required=True)
    ap.add_argument("--gyeongnam", type=Path, required=True)
    args = ap.parse_args()
    out = {"fires2015": check_2015(args.fires2015, fire_data.load_building_fires()[1]), "gyeongnam": check_lots(args.gyeongnam)}
    fire_data.save_json(OUTSIDE_NAME, out)
    print(f"저장: data/{OUTSIDE_NAME}")


if __name__ == "__main__":
    main()
