"""data/의 모든 결과와 docs/의 문서를 원자료에서 다시 만든다 (표준 라이브러리만 사용, 2코어에서 약 1시간).

저장소에 없는 자료가 있어야 하는 두 가지는 다시 만들지 않고 저장된 결과를 쓴다.
- 화재를 건축물대장에 이은 결과 (data/stock의 buildings, emd_units, fire_buildings와 data/building_links.json): scripts/link_buildings.py
- 바깥 자료로 확인한 결과 (data/outside_check.json): scripts/outside_check.py

실행: python reproduce.py                          전부
      python reproduce.py --only 지도                지도에 쓰는 결과만 (약 22분)
      python reproduce.py --main <minkipper>/final   팀 원본과의 비교까지 다시 계산
      python reproduce.py --test                     끝나고 테스트도 돌린다
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAP_STEPS = (
    ("규칙 만들기 (PCY → 본페로니)", "scripts/mine_pcy_bonferroni_rules.py"),
    ("발생률 (화재 수 ÷ 건축물대장의 건물 수)", "scripts/occurrence.py"),
    ("시간 분할 검증", "scripts/validate_scores.py"),
    ("지도 점수 모형", "scripts/build_model.py"),
    ("구역 통계", "scripts/build_regions.py"),
)
STUDY_STEPS = (
    ("시험 기간의 화재를 뒤섞어도 고른 값이 그대로인가", "scripts/validate_scores.py", "--leak"),
    ("자료 점검", "scripts/audit_data.py"),
    ("피해 기준 확인 (물가, 시도마다의 기록 방식)", "scripts/check_limits.py"),
    ("규칙 따져 보기 (무작위 대조, 조건 맞춘 비교)", "scripts/pair_checks.py"),
    ("제출 실험 재현", "scripts/reproduce_submission.py"),
    ("민감도 분석", "scripts/sensitivity.py"),
    ("넣지 않은 조건을 더 넣어 보기", "scripts/more_conditions.py"),
    ("수정 전후 비교", "scripts/compare_versions.py"),
    ("소규모 화재", "scripts/small_fires.py"),
    ("A-Priori / PCY 성능", "scripts/compare_mining.py"),
    ("LSH 밴드 고르기", "scripts/benchmark.py"),
    ("LSH 새 질의 확인", "scripts/check_lsh.py"),
)


def run(title: str, *command: str) -> None:
    print(f"\n━━ {title} ━━", flush=True)
    started = time.perf_counter()
    if subprocess.run([sys.executable, *command], cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"}).returncode:
        sys.exit(f"'{title}' 단계에서 멈췄습니다.")
    print(f"({time.perf_counter() - started:.0f}초)", flush=True)


def test_and_record() -> None:
    """모든 테스트를 돌리고 결과를 docs/테스트_결과.md에 적는다."""
    env = {**os.environ, "PYTHONUTF8": "1"}
    suites = [("파이썬", [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"])]
    if shutil.which("node"):
        suites.append(("화면 점수 (Node.js)", ["node", "tests/test_scores.js"]))
    if importlib.util.find_spec("playwright"):
        suites.append(("실제 브라우저", [sys.executable, "tests/browser.py"]))
    lines = ["# 자동화 테스트 결과", "> `python reproduce.py --test`가 만든 문서입니다.",
             "브이월드·건축HUB·Solar의 응답은 `tests/fake_upstream.py`가 흉내 낸 것입니다. 실제 키로 하는 점검은 `python check_live.py`로 따로 합니다.", f"환경: Python {platform.python_version()} / {platform.system()} {platform.machine()}, {time.strftime('%Y-%m-%d %H:%M')}"]
    failed = []
    for name, command in suites:
        print(f"\n━━ 테스트: {name} ━━", flush=True)
        started = time.perf_counter()
        done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        output = done.stdout + done.stderr
        print("\n".join(output.splitlines()[-4:]))
        if done.returncode:
            failed.append(name)
        lines.append(f"## {name}: {'실패' if done.returncode else '통과'} ({time.perf_counter() - started:.0f}초)")
        checks = re.findall(r"^test_\w+ \(tests\.(\w+)\.[\w.]+\)\n([^\n]*) \.\.\. (\w+)", output, re.M)
        if checks:
            rows = [f"| {title} | {'통과' if state == 'ok' else state} | `{module}.py` |" for module, title, state in checks]
            lines.append("\n".join([f"{len(checks)}개", "", "| 확인하는 것 | 결과 | 파일 |", "| --- | --- | --- |", *rows]))
        else:
            lines.append("```\n" + output.strip()[-1500:] + "\n```")
    (ROOT / "docs" / "테스트_결과.md").write_text("\n\n".join(lines) + "\n", encoding="utf-8")
    if failed:
        sys.exit(f"실패한 테스트: {', '.join(failed)}  (docs/테스트_결과.md)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=("지도", "분석", "문서"), help="일부만 다시 만든다")
    ap.add_argument("--main", type=Path, help="minkipper 저장소의 final 폴더")
    ap.add_argument("--test", action="store_true", help="끝나고 테스트도 돌린다")
    args = ap.parse_args()
    steps = (*(MAP_STEPS if args.only in (None, "지도") else ()), *(STUDY_STEPS if args.only in (None, "분석") else ()))
    for title, script, *options in steps:
        if args.main and script.endswith("compare_versions.py"):
            options += ["--main", str(args.main.resolve())]
        run(title, script, *options)
    if args.only != "지도":
        run("없앤 오류와 범위 정리", "scripts/scope.py")
        run("문서", "scripts/build_docs.py")
    if args.test:
        test_and_record()


if __name__ == "__main__":
    main()
