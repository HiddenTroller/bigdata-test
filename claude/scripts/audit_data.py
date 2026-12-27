"""원자료와 실험 설계를 점검한다: 중복, 학습·시험 겹침, 사후 정보, 결측, 해마다의 변화, 지역별 기록 방식, 두 원자료의 일치.

실행: python scripts/audit_data.py   →  data/audit.json
"""

from __future__ import annotations

import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, regions, scoring  # noqa: E402
from scripts.fire_data import TARGETS, TEST_YEARS, TRAIN_YEARS, cell, parse_dt, to_float  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME  # noqa: E402

AUDIT_NAME = "audit.json"
# 불이 난 뒤에야 정해지는 칸. 점수·규칙의 항목에 하나도 들어가지 않아야 한다.
AFTER_FIRE = {
    "GRNDS_ARVL_DT": "현장 도착 시각", "BGNN_POTFR_DT": "초진 시각", "PRFECT_POTFR_DT": "완진 시각", "FIRE_SUPESN_HR": "진압 시간", "DSPT_REQ_HR": "출동 소요 시간",
    "IGTN_DMNT_LCLSF_NM": "발화요인", "IGTN_HTSRC_NM": "발화열원", "FRST_IGOBJ_LCLSF_NM": "최초착화물", "IGTN_ISTR_LCLSF_NM": "발화기기", "CMBS_EXPOBJ_LCLSF_NM": "연소확대물",
    "IGTN_FLR_NM": "발화층", "SO_AREA": "소실면적", "PRPT_DAM_AMT": "재산피해", "DTH_CNT": "사망", "INJPSN_CNT": "부상",
}
BURNT_ENOUGH = 10  # ㎡. 면적당 피해액은 이보다 많이 탄 화재로만 잰다


def main() -> None:
    limits = fire_data.load_json(RULES_NAME)["metadata"]["limits"]

    def rates(part: list[dict[str, Any]]) -> dict[str, float | None]:
        """피해마다의 비율. 2020년처럼 번진 범위가 하나도 없으면 확산은 None."""
        known = {t: fire_data.labelled(part, t) for t in TARGETS}
        return {t: round(sum(fire_data.labels(k, t, limits)) / len(k), 4) if k else None for t, k in known.items()}

    rows = list(fire_data.iter_rows())
    building = [r for r in rows if fire_data.is_building_fire(r)]
    fires = fire_data.load_building_fires()[1]
    year = [parse_dt(r["RCPT_DT"]).year for r in building]

    ids = Counter(r["WRINV_NO"] for r in rows)
    copies: dict[tuple[str, ...], list[int]] = defaultdict(list)
    for r, y in zip(building, year):
        copies[tuple(v for k, v in r.items() if k != "WRINV_NO")].append(y)
    same = [ys for ys in copies.values() if len(ys) > 1]
    train_ids = {r["WRINV_NO"] for r, y in zip(building, year) if y in TRAIN_YEARS}
    test_ids = {r["WRINV_NO"] for r, y in zip(building, year) if y in TEST_YEARS}
    used = set(fire_data.BASKET_COLUMNS)
    first = min(year)
    recent = [r for r, y in zip(building, year) if y > first]
    reach, dead, ended = fire_data.read_detail("연소확대범위"), fire_data.read_detail("사망"), fire_data.read_detail("진압결과")
    out: dict[str, Any] = {
        "rows": len(rows),
        "building_fires": len(building),
        "repeated_ids": sum(n - 1 for n in ids.values()),
        "same_content_different_id": sum(len(ys) - 1 for ys in same),
        "same_content_across_split": sum(len({y in TEST_YEARS for y in ys}) > 1 for ys in same),
        "ids_in_train_and_test": len(train_ids & test_ids),
        "columns_used": sorted(used),
        "after_fire_columns_used": sorted(used & set(AFTER_FIRE)),
        "after_fire_columns": AFTER_FIRE,
        # 두 번째 원자료(번진 범위)와 조사서번호로 이은 결과. 사망자 수까지 같은지로 제대로 이었는지 본다
        "second_source": {
            "rows": len(reach),
            "matched": sum(r["WRINV_NO"].strip() in reach for r in building),
            "missing_since_2021": sum(r["WRINV_NO"].strip() not in reach for r in recent),
            "different_deaths": sum(to_float(dead[k]) != to_float(r["DTH_CNT"]) for r in building if (k := r["WRINV_NO"].strip()) in dead),
        },
        # 세 번째 원자료(진압결과)
        "third_source": {
            "rows": len(ended),
            "matched": sum(r["WRINV_NO"].strip() in ended for r in building),
            "missing_since_2021": sum(r["WRINV_NO"].strip() not in ended for r in recent),
            "values": dict(Counter(v or "(빈칸)" for v in ended.values()).most_common()),
        },
    }

    out["by_year"] = []
    for y in sorted(set(year)):
        part = fire_data.by_years(fires, [y])
        out["by_year"].append({"year": y, "fires": len(part), "recorded_top5": fire_data.top_share_limit(f["prop"] for f in part), "real_top5": round(fire_data.top_share_limit(f["real"] for f in part)), **rates(part)})

    out["missing"] = {}
    for name in (*scoring.BUILDING_GROUPS, "습도"):
        none = [f for f in fires if not any(fire_data.dimension(i) in scoring.GROUPS[name] for i in f["basket"])]
        out["missing"][name] = {"share": round(len(none) / len(fires), 4), **rates(none)}

    humidity = [to_float(r["HR_UNIT_HUM"]) for r in building]
    out["weather"] = {
        "humidity_over_100": sum(h is not None and h > 100 for h in humidity),
        "humidity_zero_or_less": sum(h is not None and h <= 0 for h in humidity),
        "wind_values": dict(Counter(cell(r, "HR_UNIT_WSPD_INFO") or "(빈칸)" for r in building).most_common()),
    }

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in fires:
        region = regions.record_region(f["sido"], f["sgg"])
        if region:
            groups[region[0]].append(f)
    out["recording_by_sido"] = {
        s: {
            "fires": len(part),
            "zero_burnt_area": round(sum(f["burn"] == 0 for f in part) / len(part), 3),
            "damage_per_m2_thousand_krw": round(statistics.median(f["prop"] / f["burn"] for f in part if f["burn"] >= BURNT_ENOUGH), 1),
        }
        for s, part in sorted(groups.items())
    }
    fire_data.save_json(AUDIT_NAME, out)
    zero = [r["zero_burnt_area"] for r in out["recording_by_sido"].values()]
    price = [r["damage_per_m2_thousand_krw"] for r in out["recording_by_sido"].values()]
    print(f"전체 {len(rows):,}건, 화재번호 중복 {out['repeated_ids']}건. 번호만 다르고 내용이 같은 건축물 화재 {out['same_content_different_id']}건 (학습·시험에 걸친 것 {out['same_content_across_split']}건)")
    print(f"학습·시험에 함께 든 화재 {out['ids_in_train_and_test']}건, 항목에 쓰인 사후 정보 칸 {len(out['after_fire_columns_used'])}개")
    print(f"두 원자료: 조사서번호로 이은 건축물 화재 {out['second_source']['matched']:,}건, 2021년 이후에 없는 것 {out['second_source']['missing_since_2021']}건, 사망자 수가 다른 것 {out['second_source']['different_deaths']}건")
    print(f"세 번째 원자료(진압결과): 이은 화재 {out['third_source']['matched']:,}건, 2021년 이후에 없는 것 {out['third_source']['missing_since_2021']}건, " + ", ".join(f"{k} {n:,}건" for k, n in out["third_source"]["values"].items()))
    print("해마다 (건수, 그해만의 상위 5%, 2025년 가격으로는):", ", ".join(f"{r['year']} {r['fires']:,}건 {r['recorded_top5']:,.0f} → {r['real_top5']:,}천원" for r in out["by_year"]))
    print("기록이 없는 비율과 그때의 재산피해 비율:", ", ".join(f"{k} {v['share']:.1%}→{v['prop']:.1%}" for k, v in out["missing"].items()))
    print(f"시도별 기록 방식: 소실면적을 0으로 적은 비율 {min(zero):.0%}~{max(zero):.0%}, ㎡당 피해액 중앙값 {min(price):.0f}~{max(price):.0f}천원")
    print(f"저장: data/{AUDIT_NAME}")


if __name__ == "__main__":
    main()
