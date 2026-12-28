"""지도에 쓰는 모형을 2020-2025년 화재 전체로 만든다.

- '불이 났을 때'의 점수(at_fire.py)와 '1년 동안'의 피해율(annual.py)은 모두 화재를 대장의 건물에 이어 놓고 대장의 조건으로 배운다.
  '1년 동안'의 점수 경계는 건축물대장의 807만 동을 위험 순서로 놓아 구한다. 발생률은 data/occurrence.json을 쓴다 (occurrence.py를 먼저 돌린다).
- 구역 통계의 '조건으로 예상'은 그 지역에서 난 화재의 기록에 적힌 조건으로 구하므로, 화재 기록으로 배운 모형도 따로 만들어 둔다.
- 규제 세기 C는 data/validation_report.json에 적힌, 2020-2023년 교차검증으로 고른 값을 쓴다 (validate_scores.py를 먼저 돌린다).
- 성능은 여기서 재지 않는다. 배우는 데 쓴 화재로 재면 실제보다 좋게 나온다. 범례에 적는 등급마다의 비율은 validate_scores.py의
  시간 분할 결과다. 대장에 이어지지 않은 화재의 몫을 채워서 구한 추정값이라, 실제로 이어진 화재 수(checked_fires)도 함께 적는다.
- 확산은 번진 범위가 적힌 2021년 이후의 화재로만 배운다.
- 끝으로 저장한 모형을 서버처럼 읽어서 전국의 건물을 모두 다시 매긴다. 순위를 만들 때의 점수·등급과 한 동이라도 다르면 멈춘다 (compared).

실행: python scripts/build_model.py   (약 3분)
      →  data/score_model.json (화면이 읽는 것), data/annual_model.json (서버가 읽는 것), data/record_model.json (구역 통계를 만들 때 읽는 것)
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import annual, at_fire, fire_data, occurrence, register, scoring  # noqa: E402
from scripts.fire_data import AREA_ITEMS, TARGET_DEFS, TARGET_NAMES, TARGETS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME, passed_rules  # noqa: E402


def env_shares(fires: list[dict]) -> dict[str, list[list]]:
    """시간대·계절·습도·풍속이 과거 화재에서 어떤 비율이었나. 화면에서 그 조건의 영향을 구할 때 '평균적인 때'로 쓴다."""
    out = {}
    for name in scoring.ENV_GROUPS:
        counts = Counter(tuple(sorted(i for i in f["basket"] if fire_data.dimension(i) in scoring.GROUPS[name])) for f in fires)
        out[name] = [[list(items), round(n / len(fires), 6)] for items, n in counts.most_common()]
    return out


def compare_with_map(yearly: annual.Annual) -> dict[str, int]:
    """전국의 건물을 지도가 쓰는 함수(Annual.result)로 한 동도 빼지 않고 매겨, 전국 순위를 만든 값(annual.Values)과 점수·등급이 같은지 센다."""
    values, rows, n = annual.Values(yearly.models, yearly.occurrence), register.load_rows(), Counter()
    values.pulls = yearly.pulls
    year_of = [None, *(next(y for y in range(1960, 2030) if register.era(y) == name) for name in register.ERAS[1:])]

    def same(i: int, k: int, shown: dict | None) -> bool:
        if not shown or not values.known(i):
            return not shown and not values.known(i)
        scores = {t: yearly.score(t, values.yearly(t, i, k)) for t in yearly.models}
        return shown["score"] == yearly.score("fires", values.rate(i, k)) and all((shown[t]["score"], shown[t]["grade"]) == (v, annual.grade_of(v)) for t, v in scores.items())

    for i, k, homes in annual.population():
        row = rows[i]
        shown = yearly.result(row.basket(), row.sido, row.cell, register.use_name(row.use, row.detail), year_of[k], row.frame)
        for name, yes in (("buildings", True), ("no_value", not shown), ("with_blanks", bool(shown) and not values.full[i]), ("different", not same(i, k, shown))):
            n[name] += homes * yes
    return {name: round(v) for name, v in n.items()}


def main() -> None:
    rules = fire_data.load_json(RULES_NAME)
    validation = fire_data.load_json("validation_report.json")
    _, fires = fire_data.load_building_fires()
    meta = rules["metadata"]
    if meta["n_fires"] != len(fires):
        sys.exit("규칙 파일이 지금 원자료와 다릅니다. mine_pcy_bonferroni_rules.py를 다시 돌리세요.")
    chosen, combos, targets, recorded, by_year = validation["selection"], at_fire.combos(fires), {}, {}, {}
    for t in TARGETS:
        rule_set, known = passed_rules(rules["pairs"], t), fire_data.labelled(fires, t)
        cases = at_fire.place(fires, t, meta["limits"])
        model = at_fire.set_cuts(at_fire.learn(cases, meta["frequent_items"], rule_set, chosen["map_c"][t]["chosen"])[0], cases, combos)
        targets[t] = {
            "name": TARGET_NAMES[t],
            "definition": TARGET_DEFS[t],
            "base_rate": round(at_fire.base_rate(cases), 6),
            "checked_grades": validation["map"]["targets"][t]["grades"],
            "checked_fires": validation["map"]["targets"][t]["n"],
            **model.spec,
        }
        recorded[t] = scoring.fit_model(known, fire_data.labels(known, t, meta["limits"]), meta["frequent_items"], rule_set, chosen["c"][t]["chosen"])[0].spec
        by_year[t] = annual.learn(annual.place(fires, t, meta["limits"]), meta["frequent_items"], rule_set, chosen["year_c"][t]["chosen"])[0]
        print(f"{TARGET_NAMES[t]}: 항목 {len(model.items)}개 + 쌍 {len(model.pairs)}개, C={model.spec['c']}, 평균 {targets[t]['base_rate']:.2%}, 예측 범위 {scoring.sigmoid(model.cuts[0]):.2%} ~ {scoring.sigmoid(model.cuts[-1]):.2%}. 1년 동안은 항목 {len(by_year[t].items)}개 + 쌍 {len(by_year[t].pairs)}개, C={by_year[t].spec['c']}")
    yearly = annual.Annual.from_models(by_year, occurrence.load(), {t: chosen["year_c"][t]["slope"] for t in TARGETS})
    links = register.load_links()

    def per_year(part: list[dict], hits: list[bool]) -> float:
        """대장의 건물 1만 동에서 한 해에 난 건수. part는 그 피해를 알 수 있는 해의 화재 전부다."""
        years = tuple(sorted({f["year"] for f in part}))
        homes = sum(n for table in register.cells(years).values() for n, _ in table.values())
        return round(1e4 * sum(links.registered_share(f) for f, hit in zip(part, hits) if hit) / homes, 2)

    mean = {"fires": per_year(fires, [True] * len(fires)), **{t: per_year(part, fire_data.labels(part, t, meta["limits"])) for t in TARGETS for part in (fire_data.labelled(fires, t),)}}
    print("1년 동안: 건물 1만 동 평균 " + ", ".join(f"{TARGET_NAMES.get(k, '화재')} {v}건" for k, v in mean.items()))
    fire_data.save_json(
        scoring.MODEL_NAME,
        {
            "metadata": {
                "method": "PCY 빈발 항목 + 본페로니 통과 쌍 → 대장의 건물에 이은 화재로 배운 L2 로지스틱 회귀 → 백분위 (scripts/at_fire.py)",
                "years": meta["years"],
                "n_fires": len(fires),
                "score": "대장의 건물에서 난 과거 화재 가운데 예측 피해율이 이보다 낮은 화재의 비율(%)",
                "grade": "점수를 20점씩 5등분",
                "checked_on": validation["test_years"],
                "limits": meta["limits"],
                "checked_limits": validation["limits"],  # 등급별 실제 비율을 잴 때 쓴 기준 (2020-2023년 화재로 정한 것)
            },
            "area_edges": list(fire_data.AREA_EDGES),
            "area_items": list(AREA_ITEMS),
            "env_shares": env_shares(fires),
            "min_match": scoring.MIN_MATCH,
            "range": list(scoring.RANGE),
            "annual": {
                "definition": "건물 1만 동에서 한 해에 나는 건수 = 발생률(화재 수 ÷ 건축물대장에서 센 건물 수) × 불이 났을 때 피해가 클 비율(대장의 조건으로 배운 것)",
                "score": "전국 건물 가운데 이 값이 이보다 낮은 건물의 비율(%)",
                "levels": list(annual.LEVELS),
                "mean": mean,
                "checked_grades": {t: validation["nation"]["targets"][t]["grades"] for t in TARGETS},
                "checked_fires": {t: validation["nation"]["targets"][t]["n_used"] for t in TARGETS},
            },
            "targets": targets,
        },
        {"combos": combos.to_json()},
    )
    spec = {"metadata": {"method": "대장의 건물에 이은 화재로, 대장에 적힌 조건만 써서 배운 L2 로지스틱 회귀 (scripts/annual.py)", "years": meta["years"], "limits": meta["limits"], "pull": "발생률 × 피해율 = v일 때 첫째 수 × v^둘째 수"}, "pulls": {t: [float(f"{v:.6g}") for v in by] for t, by in yearly.pulls.items()}, "targets": {t: m.spec for t, m in yearly.models.items()}}
    packed = {"combos": yearly.combos.to_json(), "cuts": {k: [float(f"{v:.7g}") for v in cuts] for k, cuts in yearly.cuts.items()}}
    fire_data.save_json(annual.ANNUAL_NAME, spec, packed)
    spec["metadata"]["compared"] = compared = compare_with_map(annual.load())
    print(f"지도가 쓰는 함수로 전국 {compared['buildings']:,}동(빈칸이 있는 {compared['with_blanks']:,}동, 값을 낼 수 없는 {compared['no_value']:,}동)을 다시 매김: 점수나 등급이 다른 건물 {compared['different']:,}동")
    if compared["different"]:
        sys.exit("전국 순위와 지도의 계산이 다릅니다. annual.Values와 Annual.result를 확인하세요.")
    fire_data.save_json(annual.ANNUAL_NAME, spec, packed)
    fire_data.save_json(scoring.RECORD_NAME, {"metadata": {"method": "화재 기록에 적힌 조건으로 배운 L2 로지스틱 회귀. 구역 통계의 '조건으로 예상'에만 쓴다", "years": meta["years"], "limits": meta["limits"]}, "targets": recorded})
    print(f"저장: data/{scoring.MODEL_NAME} (모르는 속성을 채울 건물 조합 {len(combos.counts):,}가지), data/{annual.ANNUAL_NAME} ({len(yearly.combos.counts):,}가지)")


if __name__ == "__main__":
    main()
