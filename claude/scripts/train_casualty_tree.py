"""지도에 쓰는 인명피해 결정 트리를 학습해 data/casualty_tree.json으로 저장한다.

- 정답: 사상자가 1명 이상인 화재
- 입력: 규칙 채굴과 같은 장바구니 + 연면적 구간
- 깊이: data/validation_report.json에 적힌, 교차검증으로 고른 값
- 성능은 validate_scores.py에서 2020-2023 → 2024-2025로 잰다. 지도에는 2020-2025년을 모두 배운 트리를 쓴다.
- 잎마다 점수(백분위)와 등급(5등분)을 함께 저장한다. 계산 방법은 scoring.py 참고.

실행: python scripts/train_casualty_tree.py   (먼저 validate_scores.py를 돌려야 한다)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import decision_tree, fire_data, scoring  # noqa: E402


def annotate(node: dict[str, Any], ordered: list[float]) -> None:
    if "item" in node:
        annotate(node["yes"], ordered)
        annotate(node["no"], ordered)
        return
    exact = node["pos"] / node["n"]
    node["score"] = round(scoring.percentile(exact, ordered), 1)
    node["grade"] = scoring.quintile_grade(exact, ordered)


def main() -> None:
    validation = json.loads((fire_data.DATA_DIR / fire_data.VALIDATION_NAME).read_text(encoding="utf-8"))
    depth = validation["tree_depth"]["chosen"]["cas"]
    _, fires = fire_data.load_building_fires()
    baskets = [decision_tree.casualty_basket(f) for f in fires]
    labels = [f["cas"] > 0 for f in fires]
    base = sum(labels) / len(labels)
    tree, vocab = decision_tree.train(baskets, labels, depth)
    ordered = sorted(decision_tree.predict(tree, b, vocab) for b in baskets)
    nested = decision_tree.to_dict(tree, vocab, base)
    annotate(nested, ordered)
    leaves = decision_tree.leaf_paths(tree, vocab)
    out = {
        "model": "결정 트리 (CART, 지니 불순도, 항목 있음/없음 이진 분할)",
        "target": "사상자 1명 이상",
        "years": [min(f["year"] for f in fires), max(f["year"] for f in fires)],
        "n_fires": len(fires),
        "n_positive": sum(labels),
        "base_rate": round(base, 4),
        "max_depth": depth,
        "min_leaf": decision_tree.DEFAULT_MIN_LEAF,
        "n_leaves": len(leaves),
        "n_items": len(vocab),
        "score_definition": "과거 건축물 화재 중 이 잎보다 인명피해 비율이 낮은 화재의 비율(%)",
        "grade_definition": "모든 화재를 잎의 인명피해 비율 순으로 5등분 (A = 상위 20%)",
        "tree": nested,
    }
    dest = fire_data.DATA_DIR / fire_data.TREE_NAME
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    top_path, top_leaf = max(leaves, key=lambda pl: pl[1].rate)
    print(f"저장: data/{dest.name} (깊이 {depth}, 잎 {len(leaves)}개, 항목 {len(vocab)}개, 평균 {base:.2%})")
    print(f"비율이 가장 높은 잎: {' · '.join(top_path)} → {top_leaf.pos}/{top_leaf.n} ({top_leaf.rate:.1%})")


if __name__ == "__main__":
    main()
