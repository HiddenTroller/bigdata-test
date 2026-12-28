"""LSH 설정 고르기: 서명 개수·밴드·행 조합마다 재현율, 후보 수, 시간을 재고 전수 비교와 견준다.

- 질의는 사람이 고르지 않는다. 실제 화재 하나의 건물 조건과 다른 화재 하나의 시간·날씨를 무작위로 짝짓고,
  1/3은 지붕을, 1/3은 지붕과 연면적을 모르는 것으로 놓는다. 용도마다 같은 수를 뽑아 흔한 용도에 치우치지 않게 한다.
- 재현율@3 = 돌려준 3건 가운데 전수 비교 3위의 유사도 이상인 것의 비율. 유사도가 똑같은 화재가 많아서 그 가운데 어느 것이든 맞은 것으로 센다.
  화재번호까지 같은 것만 센 비율(same_id)도 함께 적는다.
- 고르는 기준: 비교할 후보를 같은 용도 화재의 1/4 이하로 줄이는 조합 가운데 재현율이 가장 높은 것.
  시간은 컴퓨터 상태에 따라 흔들려서 기준으로 쓰지 않고 함께 적기만 한다.
- 여기서 고른 설정의 최종 성적은 다른 질의로 scripts/check_lsh.py가 잰다.

실행: python scripts/benchmark.py   →  data/lsh_benchmark.json   (약 2분)
"""

from __future__ import annotations

import platform
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, similar_fire_lsh as lsh  # noqa: E402

BENCH_NAME = "lsh_benchmark.json"
GRID = ((20, 2), (10, 3), (13, 3), (20, 3), (10, 4), (15, 4), (20, 4), (25, 4), (15, 5), (20, 5))
PREVIOUS = ((10, 4), (20, 2))  # main의 설정, ChatGPT가 바꾼 설정
MAX_CANDIDATES = 0.25
PER_USE, REPEATS, SEED, TOP_K = 30, 3, 20261225, 3
HIDDEN = ((), ("지붕",), ("지붕", "연면적"))


def make_queries(index: lsh.SimilarFireLSHIndex, uses: list[int], per_use: int, seed: int) -> list[dict[str, Any]]:
    """(용도, 조건 집합, 피해 종류) 질의를 무작위로 만든다. 찾을 용도는 지도와 같은 함수(purpose_item)로 정한다: 근린생활시설에서 뽑은 화재가 음식점이면 음식점."""
    rng = random.Random(seed)
    environment = {i for t, i in index.token_id.items() if fire_data.dimension(t) in fire_data.ENV_DIMENSIONS}
    sets_of = {u: sorted(index.by_use[u]) for u in uses}
    queries = []
    for use in uses:
        for k in range(per_use):
            building = index.sets[rng.choice(sets_of[use])] - environment
            weather = index.sets[index.fires[rng.randrange(len(index.fires))][lsh.PID]] & environment
            hidden = HIDDEN[k % len(HIDDEN)]
            tokens = frozenset(building | weather).difference(*(index.groups[h] for h in hidden))
            queries.append({"use": index.token_id[lsh.purpose_item(index.tokens[i] for i in tokens) or ""], "tokens": tokens, "target": rng.choice(fire_data.TARGETS), "scope": "major", "hidden": hidden})
    return queries


def recall(found: list[tuple[int, float]], best: list[tuple[int, float]]) -> float | None:
    """전수 비교의 마지막 순위 유사도 이상인 것의 비율. 전수로도 사례가 없으면 None."""
    return sum(s >= best[-1][1] - 1e-12 for _, s in found) / len(best) if best else None


def same_id(found: list[tuple[int, float]], best: list[tuple[int, float]]) -> float | None:
    """전수 비교가 고른 바로 그 화재를 찾은 비율."""
    return len({i for i, _ in found} & {i for i, _ in best}) / len(best) if best else None


def timed(work: Any) -> tuple[Any, float]:
    """(결과, 가장 빠른 시간 ms). 다른 프로그램의 방해를 줄이려고 되풀이해서 가장 빠른 값을 쓴다."""
    best, result = float("inf"), None
    for _ in range(REPEATS):
        t = time.perf_counter()
        result = work()
        best = min(best, time.perf_counter() - t)
    return result, 1000 * best


def main() -> None:
    index = lsh.SimilarFireLSHIndex(max_hashes=max(b * r for b, r in GRID))
    details = [u for u, members in index.by_use.items() if index.tokens[u].startswith(("장소중", "건물용도"))]
    uses = sorted(u for u in details if len(index.by_use[u]) > lsh.EXACT_LIMIT)
    queries = make_queries(index, uses, PER_USE, SEED)
    print(f"색인 {index.build_seconds}초, 화재 {len(index.fires):,}건, 서로 다른 집합 {len(index.sets):,}개, 질의 {len(queries)}개 (용도 {len(uses)}종)")

    best, exact_ms, whole_ms = [], [], []
    for q in queries:
        found, ms = timed(lambda: index.search(q["tokens"], q["use"], q["target"], q["scope"], TOP_K, exact=True))
        best.append(found[0])
        exact_ms.append(ms)
    for q in queries[:: len(queries) // 30]:  # 용도로 나누지 않고 모든 집합과 비교하면
        whole_ms.append(timed(lambda: [index.similarity(q["tokens"], s, frozenset()) for s in index.sets])[1])
    per_set_us = 1000 * sum(exact_ms) / sum(len(index.by_use[q["use"]]) for q in queries)

    rows = []
    for bands, width in GRID:
        index.set_bands(bands, width)
        recalls, ids, shares, times = [], [], [], []
        for q, want in zip(queries, best):
            (found, how), ms = timed(lambda: index.search(q["tokens"], q["use"], q["target"], q["scope"], TOP_K, rescue=False, exact_limit=0))
            times.append(ms)
            shares.append(how["compared_sets"] / len(index.by_use[q["use"]]))
            r = recall(found, want)
            if r is not None:
                recalls.append(r)
                ids.append(same_id(found, want))
        rows.append(
            {
                "bands": bands,
                "rows": width,
                "hashes": bands * width,
                "threshold": round((1 / bands) ** (1 / width), 3),
                "recall": round(statistics.mean(recalls), 4),
                "same_id": round(statistics.mean(ids), 4),
                "candidate_share": round(statistics.mean(shares), 4),
                "median_ms": round(statistics.median(times), 3),
                "mean_ms": round(statistics.mean(times), 3),
            }
        )
        print("  " + f"{bands}밴드×{width}행  재현율 {rows[-1]['recall']:.1%}  같은 용도 안 후보 {rows[-1]['candidate_share']:.1%}  중앙값 {rows[-1]['median_ms']}ms")

    chosen = max((r for r in rows if r["candidate_share"] <= MAX_CANDIDATES), key=lambda r: (r["recall"], -r["hashes"]))
    using = next(r for r in rows if (r["bands"], r["rows"]) == (lsh.NUM_BANDS, lsh.ROWS))
    break_even = round(1000 * using["median_ms"] / per_set_us)
    print(f"기준에 맞는 조합: {chosen['bands']}밴드×{chosen['rows']}행 / 지금 설정: {lsh.NUM_BANDS}밴드×{lsh.ROWS}행")
    print(f"전수 비교 {statistics.median(exact_ms):.2f}ms, 집합 하나에 {per_set_us:.2f}µs → 집합 {break_even}개까지는 전수가 빠름 (지금 EXACT_LIMIT {lsh.EXACT_LIMIT})")
    fire_data.save_json(
        BENCH_NAME,
        {
            "n_fires": len(index.fires),
            "distinct_sets": len(index.sets),
            "build_seconds": index.build_seconds,
            "n_queries": len(queries),
            "uses": [index.tokens[u].split(":", 1)[1] for u in uses],
            "exact": {"median_ms": round(statistics.median(exact_ms), 3), "mean_ms": round(statistics.mean(exact_ms), 3)},
            "exact_without_use_ms": round(statistics.median(whole_ms), 2),
            "grid": rows,
            "chosen": using,
            "rule": f"같은 용도 안 후보 비율 {MAX_CANDIDATES:.0%} 이하 가운데 재현율이 가장 높은 조합",
            "rule_choice": [chosen["bands"], chosen["rows"]],
            "previous": [r for r in rows if (r["bands"], r["rows"]) in PREVIOUS],
            "break_even_sets": break_even,
            "exact_limit": lsh.EXACT_LIMIT,
            "environment": f"Python {platform.python_version()} / {platform.system()} {platform.machine()}",
        },
    )
    print(f"저장: data/{BENCH_NAME}")


if __name__ == "__main__":
    main()
