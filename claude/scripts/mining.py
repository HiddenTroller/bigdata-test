"""A-Priori와 PCY 구현 (교재 Mining of Massive Datasets §6.2, §6.3.1).

fire_apriori.py · fire_pcy.py · fire_pipeline.py · 규칙 채굴 · 벤치마크가 모두 이 구현을 쓴다.
baskets는 '정렬된 정수 튜플'의 목록이다.
"""

from __future__ import annotations

import time
from array import array
from collections import Counter
from itertools import combinations
from typing import Any, Iterable, Sequence

Itemset = tuple[int, ...]


def pair_hash(a: int, b: int, n_buckets: int) -> int:
    return (a * 10007 + b) % n_buckets


def _count_pairs(baskets: Sequence[Itemset], l1: set[int], cand2: set[Itemset]) -> Counter[Itemset]:
    counts: Counter[Itemset] = Counter()
    for b in baskets:
        fb = [i for i in b if i in l1]
        for p in combinations(fb, 2):
            if p in cand2:
                counts[p] += 1
    return counts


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


def _extend(
    baskets: Sequence[Itemset], l2: dict[Itemset, int], min_count: int, max_k: int, stats: dict[str, Any]
) -> dict[Itemset, int]:
    """k ≥ 3 단계. A-Priori와 PCY가 똑같다."""
    found: dict[Itemset, int] = {}
    prev, k = l2, 3
    while prev and k <= max_k:
        cands = generate_candidates(set(prev), k)
        stats[f"c{k}_candidates"] = len(cands)
        if not cands:
            break
        union = {i for c in cands for i in c}
        counts: Counter[Itemset] = Counter()
        for b in baskets:
            fb = [i for i in b if i in union]
            for c in combinations(fb, k):
                if c in cands:
                    counts[c] += 1
        prev = {c: n for c, n in counts.items() if n >= min_count}
        stats[f"l{k}_frequent"] = len(prev)
        found.update(prev)
        k += 1
    return found


def apriori(baskets: Sequence[Itemset], min_count: int, max_k: int = 2) -> tuple[dict[Itemset, int], dict[str, Any]]:
    t0 = time.perf_counter()
    c1: Counter[int] = Counter()
    for b in baskets:
        c1.update(b)
    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    cand2 = set(combinations(l1, 2))
    c2 = _count_pairs(baskets, set(l1), cand2)
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    stats: dict[str, Any] = {
        "algorithm": "A-Priori",
        "items": len(c1),
        "l1_frequent_items": len(l1),
        "c2_candidates": len(cand2),
        "observed_pairs": len(c2),  # 후보 중 한 번이라도 나타난 쌍
        "l2_frequent_pairs": len(l2),
    }
    frequent: dict[Itemset, int] = {(i,): c1[i] for i in l1}
    frequent.update(l2)
    frequent.update(_extend(baskets, l2, min_count, max_k, stats))
    stats["seconds"] = round(time.perf_counter() - t0, 3)
    return frequent, stats


def pcy(
    baskets: Sequence[Itemset], min_count: int, max_k: int = 2, n_buckets: int = 32_771
) -> tuple[dict[Itemset, int], dict[str, Any]]:
    t0 = time.perf_counter()
    # [1회차] 항목을 세면서 모든 쌍을 해시 버킷에도 센다.
    c1: Counter[int] = Counter()
    buckets = array("I", bytes(4 * n_buckets))
    for b in baskets:
        c1.update(b)
        for x, y in combinations(b, 2):
            buckets[(x * 10007 + y) % n_buckets] += 1
    l1 = sorted(i for i, c in c1.items() if c >= min_count)

    # [사이] 버킷 수를 버킷당 1비트로 줄인다.
    bitmap = bytearray((n_buckets + 7) // 8)
    frequent_buckets = 0
    for h, c in enumerate(buckets):
        if c >= min_count:
            bitmap[h >> 3] |= 1 << (h & 7)
            frequent_buckets += 1
    del buckets

    # [2회차] 두 항목이 모두 빈발이고, 쌍의 버킷도 빈발인 쌍만 센다.
    cand2 = set()
    for x, y in combinations(l1, 2):
        h = pair_hash(x, y, n_buckets)
        if bitmap[h >> 3] >> (h & 7) & 1:
            cand2.add((x, y))
    c2 = _count_pairs(baskets, set(l1), cand2)
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    stats: dict[str, Any] = {
        "algorithm": "PCY",
        "items": len(c1),
        "l1_frequent_items": len(l1),
        "n_buckets": n_buckets,
        "frequent_buckets": frequent_buckets,
        "c2_candidates": len(cand2),
        "l2_frequent_pairs": len(l2),
    }
    frequent: dict[Itemset, int] = {(i,): c1[i] for i in l1}
    frequent.update(l2)
    frequent.update(_extend(baskets, l2, min_count, max_k, stats))
    stats["seconds"] = round(time.perf_counter() - t0, 3)
    return frequent, stats


def encode_baskets(baskets: Iterable[Iterable[str]]) -> tuple[list[str], list[Itemset]]:
    """항목 이름을 정수로 바꾼다. (번호 → 이름 목록, 정렬된 정수 튜플 목록)"""
    baskets = [frozenset(b) for b in baskets]
    vocab = sorted({i for b in baskets for i in b})
    index = {name: k for k, name in enumerate(vocab)}
    return vocab, [tuple(sorted(index[i] for i in b)) for b in baskets]


def count_itemsets(baskets: Sequence[Itemset], itemsets: Iterable[Itemset]) -> Counter[Itemset]:
    by_size: dict[int, set[Itemset]] = {}
    for s in itemsets:
        by_size.setdefault(len(s), set()).add(s)
    relevant = {i for group in by_size.values() for s in group for i in s}
    counts: Counter[Itemset] = Counter()
    for b in baskets:
        fb = [i for i in b if i in relevant]
        for k, group in by_size.items():
            for c in combinations(fb, k):
                if c in group:
                    counts[c] += 1
    return counts
