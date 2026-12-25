"""제출 보고서·영상에 나온 'M=477, 130/130' 실험을 원자료에서 다시 만들고, 조건을 하나씩 고치면 어떻게 바뀌는지 본다.

팀 저장소에는 이 숫자를 만든 스크립트가 없다 (1217/METHOD_EVALUATION_REPORT.md, 커밋 a4e25c1에 결과만 있다).
보고서에 적힌 값(학습 101,220건, 기준 48,492천원, 후보 477쌍)을 모두 만족하는 설정을 찾아 보니 아래와 같았고,
통과 130 / 기각 46, 평균 향상도 2.72 → 2.68, 유지 130/130과 34/46까지 모두 같게 나온다.

  - 건물 화재 = 장소가 자동차·철도, 임야, 야외가 아닌 화재 (화재유형은 보지 않음)
  - 항목 = 제출본의 37개. 불이 난 뒤에 생기는 '출동도착:7분 이상/미만'이 들어 있음
  - 후보 = 학습 기간에 30건 이상 나온 쌍, 재산피해 상위 5%만 검정, 향상도 1.15 이상, p < 0.05 / 477

실행: python scripts/reproduce_submission.py   →  data/submission_check.json
"""

from __future__ import annotations

import sys
from collections import Counter
from collections.abc import Callable
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data  # noqa: E402
from scripts.fire_data import TEST_YEARS, TRAIN_YEARS, cell, humidity_item, parse_dt, scale_item, season_item, time_item, to_float  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, fisher_greater  # noqa: E402

SUBMISSION_NAME = "submission_check.json"
MIN_FIRES, MIN_LIFT = 30, 1.15
# 제출본(minkipper main 339dd85, scripts/mine_pcy_rules.py)의 항목
LARGE = {"주거", "생활서비스", "판매,업무시설", "산업시설", "교육시설"}
MIDDLE = {"단독주택", "공동주택", "음식점", "판매시설", "일반업무", "공장시설", "창고시설", "교육시설"}
WALLS = {"철근콘크리트조", "벽돌조", "철골조", "샌드위치패널조", "목조"}
ROOFS = {"슬라브가": "슬라브가", "샌드위치패널": "샌드위치패널", "스레트가": "스레트가", "와가": "기와", "한식기와": "기와", "시멘트기와": "기와"}
COLUMNS = (*fire_data.FIRE_COLUMNS, "GRNDS_ARVL_DT")
REPORTED = {"n_train": 101_220, "limit": 48_492, "pairs": 477, "above": 176, "passed": 130, "passed_train": 2.72, "passed_test": 2.68, "passed_kept": 130, "rejected": 46, "rejected_train": 1.68, "rejected_test": 1.56, "rejected_kept": 34}


def submitted_basket(row: dict[str, str]) -> set[str]:
    large, middle = cell(row, "FCLT_PLC_LCLSF_NM"), cell(row, "FCLT_PLC_MCLSF_NM")
    if large == "교육시설" and middle in ("학교", "연구,학원"):
        middle = "교육시설"
    wall, roof = cell(row, "BLDG_STRCTR_NM"), ROOFS.get(cell(row, "BLDG_SRTRF_NM"))
    items: set[str | None] = {
        f"장소대:{large}" if large in LARGE else None,
        f"장소중:{middle}" if middle in MIDDLE else None,
        f"구조(기둥벽):{wall}" if wall in WALLS else None,
        f"구조(지붕):{roof}" if roof else None,
        scale_item(to_float(row["GRND_NOFL"])),
    }
    received, arrived = parse_dt(row["RCPT_DT"]), parse_dt(row["GRNDS_ARVL_DT"])
    if received:
        items |= {time_item(received.hour), season_item(received.month)}
        if arrived and arrived >= received:
            items.add("출동도착:" + ("7분이상" if (arrived - received).total_seconds() >= 420 else "7분미만"))
    humidity = to_float(row["HR_UNIT_HUM"])
    if humidity is not None and humidity > 0:  # 제출본은 100을 넘는 오류값도 '습함'으로 봤다
        items.add(humidity_item(min(humidity, 100.0)))
    return {i for i in items if i}


def submitted_is_building(row: dict[str, str]) -> bool:
    return cell(row, "FCLT_PLC_LCLSF_NM") not in ("자동차,철도차량", "임야", "") and cell(row, "FCLT_PLC_MCLSF_NM") != "야외"


def submitted_pair(a: str, b: str) -> bool:
    if {fire_data.dimension(a), fire_data.dimension(b)} == {"장소대", "장소중"}:
        return False
    return any(i.startswith(("장소대:", "장소중:", "구조(", "건물규모:")) for i in (a, b))


Fires = list[tuple[set[str], float, int]]  # (항목, 재산피해, 연도)


def experiment(fires: Fires, valid: Callable[[str, str], bool]) -> dict[str, Any]:
    train, test = ([f for f in fires if f[2] in years] for years in (TRAIN_YEARS, TEST_YEARS))
    limit = fire_data.top_share_limit(f[1] for f in train)

    def count(part: Fires) -> tuple[Counter[tuple[str, str]], Counter[tuple[str, str]], int, int]:
        total: Counter[tuple[str, str]] = Counter()
        hits: Counter[tuple[str, str]] = Counter()
        for basket, damage, _ in part:
            pairs = list(combinations(sorted(basket), 2))
            total.update(pairs)
            if damage >= limit:
                hits.update(pairs)
        return total, hits, len(part), sum(f[1] >= limit for f in part)

    def lift(pair: tuple[str, str], counts: tuple[Counter, Counter, int, int]) -> float:
        total, hits, n, positives = counts
        return hits[pair] / total[pair] / (positives / n) if total[pair] else 0.0

    before, after = count(train), count(test)
    pairs = [p for p, n in before[0].items() if n >= MIN_FIRES and valid(*p)]
    above = [p for p in pairs if lift(p, before) >= MIN_LIFT]
    passed = [p for p in above if fisher_greater(before[1][p], before[0][p], before[3], before[2]) < ALPHA / len(pairs)]
    rejected = [p for p in above if p not in set(passed)]

    def summary(name: str, group: list[tuple[str, str]]) -> dict[str, Any]:
        later = [lift(p, after) for p in group]
        again = sum(fisher_greater(after[1][p], after[0][p], after[3], after[2]) < ALPHA / len(group) for p in group)
        return {
            name: len(group),
            f"{name}_train": round(sum(lift(p, before) for p in group) / len(group), 2),
            f"{name}_test": round(sum(later) / len(later), 2),
            f"{name}_kept": sum(v >= MIN_LIFT for v in later),
            f"{name}_significant_again": again,
        }

    return {"n_train": before[2], "n_test": after[2], "limit": limit, "pairs": len(pairs), "above": len(above), **summary("passed", passed), **summary("rejected", rejected)}


def main() -> None:
    rows = list(fire_data.iter_rows(COLUMNS))
    loose = [r for r in rows if submitted_is_building(r)]
    strict = [r for r in rows if fire_data.is_building_fire(r)]

    def fires(part: list[dict[str, str]], basket: Callable[[dict[str, str]], Any], drop: str = "\0", least: int = 0) -> Fires:
        out = []
        for r in part:
            items = {i for i in basket(r) if not i.startswith(drop)}
            if len(items) >= least:
                out.append((items, to_float(r["PRPT_DAM_AMT"]) or 0.0, parse_dt(r["RCPT_DT"]).year))
        return out

    steps = {
        "submitted": ("제출 실험 그대로", experiment(fires(loose, submitted_basket, least=2), submitted_pair)),
        "no_arrival": ("불이 난 뒤에 생기는 '출동도착' 제외", experiment(fires(loose, submitted_basket, "출동도착", 2), submitted_pair)),
        "building_only": ("화재유형이 '건축,구조물'인 화재만", experiment(fires(strict, submitted_basket, "출동도착"), submitted_pair)),
        "now": ("지금의 항목(누락·표기 차이 수정)과 쌍 조건", experiment(fires(strict, fire_data.build_basket), fire_data.is_valid_pair)),
    }
    out = {"reported": REPORTED, "steps": {k: {"label": label, **r} for k, (label, r) in steps.items()}}
    first = out["steps"]["submitted"]
    out["reproduced"] = {k: first[k] == v for k, v in REPORTED.items()}
    for r in out["steps"].values():
        print(
            f"{r['label']}: 학습 {r['n_train']:,}건, 기준 {r['limit']:,.0f}천원, 후보 {r['pairs']}쌍, 향상도 {MIN_LIFT} 이상 {r['above']} → "
            f"통과 {r['passed']} ({r['passed_train']}→{r['passed_test']}배, 유지 {r['passed_kept']}, 다시 유의 {r['passed_significant_again']}), "
            f"기각 {r['rejected']} ({r['rejected_train']}→{r['rejected_test']}배, 유지 {r['rejected_kept']}, 다시 유의 {r['rejected_significant_again']})"
        )
    print("보고서 숫자와 일치:", "모두 일치" if all(out["reproduced"].values()) else out["reproduced"])
    fire_data.save_json(SUBMISSION_NAME, out)
    print(f"저장: data/{SUBMISSION_NAME}")


if __name__ == "__main__":
    main()
