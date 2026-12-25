#!/usr/bin/env python3
"""화재 데이터 복합 패턴 마이닝 — PCY만 사용 (교재 §6.3.1, 해시 버킷 + 비트맵)

알고리즘 구현은 scripts/mining.py, 나머지 단계는 fire_pipeline.py와 같다.
실행: python fire_pcy.py [--place 음식점] [--target casualty] [--n-buckets 32771] [--no-llm]
결과: out/report_pcy.md, out/stats_pcy.json
"""

from fire_pipeline import run

if __name__ == "__main__":
    run(("pcy",), "report_pcy", __doc__ or "")
