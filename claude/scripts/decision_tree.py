"""장바구니 품목으로 학습하는 작은 결정 트리 (CART, 지니 불순도, 교재 12장).

각 품목을 '있다/없다'로 나누는 이진 분할만 쓴다. 행 집합은 파이썬 정수 비트셋으로 표현해서
15만 건을 표준 라이브러리만으로 몇 초 안에 학습한다.

validate_scores.py(시간 분할 검증)가 쓴다. 지도용 인명피해 트리(data/casualty_tree.json)는 disaster-blueprint-docx 브랜치의
train_casualty_tree.py가 같은 함수로 학습했다.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

# 과적합을 막기 위해 얕게(깊이 4), 잎마다 최소 300건
DEFAULT_MAX_DEPTH = 4
DEFAULT_MIN_LEAF = 300

# 지도의 인명피해 트리: 깊이 6 + 연면적 품목 (tree_experiment.py 결과로 정함).
# 깊이 4는 주거 건물이 받을 수 있는 점수가 8가지뿐이라 연중 지도가 '주거 vs 비주거'로만 갈렸다.
CASUALTY_MAX_DEPTH = 6


def casualty_basket(record: dict[str, Any]) -> set[str]:
    """인명피해 트리가 보는 장바구니 = PCY 장바구니 + 연면적 구간(있으면)."""
    basket = set(record["basket"])
    if record.get("area_item"):
        basket.add(record["area_item"])
    return basket


def gini(pos: int, n: int) -> float:
    """두 부류(피해 있음/없음)의 지니 불순도 2p(1-p). 한쪽만 있으면 0, 반반이면 0.5."""
    if n == 0:
        return 0.0
    p = pos / n
    return 2.0 * p * (1.0 - p)


class Node:
    __slots__ = ("feature", "yes", "no", "n", "pos")

    def __init__(self, n: int, pos: int) -> None:
        self.feature: int | None = None  # 나누는 품목의 번호 (잎이면 None)
        self.yes: Node | None = None  # 품목이 있는 화재
        self.no: Node | None = None  # 품목이 없는 화재
        self.n = n  # 이 마디에 도착한 학습 화재 수
        self.pos = pos  # 그중 피해가 난 화재 수

    @property
    def rate(self) -> float:
        return self.pos / self.n if self.n else 0.0


def encode(baskets: Sequence[set[str]], labels: Sequence[bool]) -> tuple[list[str], list[int], int, int]:
    """장바구니 목록을 (품목 목록, 품목별 비트셋, 정답 비트셋, 전체 비트셋)으로 바꾼다.

    품목 k의 비트셋에서 i번째 비트가 1이면 i번째 화재 장바구니에 품목 k가 있다는 뜻이다.
    """
    vocab = sorted({item for b in baskets for item in b})
    index = {item: k for k, item in enumerate(vocab)}
    feature_bits = [0] * len(vocab)
    label_bits = 0
    for row_i, (basket, flag) in enumerate(zip(baskets, labels)):
        bit = 1 << row_i
        for item in basket:
            feature_bits[index[item]] |= bit
        if flag:
            label_bits |= bit
    all_bits = (1 << len(baskets)) - 1
    return vocab, feature_bits, label_bits, all_bits


def fit_tree(
    feature_bits: list[int],
    label_bits: int,
    all_bits: int,
    depth: int = 0,
    max_depth: int = DEFAULT_MAX_DEPTH,
    min_leaf: int = DEFAULT_MIN_LEAF,
) -> Node:
    """지니 불순도를 가장 많이 줄이는 품목으로 나누기를 반복한다 (탐욕적, 되돌리지 않음)."""
    n = all_bits.bit_count()
    pos = (all_bits & label_bits).bit_count()
    node = Node(n, pos)
    if depth >= max_depth or pos == 0 or pos == n:
        return node

    parent_impurity = gini(pos, n)
    best = (0.0, -1, 0, 0)
    for f, bits in enumerate(feature_bits):
        yes_bits = all_bits & bits
        n_yes = yes_bits.bit_count()
        n_no = n - n_yes
        if n_yes < min_leaf or n_no < min_leaf:
            continue
        pos_yes = (yes_bits & label_bits).bit_count()
        pos_no = pos - pos_yes
        child = (n_yes * gini(pos_yes, n_yes) + n_no * gini(pos_no, n_no)) / n
        gain = parent_impurity - child
        if gain > best[0]:
            best = (gain, f, yes_bits, all_bits & ~bits)
    if best[1] < 0 or best[0] <= 1e-7:
        return node

    node.feature = best[1]
    node.yes = fit_tree(feature_bits, label_bits, best[2], depth + 1, max_depth, min_leaf)
    node.no = fit_tree(feature_bits, label_bits, best[3], depth + 1, max_depth, min_leaf)
    return node


def predict(node: Node, basket: set[str] | Iterable[str], vocab: list[str]) -> float:
    """장바구니가 도착하는 잎의 피해 비율을 돌려준다."""
    basket = basket if isinstance(basket, set) else set(basket)
    while node.feature is not None:
        node = node.yes if vocab[node.feature] in basket else node.no  # type: ignore[assignment]
    return node.rate


def leaf_paths(node: Node, vocab: list[str], path: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], Node]]:
    """잎마다 (조건 목록, 잎)을 만든다. 조건은 '품목' 또는 'NOT 품목'."""
    if node.feature is None:
        return [(path, node)]
    item = vocab[node.feature]
    return leaf_paths(node.yes, vocab, path + (item,)) + leaf_paths(node.no, vocab, path + (f"NOT {item}",))  # type: ignore[arg-type]


def tree_size(node: Node) -> int:
    return 1 if node.feature is None else 1 + tree_size(node.yes) + tree_size(node.no)  # type: ignore[arg-type]


def to_dict(node: Node, vocab: list[str], base_rate: float) -> dict[str, Any]:
    """브라우저(app.js)에서 그대로 따라 내려갈 수 있는 중첩 JSON으로 바꾼다."""
    if node.feature is None:
        return {
            "n": node.n,
            "pos": node.pos,
            "rate": round(node.rate, 4),
            "lift": round(node.rate / base_rate, 2) if base_rate > 0 else None,
        }
    return {
        "item": vocab[node.feature],
        "n": node.n,
        "pos": node.pos,
        "yes": to_dict(node.yes, vocab, base_rate),  # type: ignore[arg-type]
        "no": to_dict(node.no, vocab, base_rate),  # type: ignore[arg-type]
    }
