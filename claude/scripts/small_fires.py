"""어떤 불이 잦고, 소규모 화재와 피해가 큰 화재는 무엇이 다른가. 불이 난 뒤에 아는 값(발화요인·기기·도착 시간)까지 쓰는 설명 분석이며 점수에는 쓰지 않는다.

- 잦은 장면: 용도 + 발화요인 + 최초착화물의 세 항목이 1% 이상 함께 나온 조합. A-Priori와 PCY를 세 항목까지 돌리고, 바로 센 값과도 맞춘다.
- 소규모:    사상자 없음 + 기록된 재산피해 100만 원 미만. 건축물 화재 재산피해의 중앙값이 87만 원이라 대략 아래쪽 절반이다.
- 조기 진압: 소규모 가운데 신고 접수부터 완진까지 10분 이하.
- 큰 피해:   재산피해 상위 5% (규칙·점수와 같은 기준).
- 초기소화:  소방대가 오기 전에 무엇으로 끄려 했나 (두 번째 원자료의 초기소화활동, 2021년부터).

원자료의 한계
- 불이 난 곳이 실내인지 실외인지 적은 칸이 없다. 발화층은 모든 건물 화재에 적혀 있어 실내의 근거가 되지 못한다.
- 초기소화활동은 60%가 빈칸이다. 하지 않은 것인지 적지 않은 것인지 구별할 수 없어, 빈칸을 '하지 않음'으로 부르지 않는다.
- 누가 불을 껐는지(자체 진압 여부) 적은 칸은 없다. 소방대가 도착한 시각과 완진 시각이 같은 화재는 '도착했을 때 이미 꺼졌거나 곧 꺼진' 화재라고만 말할 수 있다.

실행: python scripts/small_fires.py   →  data/small_fires.json
"""

from __future__ import annotations

import math
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics, mining, scoring  # noqa: E402
from scripts.fire_data import WIDE, cell, known, parse_dt  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import ALPHA, RULES_NAME, fisher_greater  # noqa: E402
from scripts.similar_fire_lsh import QUICK_MINUTES, SMALL_DAMAGE  # noqa: E402

SMALL_NAME = "small_fires.json"
# 기록에서 원인을 밝히지 못한 것도 큰 피해 화재의 특징이라 이 분석에서는 '미상'을 버리지 않는다.
CAUSES = (("발화요인", "IGTN_DMNT_LCLSF_NM"), ("발화요인(상세)", "IGTN_DMNT_SCLSF_NM"), ("발화기기", "IGTN_ISTR_LCLSF_NM"), ("최초착화물", "FRST_IGOBJ_LCLSF_NM"))
COLUMNS = ("FIRE_TYPE_NM", "WRINV_NO", "RCPT_DT", *(c for _, c in CAUSES), "GRNDS_ARVL_DT", "PRFECT_POTFR_DT")
# 초기소화활동에 적힌 값 → 화면에 쓸 이름. '피난방송 및 대피유도'는 불을 끄려 한 것이 아니라 뺀다.
FIRST_AID = {"소화기사용": "소화기", "옥내,옥외소화전사용": "소화전", "양동이, 모래사용": "양동이·모래", "기타(초기소화활동)": "그 밖의 방법"}
PATTERN_SUPPORT, TOP = 0.01, 8


def minutes(row: dict[str, str], start: str, end: str) -> float | None:
    a, b = parse_dt(row[start]), parse_dt(row[end])
    return (b - a).total_seconds() / 60 if a and b and b >= a else None


def read() -> list[dict[str, Any]]:
    """건축물 화재에 불이 난 뒤의 값들을 붙인다. large는 재산피해가 규칙·점수와 같은 기준을 넘었는지다."""
    building = fire_data.load_building_fires()[1]
    large = fire_data.labels(building, "prop", fire_data.load_json(RULES_NAME)["metadata"]["limits"])
    first = fire_data.read_detail("초기소화활동")
    fires = []
    for f, big, row in zip(building, large, filter(fire_data.is_building_fire, fire_data.iter_rows(COLUMNS)), strict=True):
        assert f["id"] == cell(row, "WRINV_NO")
        fires.append(
            {
                **f,
                "large": big,
                "first": first.get(f["id"]),
                "after": {f"{name}:{cell(row, column) or '기록 없음'}" for name, column in CAUSES},
                "kitchen": cell(row, "IGTN_ISTR_LCLSF_NM") == "주방기기" or cell(row, "IGTN_DMNT_SCLSF_NM") == "음식물 조리중",
                "electric": known(row, "IGTN_DMNT_LCLSF_NM") == "전기적 요인",
                "arrive": minutes(row, "RCPT_DT", "GRNDS_ARVL_DT"),
                "total": minutes(row, "RCPT_DT", "PRFECT_POTFR_DT"),
                "fight": minutes(row, "GRNDS_ARVL_DT", "PRFECT_POTFR_DT"),
            }
        )
    return fires


def shares(fires: list[dict[str, Any]], name: str, limit: int) -> list[tuple[str, float]]:
    counts = Counter(i.split(":", 1)[1] for f in fires for i in f["after"] if i.startswith(name + ":"))
    return [(k, n / len(fires)) for k, n in counts.most_common(limit)]


def patterns(one: list[dict[str, Any]], other: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """one에서 1% 이상 나온 쌍(PCY) 가운데, other보다 유의하게 잦은 것을 비율의 배수 순으로. 원인 '미상·기타'는 뺀다."""
    def items(f: dict[str, Any]) -> set[str]:
        after = {i for i in f["after"] if not i.startswith("발화요인:") and not i.split(":", 1)[1].startswith(("미상", "기타", "기록 없음"))}
        return {i for i in f["basket"] if not i.startswith("장소대")} | after

    vocab, baskets = mining.encode_baskets(items(f) for f in (*one, *other))
    mine, theirs = baskets[: len(one)], baskets[len(one) :]
    found, _ = mining.pcy(mine, math.ceil(len(one) * PATTERN_SUPPORT))
    # 같은 종류의 두 값(예: 용도 둘)과 날씨끼리의 쌍은 뺀다
    pairs = [p for p in found if len(p) == 2 and fire_data.is_valid_pair(vocab[p[0]], vocab[p[1]]) and any(vocab[i].split(":")[0].startswith(("발화", "최초")) for i in p)]
    there = mining.count_itemsets(theirs, pairs)
    n, m = len(one), len(other)
    rows = []
    for p in pairs:
        a, b = found[p], there[p]
        if a / n > (b + 1) / (m + 1) and fisher_greater(a, a + b, n, n + m) < ALPHA / len(pairs):
            rows.append({"items": [vocab[i] for i in p], "share": round(a / n, 4), "other_share": round(b / m, 4), "ratio": round((a / n) / ((b + 1) / (m + 1)), 1)})
    return sorted(rows, key=lambda r: (-r["ratio"], -r["share"]))[:TOP]


SCENE = ("장소중", "발화요인", "최초착화물")


def scenes(fires: list[dict[str, Any]]) -> dict[str, Any]:
    """자주 나온 '용도 + 발화요인 + 최초착화물'. 셋 가운데 하나라도 미상·기타면 뺀다."""
    known_fires = []
    for f in fires:
        parts = {i.split(":", 1)[0]: i for i in (*f["basket"], *f["after"]) if i.split(":", 1)[0] in SCENE and not i.split(":", 1)[1].startswith(("미상", "기타", "기록 없음"))}
        if len(parts) == len(SCENE):
            known_fires.append((tuple(parts[k] for k in SCENE), f))
    n = len(known_fires)
    minimum = math.ceil(n * PATTERN_SUPPORT)
    vocab, baskets = mining.encode_baskets(t for t, _ in known_fires)
    one, how_one = mining.apriori(baskets, minimum, 3)
    two, how_two = mining.pcy(baskets, minimum, 3)
    direct = Counter(t for t, _ in known_fires)
    found = {tuple(sorted(vocab[i] for i in ids)): c for ids, c in one.items() if len(ids) == 3}
    if one != two or found != {tuple(sorted(t)): c for t, c in direct.items() if c >= minimum}:
        raise ValueError("세 항목 조합: A-Priori, PCY, 바로 센 값이 서로 다릅니다.")
    pairs, prop, hurt = Counter(t[:2] for t, _ in known_fires), Counter(), Counter()
    for t, f in known_fires:
        prop[t] += f["large"]
        hurt[t] += f["cas"] > 0
    rows = [
        {"items": list(t), "n": c, "share": round(c / n, 4), "confidence": round(c / pairs[t[:2]], 4), "prop": round(prop[t] / c, 4), "cas": round(hurt[t] / c, 4)}
        for t, c in direct.most_common() if c >= minimum
    ]
    return {"n": n, "left_out": len(fires) - n, "min_count": minimum, "prop": round(prop.total() / n, 4), "cas": round(hurt.total() / n, 4), "pair_candidates": [how_one["c2_candidates"], how_two["c2_candidates"]], "rows": rows}


def first_aid(fires: list[dict[str, Any]]) -> dict[str, Any]:
    """초기소화의 종류마다: 도착했을 때 이미 꺼져 있던 비율과 넓게 번진 비율. 용도·연면적이 같은 빈칸 화재와도 견준다.

    불이 작아서 소화기로 끌 수 있었던 것일 수도 있으므로 효과라고 부르지 않는다.
    """
    recorded = [f for f in fires if f["first"] is not None and f["reach"] and f["fight"] is not None]
    blank: dict[Any, list[int]] = {}
    for f in recorded:
        if not f["first"]:
            n = blank.setdefault((f["place"][1], fire_data.area_item(f["area"])), [0, 0, 0])
            n[0] += 1
            n[1] += f["reach"] in WIDE
            n[2] += f["fight"] == 0
    rows = []
    for value, name in (*FIRST_AID.items(), ("", "빈칸")):
        mine = [f for f in recorded if f["first"] == value]
        alike = [blank[c] for f in mine if (c := (f["place"][1], fire_data.area_item(f["area"]))) in blank]
        rows.append(
            {
                "name": name,
                "n": len(mine),
                "share": round(len(mine) / len(recorded), 4),
                "wide": round(sum(f["reach"] in WIDE for f in mine) / len(mine), 4),
                "wide_alike": round(math.fsum(b[1] / b[0] for b in alike) / len(alike), 4),
                "out_on_arrival": round(sum(f["fight"] == 0 for f in mine) / len(mine), 4),
                "out_alike": round(math.fsum(b[2] / b[0] for b in alike) / len(alike), 4),
            }
        )
    return {"n": len(recorded), "years": [min(f["year"] for f in recorded), max(f["year"] for f in recorded)], "rows": rows}


def main() -> None:
    fires = read()
    small = [f for f in fires if f["cas"] == 0 and f["prop"] < SMALL_DAMAGE]
    quick = [f for f in small if f["total"] is not None and 0 < f["total"] <= QUICK_MINUTES]
    large = [f for f in fires if f["large"]]
    groups = {"small": ("소규모", small), "quick": ("조기 진압", quick), "large": ("큰 피해", large), "all": ("건축물 화재 전체", fires)}
    out: dict[str, Any] = {
        "median_damage_thousand_krw": statistics.median(f["prop"] for f in fires),
        "definitions": {"small": "사상자 없음, 재산피해 100만 원 미만", "quick": f"소규모 가운데 접수부터 완진까지 {QUICK_MINUTES}분 이하", "large": "재산피해 상위 5% (물가와 시도마다의 기록 방식을 맞춘 금액)"},
        "groups": {},
        "causes": {},
    }
    for key, (label, members) in groups.items():
        n = len(members)
        fights = [f["fight"] for f in members if f["fight"] is not None]
        out["groups"][key] = {
            "label": label,
            "n": n,
            "share": round(n / len(fires), 4),
            "kitchen": round(sum(f["kitchen"] for f in members) / n, 4),
            "electric": round(sum(f["electric"] for f in members) / n, 4),
            "out_on_arrival": round(sum(v == 0 for v in fights) / n, 4),
            "median_arrival_minutes": statistics.median(f["arrive"] for f in members if f["arrive"] is not None),
            "median_total_minutes": statistics.median(f["total"] for f in members if f["total"] is not None),
        }
        print(f"{label}: {n:,}건 ({n / len(fires):.1%}), 주방 {out['groups'][key]['kitchen']:.1%}, 전기 {out['groups'][key]['electric']:.1%}, 도착 때 꺼짐 {out['groups'][key]['out_on_arrival']:.1%}, 접수→완진 {out['groups'][key]['median_total_minutes']:.0f}분")
    for name, _ in CAUSES:
        big = dict(shares(large, name, 1000))
        little = dict(shares(small, name, 1000))
        keep = list(dict.fromkeys([k for k, _ in shares(small, name, 5)] + [k for k, _ in shares(large, name, 5)]))
        out["causes"][name] = [{"value": k, "small": round(little.get(k, 0), 4), "large": round(big.get(k, 0), 4)} for k in keep]
    out["patterns"] = {"small": patterns(small, large), "large": patterns(large, small)}
    for key, title in (("small", "소규모에 몰린 쌍"), ("large", "큰 피해에 몰린 쌍")):
        print(title)
        for r in out["patterns"][key]:
            print(f"   {' + '.join(r['items'])}: {r['share']:.1%} 대 {r['other_share']:.1%} ({r['ratio']}배)")

    out["first_aid"] = a = first_aid(fires)
    print(f"초기소화활동 ({a['n']:,}건): " + ", ".join(f"{r['name']} {r['share']:.1%} (넓게 번짐 {r['wide']:.1%}, 조건이 같은 빈칸 화재 {r['wide_alike']:.1%}; 도착 때 꺼짐 {r['out_on_arrival']:.1%}, {r['out_alike']:.1%})" for r in a["rows"]))

    out["scenes"] = s = scenes(fires)
    print(f"잦은 장면 {len(s['rows'])}가지 (셋을 모두 아는 화재 {s['n']:,}건, 평균 재산피해 {s['prop']:.1%}, 인명피해 {s['cas']:.1%}), PCY 후보 쌍 {s['pair_candidates']}")
    for r in s["rows"][:TOP]:
        print(f"   {' + '.join(i.split(':', 1)[1] for i in r['items'])}: {r['n']:,}건 ({r['share']:.1%}), 재산피해 {r['prop']:.1%}, 인명피해 {r['cas']:.1%}")

    # 도착이 늦을수록 큰 피해가 많았나. 건물·시간·날씨가 달라서 생기는 차이는 점수 모형의 예측값으로 덜어낸다.
    model = scoring.load_models()[0]["prop"]
    timed = sorted((f for f in fires if f["arrive"] is not None), key=lambda f: f["arrive"])
    out["arrival"] = []
    edges = [timed[len(timed) * k // 5]["arrive"] for k in range(1, 5)]
    for k in range(5):
        lo, hi = (edges[k - 1] if k else 0), (edges[k] if k < 4 else math.inf)
        part = [f for f in timed if lo <= f["arrive"] < hi]
        actual, expected = sum(f["large"] for f in part), math.fsum(model.probability(f["basket"]) for f in part)
        low, high = metrics.wilson(actual, len(part))
        out["arrival"].append({"from": round(lo, 1), "to": None if hi == math.inf else round(hi, 1), "n": len(part), "rate": round(actual / len(part), 4), "expected": round(expected / len(part), 4), "ratio": round(actual / expected, 3), "ratio_ci95": [round(low * len(part) / expected, 3), round(high * len(part) / expected, 3)]})
        r = out["arrival"][-1]
        print(f"도착 {r['from']}~{r['to'] or ''}분: {r['n']:,}건, 큰 피해 {r['rate']:.1%}, 조건으로 예상 {r['expected']:.1%} → {r['ratio']:.2f}배 {r['ratio_ci95']}")
    fire_data.save_json(SMALL_NAME, out)
    print(f"저장: data/{SMALL_NAME}")


if __name__ == "__main__":
    main()
