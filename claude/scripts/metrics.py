"""평가 지표. 점수가 같은 화재는 한 묶음으로 다뤄서, 자료가 놓인 순서에 따라 값이 달라지지 않게 한다."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Hashable, Sequence
from typing import Any

Group = tuple[float, float, float]  # (점수, 피해 수, 비피해 수). 점수 내림차순


def groups(scores: Sequence[float], labels: Sequence[bool], weights: Sequence[float] | None = None) -> list[Group]:
    """weights를 주면 건수 대신 무게를 센다."""
    pos: Counter[float] = Counter()
    neg: Counter[float] = Counter()
    if weights is None:
        for (s, y), n in Counter(zip(scores, labels)).items():
            (pos if y else neg)[s] += n
    else:
        for s, y, w in zip(scores, labels, weights, strict=True):
            (pos if y else neg)[s] += w
    return [(s, pos[s], neg[s]) for s in sorted(pos.keys() | neg.keys(), reverse=True)]


def roc_auc(gs: Sequence[Group]) -> float:
    n_pos, n_neg = sum(g[1] for g in gs), sum(g[2] for g in gs)
    wins, seen = 0.0, 0
    for _, p, q in gs:
        wins += p * (n_neg - seen - q) + 0.5 * p * q
        seen += q
    return wins / (n_pos * n_neg)


def within_auc(scores: Sequence[float], labels: Sequence[bool], places: Sequence[Hashable]) -> float:
    """같은 곳(시도)의 화재끼리만 짝지은 AUC. 곳마다의 차이를 맞힌 몫을 뺀 값이다."""
    members: dict[Hashable, list[int]] = {}
    for i, p in enumerate(places):
        members.setdefault(p, []).append(i)
    won = pairs = 0.0
    for idx in members.values():
        gs = groups([scores[i] for i in idx], [labels[i] for i in idx])
        weight = sum(g[1] for g in gs) * sum(g[2] for g in gs)
        if weight:
            won += roc_auc(gs) * weight
            pairs += weight
    return won / pairs


def pr_auc(gs: Sequence[Group]) -> float:
    n_pos = sum(g[1] for g in gs)
    tp = seen = 0
    area = 0.0
    for _, p, q in gs:
        tp += p
        seen += p + q
        area += (p / n_pos) * (tp / seen)
    return area


def top_rate(gs: Sequence[Group], share: float = 0.10) -> float:
    """점수 상위 share 화재 중 실제 피해 비율. 경계에 걸친 동점 묶음은 필요한 만큼만 비례로 센다."""
    want = share * sum(g[1] + g[2] for g in gs)
    taken = hits = 0.0
    for _, p, q in gs:
        use = min(p + q, want - taken)
        hits += p * use / (p + q)
        taken += use
        if taken >= want:
            break
    return hits / want


def rank_summary(scores: Sequence[float], labels: Sequence[bool]) -> dict[str, Any]:
    gs = groups(scores, labels)
    base = sum(labels) / len(labels)
    top = top_rate(gs)
    return {
        "auc": round(roc_auc(gs), 4),
        "pr_auc": round(pr_auc(gs), 4),
        "top10_rate": round(top, 4),
        "top10_vs_base": round(top / base, 2),
        "distinct_scores": len(gs),
    }


def population_rank(cases: Sequence[tuple[float, float]], population: Sequence[tuple[float, float]], clusters: Sequence[Hashable], shares: Sequence[float] = (0.01, 0.05, 0.10, 0.20)) -> dict[str, Any]:
    """전국 건물 속에서 피해가 난 건물의 순위. cases는 (점수, 무게), population은 (점수, 건물 수)의 목록이다.

    AUC = 피해가 난 건물의 점수가 아무 건물의 점수보다 높을 확률(같으면 절반). 구간은 같은 시군구의 화재끼리 닮은 만큼 넓힌다.
    capture = 점수 상위 몇 %의 건물 안에서 피해의 몇 %가 났나.
    """
    weight: dict[float, float] = {}
    for s, w in population:
        weight[s] = weight.get(s, 0.0) + w
    total, below, place = math.fsum(weight.values()), 0.0, {}
    for s in sorted(weight):
        place[s] = (below, below + weight[s])
        below += weight[s]
    levels = sorted(weight)
    spots = []
    for s, w in cases:
        if s not in place:  # 건물 분포에 없는 점수
            k = bisect_left(levels, s)
            edge = place[levels[k]][0] if k < len(levels) else total
            place[s] = (edge, edge)
        spots.append((*place[s], w))
    mass = math.fsum(w for _, _, w in spots)
    auc = math.fsum((lo + hi) / 2 / total * w for lo, hi, w in spots) / mass
    sums: dict[Hashable, float] = {}
    for c, (lo, hi, w) in zip(clusters, spots):
        sums[c] = sums.get(c, 0.0) + w * ((lo + hi) / 2 / total - auc)
    half = 1.96 * math.sqrt(len(sums) / (len(sums) - 1) * math.fsum(v * v for v in sums.values())) / mass
    capture = {}
    for share in shares:
        edge = total * (1 - share)
        capture[f"{share:.0%}"] = round(math.fsum(w * (1.0 if lo >= edge else 0.0 if hi <= edge else (hi - edge) / (hi - lo)) for lo, hi, w in spots) / mass, 4)
    return {"auc": round(auc, 4), "ci95": [round(auc - half, 4), round(auc + half, 4)], "capture": capture}


def pull_strength(pairs: Sequence[tuple[float, float]], base: Sequence[float], rate: bool = False, grid: Sequence[float] = tuple(10 ** (k / 4) for k in range(-12, 17))) -> float:
    """작은 묶음의 비율을 base로 얼마나 당길까. (건수, 분모)들이 base에서 흩어진 정도를 가장 잘 설명하는 가상의 분모를 고른다.

    비율(rate=False)은 베타-이항, 분모에 견준 건수(rate=True)는 감마-포아송의 가능도를 쓴다 (경험적 베이즈).
    """
    g = math.lgamma

    def fit(k: float) -> float:
        out = 0.0
        for (x, n), b in zip(pairs, base):
            if n <= 0 or not 0 < b or (not rate and b >= 1):
                continue
            a = k * b  # 가상의 건수
            if rate:
                out += g(x + a) - g(a) + a * math.log(k / (k + n)) + x * math.log(n / (k + n))
            else:
                c = k - a
                out += g(x + a) - g(a) + g(n - x + c) - g(c) - g(n + k) + g(k)
        return out

    return round(max(grid, key=fit), 4)


def probability_summary(probs: Sequence[float], labels: Sequence[bool], bins: int = 10) -> dict[str, Any]:
    """예측 확률이 실제 비율과 맞는지. Brier = 평균 제곱 오차이므로 RMSE는 그 제곱근이다."""
    n = len(labels)
    base = sum(labels) / n
    brier = math.fsum((p - y) ** 2 for p, y in zip(probs, labels)) / n
    reference = base * (1 - base)  # 모든 화재에 평균 비율을 적어 낸 경우
    order = sorted(range(n), key=probs.__getitem__)
    curve, gap = [], 0.0
    for b in range(bins):
        part = order[b * n // bins : (b + 1) * n // bins]
        predicted = math.fsum(probs[i] for i in part) / len(part)
        observed = sum(labels[i] for i in part) / len(part)
        curve.append({"predicted": round(predicted, 4), "observed": round(observed, 4), "n": len(part)})
        gap += len(part) / n * abs(predicted - observed)
    return {
        "brier": round(brier, 5),
        "brier_skill": round(1 - brier / reference, 4),
        "rmse": round(math.sqrt(brier), 4),
        "mae": round(math.fsum(abs(p - y) for p, y in zip(probs, labels)) / n, 4),
        "calibration_error": round(gap, 4),
        "mean_predicted": round(math.fsum(probs) / n, 4),
        "observed": round(base, 4),
        "curve": curve,
    }


def weighted_summary(probs: Sequence[float], labels: Sequence[bool], weights: Sequence[float], bins: int = 10) -> dict[str, float]:
    """무게가 있는 화재의 예측 확률이 실제 비율과 맞는지. calibration_error는 무게를 똑같이 나눈 열 묶음에서 예측과 실제가 벌어진 정도의 평균이다."""
    same: dict[float, list[float]] = {}  # 예측이 같은 화재는 한 덩어리로 다뤄서, 묶음의 경계에 걸리면 피해의 비율을 지키며 나눈다
    for p, y, w in zip(probs, labels, weights, strict=True):
        cell = same.setdefault(p, [0.0, 0.0])
        cell[0] += w
        cell[1] += w * y
    whole = math.fsum(w for w, _ in same.values())
    total, k, room = [[0.0, 0.0] for _ in range(bins)], 0, whole / bins
    for p in sorted(same):
        weight, hits = same[p]
        left = weight
        while left > 0:
            part = min(left, room) if k < bins - 1 else left
            total[k][0] += part * p
            total[k][1] += hits * part / weight
            left, room = left - part, room - part
            if room <= 0 and k < bins - 1:
                k, room = k + 1, whole / bins
    return {
        "brier": round(math.fsum(w * (p - y) ** 2 for p, y, w in zip(probs, labels, weights)) / whole, 5),
        "calibration_error": round(math.fsum(abs(p - y) for p, y in total) / whole, 4),
        "mean_predicted": round(math.fsum(p for p, _ in total) / whole, 4),
        "observed": round(math.fsum(y for _, y in total) / whole, 4),
    }


def midranks(values: Sequence[float]) -> list[float]:
    ordered = sorted(values)
    where = {v: (bisect_left(ordered, v) + bisect_right(ordered, v)) / 2 for v in set(values)}
    return [where[v] for v in values]


def spearman(a: Sequence[float], b: Sequence[float]) -> float:
    ra, rb = midranks(a), midranks(b)
    m = len(a) / 2
    num = math.fsum((x - m) * (y - m) for x, y in zip(ra, rb))
    return num / math.sqrt(math.fsum((x - m) ** 2 for x in ra) * math.fsum((y - m) ** 2 for y in rb))


def wilson(hits: float, n: float, z: float = 1.96) -> tuple[float, float]:
    """비율의 95% 구간."""
    p, d = hits / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return mid - half, mid + half


def shared_wilson(flags: Sequence[bool], weights: Sequence[float]) -> tuple[float, float]:
    """화재를 구역마다의 확률(weights)만큼 나눠 센 비율의 95% 구간.

    화재 수가 적어 생기는 흔들림에, 어느 화재가 정말 이 구역의 것인지 모르는 데서 오는 흔들림을 더한다. 화재 i가 이 구역의 것일 확률이 w이면
    비율의 분산이 w(1 - w)(y - 비율)² / n² 만큼 늘어난다. 분산이 늘어난 만큼 화재 수를 줄여서 윌슨 구간을 구한다. 모두 확실하면 보통의 윌슨 구간이다.
    분산을 견줄 때의 비율에는 반 건을 더한다. 그러지 않으면 피해가 한 건도 안 되는 구역에서 앞의 흔들림을 너무 작게 보아 구간이 지나치게 넓어진다.
    """
    n = math.fsum(weights)
    hits = math.fsum(w for y, w in zip(flags, weights) if y)
    p = (hits + 0.5) / (n + 1)
    own = p * (1 - p) / n
    shared = math.fsum(w * (1 - w) * (y - p) ** 2 for y, w in zip(flags, weights)) / (n * n)
    size = n * own / (own + shared)
    return wilson(hits / n * size, size)


def _placements(scores: Sequence[float], labels: Sequence[bool]) -> tuple[float, list[float]]:
    """(AUC, 화재마다의 자리값). 피해 화재는 '이보다 점수가 낮은 비피해 화재의 비율', 비피해 화재는 '이보다 높은 피해 화재의 비율'."""
    pos = sorted(s for s, y in zip(scores, labels) if y)
    neg = sorted(s for s, y in zip(scores, labels) if not y)
    m, n = len(pos), len(neg)
    memo = {s: ((bisect_left(neg, s) + bisect_right(neg, s)) / 2 / n, 1 - (bisect_left(pos, s) + bisect_right(pos, s)) / 2 / m) for s in set(scores)}
    values = [memo[s][0 if y else 1] for s, y in zip(scores, labels)]
    return math.fsum(v for v, y in zip(values, labels) if y) / m, values


def auc_interval(scores: Sequence[float], labels: Sequence[bool], z: float = 1.96) -> tuple[float, float]:
    """AUC의 95% 구간 (DeLong)."""
    auc, places = _placements(scores, labels)
    spread = 0.0
    for side in (True, False):
        mine = [p for p, y in zip(places, labels) if y == side]
        spread += sum((p - auc) ** 2 for p in mine) / (len(mine) - 1) / len(mine)
    return auc - z * math.sqrt(spread), auc + z * math.sqrt(spread)


def _top_weights(scores: Sequence[float], share: float) -> list[float]:
    """점수 상위 share에 드는 정도(0~1). 경계의 동점 묶음은 필요한 만큼 나눠 갖는다."""
    want, taken, weight = share * len(scores), 0.0, {}
    for s, n in sorted(Counter(scores).items(), reverse=True):
        weight[s] = max(0.0, min(1.0, (want - taken) / n))
        taken += n
    return [weight[s] for s in scores]


def compare(a: Sequence[float], b: Sequence[float], labels: Sequence[bool], clusters: Sequence[Hashable] | None = None) -> dict[str, Any]:
    """a의 AUC와 (a − b) 차이의 95% 구간. 같은 화재에 매긴 두 점수라서 짝지어 비교한다.

    AUC는 DeLong(1988) 방법이고, clusters를 주면 같은 묶음(시군구)의 화재끼리 닮은 만큼 넓히는 Obuchowski(1997) 방법이다.
    상위 10% 적중률은 경계를 고정하고 같은 방식으로 분산을 구한다.
    """
    m = sum(labels)
    n = len(labels) - m
    units = clusters or range(len(labels))

    def interval(estimate: float, influence: Sequence[float]) -> dict[str, Any]:
        sums: dict[Hashable, float] = {}
        for u, v in zip(units, influence):
            sums[u] = sums.get(u, 0.0) + v
        k = len(sums)
        half = 1.96 * math.sqrt(k / (k - 1) * math.fsum(v * v for v in sums.values()))
        return {"value": round(estimate, 4), "ci95": [round(estimate - half, 4), round(estimate + half, 4)]}

    auc_a, va = _placements(a, labels)
    auc_b, vb = _placements(b, labels)
    part_a = [(v - auc_a) / (m if y else n) for v, y in zip(va, labels)]
    part_b = [(v - auc_b) / (m if y else n) for v, y in zip(vb, labels)]
    size = 0.10 * len(labels)
    gap = [(x - z) * y / size for x, z, y in zip(_top_weights(a, 0.10), _top_weights(b, 0.10), labels)]
    mean = math.fsum(gap) / len(gap)
    return {
        "auc": interval(auc_a, part_a),
        "auc_diff": interval(auc_a - auc_b, [x - z for x, z in zip(part_a, part_b)]),
        "top10_diff": interval(math.fsum(gap), [g - mean for g in gap]),
    }
