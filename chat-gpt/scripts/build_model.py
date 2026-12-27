"""지도 공통 입력으로 시간 외 검증 후 2020–2025년 전체를 학습한다.
검증용 등급표와 규제 세기는 map_validation에서 과거 자료만으로 정한다.
원기록 대조용 validation_report.json을 먼저 만든다.
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, scoring, map_validation  # noqa: E402
from scripts.fire_data import AREA_ITEMS, TARGET_DEFS, TARGET_NAMES, TARGETS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import derive_rules, add_alone_rates, passed_rules  # noqa: E402


def env_shares(fires: list[dict]) -> dict[str, list[list]]:
    """시간대·계절·습도·풍속이 과거 화재에서 어떤 비율이었나. 화면에서 그 조건의 영향을 구할 때 '평균적인 때'로 쓴다."""
    out = {}
    for name in scoring.ENV_GROUPS:
        counts = Counter(tuple(sorted(i for i in f["basket"] if fire_data.dimension(i) in scoring.GROUPS[name])) for f in fires)
        out[name] = [[list(items), round(n / len(fires), 6)] for items, n in counts.most_common()]
    return out


def main(selection=None) -> None:
    validation = fire_data.load_json("validation_report.json")
    choice = selection or map_validation.rolling()
    _, raw = fire_data.load_building_fires()
    audit = map_validation.evaluate(raw, choice, validation)
    fires = map_validation.common(raw)
    limits = fire_data.damage_limits(fires)
    pairs, meta = derive_rules(fires, limits)
    add_alone_rates(pairs, fires, limits)
    meta["years"] = [min(f["year"] for f in fires),max(f["year"] for f in fires)]
    rules = {"metadata":meta, "pairs":pairs}
    targets = {}
    for t in TARGETS:
        y = fire_data.labels(fires, t, meta["limits"])
        checked = audit["targets"][t]["common"]
        model, _ = scoring.fit_model(fires, y, meta["frequent_items"], passed_rules(rules["pairs"], t), choice["c"][t])
        scoring.attach_cuts(model, fires)
        targets[t] = {
            "name": TARGET_NAMES[t],
            "definition": TARGET_DEFS[t],
            "limit": meta["limits"][t],
            "base_rate": round(sum(y) / len(y), 6),
            "checked_limit": audit["limits"][t],
            "held": checked["held"],
            "checked_grades": checked["grades"],
            **model.spec,
        }
        print(f"{TARGET_NAMES[t]}: 항목 {len(model.items)}개 + 쌍 {len(model.pairs)}개, C={choice['c'][t]}, 평균 {sum(y) / len(y):.2%}, 예측 범위 {scoring.sigmoid(model.cuts[0]):.2%} ~ {scoring.sigmoid(model.cuts[-1]):.2%}")
    combos = scoring.Combos.from_fires(fires).to_json()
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
            },
            "verification": audit,
            "area_edges": list(fire_data.AREA_EDGES),
            "area_items": list(AREA_ITEMS),
            "env_shares": env_shares(fires),
            "min_match": scoring.MIN_MATCH,
            "range": list(scoring.RANGE),
            "targets": targets,
        },
        {"combos": combos, "map_rules": rules},
    )
    print(f"저장: data/{scoring.MODEL_NAME} (모르는 속성을 채울 건물 조합 {len(combos['rows']):,}가지)")


if __name__ == "__main__":
    main()
