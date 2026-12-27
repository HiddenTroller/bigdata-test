"""L2 규제 로지스틱 회귀. 표준 라이브러리만 쓴다.

특징은 모두 '있다/없다'이고, 특징이 같은 화재는 한 묶음으로 합쳐 (건수, 피해 건수)로 계산한다.
최소화하는 값 = ½·Σw² + C·Σ로그손실 (scikit-learn의 LogisticRegression과 같은 식. 절편은 규제하지 않는다)
푸는 방법   = 뉴턴법. 매번 필요한 방향을 켤레기울기법으로 구한다 (Newton-CG).
              특징끼리 많이 겹쳐서(주거 ⊃ 단독주택) 그냥 풀면 느리므로, 모든 화재의 확률이 평균과 같다고 본
              이계도함수 행렬의 촐레스키 분해로 먼저 보정한다. 특징 쌍의 겹침은 비트셋으로 한꺼번에 센다.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Hashable, Iterable, Sequence

Features = tuple[int, ...]


def group(rows: Iterable[Features], labels: Iterable[bool]) -> tuple[list[Features], list[int], list[int]]:
    """특징이 같은 화재를 묶는다: (특징 목록, 건수, 피해 건수)."""
    total: Counter[Features] = Counter()
    hits: Counter[Features] = Counter()
    for r, y in zip(rows, labels):
        total[r] += 1
        if y:
            hits[r] += 1
    keys = list(total)
    return keys, [total[k] for k in keys], [hits[k] for k in keys]


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return math.sumprod(a, b) if hasattr(math, "sumprod") else sum(map(float.__mul__, a, b))


class _Preconditioner:
    """평균 확률에서의 이계도함수 행렬 M = I + C·p(1−p)·XᵀNX (절편은 규제 없음)의 촐레스키 분해."""

    def __init__(self, rows: list[list[int]], n: list[int], c: float, rate: float) -> None:
        size = len(n) // 8 + 1

        def bitset(members: Iterable[int]) -> int:
            raw = bytearray(size)
            for i in members:
                raw[i >> 3] |= 1 << (i & 7)
            return int.from_bytes(raw, "little")

        columns = [bitset(r) for r in rows] + [bitset(range(len(n)))]
        # 묶음의 건수를 이진수 자리로 나눠서, 비트 수를 세는 것만으로 '건수의 합'을 구한다.
        planes = [(1 << b, bitset(i for i, v in enumerate(n) if v >> b & 1)) for b in range(max(n).bit_length())]
        split = [[col & mask for col in columns] for _, mask in planes]
        weight = c * rate * (1 - rate)
        lower: list[list[float]] = []
        for i in range(len(columns)):
            line: list[float] = []
            for j in range(i + 1):
                shared = sum(w * (cols[i] & cols[j]).bit_count() for (w, _), cols in zip(planes, split))
                a = weight * shared + (1.0 if i == j and i < len(rows) else 0.0)
                a -= _dot(line, lower[j][:j] if j < i else line)
                line.append(math.sqrt(a) if i == j else a / lower[j][j])
            lower.append(line)
        self.lower = [line[:-1] for line in lower]
        self.diagonal = [line[-1] for line in lower]
        d = len(lower)
        self.upper = [[lower[k][i] for k in range(i + 1, d)] for i in range(d)]

    def solve(self, r: list[float]) -> list[float]:
        y: list[float] = []
        for line, d, v in zip(self.lower, self.diagonal, r):
            y.append((v - _dot(line, y)) / d)
        x: list[float] = []  # 뒤에서부터 구해 거꾸로 쌓는다
        for i in range(len(y) - 1, -1, -1):
            x.append((y[i] - _dot(self.upper[i], x[::-1])) / self.diagonal[i])
        return x[::-1]


class Problem:
    def __init__(self, features: list[Features], n: list[int], hits: list[int], n_features: int, c: float) -> None:
        self.features, self.n, self.hits, self.c = features, n, hits, c
        self.total = sum(n)
        rows: list[list[int]] = [[] for _ in range(n_features)]
        for i, fs in enumerate(features):
            for f in fs:
                rows[f].append(i)
        self.rows = rows
        self.rate = sum(hits) / self.total
        self.preconditioner = _Preconditioner(rows, n, c, self.rate)

    def start(self) -> list[float]:
        """특징을 하나도 쓰지 않은 모형 (평균 비율)."""
        return [0.0] * len(self.rows) + [math.log(self.rate / (1 - self.rate))]

    def _forward(self, w: Sequence[float]) -> list[float]:
        b, get = w[-1], w.__getitem__
        return [b + sum(map(get, fs)) for fs in self.features]

    def _back(self, w: Sequence[float], values: list[float]) -> list[float]:
        """특징마다 규제 항 + C·Σ(그 특징이 있는 묶음의 값). 마지막 칸은 절편."""
        get, c = values.__getitem__, self.c
        out = [wj + c * sum(map(get, r)) for wj, r in zip(w, self.rows)]
        out.append(c * math.fsum(values))
        return out

    def loss(self, w: Sequence[float]) -> tuple[float, list[float]]:
        """(최소화할 값, 묶음마다의 확률)."""
        exp, log1p = math.exp, math.log1p
        total, probs = 0.0, []
        for z, n, k in zip(self._forward(w), self.n, self.hits):
            if z >= 0:
                e = exp(-z)
                total += n * (z + log1p(e)) - k * z
                probs.append(1 / (1 + e))
            else:
                e = exp(z)
                total += n * log1p(e) - k * z
                probs.append(e / (1 + e))
        return 0.5 * _dot(w[:-1], w[:-1]) + self.c * total, probs

    def gradient(self, w: Sequence[float], probs: list[float]) -> list[float]:
        return self._back(w, [n * p - k for n, p, k in zip(self.n, probs, self.hits)])

    def curvature(self, probs: list[float]) -> list[float]:
        """묶음마다의 이계도함수."""
        return [n * p * (1 - p) for n, p in zip(self.n, probs)]

    def multiply(self, v: list[float], d: Sequence[float]) -> list[float]:
        """이계도함수 행렬 × d. 행렬을 만들지 않는다."""
        return self._back(d, list(map(float.__mul__, v, self._forward(d))))


def fit(problem: Problem, start: Sequence[float] | None = None, *, tol: float = 1e-7, max_iter: int = 60) -> tuple[list[float], dict[str, float]]:
    """(가중치, 절편이 마지막). 기울기의 가장 큰 성분을 C × 화재 수로 나눈 값이 tol보다 작아지면 멈춘다."""
    w = list(start) if start else problem.start()
    limit = tol * problem.c * problem.total
    value, probs = problem.loss(w)
    g = problem.gradient(w, probs)
    products = 0
    for step in range(max_iter):
        size = max(map(abs, g))
        if size <= limit:
            break
        v = problem.curvature(probs)
        # H·d = −g 를 켤레기울기법으로 푼다. 답에 가까워질수록 더 정확하게 푼다.
        d = [0.0] * len(w)
        r = [-x for x in g]
        z = problem.preconditioner.solve(r)
        p, rz = z, _dot(r, z)
        stop = min(0.1, math.sqrt(size / (problem.c * problem.total))) ** 2 * rz
        for _ in range(len(w)):
            hp = problem.multiply(v, p)
            products += 1
            alpha = rz / _dot(p, hp)
            d = [a + alpha * b for a, b in zip(d, p)]
            r = [a - alpha * b for a, b in zip(r, hp)]
            z = problem.preconditioner.solve(r)
            fresh = _dot(r, z)
            if fresh <= stop:
                break
            beta, rz = fresh / rz, fresh
            p = [a + beta * b for a, b in zip(z, p)]
        slope, rate = _dot(g, d), 1.0
        while True:
            candidate = [a + rate * b for a, b in zip(w, d)]
            new_value, new_probs = problem.loss(candidate)
            if new_value <= value + 1e-4 * rate * slope or rate < 1e-8:
                break
            rate /= 2
        w, value, probs = candidate, new_value, new_probs
        g = problem.gradient(w, probs)
    return w, {"iterations": step, "products": products, "objective": value, "max_gradient": max(map(abs, g)) / (problem.c * problem.total)}


def solve(matrix: Sequence[Sequence[float]], right: Sequence[float]) -> list[float]:
    """작은 연립방정식 (가우스 소거법)."""
    n, rows = len(right), [[*r, v] for r, v in zip(matrix, right)]
    for i in range(n):
        top = max(range(i, n), key=lambda r: abs(rows[r][i]))
        rows[i], rows[top] = rows[top], rows[i]
        for r in range(n):
            if r != i:
                k = rows[r][i] / rows[i][i]
                rows[r] = [x - k * y for x, y in zip(rows[r], rows[i])]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def recalibrate(groups: Iterable[tuple[Sequence[float], float, float]]) -> list[float]:
    """예측을 실제 비율에 맞추는 몇 개의 수 w: 로그 오즈 = w·x. groups는 (x, 건수, 피해 건수)이고 규제는 두지 않는다."""
    data = [(tuple(x), n, k) for x, n, k in groups]
    size = len(data[0][0])
    w = [0.0] * size
    for _ in range(50):
        gradient, curve = [0.0] * size, [[0.0] * size for _ in range(size)]
        for x, n, k in data:
            q = 1 / (1 + math.exp(-sum(a * b for a, b in zip(w, x))))
            e, v = k - n * q, n * q * (1 - q)
            for i in range(size):
                gradient[i] += e * x[i]
                for j in range(size):
                    curve[i][j] += v * x[i] * x[j]
        step = solve(curve, gradient)
        w = [a + b for a, b in zip(w, step)]
        if max(map(abs, step)) < 1e-10:
            break
    return w


def predict(w: Sequence[float], features: Iterable[int]) -> float:
    z = w[-1] + sum(map(w.__getitem__, features))
    return 1 / (1 + math.exp(-z)) if z >= 0 else 1 - 1 / (1 + math.exp(z))


def train(rows: Sequence[Features], labels: Sequence[Hashable], n_features: int, c: float, start: list[float] | None = None) -> tuple[list[float], dict[str, float]]:
    features, n, hits = group(rows, labels)  # type: ignore[arg-type]
    return fit(Problem(features, n, hits, n_features, c), start)
