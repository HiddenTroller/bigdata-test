"""비교용 결정 트리 (CART, 지니 불순도, 교재 12장). 지도 점수에는 쓰지 않는다.

항목이 '있다/없다'로 나누는 이진 분할만 쓴다. 행 집합을 파이썬 정수 비트셋으로 나타내서 15만 건을 몇 초 안에 배운다.
깊이는 validate_scores.py가 2020-2023년 안에서 연도별 교차검증으로 고른다.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

MIN_LEAF = 300  # 잎 하나의 비율을 믿을 수 있도록 남기는 최소 화재 수


class Node:
    __slots__ = ("feature", "yes", "no", "n", "pos")

    def __init__(self, n: int, pos: int) -> None:
        self.feature: str | None = None
        self.yes: Node | None = None
        self.no: Node | None = None
        self.n, self.pos = n, pos

    @property
    def rate(self) -> float:
        return self.pos / self.n if self.n else 0.0


def _gini(pos: int, n: int) -> float:
    p = pos / n
    return 2.0 * p * (1.0 - p)


def _encode(baskets: Sequence[Collection[str]], labels: Sequence[bool]) -> tuple[dict[str, int], int, int]:
    size = len(baskets) // 8 + 1
    columns: dict[str, bytearray] = {}
    hits = bytearray(size)
    for row, (basket, y) in enumerate(zip(baskets, labels)):
        byte, bit = row >> 3, 1 << (row & 7)
        for item in basket:
            columns.setdefault(item, bytearray(size))[byte] |= bit
        if y:
            hits[byte] |= bit
    return {k: int.from_bytes(columns[k], "little") for k in sorted(columns)}, int.from_bytes(hits, "little"), (1 << len(baskets)) - 1


def _grow(columns: dict[str, int], hits: int, rows: int, depth: int, max_depth: int) -> Node:
    n, pos = rows.bit_count(), (rows & hits).bit_count()
    node = Node(n, pos)
    if depth >= max_depth or pos in (0, n):
        return node
    parent = _gini(pos, n)
    best_gain, best = 1e-7, None
    for item, bits in columns.items():
        yes = rows & bits
        a = yes.bit_count()
        b = n - a
        if a < MIN_LEAF or b < MIN_LEAF:
            continue
        pa = (yes & hits).bit_count()
        gain = parent - (a * _gini(pa, a) + b * _gini(pos - pa, b)) / n
        if gain > best_gain:
            best_gain, best = gain, (item, yes, rows & ~bits)
    if best:
        node.feature = best[0]
        node.yes = _grow(columns, hits, best[1], depth + 1, max_depth)
        node.no = _grow(columns, hits, best[2], depth + 1, max_depth)
    return node


def train(baskets: Sequence[Collection[str]], labels: Sequence[bool], max_depth: int) -> Node:
    columns, hits, rows = _encode(baskets, labels)
    return _grow(columns, hits, rows, 0, max_depth)


def rates_by_depth(node: Node, basket: Collection[str]) -> list[float]:
    """뿌리에서 잎까지 지나는 마디의 피해 비율.

    탐욕적으로 키운 트리를 깊이 d에서 자르면 곧 깊이 d 트리다. 그래서 d번째 값(잎에 먼저 닿으면 마지막 값)이 깊이 d 트리의 예측이다.
    """
    path = [node.rate]
    while node.feature is not None:
        node = node.yes if node.feature in basket else node.no  # type: ignore[assignment]
        path.append(node.rate)
    return path


def predict(node: Node, basket: Collection[str]) -> float:
    return rates_by_depth(node, basket)[-1]


def n_leaves(node: Node) -> int:
    return 1 if node.feature is None else n_leaves(node.yes) + n_leaves(node.no)  # type: ignore[arg-type]
