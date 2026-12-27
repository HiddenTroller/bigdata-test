"""지도에 쓰는 점수 모형을 2020-2025년 화재 전체로 만든다.

- 규제 세기 C는 data/validation_report.json에 적힌, 2020-2023년 교차검증으로 고른 값을 쓴다 (validate_scores.py를 먼저 돌린다).
- 성능은 여기서 재지 않는다. 배우는 데 쓴 화재로 재면 실제보다 좋게 나온다. 성능은 validate_scores.py의 시간 분할 결과다.
- 등급별 실제 피해율은 시간 분할 검증(2024-2025년)에서 가져와 범례에 쓴다.
- 확산은 번진 범위가 적힌 2021년 이후의 화재로만 배운다.
- '1년 동안' 점수의 경계는 전국 건물을 위험 순서로 놓아 구한다. 발생률은 data/occurrence.json을 쓴다 (occurrence.py를 먼저 돌린다).

실행: python scripts/build_model.py   →  data/score_model.json
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, occurrence, scoring  # noqa: E402
from scripts.fire_data import AREA_ITEMS, TARGET_DEFS, TARGET_NAMES, TARGETS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME, passed_rules  # noqa: E402


def env_shares(fires: list[dict]) -> dict[str, list[list]]:
    """시간대·계절·습도·풍속이 과거 화재에서 어떤 비율이었나. 화면에서 그 조건의 영향을 구할 때 '평균적인 때'로 쓴다."""
    out = {}
    for name in scoring.ENV_GROUPS:
        counts = Counter(tuple(sorted(i for i in f["basket"] if fire_data.dimension(i) in scoring.GROUPS[name])) for f in fires)
        out[name] = [[list(items), round(n / len(fires), 6)] for items, n in counts.most_common()]
    return out


def main() -> None:
    rules = fire_data.load_json(RULES_NAME)
    validation = fire_data.load_json("validation_report.json")
    _, fires = fire_data.load_building_fires()
    meta = rules["metadata"]
    if meta["n_fires"] != len(fires):
        sys.exit("규칙 파일이 지금 원자료와 다릅니다. mine_pcy_bonferroni_rules.py를 다시 돌리세요.")
    targets, models = {}, {}
    for t in TARGETS:
        known = fire_data.labelled(fires, t)
        y = fire_data.labels(known, t, meta["limits"])
        checked = validation["targets"][t]
        model, _ = scoring.fit_model(known, y, meta["frequent_items"], passed_rules(rules["pairs"], t), checked["c"])
        scoring.attach_cuts(model, fires)
        models[t] = model
        targets[t] = {
            "name": TARGET_NAMES[t],
            "definition": TARGET_DEFS[t],
            "base_rate": round(sum(y) / len(y), 6),
            "checked_grades": checked["grades"],
            **model.spec,
        }
        print(f"{TARGET_NAMES[t]}: 항목 {len(model.items)}개 + 쌍 {len(model.pairs)}개, C={checked['c']}, 평균 {sum(y) / len(y):.2%}, 예측 범위 {scoring.sigmoid(model.cuts[0]):.2%} ~ {scoring.sigmoid(model.cuts[-1]):.2%}")
    filled, mix, rates = scoring.Combos.from_fires(fires), scoring.env_mix(fires), occurrence.load()
    combos = filled.to_json()
    annual = scoring.Annual(models, filled, rates, mix)
    annual.set_cuts(fires)
    used = [f for f in fires if occurrence.cell_of_fire(f)]

    def per_year(part: list[dict], hits: int) -> float:
        """건물 1만 동에서 한 해에 난 건수. 화재 한 건은 발생률의 역수만큼의 건물·년을 대표한다."""
        return round(1e4 * hits / sum(1 / rates.exact(f["sido"], occurrence.cell_of_fire(f)) for f in part), 2)  # type: ignore[arg-type]

    mean = {"fires": per_year(used, len(used)), **{t: per_year(part, sum(fire_data.labels(part, t, meta["limits"]))) for t in TARGETS for part in (fire_data.labelled(used, t),)}}
    print("1년 동안: 건물 1만 동 평균 " + ", ".join(f"{TARGET_NAMES.get(k, '화재')} {v}건" for k, v in mean.items()))
    fire_data.save_json(
        scoring.MODEL_NAME,
        {
            "metadata": {
                "method": "PCY 빈발 항목 + 본페로니 통과 쌍 → L2 로지스틱 회귀 → 백분위",
                "years": meta["years"],
                "n_fires": len(fires),
                "score": "과거 건축물 화재 가운데 예측 피해율이 이보다 낮은 화재의 비율(%)",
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
                "definition": "건물 1만 동에서 한 해에 나는 건수 = 발생률(화재 수 ÷ 공식 건물 수) × 불이 났을 때의 예측 피해율",
                "score": "전국 건물 가운데 이 값이 이보다 낮은 건물의 비율(%)",
                "levels": list(scoring.ANNUAL_LEVELS),
                "mean": mean,
                "checked_grades": {t: validation["nation"]["targets"][t]["grades"] for t in TARGETS},
            },
            "targets": targets,
        },
        {"combos": combos, "annual_cuts": {k: [float(f"{v:.7g}") for v in cuts] for k, cuts in annual.cuts.items()}, "env_mix": [[list(items), round(share, 8)] for items, share in mix]},
    )
    print(f"저장: data/{scoring.MODEL_NAME} (모르는 속성을 채울 건물 조합 {len(combos['rows']):,}가지)")


if __name__ == "__main__":
    main()
