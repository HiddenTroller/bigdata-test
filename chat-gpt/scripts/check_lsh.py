"""Replay new scenarios with and without fallback against exhaustive results."""
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.similar_fire_lsh import SimilarFireLSHIndex, MATCHABLE_ITEMS, NUM_BANDS, ROWS_PER_BAND


def scenarios():
    locations = ["인천광역시 중구", "대구광역시 동구", "대전광역시 서구", "울산광역시 남구", "경기도 수원시", "제주특별자치도 제주시"]
    buildings = [
        ("공동주택", "공동주택", "철근콘크리트조", "고층(6+)"),
        ("창고/공장시설", "공장시설", "샌드위치패널조", "저층(1~2)"),
        ("역사·터미널", "", "철골조", "중층(3~5)"),
        ("교육연구시설", "교육시설", "철근콘크리트조", "중층(3~5)"),
        ("전통시장/상점가", "판매시설", "벽돌조", "저층(1~2)"),
        ("단독주택", "단독주택", "벽돌조", "저층(1~2)"),
    ]
    weather = [
        ("봄", "주간(06-18)", "건조(<30)"), ("여름", "야간(18-24)", "습함(60+)"),
        ("가을", "심야(00-06)", "보통(30-60)"), ("겨울", "주간(06-18)", "보통(30-60)"),
        ("봄", "야간(18-24)", "보통(30-60)"),
    ]
    for i, (usage, item, wall, size) in enumerate(buildings):
        basket = ["구조(기둥벽):" + wall, "건물규모:" + size]
        if item:
            basket.append("장소중:" + item)
        for j, (season, hour, humidity) in enumerate(weather):
            env = ["계절:" + season, "시간대:" + hour, "습도:" + humidity]
            assert set(basket + env) <= MATCHABLE_ITEMS
            for scope, cas in [("major", False), ("major", True), ("small", False), ("quick", False)]:
                yield dict(static_basket=basket, env_items=env, address=locations[(i+j) % 6],
                           usage=usage, scope=scope, prefer_casualty=cas)


def summary(rows):
    valid = [r for r in rows if r["exact"]]
    stats = dict(n=len(rows), evaluated=len(valid), fallback=sum(r["fallback"] for r in rows))
    for mode in ("raw", "default"):
        ratios = [len(set(r["exact"]) & set(r[mode])) / len(r["exact"]) for r in valid]
        stats[mode] = dict(recall=round(statistics.mean(ratios), 5) if ratios else None,
                           full_matches=sum(x == 1 for x in ratios))
    return stats


def main():
    index = SimilarFireLSHIndex()
    original = json.loads((ROOT / "data/lsh_benchmark.json").read_text(encoding="utf8"))
    rows = []
    for q in scenarios():
        assert all(q != x["query"] for x in original["queries"])
        row = dict(query=q)
        for mode, opts in [("raw", dict(allow_fallback=False)), ("default", {}), ("exact", dict(exact=True))]:
            result = index.query(**q, **opts)
            row[mode] = [r["case_id"] for r in result["lsh_similar_cases"]]
            if mode == "default":
                row["fallback"] = result["lsh_stats"]["used_fallback"]
            else:
                assert not result["lsh_stats"]["used_fallback"]
        assert row["fallback"] or row["raw"] == row["default"]
        rows.append(row)
    groups = {u: summary([r for r in rows if r["query"]["usage"] == u])
              for u in sorted({r["query"]["usage"] for r in rows})}
    report = dict(bands=NUM_BANDS, rows_per_band=ROWS_PER_BAND, overall=summary(rows), groups=groups)
    print(report)
    (ROOT / "data/lsh_check.json").write_text(json.dumps(dict(report, queries=rows),
        ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
