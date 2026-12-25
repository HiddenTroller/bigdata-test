"""Fixed-query LSH benchmark. Exact uses all patterns, identical filters and tie breaks."""
from pathlib import Path
import json
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.similar_fire_lsh import SimilarFireLSHIndex


def main():
    index = SimilarFireLSHIndex()
    scenarios = [
        ("공동주택", "장소중:공동주택", "철근콘크리트조", "서울특별시 강남구"),
        ("창고/공장시설", "장소중:공장시설", "철골조", "충청남도 천안시"),
        ("역사·터미널", "", "철골조", "세종특별자치시 조치원읍"),
        ("단독주택", "장소중:단독주택", "목조", "부산광역시 동구"),
        ("교육연구시설", "장소중:교육시설", "벽돌조", "광주광역시 북구"),
        ("전통시장/상점가", "장소중:판매시설", "철골조", "서울특별시 종로구"),
    ]
    tests = [dict(static_basket=[i for i in [item, "구조(기둥벽):" + wall, "건물규모:저층(1~2)"] if i],
                  env_items=["시간대:심야(00-06)", "계절:겨울", "습도:건조(<30)"],
                  address=address, usage=usage, scope=scope, prefer_casualty=cas)
             for usage, item, wall, address in scenarios
             for scope, cas in [("major", False), ("major", True), ("all", False), ("quick", False)]]
    tests.append(dict(static_basket=[], env_items=[]))
    first = index.query(**tests[0])["lsh_stats"]["query_ms"]
    rows, errors = [], []
    for query in tests:
        times = {False: [], True: []}
        results = {}
        for repeat in range(3):
            for exact in ([False, True] if repeat % 2 == 0 else [True, False]):
                start = time.perf_counter()
                results[exact] = index.query(**query, exact=exact)
                times[exact].append((time.perf_counter() - start) * 1000)
        def ids(exact):
            return {c["case_id"] for c in results[exact]["lsh_similar_cases"]}
        gold = ids(True)
        for c in results[False]["lsh_similar_cases"]:
            errors.append(abs(c["jaccard"] - c["minhash_est"]))
        stats = results[False]["lsh_stats"]
        rows.append(dict(query=query, approx=sorted(ids(False)), exact=sorted(gold),
                         recall=len(ids(False) & gold) / len(gold) if gold else None,
                         reduction=stats["candidate_reduction_pct"], fallback=stats["used_fallback"],
                         ms=round(statistics.median(times[False]), 3),
                         exact_ms=round(statistics.median(times[True]), 3)))
    output = dict(n=len(index.records), patterns=len(index.pattern_sets), build_sec=index.build_elapsed_sec,
                  first_query_ms=first, median_ms=statistics.median(r["ms"] for r in rows),
                  exact_median_ms=statistics.median(r["exact_ms"] for r in rows),
                  reduction=round(statistics.mean(r["reduction"] for r in rows), 2),
                  recall=round(statistics.mean(r["recall"] for r in rows if r["recall"] is not None), 4),
                  returned_mae=round(statistics.mean(errors), 5),
                  fallbacks=sum(r["fallback"] for r in rows))
    print(output)
    (ROOT / "data/lsh_benchmark.json").write_text(json.dumps(dict(output, queries=rows),
                                                            indent=2, ensure_ascii=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
