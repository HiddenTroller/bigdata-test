"""LSH 유사 화재 검색을 전수 비교와 견준다: 시간, 건너뛴 비율, 정답을 놓친 정도, MinHash 오차.

질의: 실제 화재 하나의 건물 속성 + 다른 화재 하나의 시간·계절·날씨를 무작위로 짝지은 300개 (시드 고정).
      사람이 고른 예시가 아니며, 색인에 든 화재를 그대로 다시 찾는 일도 피한다.
비교 대상
- 전수(화재):   건축물 화재를 한 건씩 자카드 비교
- 전수(집합):   같은 항목 집합을 하나로 합친 뒤 모두 비교
- LSH:          지도에서 쓰는 검색. 모자랄 때 하는 보충 탐색 시간까지 포함
재현율@3: LSH가 돌려준 3건 중, 전수 비교 3위 유사도 이상인 것의 비율

실행: python scripts/benchmark_lsh.py   →  data/lsh_benchmark.json
"""

from __future__ import annotations

import json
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

from scripts import fire_data  # noqa: E402
from scripts.similar_fire_lsh import NUM_BANDS, NUM_HASHES, ROWS, SimilarFireLSHIndex, purpose_item  # noqa: E402

N_QUERIES, TOP_K, SEED = 300, 3, 20261225


def main() -> None:
    index = SimilarFireLSHIndex()
    rng = random.Random(SEED)
    everything = range(len(index.pattern_sets))
    fire_sets = [index.pattern_sets[f[0]] for f in index.fires]
    times: dict[str, list[float]] = {"fires": [], "patterns": [], "lsh": []}
    skipped, recalls, errors, full_scans = [], [], [], 0

    for _ in range(N_QUERIES):
        a, b = (index.pattern_sets[index.fires[rng.randrange(len(index.fires))][0]] for _ in range(2))
        names = lambda s: [index.tokens[t] for t in sorted(s) if t < index.n_items]  # noqa: E731
        static = [i for i in names(a) if fire_data.dimension(i) not in fire_data.ENV_DIMENSIONS]
        env = [i for i in names(b) if fire_data.dimension(i) in fire_data.ENV_DIMENSIONS]
        casualty = rng.random() < 0.5
        tokens = index.encode(static + env)
        purpose = purpose_item(static)
        pid_need = index.token_id[purpose] if purpose else None
        fits = lambda pid: pid_need is None or pid_need in index.pattern_sets[pid]  # noqa: E731
        sim = lambda pid: index.jaccard(tokens, index.pattern_sets[pid])  # noqa: E731

        t = time.perf_counter()
        for s in fire_sets:
            index.jaccard(tokens, s)
        times["fires"].append(time.perf_counter() - t)

        t = time.perf_counter()
        exact = index.search(everything, sim, fits, TOP_K, casualty, set(), set())
        times["patterns"].append(time.perf_counter() - t)

        result = index.query(static, env, top_k=TOP_K, prefer_casualty=casualty)
        stats = result["lsh_stats"]
        times["lsh"].append(stats["search_ms"] / 1000)
        skipped.append(stats["skipped_pct"])
        full_scans += stats["full_scan"]
        if exact:
            floor = sim(index.fires[exact[-1]][0])
            recalls.append(sum(c["jaccard"] >= round(floor, 3) for c in result["similar_cases"]) / len(exact))
        sig = index.signature(tokens)
        for pid in list(index.candidates(sig))[:50]:
            estimate = sum(x == y for x, y in zip(sig, index.pattern_sigs[pid])) / NUM_HASHES
            errors.append(abs(estimate - sim(pid)))

    def ms(xs: list[float]) -> dict[str, float]:
        return {"mean_ms": round(1000 * statistics.mean(xs), 2), "median_ms": round(1000 * statistics.median(xs), 2)}

    out: dict[str, Any] = {
        "n_queries": N_QUERIES,
        "top_k": TOP_K,
        "hashes": NUM_HASHES,
        "bands": NUM_BANDS,
        "rows": ROWS,
        "indexed_fires": len(index.fires),
        "unique_patterns": len(index.pattern_sets),
        "build_seconds": index.build_seconds,
        "full_scan_fires": ms(times["fires"]),
        "full_scan_patterns": ms(times["patterns"]),
        "lsh": ms(times["lsh"]),
        "speedup_vs_patterns_median": round(statistics.median(times["patterns"]) / statistics.median(times["lsh"]), 1),
        "speedup_vs_patterns_mean": round(statistics.mean(times["patterns"]) / statistics.mean(times["lsh"]), 1),
        "speedup_vs_fires_median": round(statistics.median(times["fires"]) / statistics.median(times["lsh"]), 1),
        "speedup_vs_fires_mean": round(statistics.mean(times["fires"]) / statistics.mean(times["lsh"]), 1),
        "skipped_pct_mean": round(statistics.mean(skipped), 2),
        "skipped_pct_median": round(statistics.median(skipped), 2),
        "full_scan_share": round(full_scans / N_QUERIES, 4),
        "recall_at_k": round(statistics.mean(recalls), 4),
        "minhash_mae": round(statistics.mean(errors), 4),
        "environment": f"Python {platform.python_version()} / {platform.system()} {platform.machine()}",
    }
    dest = fire_data.DATA_DIR / fire_data.LSH_BENCH_NAME
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for k, v in out.items():
        print(f"{k}: {v}")
    print(f"저장: data/{dest.name}")


if __name__ == "__main__":
    main()
