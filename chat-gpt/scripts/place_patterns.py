"""건축물 화재의 장소 대분류 × 발화요인 × 최초착화물. 사후 기술통계 전용."""
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts import fire_data, mining

COLUMNS = ("FCLT_PLC_LCLSF_NM", "IGTN_DMNT_LCLSF_NM", "FRST_IGOBJ_LCLSF_NM")


def analyze(rows):
    total = 0
    records = []
    for row in rows:
        if not fire_data.is_building_fire(row):
            continue
        total += 1
        triple = tuple(fire_data.known(row, col) for col in COLUMNS)
        if all(triple):
            records.append(triple)
    if not records:
        raise ValueError("장소·발화요인·최초착화물이 모두 확인된 건축물 화재가 없습니다.")
    n = len(records)
    minimum = (n + 99) // 100
    # 같은 글자라도 항목의 종류가 다르면 별도 토큰이다.
    vocab, baskets = mining.encode_baskets([[f"{k}:{v}" for k, v in enumerate(r)] for r in records])
    a, _ = mining.apriori(baskets, minimum, max_k=3)
    b, _ = mining.pcy(baskets, minimum, max_k=3)
    counts = Counter(records)
    frequent = {k: v for k, v in counts.items() if v >= minimum}
    decoded = {tuple(vocab[i].split(":", 1)[1] for i in ids): v for ids, v in a.items() if len(ids) == 3}
    if a != b or decoded != frequent:
        raise ValueError("Apriori·PCY·직접 집계가 다릅니다.")
    pairs = Counter(r[:2] for r in records)
    objects = Counter(r[2] for r in records)
    results = []
    for key, count in sorted(frequent.items(), key=lambda pair: (-pair[1], pair[0])):
        p, cause, obj = key
        cond = count / pairs[key[:2]]
        results.append(dict(place=p, cause=cause, first=obj, count=count, support=count/n,
                            pair_count=pairs[key[:2]], confidence=cond, base=objects[obj]/n,
                            lift=cond/(objects[obj]/n)))
    return dict(buildings=total, used=n, excluded=total-n, minimum=minimum, distinct=len(counts),
                verified=True, patterns=results)


if __name__ == "__main__":
    result = analyze(fire_data.iter_rows(("FIRE_TYPE_NM", *COLUMNS)))
    fire_data.save_json("place_patterns.json", result)
    print(f"건축물 {result['buildings']:,}건 중 {result['used']:,}건, 빈발 조합 {len(result['patterns'])}개 일치")
