"""재산피해의 기준이 어느 해, 어느 시도에서나 같은 뜻인지 확인한다. 기준을 정하는 방법도 여기서 견줘 골랐다.

1. 물가:   해마다의 상위 5% 금액이, 기록된 그대로일 때와 2025년 가격일 때 얼마나 움직이나.
2. 시도:   시도마다의 기록 방식을 맞추는 방법들을, 배율을 구하는 데 쓰지 않은 해의 화재로 견준다.
           용도와 연면적, 번진 범위, 불을 끄는 데 걸린 시간(도착부터 완진까지)이 같은 화재라면 어느 시도에서나 비슷한 비율로 큰 피해가 되어야 한다.
           시도마다 그 비율에서 보통 몇 배나 벗어나는지를 잰다 (RULERS). 화재 수가 적어 우연히 벗어나는 만큼은 뺀다. 1이면 남은 차이가 없다.
           번진 범위나 시간 하나만 같은 화재끼리 견준 값도 함께 적는다. 용도와 연면적은 셋 모두 똑같은 구분(대분류, 여덟 구간)으로 맞춘다.
           그 값에는 시도마다의 실제 차이(소방서까지의 거리, 지형)가 섞인다.
           이 방법은 네 가지가 같은 화재라면 큰 피해의 비율도 같다고 본다. 시도마다 건물의 자산이나 재고의 값이 정말 다르면 그 차이까지
           지워질 수 있으므로, 맞추기 전과 뒤에 어느 화재가 큰 피해로 바뀌었는지를 시도마다 센다 (moved).
           방법은 2021-2023년에서 한 해씩 빼며 골랐고, 2024-2025년으로 다시 확인한다.
3. 확산:   소실면적(㎡)과 번진 범위(연소확대범위) 가운데 어느 쪽이 시도끼리 견줄 만한가. 같은 방법으로 잰다.

실행: python scripts/check_limits.py   →  data/limits_check.json   (약 1분)
"""

from __future__ import annotations

import math
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics  # noqa: E402
from scripts.fire_data import TEST_YEARS, TRAIN_YEARS, WIDE, top_share_limit  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME  # noqa: E402

LIMITS_NAME = "limits_check.json"
METHODS = {
    "recorded": "기록된 금액에 전국 한 기준 (고치기 전)",
    "price": "물가만 맞추고 전국 한 기준",
    "own": "시도마다 상위 5%",
    "amount": "넓게 번진 화재의 금액으로 배율을 구함",
    "reach": "번진 범위가 같은 화재끼리 견줘 배율을 구함",
    "matched": "번진 범위와 진압 시간이 모두 같은 화재끼리 견줘 배율을 구함 (지금)",
}

Fire = dict[str, Any]
Judge = Callable[[Fire], bool]


def same_reach(f: Fire) -> tuple[Any, ...]:
    """fire_data.alike에서 진압 시간만 뺀 것."""
    return fire_data.alike(f)[:3]


def same_minutes(f: Fire) -> tuple[Any, ...]:
    """fire_data.alike에서 번진 범위만 뺀 것."""
    use, area, _, minutes = fire_data.alike(f)
    return use, area, minutes


RULERS = {"all": ("용도·연면적·번진 범위·진압 시간이 모두 같은 화재", fire_data.alike), "reach": ("번진 범위만 같은 화재", same_reach), "minutes": ("진압 시간만 같은 화재", same_minutes)}


# ───────────── 기준을 정하는 방법들 ─────────────
def centered(ratios: dict[str, float], fires: Sequence[Fire]) -> dict[str, float]:
    """화재 수로 무게를 준 평균이 1이 되게 고친 배율."""
    n = Counter(f["sido"] for f in fires if f["sido"] in ratios)
    usual = sum(n[s] * math.log(v) for s, v in ratios.items()) / sum(n.values())
    return {s: math.exp(math.log(v) - usual) for s, v in ratios.items()}


def ratios_by_amount(fires: Sequence[Fire]) -> dict[str, float]:
    """로그 금액 = 조건이 같은 화재의 평균 + 시도의 몫. 금액이 뚜렷한 '넓게 번진 화재'로만 구한다."""
    groups: dict[tuple[Any, str], list[float]] = defaultdict(list)
    for f in fires:
        if f["reach"] in WIDE and f["real"] > 0 and f["sido"]:
            groups[(same_reach(f), f["sido"])].append(math.log(f["real"]))
    share = dict.fromkeys(sorted({s for _, s in groups}), 0.0)
    for _ in range(500):
        cells, sidos = defaultdict(lambda: [0.0, 0]), defaultdict(lambda: [0.0, 0])
        for (c, s), v in groups.items():
            cells[c][0] += sum(v) - share[s] * len(v)
            cells[c][1] += len(v)
        for (c, s), v in groups.items():
            sidos[s][0] += sum(v) - cells[c][0] / cells[c][1] * len(v)
            sidos[s][1] += len(v)
        moved = {s: total / n for s, (total, n) in sidos.items()}
        change = max(abs(moved[s] - share[s]) for s in share)
        share = moved
        if change < 1e-6:
            break
    return centered({s: math.exp(v) for s, v in share.items()}, fires)


def judges(train: list[Fire]) -> dict[str, Judge]:
    """방법마다, 화재 하나의 재산피해가 컸는지 답하는 함수."""
    def fixed(ratio: dict[str, float]) -> Judge:
        limits = {"ratio": ratio}
        edge = top_share_limit(fire_data.usual_amount(f, limits) for f in train)
        return lambda f: fire_data.usual_amount(f, limits) >= edge

    by_sido: dict[str, list[float]] = defaultdict(list)
    for f in train:
        if f["sido"]:
            by_sido[f["sido"]].append(f["real"])
    recorded, now = top_share_limit(f["prop"] for f in train), fire_data.damage_limits(train)
    return {
        "recorded": lambda f: f["prop"] >= recorded,
        "price": fixed({}),
        "own": fixed(centered({s: top_share_limit(v) for s, v in by_sido.items()}, train)),
        "amount": fixed(ratios_by_amount(train)),
        "reach": fixed(fire_data.sido_ratios(train, same_reach)),
        "matched": lambda f: fire_data.usual_amount(f, now) >= now["prop"],
    }


# ───────────── 채점 ─────────────
def share_by_sido(fires: Sequence[Fire], hits: Sequence[bool]) -> dict[str, float]:
    n, k = Counter(f["sido"] for f in fires), Counter(f["sido"] for f, y in zip(fires, hits) if y)
    return {s: k[s] / n[s] for s in sorted(n)}


def leftover(fires: Sequence[Fire], hits: Sequence[bool], same: Callable[[Fire], Any]) -> tuple[float, float]:
    """(조건이 같은 화재의 전국 비율에서 시도마다 보통 몇 배 벗어나나, 화재 수가 적어 우연히 벗어나는 몫). 앞의 값은 뒤의 몫을 뺀 것이다."""
    cell = [same(f) for f in fires]
    n, k = Counter(cell), Counter(c for c, y in zip(cell, hits) if y)
    expected, actual, fires_in = Counter(), Counter(), Counter()
    for c, f, y in zip(cell, fires, hits):
        expected[f["sido"]] += k[c] / n[c]
        actual[f["sido"]] += y
        fires_in[f["sido"]] += 1
    log = {s: math.log((actual[s] + 0.5) / (expected[s] + 0.5)) for s in fires_in}
    total = sum(fires_in.values())
    mean = sum(fires_in[s] * v for s, v in log.items()) / total
    spread = sum(fires_in[s] * (v - mean) ** 2 for s, v in log.items()) / total
    chance = sum(fires_in[s] / (expected[s] + 0.5) for s in fires_in) / total
    return math.exp(math.sqrt(max(0.0, spread - chance))), math.exp(math.sqrt(chance))


def judge_years(fires: Sequence[Fire], hits: Sequence[bool]) -> dict[str, float]:
    """RULERS마다의 남은 차이(배)와 그 평균, 우연히 벗어나는 몫.
    rank_30, rank_60: 큰 피해의 비율이 높은 시도일수록 진압이 30분·60분 넘게 걸린 화재도 많은가 (순위 상관)."""
    pairs = [(f, y) for f, y in zip(fires, hits) if f["sido"] and f["reach"] and f["minutes"] is not None]
    known, flags = [f for f, _ in pairs], [y for _, y in pairs]
    out = {}
    for name, (_, same) in RULERS.items():
        out[name], chance = leftover(known, flags, same)
        out.setdefault("chance", chance)
    out["mean"] = sum(out[name] for name in RULERS) / len(RULERS)
    large = share_by_sido(known, flags)
    for minutes in (30, 60):
        slow = share_by_sido(known, [f["minutes"] > minutes for f in known])
        out[f"rank_{minutes}"] = metrics.spearman(list(large.values()), [slow[s] for s in large])
    return {k: round(v, 2 if k.startswith("rank") else 3) for k, v in out.items()}


def mean_of(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    return {k: round(sum(r[k] for r in rows) / len(rows), 2 if k.startswith("rank") else 3) for k in rows[0]}


def main() -> None:
    fires = fire_data.load_building_fires()[1]
    years = sorted({f["year"] for f in fires})
    price = [
        {"year": y, "index": fire_data.COST_INDEX[y], "recorded": top_share_limit(f["prop"] for f in part), "real": round(top_share_limit(f["real"] for f in part))}
        for y in years for part in (fire_data.by_years(fires, [y]),)
    ]
    spread = {k: round(max(r[k] for r in price) / min(r[k] for r in price), 3) for k in ("recorded", "real")}
    print("해마다의 상위 5% (기록된 금액 → 2025년 가격, 천원): " + ", ".join(f"{r['year']} {r['recorded']:,.0f} → {r['real']:,.0f}" for r in price) + f". 가장 큰 해 ÷ 가장 작은 해 {spread['recorded']} → {spread['real']}")

    known_years = [y for y in TRAIN_YEARS if any(f["reach"] for f in fires if f["year"] == y)]
    folds = []
    for y in known_years:  # 한 해를 빼고 정한 기준으로 그 해를 잰다
        judge, valid = judges(fire_data.by_years(fires, [v for v in TRAIN_YEARS if v != y])), fire_data.by_years(fires, [y])
        folds.append({m: judge_years(valid, [j(f) for f in valid]) for m, j in judge.items()})
    judge, test = judges(fire_data.by_years(fires, TRAIN_YEARS)), fire_data.by_years(fires, TEST_YEARS)
    rows = {m: {"label": label, "chosen_on": mean_of([f[m] for f in folds]), "confirmed_on": judge_years(test, [judge[m](f) for f in test])} for m, label in METHODS.items()}
    best = min(rows, key=lambda m: rows[m]["chosen_on"]["mean"])
    if best != "matched":
        raise SystemExit(f"배율을 구하는 방법은 '{METHODS[best]}'가 가장 낫습니다. fire_data.alike를 고치세요.")
    print(f"시도마다의 기준을 정하는 방법: {known_years}년에서 한 해씩 빼고 잰 값 → 2024-2025년. 가장 작은 것: {METHODS[best]}")
    for r in rows.values():
        print(f"  {r['label']:<32} 남은 차이 (모두 같은·번진 범위만·시간만) " + " → ".join("·".join(f"{r[on][k]:.2f}" for k in RULERS) for on in ("chosen_on", "confirmed_on")) + f"배, 순위 상관(30분·60분) {r['chosen_on']['rank_30']}·{r['chosen_on']['rank_60']} → {r['confirmed_on']['rank_30']}·{r['confirmed_on']['rank_60']}")

    area_limit = top_share_limit(f["burn"] for f in fire_data.by_years(fires, TRAIN_YEARS))
    burn = {}
    for name, label, hit in (("area", f"소실면적 {area_limit:g}㎡ 이상 (상위 5%, 고치기 전)", lambda f: f["burn"] >= area_limit), ("reach", "여러 층·건물 전체·옆 건물로 번짐 (지금)", lambda f: f["reach"] in WIDE)):
        parts = [[f for f in fire_data.by_years(fires, ys) if f["reach"]] for ys in (known_years, TEST_YEARS)]
        burn[name] = {"label": label, "rate": round(sum(map(hit, parts[1])) / len(parts[1]), 4), "chosen_on": judge_years(parts[0], [hit(f) for f in parts[0]]), "confirmed_on": judge_years(parts[1], [hit(f) for f in parts[1]])}
        print(f"  확산: {label}: 진압 시간이 같은 화재끼리의 차이 {burn[name]['chosen_on']['minutes']:.2f}배 → {burn[name]['confirmed_on']['minutes']:.2f}배, 순위 상관 {burn[name]['confirmed_on']['rank_30']}·{burn[name]['confirmed_on']['rank_60']}")

    # 두 기준이 가리키는 건물이 거의 반대라는 것을 숨기지 않는다: 큰 건물은 ㎡가 크고, 작은 건물은 전체가 타기 쉽다
    by_area = []
    for item in fire_data.AREA_ITEMS:
        part = [f for f in fires if f["reach"] and fire_data.area_item(f["area"]) == item]
        by_area.append({"label": item.split(":")[1], "fires": len(part), "area": round(sum(f["burn"] >= area_limit for f in part) / len(part), 4), "reach": round(sum(f["reach"] in WIDE for f in part) / len(part), 4)})
    print("  연면적마다 (소실면적 기준 / 번진 범위): " + ", ".join(f"{r['label']} {r['area']:.1%}/{r['reach']:.1%}" for r in by_area))

    limits, before = fire_data.load_json(RULES_NAME)["metadata"]["limits"], top_share_limit(f["prop"] for f in fires)
    # 물가만 맞춘 전국 한 기준과 견줘, 시도를 맞추면 어느 화재가 큰 피해에 새로 들고 빠지나
    price_limit = top_share_limit(f["real"] for f in fires)
    priced, matched = [f["real"] >= price_limit for f in fires], fire_data.labels(fires, "prop", limits)
    moved = {"out": sum(a and not b for a, b in zip(priced, matched)), "in": sum(b and not a for a, b in zip(priced, matched)), "price_limit": round(price_limit)}
    print(f"시도를 맞추면 큰 피해에서 빠지는 화재 {moved['out']:,}건, 새로 드는 화재 {moved['in']:,}건")
    table = {}
    for s in sorted({f["sido"] for f in fires if f["sido"]}, key=lambda s: -limits["ratio"][s]):
        part = [f for f in fires if f["sido"] == s]
        wide, timed = [f for f in part if f["reach"]], [f for f in part if f["minutes"] is not None]
        table[s] = {
            "fires": len(part),
            "ratio": limits["ratio"][s],
            "limit": round(limits["prop"] * limits["ratio"][s]),
            "before": round(sum(f["prop"] >= before for f in part) / len(part), 4),
            "after": round(sum(fire_data.labels(part, "prop", limits)) / len(part), 4),
            "hits_price": sum(f["real"] >= price_limit for f in part),  # 물가만 맞췄을 때의 큰 피해 건수
            "hits_after": sum(fire_data.labels(part, "prop", limits)),
            "zero": round(sum(f["prop"] == 0 for f in part) / len(part), 4),
            "wide": round(sum(f["reach"] in WIDE for f in wide) / len(wide), 4),
            "over_hour": round(sum(f["minutes"] > 60 for f in timed) / len(timed), 4),
        }
    known = [f for f in fires if f["reach"]]
    now = {"before": judge_years(known, [f["prop"] >= before for f in known]), "after": judge_years(known, fire_data.labels(known, "prop", limits))}
    print(f"지도에 쓰는 화재({known[0]['year']}년부터)에서 시도마다의 차이: 맞추기 전 {now['before']['all']:.2f}배 → 맞춘 뒤 {now['after']['all']:.2f}배 (번진 범위만 같은 화재 {now['after']['reach']:.2f}배, 시간만 같은 화재 {now['after']['minutes']:.2f}배)")
    print("시도마다의 배율: " + ", ".join(f"{s} {r['ratio']}" for s, r in table.items()))
    fire_data.save_json(
        LIMITS_NAME,
        {
            "price": {"base_year": fire_data.PRICE_YEAR, "years": price, "largest_over_smallest": spread},
            "chosen_on_years": known_years,
            "confirmed_on_years": list(TEST_YEARS),
            "best": best,
            "rulers": {name: label for name, (label, _) in RULERS.items()},
            "methods": rows,
            "burn": burn,
            "burn_by_area": by_area,
            "limit": limits["prop"],
            "before_limit": before,
            "known_years": sorted({f["year"] for f in known}),
            "map": now,
            "moved": moved,
            "sido": table,
        },
    )
    print(f"저장: data/{LIMITS_NAME}")


if __name__ == "__main__":
    main()
