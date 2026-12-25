#!/usr/bin/env python3
"""화재 데이터 복합 패턴 마이닝 — A-Priori만 사용 (교재 §6.2)

알고리즘 구현은 scripts/mining.py, 나머지 단계는 fire_pipeline.py와 같다.
실행: python fire_apriori.py [--place 음식점] [--target casualty] [--no-llm]
결과: out/report_apriori.md, out/stats_apriori.json
"""

from fire_pipeline import run

if __name__ == "__main__":
    run(("apriori",), "report_apriori", __doc__ or "")
