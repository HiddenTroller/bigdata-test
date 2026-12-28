"""A-Priori와 PCY를 같은 조건에서 비교한다: 후보 쌍, 결과 일치, 시간(평균 ± 표준편차), 메모리.

1. 기본 비교        전체 화재(모든 항목)와 건축물 화재(지도 항목). 순서를 번갈아 5번씩 잰다.
2. 무엇이 빨라졌나  고치기 전 구현과 견준다. tracemalloc을 켠 채 잰 시간이 왜 틀리는지도 보인다.
3. 해시 비용        PCY 1회차에서 쌍 만들기·해시·세기가 차지하는 시간
4. 버킷 수          후보 수와 2회차 메모리. 규칙 만들기에 쓸 버킷 수를 여기서 정한다.
5. 최소 지지도, 6. 자료 크기, 7. 항목을 얼마나 잘게 나누나: PCY가 유리해지는 조건을 찾는다.

시간은 tracemalloc을 끄고 재고, 파이썬이 실제로 쓴 메모리는 따로 잰다. 켜고 재면 메모리 할당이 많은 쪽이 더 느려 보인다.
실행: python scripts/compare_mining.py   →  data/mining.json   (약 4분)
"""

from __future__ import annotations

import gc
import math
import platform
import random
import statistics
import sys
import time
import tracemalloc
from collections import Counter, deque
from collections.abc import Callable, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import fire_pipeline  # noqa: E402
from scripts import fire_data, mining  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import MIN_SUPPORT, N_BUCKETS  # noqa: E402
from scripts.mining import Itemset  # noqa: E402

MINING_NAME = "mining.json"
BUCKETS = (257, 521, 1_021, 2_053, 4_099, 8_209, 16_411, 32_771, 65_537)  # 2의 거듭제곱 근처의 소수
SUPPORTS = (0.05, 0.02, 0.01, 0.005, 0.002, 0.001)
SIZES = (0.25, 0.5, 0.75, 1.0)
REPEATS = 5

GROUP_COLUMNS = ("FCLT_PLC_LCLSF_NM", "FCLT_PLC_MCLSF_NM", "IGTN_DMNT_LCLSF_NM", "IGTN_HTSRC_NM", "FRST_IGOBJ_LCLSF_NM", "CMBS_EXPOBJ_LCLSF_NM", "BLDG_STRCTR_NM", "BLDG_SRTRF_NM", "BLDG_STTS_NM", "SPFPTG_NM", "DOW_NM", "CTPV_NM")
DETAIL_COLUMNS = (*GROUP_COLUMNS, "FCLT_PLC_SCLSF_NM", "IGTN_HTSRC_SCLSF_NM", "IGTN_DMNT_SCLSF_NM", "FRST_IGOBJ_SCLSF_NM", "IGTN_ISTR_LCLSF_NM", "IGTN_ISTR_SCLSF_NM", "CMBS_EXPOBJ_SCLSF_NM", "SGG_NM", "FRSTN_NM", "CNTR_NM")


# ───────────── 고치기 전 구현 (커밋 58af05e, k=2 부분) ─────────────
def old_apriori(baskets: Sequence[Itemset], min_count: int) -> dict[Itemset, int]:
    c1: Counter[int] = Counter()
    for b in baskets:
        c1.update(b)
    l1 = {i for i, c in c1.items() if c >= min_count}
    candidates = set(combinations(sorted(l1), 2))
    c2: Counter[Itemset] = Counter()
    for b in baskets:
        for p in combinations([i for i in b if i in l1], 2):
            if p in candidates:
                c2[p] += 1
    return {p: c for p, c in c2.items() if c >= min_count}


def old_pcy(baskets: Sequence[Itemset], min_count: int, n_buckets: int = 32_771) -> dict[Itemset, int]:
    c1: Counter[int] = Counter()
    bucket = [0] * n_buckets
    for b in baskets:
        c1.update(b)
        for x, y in combinations(b, 2):
            bucket[(x * 10007 + y) % n_buckets] += 1
    l1 = {i for i, c in c1.items() if c >= min_count}
    bitmap = [c >= min_count for c in bucket]
    candidates = {(x, y) for x, y in combinations(sorted(l1), 2) if bitmap[(x * 10007 + y) % n_buckets]}
    c2: Counter[Itemset] = Counter()
    for b in baskets:
        for p in combinations([i for i in b if i in l1], 2):
            if p in candidates:
                c2[p] += 1
    return {p: c for p, c in c2.items() if c >= min_count}


# ───────────── 재기 ─────────────
def spread(times: Sequence[float]) -> dict[str, float]:
    return {"mean": round(statistics.mean(times), 3), "sd": round(statistics.stdev(times), 3) if len(times) > 1 else 0.0, "min": round(min(times), 3)}


def clock(work: Callable[[], Any]) -> float:
    gc.collect()
    t = time.perf_counter()
    work()
    return time.perf_counter() - t


def alternate(works: dict[str, Callable[[], Any]], repeats: int = REPEATS) -> dict[str, dict[str, float]]:
    """순서를 번갈아 가며 되풀이한다. 늘 먼저 도는 쪽이 손해나 이득을 보지 않게 하려는 것이다."""
    times: dict[str, list[float]] = {name: [] for name in works}
    for turn in range(repeats):
        for name in list(works)[:: 1 if turn % 2 == 0 else -1]:
            times[name].append(clock(works[name]))
    return {name: spread(t) for name, t in times.items()}


def python_peak(work: Callable[[], Any]) -> int:
    gc.collect()
    tracemalloc.start()
    work()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return peak


def pair_summary(baskets: Sequence[Itemset], support: float, n_buckets: int, repeats: int = 3) -> dict[str, Any]:
    min_count = max(2, math.ceil(len(baskets) * support))
    a, sa = mining.apriori(baskets, min_count)
    p, sp = mining.pcy(baskets, min_count, n_buckets=n_buckets)
    if a != p:
        raise RuntimeError("두 알고리즘의 결과가 다릅니다.")
    possible = sa["c2_candidates"]
    times = alternate({"apriori": lambda: mining.apriori(baskets, min_count), "pcy": lambda: mining.pcy(baskets, min_count, n_buckets=n_buckets)}, repeats)
    return {
        "n": len(baskets),
        "items": sa["items"],
        "min_count": min_count,
        "frequent_items": sa["l1_frequent_items"],
        "possible_pairs": possible,
        "observed_pairs": sa["observed_pairs"],
        "frequent_pairs": sa["l2_frequent_pairs"],
        "pcy_candidates": sp["c2_candidates"],
        "reduction": round(1 - sp["c2_candidates"] / possible, 4) if possible else 0.0,
        "n_buckets": n_buckets,
        "apriori_bytes": mining.pass2_bytes("A-Priori", possible, sa["observed_pairs"]),
        "pcy_bytes": mining.pass2_bytes("PCY", possible, sp["c2_candidates"], n_buckets),
        "seconds": times,
        "pass_seconds": {"apriori": [sa["pass1_seconds"], sa["pass2_seconds"]], "pcy": [sp["pass1_seconds"], sp["pass2_seconds"]]},
    }


def best_buckets(baskets: Sequence[Itemset], support: float, sizes: Sequence[int]) -> int:
    """2회차 메모리(비트맵 + 후보)가 가장 작은 버킷 수. 2회차는 돌리지 않고 후보 수만 센다."""
    min_count = max(2, math.ceil(len(baskets) * support))
    groups, items = mining.group(baskets), Counter(i for b in baskets for i in b)
    frequent = sorted(i for i, c in items.items() if c >= min_count)

    def memory(n: int) -> int:
        full = [c >= min_count for c in mining.count_buckets(groups, max(items) + 1, n)]
        return mining.pass2_bytes("PCY", 0, sum(full[mining.bucket_of(a, b, n)] for a, b in combinations(frequent, 2)), n)

    return min(sizes, key=memory)


def show(label: str, r: dict[str, Any]) -> None:
    s = r["seconds"]
    print(
        f"  {label:<22} 항목 {r['items']:>5} 후보 {r['possible_pairs']:>9,} → {r['pcy_candidates']:>9,} ({r['reduction']:.1%})  빈발 {r['frequent_pairs']:>6,}  "
        f"2회차 메모리 {r['apriori_bytes']:>9,} / {r['pcy_bytes']:>9,}B  시간 {s['apriori']['mean']:.2f}±{s['apriori']['sd']:.2f} / {s['pcy']['mean']:.2f}±{s['pcy']['sd']:.2f}초"
    )


def main() -> None:
    print("원자료 읽기")
    rows = list(fire_data.iter_rows())
    building = [r for r in rows if fire_data.is_building_fire(r)]
    everything = [fire_pipeline.build_basket(r) for r in rows]
    common = {i for i, c in Counter(i for b in everything for i in b).items() if c / len(rows) > 0.85}
    _, all_fires = mining.encode_baskets(b - common for b in everything)
    _, fires = mining.encode_baskets(f["basket"] for f in fire_data.load_building_fires()[1])  # 규칙을 만들 때와 같은 장바구니
    min_count = math.ceil(len(fires) * MIN_SUPPORT)
    measured: dict[tuple[str, float, int], dict[str, Any]] = {}

    def summary(name: str, data: Sequence[Itemset], support: float, buckets: int, repeats: int = 3) -> dict[str, Any]:
        """같은 자료를 같은 조건으로 두 번 재지 않는다. 다시 재면 똑같은 것이 표마다 다른 시간으로 적힌다."""
        key = (name, support, buckets)
        if key not in measured:
            measured[key] = pair_summary(data, support, buckets, repeats)
        return dict(measured[key])

    out: dict[str, Any] = {"environment": f"Python {platform.python_version()} / {platform.system()} {platform.machine()}", "min_support": MIN_SUPPORT, "scans": {"apriori": 2, "pcy": 2}}

    print("[1] 기본 비교 (A-Priori / PCY)")
    out["basic"] = {}
    for key, label, data, buckets in (("all", "전체 화재, 모든 항목", all_fires, 32_771), ("building", "건축물 화재, 지도 항목", fires, N_BUCKETS)):
        r = summary(key, data, MIN_SUPPORT, buckets, REPEATS)
        low = math.ceil(len(data) * MIN_SUPPORT)
        r |= {"label": label, "distinct_baskets": len(set(data)), "python_peak_bytes": {"apriori": python_peak(lambda: mining.apriori(data, low)), "pcy": python_peak(lambda: mining.pcy(data, low, n_buckets=buckets))}}
        out["basic"][key] = r
        show(label, r)

    print("[2] 고치기 전과 비교 (건축물 화재)")
    if old_apriori(fires, min_count) != {k: v for k, v in mining.apriori(fires, min_count)[0].items() if len(k) == 2} or old_pcy(fires, min_count) != old_apriori(fires, min_count):
        raise RuntimeError("고치기 전 구현과 결과가 다릅니다.")
    before = alternate({"apriori": lambda: old_apriori(fires, min_count), "pcy": lambda: old_pcy(fires, min_count)})
    traced = {}
    for name, work in (("apriori", old_apriori), ("pcy", old_pcy)):
        tracemalloc.start()
        traced[name] = round(clock(lambda: work(fires, min_count)), 3)
        tracemalloc.stop()
    out["before"] = {"seconds": before, "with_tracemalloc": traced}
    after = out["basic"]["building"]["seconds"]
    for name in ("apriori", "pcy"):
        print(f"  {name:<8} 고치기 전 {before[name]['mean']}초 → 지금 {after[name]['mean']}초   (tracemalloc을 켜고 잰 고치기 전 시간 {traced[name]}초)")

    print("[3] PCY 1회차의 해시 비용 (건축물 화재)")
    groups = mining.group(fires)
    n_items = 1 + max(map(max, fires))
    distinct = [b for members in groups.values() for b in members]
    cost = {
        "pairs_all": sum(len(b) * (len(b) - 1) // 2 for b in fires),
        "pairs_distinct": sum(len(b) * (len(b) - 1) // 2 for b in distinct),
        "make_pairs": min(clock(lambda: deque(mining._combos(distinct), 0)) for _ in range(REPEATS)),
        "hash_each_pair": min(clock(lambda: [mining.bucket_of(a, b, N_BUCKETS) for t in distinct for a, b in combinations(t, 2)]) for _ in range(REPEATS)),
        "count_buckets": min(clock(lambda: mining.count_buckets(groups, n_items, N_BUCKETS)) for _ in range(REPEATS)),
    }
    out["hash_cost"] = {k: round(v, 4) if isinstance(v, float) else v for k, v in cost.items()}
    print("  ", out["hash_cost"])

    print("[4] 버킷 수 (건축물 화재)")
    base = out["basic"]["building"]
    out["buckets"] = []
    for n in BUCKETS:
        _, s = mining.pcy(fires, min_count, n_buckets=n)
        row = {
            "n_buckets": n,
            "frequent_buckets": s["frequent_buckets"],
            "candidates": s["c2_candidates"],
            "false_candidates": s["c2_candidates"] - s["l2_frequent_pairs"],
            "pass2_bytes": mining.pass2_bytes("PCY", 0, s["c2_candidates"], n),
            "seconds": round(min(mining.pcy(fires, min_count, n_buckets=n)[1]["seconds"] for _ in range(3)), 3),
        }
        out["buckets"].append(row)
        print(f"   버킷 {n:>6}: 후보 {row['candidates']} (헛후보 {row['false_candidates']}), 2회차 {row['pass2_bytes']:,}바이트, {row['seconds']}초")
    smallest = min(out["buckets"], key=lambda r: r["pass2_bytes"])["n_buckets"]
    out["chosen_buckets"] = {"n_buckets": N_BUCKETS, "smallest_memory": smallest}
    if smallest != N_BUCKETS:
        print(f"   주의: 메모리가 가장 작은 값은 {smallest}입니다. mine_pcy_bonferroni_rules.N_BUCKETS를 바꾸세요 (지금 {N_BUCKETS}).")
    print(f"   PCY가 메모리에서 이기려면 후보가 {base['apriori_bytes'] // 12}개보다 적어야 하는데, 빈발 쌍만 {base['frequent_pairs']}개")

    print("[5] 최소 지지도 (건축물 화재)")
    out["supports"] = []
    for s in SUPPORTS:
        r = summary("building", fires, s, best_buckets(fires, s, BUCKETS))
        out["supports"].append({"support": s, **r})
        show(f"지지도 {s:.1%}", r)

    print("[6] 자료 크기 (전체 화재)")
    rng = random.Random(20261225)
    out["sizes"] = []
    for share in SIZES:
        part = all_fires if share == 1 else rng.sample(all_fires, int(len(all_fires) * share))
        r = summary("all" if share == 1 else f"all × {share}", part, MIN_SUPPORT, 32_771)
        out["sizes"].append({"share": share, **r})
        show(f"{len(part):,}건", r)

    print("[7] 항목을 잘게 나눌수록 (건축물 화재, 버킷은 메모리가 가장 작은 값)")
    out["details"] = []
    wide = (4_099, 32_771, 262_147, 1_048_583)
    for label, columns in (("지도 항목", None), ("대·중분류", GROUP_COLUMNS), ("소분류·시군구·센터까지", DETAIL_COLUMNS)):
        data = fires
        if columns:
            _, data = mining.encode_baskets({f"{c}:{v}" for c in columns if (v := fire_data.known(r, c))} for r in building)
        for s in (0.01, 0.001):
            r = summary(label if columns else "building", data, s, best_buckets(data, s, wide))
            out["details"].append({"label": label, "support": s, **r})
            show(f"{label} {s:.1%}", r)
    fire_data.save_json(MINING_NAME, out)
    print(f"저장: data/{MINING_NAME}")


if __name__ == "__main__":
    main()
