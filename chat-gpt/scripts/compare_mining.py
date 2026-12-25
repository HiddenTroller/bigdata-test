"""Reproduce both submitted populations, plus the cleaned deployment basket."""
from collections import Counter
from itertools import combinations
from pathlib import Path
import sys, json, math, time, tracemalloc, gc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.dataset import dataset
from scripts.mine_pcy_bonferroni_rules import load_building_records, p95_threshold
from scripts.mine_pcy_rules import iter_nfds_rows
from fire_pipeline import apriori, pcy, build_basket


def compare(baskets, historical):
    counts = Counter(i for basket in baskets for i in basket)
    vocab = sorted(i for i in counts if counts[i]/len(baskets) <= .85)
    ids = {v: i for i, v in enumerate(vocab)}
    encoded = [tuple(sorted(ids[i] for i in b if i in ids)) for b in baskets]
    threshold = (int if historical else math.ceil)(len(baskets)*.01)
    singles = {ids[i] for i in vocab if counts[i] >= threshold}
    observed = Counter(p for b in encoded for p in combinations([i for i in b if i in singles], 2))
    expected = {p: n for p, n in observed.items() if n >= threshold}
    out = dict(n=len(baskets), min_count=threshold, observed=len(observed), frequent=len(expected))
    for method in (apriori, pcy):
        gc.collect()
        tracemalloc.start()
        start = time.perf_counter()
        freq, stats = method(encoded, threshold, 2)
        elapsed = time.perf_counter() - start
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        if {k:v for k,v in freq.items() if len(k)==2} != expected:
            raise RuntimeError("L2 counts differ")
        out[method.__name__] = dict(candidates=stats["c2_candidates"], peak_bytes=peak, seconds=round(elapsed, 3))
    print(out)
    return out


def run():
    data = dataset()
    out = {"all": compare([build_basket(r) for r in iter_nfds_rows(data)], True)}
    for label, historical in (("submission", True), ("map", False)):
        props, rows = load_building_records(data, historical=historical)
        threshold = p95_threshold([p for _, p in props])
        pair = {"구조(기둥벽):철골조", "시간대:심야(00-06)"}
        matches = [r for r in rows if pair <= r["basket"]]
        out[label] = compare([r["basket"] for r in rows], historical)
        out[label]["steel_night"] = dict(heavy=sum(r["prop"] >= threshold for r in rows),
                                         pair=len(matches), hits=sum(r["prop"] >= threshold for r in matches))
        del rows, matches
    (ROOT/"data/mining.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    run()
