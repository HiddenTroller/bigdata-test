"""Out-of-period checks on incidents. No observations from a later year in fitting."""
from collections import Counter, defaultdict
import random


def paired_top_interval(a, b, y, repeats=500):
    """Paired event bootstrap with score ties weighted proportionally at the cut."""
    arank = {v: i for i, v in enumerate(sorted(set(a), reverse=True))}
    brank = {v: i for i, v in enumerate(sorted(set(b), reverse=True))}
    triples = [(arank[x], brank[z], label) for x, z, label in zip(a, b, y)]
    size = len(y)
    rng = random.Random(20261225)

    def rate(pairs):
        left = size * .1
        hits = 0.
        for count, pos in pairs:
            if count and count >= left:
                hits += pos * left / count
                break
            hits += pos
            left -= count
        return hits / (.1 * size)

    def diff(rows):
        ac = [[0, 0] for _ in arank]
        bc = [[0, 0] for _ in brank]
        for i, j, label in rows:
            ac[i][0] += 1
            bc[j][0] += 1
            ac[i][1] += label
            bc[j][1] += label
        return rate(ac) - rate(bc)

    samples = sorted(diff(rng.choices(triples, k=size)) for _ in range(repeats))
    return {"difference": round(diff(triples), 5), "repeats": repeats,
            "ci95": [round(samples[int(p * repeats)], 5) for p in (.025, .975)]}


def groups(test, y, values, summarize):
    grouped = defaultdict(list)
    for i, r in enumerate(test):
        for field in ("year", "usage", "region"):
            grouped[f"{field}/{r[field]}"].append(i)
    output = {}
    for key, idx in sorted(grouped.items()):
        labels = [y[i] for i in idx]
        if len(idx) >= 300 and min(sum(labels), len(idx)-sum(labels)) >= 10:
            output[key] = dict(n=len(idx), positive=sum(labels),
                               **summarize([values[i] for i in idx], labels))
    return output


def retention(candidates, test, threshold):
    # Freeze decision, target and pair before examining later incidents.
    from itertools import combinations
    counts = Counter()
    by_target = {"prop": Counter(), "cas": Counter()}
    positives = Counter()
    for r in test:
        pairs = list(combinations(sorted(r["basket"]), 2))
        counts.update(pairs)
        for key, flag in (("prop", r["prop"] >= threshold), ("cas", r["cas"] > 0)):
            if flag:
                positives[key] += 1
                by_target[key].update(pairs)
    out = {}
    for key, counter in by_target.items():
        rows = []
        for rule in candidates:
            if not rule["pass_" + key]:
                continue
            pair = tuple(rule["items"])
            n = counts[pair]
            hit = counter[pair]
            lift = hit / n / (positives[key] / len(test)) if n else None
            rows.append(dict(items=pair, train=rule["lift_" + key], n=n, hits=hit,
                             lift=round(lift, 5) if n else None,
                             maintained=bool(n and lift >= 1.15)))
        out[key] = dict(total=len(rows), maintained=sum(r["maintained"] for r in rows),
                        unobserved=sum(not r["n"] for r in rows), rules=rows)
    return out
