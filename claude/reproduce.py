"""data/와 docs/의 모든 결과를 원자료에서 다시 만든다 (약 6분, 표준 라이브러리만 사용).

실행: python reproduce.py [--main <minkipper 저장소의 final 폴더>] [--test]
--main을 주면 main과의 비교도 다시 계산하고, 안 주면 저장된 비교 결과를 그대로 쓴다.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STEPS = (
    ("규칙 만들기", "scripts/mine_pcy_bonferroni_rules.py"),
    ("시간 분할 검증", "scripts/validate_scores.py"),
    ("인명피해 결정 트리", "scripts/train_casualty_tree.py"),
    ("A-Priori / PCY 비교", "scripts/benchmark_mining.py"),
    ("LSH 비교", "scripts/benchmark_lsh.py"),
)


def run(title: str, *command: str) -> None:
    print(f"\n━━ {title} ━━", flush=True)
    if subprocess.run([sys.executable, *command], cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"}).returncode:
        sys.exit(f"'{title}' 단계에서 멈췄습니다.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", help="minkipper 저장소의 final 폴더")
    ap.add_argument("--test", action="store_true", help="끝나고 테스트도 돌린다")
    args = ap.parse_args()
    for title, script in STEPS:
        run(title, script)
    if args.main:
        run("main과 비교", "scripts/compare_with_main.py", "--main", str(Path(args.main).resolve()))
    run("보고서", "scripts/build_report.py")
    if args.test:
        run("테스트", "-m", "unittest", "discover", "-s", "tests", "-t", ".")


if __name__ == "__main__":
    main()
