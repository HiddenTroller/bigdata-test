"""LSH의 최종 성적. 설정을 고를 때(benchmark.py) 쓰지 않은 질의로 잰다.

1. 새 질의: 기록이 있는 모든 용도에서 같은 수씩, 다른 시드로 뽑은 무작위 조건. 사례 범위(모든 규모·소규모·조기 진압)도 섞는다.
   '자동'은 지도에서 실제로 쓰는 방식(적은 용도는 전수, 모자라면 처음부터 전수)이고, 'LSH만'은 그 장치를 끈 것이다.
   전수 비교로 끝난 질의는 언제나 다 맞으므로, 자동 방식이 실제로 LSH를 쓴 질의만의 성적(through_lsh)도 따로 적는다.
2. 이전 질의: ChatGPT가 쓴 120개 조건을 그대로 옮겨 고치기 전과 비교한다.

실행: python scripts/check_lsh.py   →  data/lsh_check.json
"""

from __future__ import annotations

import random
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import building_codes, fire_data, similar_fire_lsh as lsh  # noqa: E402
from scripts.benchmark import TOP_K, make_queries, recall, same_id  # noqa: E402

CHECK_NAME = "lsh_check.json"
PER_USE, SEED = 30, 77_001  # benchmark.py와 다른 시드
# 고치기 전 결과 (커밋 58af05e의 data/lsh_check.json)
BEFORE = {"공동주택": (1.0, 1.0), "창고·공장시설": (1.0, 1.0), "역사·터미널": (0.26667, 0.8), "교육연구시설": (1.0, 1.0), "전통시장·상점가": (1.0, 1.0), "단독주택": (1.0, 1.0)}


def previous_queries(index: lsh.SimilarFireLSHIndex) -> list[dict[str, Any]]:
    """ChatGPT의 용도 6개 × 계절·시간·습도 5개 × 검색 방식 4개. 용도는 건축물대장 용도로 바꿔 넣는다."""
    buildings = (
        ("공동주택", "공동주택", "철근콘크리트조", "고층(6+)"),
        ("창고·공장시설", "공장", "샌드위치패널조", "저층(1~2)"),
        ("역사·터미널", "운수시설", "철골조", "중층(3~5)"),
        ("교육연구시설", "교육연구시설", "철근콘크리트조", "중층(3~5)"),
        ("전통시장·상점가", "판매시설", "벽돌조", "저층(1~2)"),
        ("단독주택", "단독주택", "벽돌조", "저층(1~2)"),
    )
    weather = (("봄", "주간(06-18)", "건조(<30)"), ("여름", "야간(18-24)", "습함(60+)"), ("가을", "심야(00-06)", "보통(30-60)"), ("겨울", "주간(06-18)", "보통(30-60)"), ("봄", "야간(18-24)", "보통(30-60)"))
    out = []
    for label, use, wall, scale in buildings:
        items = [*building_codes.USE_ITEMS[use], f"구조(기둥벽):{wall}", f"건물규모:{scale}"]
        purpose = lsh.purpose_item(items)
        for season, hour, humidity in weather:
            tokens = index.encode([*items, f"계절:{season}", f"시간대:{hour}", f"습도:{humidity}"])
            for scope, target in (("major", "prop"), ("major", "cas"), ("small", "prop"), ("quick", "prop")):
                out.append({"label": label, "use": index.token_id[purpose], "tokens": tokens, "target": target, "scope": scope})
    return out


def judge(index: lsh.SimilarFireLSHIndex, queries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for q in queries:
        args = (q["tokens"], q["use"], q["target"], q["scope"], TOP_K)
        best, _ = index.search(*args, exact=True)
        raw, how_raw = index.search(*args, rescue=False, exact_limit=0)
        auto, how = index.search(*args)
        if best:
            rows.append({**q, "raw": recall(raw, best), "auto": recall(auto, best), "raw_id": same_id(raw, best), "auto_id": same_id(auto, best), "same": [f for f, _ in auto] == [f for f, _ in best], "method": how["method"], "share": how_raw["compared_sets"] / len(index.by_use[q["use"]])})
    return rows


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    used = [r for r in rows if r["method"] == "LSH"]
    return {
        "n": len(rows),
        "through_lsh": {"n": len(used), **({"automatic": round(statistics.mean(r["auto"] for r in used), 4), "automatic_same_id": round(statistics.mean(r["auto_id"] for r in used), 4)} if used else {})},
        "lsh_only": round(statistics.mean(r["raw"] for r in rows), 4),
        "automatic": round(statistics.mean(r["auto"] for r in rows), 4),
        "lsh_only_same_id": round(statistics.mean(r["raw_id"] for r in rows), 4),
        "automatic_same_id": round(statistics.mean(r["auto_id"] for r in rows), 4),
        "identical": sum(r["same"] for r in rows),
        "methods": {m: sum(r["method"] == m for r in rows) for m in sorted({r["method"] for r in rows})},
    }


def main() -> None:
    index = lsh.SimilarFireLSHIndex()
    uses = sorted(u for u in index.by_use if index.tokens[u].startswith(("장소중", "건물용도")) or index.tokens[u] == "장소대:교육시설")
    queries = make_queries(index, uses, PER_USE, SEED)
    rng = random.Random(SEED)
    for q in queries:
        q["label"] = index.tokens[q["use"]].split(":", 1)[1]
        q["scope"] = rng.choice(lsh.SCOPES)
    fresh, old = judge(index, queries), judge(index, previous_queries(index))
    out = {
        "bands": lsh.NUM_BANDS,
        "rows": lsh.ROWS,
        "exact_limit": lsh.EXACT_LIMIT,
        "new_queries": {
            "overall": summary(fresh),
            "by_use": {label: {"sets": len(index.by_use[u]), "fires": sum(len(index.members[p]) for p in index.by_use[u]), **summary([r for r in fresh if r["use"] == u])} for u, label in sorted({(r["use"], r["label"]) for r in fresh}, key=lambda x: -len(index.by_use[x[0]]))},
        },
        "previous_queries": {
            "overall": summary(old),
            "by_use": {label: {"before_lsh_only": BEFORE[label][0], "before_automatic": BEFORE[label][1], **summary([r for r in old if r["label"] == label])} for label in BEFORE},
        },
    }
    for name in ("new_queries", "previous_queries"):
        print(name, out[name]["overall"])
        for label, r in out[name]["by_use"].items():
            print(f"   {label:<10} LSH만 {r['lsh_only']:.1%}  자동 {r['automatic']:.1%}  완전 일치 {r['identical']}/{r['n']}  {r['methods']}")
    fire_data.save_json(CHECK_NAME, out)
    print(f"저장: data/{CHECK_NAME}")


if __name__ == "__main__":
    main()
