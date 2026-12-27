"""소방대 도착 시간을 조건으로 넣은 까닭과, 점수에 넣지 않은 조건을 더 넣으면 나아지는지를 잰다. 지금 자료로 갈 수 있는 끝이 어디인지도 여기서 본다.

1. 화재 기록에 있지만 쓰지 않는 칸: 다중이용업소, 소방안전관리대상, 화재보험 의무 대상, 건물 상태(사용 중·빈집·공사 중), 지하층, 건축면적, 장소의 소분류.
   하나씩, 그리고 한꺼번에 넣어 본다. 대부분 대장에서 확인할 수 없어 지도에는 쓸 수 없는 값이다.
2. 시군구: 어느 시군구인지를 그대로 넣어 본다. 고령 인구, 소득, 업소 수처럼 시군구마다 하나씩 있는 통계를 무엇이든 붙였을 때 얻을 수 있는 것의 상한이다.
3. 확산의 사유: 소방서가 적은 '연소확대사유'에서 건물 사이가 좁아서 번진 화재가 얼마나 되나.
4. 소방대 도착: 동네의 도착 구간마다 피해가 컸던 비율. 먼 동네에 공장과 창고가 많은 만큼을 빼려고, 용도·연면적·벽이 같은 전국 화재의 비율로
   예상한 것의 몇 배인지도 구한다.

1과 2는 2020-2023년에서 한 해씩 빼고 채점한 AUC의 평균이고 시험 기간은 쓰지 않는다. 규칙과 C는 지도와 같고 조건만 더한다.
실행: python scripts/more_conditions.py   →  data/more_conditions.json   (약 4분)
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics, regions, scoring  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, TRAIN_YEARS, WIDE, cell  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME, derive_rules, passed_rules  # noqa: E402

MORE_NAME = "more_conditions.json"
COLUMNS = {"다중이용업소": "MUB_YN", "소방안전관리대상": "ARSON_MNG_TRGT_YN", "화재보험 의무 대상": "FIRE_INSRNC_OBLG_TRGT_YN", "건물 상태": "BLDG_STTS_NM", "장소 소분류": "FCLT_PLC_SCLSF_NM"}
NUMBERS = {"지하층": "UDGD_NOFL", "건축면적": "BTTM_AREA"}
EVERY, REGION = "위의 칸 모두", "시군구"
LEAST = 100  # 이보다 드문 값은 '그 밖'으로 묶는다


def extra_items() -> dict[str, dict[str, frozenset[str]]]:
    """조건의 이름 → 조사서번호 → 더할 항목."""
    rows = [r for r in fire_data.iter_rows(("FIRE_TYPE_NM", "WRINV_NO", *COLUMNS.values(), *NUMBERS.values())) if fire_data.is_building_fire(r)]
    out: dict[str, dict[str, frozenset[str]]] = {}
    for name, column in COLUMNS.items():
        n = Counter(cell(r, column) for r in rows)
        out[name] = {cell(r, "WRINV_NO"): frozenset({f"{name}:{v if n[v] >= LEAST else '그 밖'}"}) for r in rows for v in (cell(r, column),)}
    floors = lambda r: f"지하층:{min(2, int(fire_data.to_float(r['UDGD_NOFL']) or 0))}"  # noqa: E731
    foot = lambda r: (fire_data.area_item(fire_data.to_float(r["BTTM_AREA"])) or ":모름").replace("연면적", "건축면적")  # noqa: E731
    for name, item in (("지하층", floors), ("건축면적", foot)):
        out[name] = {cell(r, "WRINV_NO"): frozenset({item(r)}) for r in rows}
    out[EVERY] = {key: frozenset().union(*(out[name][key] for name in (*COLUMNS, *NUMBERS))) for key in out["지하층"]}
    return out


def one_year(held_out: int) -> dict[str, dict[str, tuple[float, float]]]:
    """피해 → 조건 → (AUC, 같은 시도 안에서만 견준 AUC)."""
    fires, extra = fire_data.load_building_fires()[1], extra_items()
    extra[REGION] = {f["id"]: frozenset({"시군구:" + " ".join(region)}) if (region := regions.record_region(f["sido"], f["sgg"])) else frozenset() for f in fires}
    train, valid = fire_data.by_years(fires, [y for y in TRAIN_YEARS if y != held_out]), fire_data.by_years(fires, [held_out])
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    chosen = fire_data.load_json("validation_report.json")["selection"]["c"]
    out: dict[str, dict[str, tuple[float, float]]] = {}
    for t in TARGETS:
        learn, check = fire_data.labelled(train, t), fire_data.labelled(valid, t)
        if not check:
            continue
        y_train, y, rules = fire_data.labels(learn, t, limits), fire_data.labels(check, t, limits), passed_rules(tests, t)
        out[t] = {}
        for name in ("지금", *(extra if t == "cas" else (EVERY, REGION))):
            more = extra.get(name, {})
            items = sorted({*info["frequent_items"], *(i for f in learn for i in more.get(f["id"], ()))})
            model, _ = scoring.fit_model([{**f, "basket": f["basket"] | more.get(f["id"], frozenset())} for f in learn], y_train, items, rules, chosen[t]["chosen"])
            scores = [model.linear(f["basket"] | more.get(f["id"], frozenset())) for f in check]
            out[t][name] = metrics.roc_auc(metrics.groups(scores, y)), metrics.within_auc(scores, y, [f["sido"] for f in check])
    return out


def reasons() -> dict[str, Any]:
    """번진 화재에 소방서가 적은 사유. 한 화재에 여럿이 적힐 수 있다."""
    why, reach = fire_data.read_detail("연소확대사유"), fire_data.read_detail("연소확대범위")
    ids = {f["id"] for f in fire_data.load_building_fires()[1]}
    out = {}
    for name, kinds in (("spread", WIDE), ("next_door", {"인근 건물로 연소"})):
        part = [[w for w in why[k].split("/") if w] for k, r in reach.items() if k in ids and r in kinds]
        n = Counter(w for words in part for w in set(words))
        out[name] = {"fires": len(part), "blank": round(sum(not words for words in part) / len(part), 4), "reasons": [{"reason": w, "fires": k, "share": round(k / len(part), 4)} for w, k in n.most_common()]}
    return out


def by_arrival() -> list[dict[str, Any]]:
    """동네의 소방대 도착 구간마다의 피해 비율과, 용도·연면적·벽이 같은 전국 화재로 예상한 것의 몇 배인지."""
    fires, limits = fire_data.load_building_fires()[1], fire_data.load_json(RULES_NAME)["metadata"]["limits"]
    kind = lambda f: next((i for i in f["basket"] if i in fire_data.ARRIVAL_ITEMS), None)  # noqa: E731
    rows: list[dict[str, Any]] = [{"item": item, "fires": 0} for item in fire_data.ARRIVAL_ITEMS]
    at = {r["item"]: r for r in rows}
    for t in TARGETS:
        known = [f for f in fire_data.labelled(fires, t) if kind(f)]
        flags = fire_data.labels(known, t, limits)
        alike = [(f["place"][1], fire_data.area_item(f["area"]), f["wall"]) for f in known]
        n, k = Counter(alike), Counter(c for c, y in zip(alike, flags) if y)
        total, hits, expected = Counter(), Counter(), Counter()
        for f, c, y in zip(known, alike, flags):
            total[kind(f)] += 1
            hits[kind(f)] += y
            expected[kind(f)] += k[c] / n[c]
        for item, r in at.items():
            r[t] = {"rate": round(hits[item] / total[item], 4), "ratio": round(hits[item] / expected[item], 2)}
            r["fires"] = max(r["fires"], total[item])
    return rows


def main() -> None:
    with ProcessPoolExecutor(max_workers=min(len(TRAIN_YEARS), os.cpu_count() or 1)) as pool:
        folds = list(pool.map(one_year, TRAIN_YEARS))
    targets = {}
    for t in TARGETS:
        mine = [f[t] for f in folds if t in f]
        targets[t] = [{"name": name, "auc": round(sum(f[name][0] for f in mine) / len(mine), 4), "within_sido": round(sum(f[name][1] for f in mine) / len(mine), 4)} for name in mine[0]]
        print(f"{TARGET_NAMES[t]}: " + ", ".join(f"{r['name']} {r['auc']:.4f} (같은 시도 안 {r['within_sido']:.4f})" for r in targets[t]))
    spread = reasons()
    for label, part in (("번진 화재", spread["spread"]), ("옆 건물로 번진 화재", spread["next_door"])):
        print(f"{label} {part['fires']:,}건 (사유 빈칸 {part['blank']:.1%}): " + ", ".join(f"{r['reason']} {r['share']:.1%}" for r in part["reasons"][:7]))
    arrival = by_arrival()
    for r in arrival:
        print(f"{r['item'].split(':')[1]} ({r['fires']:,}건): " + ", ".join(f"{TARGET_NAMES[t]} {r[t]['rate']:.1%} (예상의 {r[t]['ratio']:.2f}배)" for t in TARGETS))
    fire_data.save_json(MORE_NAME, {"arrival": arrival, "method": "2020-2023년에서 한 해씩 빼고 잰 AUC의 평균. 지도의 항목과 규칙에 그 조건만 더함", "every": EVERY, "region": REGION, "targets": targets, "reasons": spread})
    print(f"저장: data/{MORE_NAME}")


if __name__ == "__main__":
    main()
