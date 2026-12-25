"""A-Priori와 PCY 구현 (교재 Mining of Massive Datasets §6.2, §6.3.1). 표준 라이브러리만 쓴다.

규칙 만들기, 성능 비교, fire_pipeline.py가 모두 이 구현을 쓴다. baskets는 '정렬된 정수 튜플'의 목록이다.

두 알고리즘 모두 장바구니를 두 번 훑는다 (k=2).
- A-Priori: 1회차에 항목을 세고, 2회차에 빈발 항목끼리의 쌍을 모두 센다.
- PCY:      1회차에 항목을 세면서 모든 쌍을 해시 버킷에도 센다. 버킷을 1비트로 줄인 뒤,
            2회차에는 버킷도 빈발인 쌍만 센다. 1회차 일이 늘어나는 대신 2회차 후보가 줄어든다.

두 알고리즘에 똑같이 적용한 빠르게 하기 (효과는 docs/성능_비교.md)
- 같은 장바구니는 한 번만 계산하고 나온 횟수를 곱한다. 건축물 화재 148,338건에서 서로 다른 장바구니는 33,859개다.
- 쌍을 만들고 세는 일은 파이썬 반복문 대신 C로 된 itertools·Counter에 맡긴다.
- PCY의 해시 (a × 10007 + b) mod n에서 곱셈과 나머지는 항목마다 한 번만 미리 계산한다.
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from itertools import chain, combinations, repeat
from typing import Any

Itemset = tuple[int, ...]
Groups = dict[int, list[Itemset]]  # 나온 횟수 → 그만큼 나온 서로 다른 장바구니들

HASH_FACTOR = 10_007


def group(baskets: Iterable[Itemset]) -> Groups:
    out: Groups = {}
    for b, times in Counter(baskets).items():
        out.setdefault(times, []).append(b)
    return out


def _count(groups: Groups, keys: Callable[[list[Itemset]], Iterable[Any]]) -> Counter[Any]:
    """묶음마다 keys가 내놓는 것을 세고 나온 횟수를 곱해 더한다."""
    total: Counter[Any] = Counter()
    for times, members in groups.items():
        for key, n in Counter(keys(members)).items():
            total[key] += times * n
    return total


def _combos(baskets: Iterable[Itemset], k: int = 2) -> Iterator[Itemset]:
    return chain.from_iterable(map(combinations, baskets, repeat(k)))


def _keep(groups: Groups, allowed: set[int]) -> Groups:
    """장바구니에서 allowed에 든 항목만 남긴다."""
    inside = allowed.__contains__
    return {times: [tuple(filter(inside, b)) for b in members] for times, members in groups.items()}


def bucket_of(a: int, b: int, n_buckets: int) -> int:
    return (a * HASH_FACTOR + b) % n_buckets


def count_buckets(groups: Groups, n_items: int, n_buckets: int) -> list[int]:
    """모든 쌍을 해시 버킷에 센다. bucket_of와 같은 해시지만 (a × 10007) mod n은 항목마다 한 번만 계산하고,
    넘친 칸은 마지막에 접어 넣는다."""
    start = [a * HASH_FACTOR % n_buckets for a in range(n_items)]
    counts = [0] * (n_buckets + n_items)
    for times, members in groups.items():
        for basket in members:
            for a, b in combinations(basket, 2):
                counts[start[a] + b] += times
    for i in range(n_buckets, len(counts)):
        counts[i % n_buckets] += counts[i]
    return counts[:n_buckets]


def generate_candidates(prev: set[Itemset], k: int) -> set[Itemset]:
    """L(k-1) → C(k): 앞 k-2개가 같은 것끼리 잇고, 부분집합이 하나라도 빈발이 아니면 버린다."""
    by_prefix: dict[Itemset, list[int]] = {}
    for s in prev:
        by_prefix.setdefault(s[:-1], []).append(s[-1])
    out: set[Itemset] = set()
    for prefix, tails in by_prefix.items():
        tails.sort()
        for x, y in combinations(tails, 2):
            cand = prefix + (x, y)
            if all(cand[:j] + cand[j + 1 :] in prev for j in range(k)):
                out.add(cand)
    return out


def _extend(groups: Groups, l2: dict[Itemset, int], min_count: int, max_k: int, stats: dict[str, Any]) -> dict[Itemset, int]:
    """k ≥ 3 단계. A-Priori와 PCY가 똑같다."""
    found: dict[Itemset, int] = {}
    prev, k = l2, 3
    while prev and k <= max_k:
        cands = generate_candidates(set(prev), k)
        stats[f"c{k}_candidates"] = len(cands)
        if not cands:
            break
        kept = _keep(groups, {i for c in cands for i in c})
        counts = _count(kept, lambda members: filter(cands.__contains__, _combos(members, k)))
        prev = {c: n for c, n in counts.items() if n >= min_count}
        stats[f"l{k}_frequent"] = len(prev)
        found.update(prev)
        k += 1
    return found


def _finish(groups: Groups, c1: Counter[int], l1: list[int], c2: Counter[Itemset], min_count: int, max_k: int, stats: dict[str, Any], t0: float) -> tuple[dict[Itemset, int], dict[str, Any]]:
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    frequent: dict[Itemset, int] = {(i,): c1[i] for i in l1}
    frequent.update(l2)
    stats["l2_frequent_pairs"] = len(l2)
    frequent.update(_extend(groups, l2, min_count, max_k, stats))
    stats["seconds"] = round(time.perf_counter() - t0, 4)
    return frequent, stats


def apriori(baskets: Sequence[Itemset], min_count: int, max_k: int = 2) -> tuple[dict[Itemset, int], dict[str, Any]]:
    t0 = time.perf_counter()
    groups = group(baskets)
    c1 = _count(groups, chain.from_iterable)
    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    t1 = time.perf_counter()
    c2 = _count(_keep(groups, set(l1)), _combos)  # 빈발 항목끼리의 쌍은 모두 후보라서 따로 확인할 필요가 없다
    stats: dict[str, Any] = {
        "algorithm": "A-Priori",
        "items": len(c1),
        "l1_frequent_items": len(l1),
        "c2_candidates": len(l1) * (len(l1) - 1) // 2,
        "observed_pairs": len(c2),  # 후보 가운데 한 번이라도 나타난 쌍
        "pass1_seconds": round(t1 - t0, 4),
        "pass2_seconds": round(time.perf_counter() - t1, 4),
    }
    return _finish(groups, c1, l1, c2, min_count, max_k, stats, t0)


def pcy(baskets: Sequence[Itemset], min_count: int, max_k: int = 2, n_buckets: int = 4_099) -> tuple[dict[Itemset, int], dict[str, Any]]:
    t0 = time.perf_counter()
    groups = group(baskets)
    # [1회차] 항목 세기 + 모든 쌍을 버킷에 세기
    c1 = _count(groups, chain.from_iterable)
    counts = count_buckets(groups, max(c1, default=-1) + 1, n_buckets)
    l1 = sorted(i for i, c in c1.items() if c >= min_count)

    # [사이] 버킷 수를 버킷당 1비트로 줄인다.
    bitmap = bytearray((n_buckets + 7) // 8)
    frequent_buckets = 0
    for h, c in enumerate(counts):
        if c >= min_count:
            bitmap[h >> 3] |= 1 << (h & 7)
            frequent_buckets += 1
    del counts
    # 두 항목이 모두 빈발이고, 쌍의 버킷도 빈발인 쌍만 후보로 남긴다.
    candidates = set()
    for a, b in combinations(l1, 2):
        h = bucket_of(a, b, n_buckets)
        if bitmap[h >> 3] >> (h & 7) & 1:
            candidates.add((a, b))
    t1 = time.perf_counter()

    # [2회차] 후보만 센다.
    c2 = _count(_keep(groups, set(l1)), lambda members: filter(candidates.__contains__, _combos(members)))
    stats: dict[str, Any] = {
        "algorithm": "PCY",
        "items": len(c1),
        "l1_frequent_items": len(l1),
        "n_buckets": n_buckets,
        "frequent_buckets": frequent_buckets,
        "c2_candidates": len(candidates),
        "pass1_seconds": round(t1 - t0, 4),
        "pass2_seconds": round(time.perf_counter() - t1, 4),
    }
    return _finish(groups, c1, l1, c2, min_count, max_k, stats, t0)


def encode_baskets(baskets: Iterable[Iterable[str]]) -> tuple[list[str], list[Itemset]]:
    """항목 이름을 정수로 바꾼다. (번호 → 이름 목록, 정렬된 정수 튜플 목록)"""
    baskets = list(baskets)
    vocab = sorted(set(chain.from_iterable(baskets)))
    index = {name: k for k, name in enumerate(vocab)}
    return vocab, [tuple(sorted({index[i] for i in b})) for b in baskets]


def count_itemsets(baskets: Sequence[Itemset], itemsets: Iterable[Itemset]) -> Counter[Itemset]:
    """정해진 항목집합이 몇 번 나오는지만 센다."""
    by_size: dict[int, set[Itemset]] = {}
    for s in itemsets:
        by_size.setdefault(len(s), set()).add(s)
    kept = _keep(group(baskets), {i for members in by_size.values() for s in members for i in s})
    counts: Counter[Itemset] = Counter()
    for k, wanted in by_size.items():
        counts.update(_count(kept, lambda members: filter(wanted.__contains__, _combos(members, k))))
    return counts


# ───────────── 메모리 어림 (교재 §6.3.1의 셈법) ─────────────
def pass2_bytes(algorithm: str, possible: int, counted: int, n_buckets: int = 0) -> int:
    """2회차에 필요한 표의 크기.

    A-Priori: 삼각 행렬(가능한 쌍마다 4바이트)과 (i, j, 개수) 12바이트 표 가운데 작은 쪽.
    PCY:      비트맵(버킷당 1비트) + 후보마다 12바이트. 후보가 띄엄띄엄 남아 삼각 행렬을 쓸 수 없다.
    """
    if algorithm == "A-Priori":
        return min(4 * possible, 12 * counted)
    return (n_buckets + 7) // 8 + 12 * counted
