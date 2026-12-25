"""A-Priori와 PCY를 같은 장바구니에서 비교한다: 후보 쌍 수, 결과 일치, 시간, 메모리.

- 대상: 규칙 채굴에 쓰는 건축물 화재 장바구니 (최소 지지도 1%, k=2)
- PCY는 버킷 수를 바꿔 가며 잰다. 규칙 채굴에 쓸 버킷 수는 '2회차 메모리가 가장 작은 값'으로 정한다.
- 2회차 메모리(교재 §6.3.1 방식)
    A-Priori: 삼각 행렬이면 쌍마다 4바이트. 쌍이 드물면 (i, j, 개수) 12바이트 표. 둘 중 작은 쪽.
    PCY:      비트맵(버킷당 1비트) + 후보 쌍마다 12바이트. 후보가 띄엄띄엄 남아 삼각 행렬을 쓸 수 없다.
- 시간은 5번 재서 중앙값, 파이썬 피크 메모리는 시간과 따로 tracemalloc으로 잰다.

실행: python scripts/benchmark_mining.py   →  data/mining_benchmark.json
"""

from __future__ import annotations

import json
import math
import platform
import statistics
import sys
import tracemalloc
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, mining  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import MIN_SUPPORT, N_BUCKETS  # noqa: E402

BUCKETS = (257, 521, 1_021, 2_053, 4_099, 8_209, 16_411, 32_771)  # 2의 거듭제곱 근처의 소수
REPEATS = 5


def measure(fn: Callable[[], tuple[dict, dict[str, Any]]]) -> tuple[dict, dict[str, Any]]:
    runs = [fn() for _ in range(REPEATS)]
    frequent, stats = runs[0]
    stats = dict(stats)
    stats["seconds"] = round(statistics.median(s["seconds"] for _, s in runs), 3)
    tracemalloc.start()
    fn()
    stats["python_peak_kb"] = round(tracemalloc.get_traced_memory()[1] / 1024, 1)
    tracemalloc.stop()
    return frequent, stats


def main() -> None:
    _, fires = fire_data.load_building_fires()
    _, baskets = mining.encode_baskets(f["basket"] for f in fires)
    min_count = math.ceil(len(baskets) * MIN_SUPPORT)

    base, a = measure(lambda: mining.apriori(baskets, min_count))
    possible, observed = a["c2_candidates"], a["observed_pairs"]
    a["pass2_bytes"] = min(4 * possible, 12 * observed)
    print(f"A-Priori  후보 {possible}  시간 {a['seconds']}초  2회차 {a['pass2_bytes']:,}바이트  파이썬 피크 {a['python_peak_kb']}KB")

    sweep = []
    for n_buckets in BUCKETS:
        found, s = measure(lambda: mining.pcy(baskets, min_count, n_buckets=n_buckets))
        s["pass2_bytes"] = (n_buckets + 7) // 8 + 12 * s["c2_candidates"]
        s["reduction_vs_possible"] = round(1 - s["c2_candidates"] / possible, 4)
        s["identical_to_apriori"] = found == base
        sweep.append(s)
        print(
            f"PCY {n_buckets:>6}  후보 {s['c2_candidates']} ({s['reduction_vs_possible']:.1%} 절감)  시간 {s['seconds']}초  "
            f"2회차 {s['pass2_bytes']:,}바이트  파이썬 피크 {s['python_peak_kb']}KB  결과 일치 {s['identical_to_apriori']}"
        )

    best = min(sweep, key=lambda s: s["pass2_bytes"])
    print(f"2회차 메모리가 가장 작은 버킷 수: {best['n_buckets']}")
    if best["n_buckets"] != N_BUCKETS:
        print(f"주의: mine_pcy_bonferroni_rules.N_BUCKETS는 {N_BUCKETS}입니다. {best['n_buckets']}로 바꾸세요.")
    out = {
        "n_baskets": len(baskets),
        "min_support": MIN_SUPPORT,
        "min_count": min_count,
        "possible_pairs": possible,
        "observed_pairs": observed,
        "frequent_pairs": a["l2_frequent_pairs"],
        "apriori": a,
        "pcy_sweep": sweep,
        "chosen_n_buckets": best["n_buckets"],
        "chosen": best,
        "pcy_saves_memory": best["pass2_bytes"] < a["pass2_bytes"],
        "break_even_note": "PCY 후보는 쌍마다 12바이트, 삼각 행렬은 4바이트라 후보를 2/3 넘게 없애야 PCY가 메모리에서 이긴다 (교재 §6.3.1)",
        "repeats": REPEATS,
        "environment": f"Python {platform.python_version()} / {platform.system()} {platform.machine()}",
    }
    dest = fire_data.DATA_DIR / fire_data.MINING_BENCH_NAME
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"저장: data/{dest.name}")


if __name__ == "__main__":
    main()
