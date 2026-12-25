"""minkipper main의 점수식과 이 폴더의 점수를 '같은 시험 화재, 같은 정답'으로 견준다.

두 쪽의 검증 숫자를 그냥 나란히 놓으면 안 된다. main은 대형피해 기준(전체 화재의 상위 5%)과 대상(건축물이 아닌 화재 포함)이 달라서
문제의 난이도 자체가 다르기 때문이다. 여기서는 main 코드로 만든 규칙과 점수를 이 폴더의 시험 화재에 매겨 비교한다.

- main 점수 = PCY 60점 부분 + 구조 10점 부분 + 날씨 가감점. 나머지 30점(노후도·밀집도·업소)은 화재 기록에 값이 없어 계산할 수 없다.
- main 코드는 고치지 않고 별도 프로세스에서 읽기만 한다.

실행: python scripts/compare_with_main.py --main <minkipper 저장소의 final 폴더>   →  data/comparison_with_main.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, scoring  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import derive_rules  # noqa: E402
from scripts.validate_scores import TEST_YEARS, TRAIN_YEARS, by_years, bootstrap_diff, labels_for, summarize  # noqa: E402

# main 폴더에서 실행되는 코드: main의 함수로 규칙을 만들고, 건축물 화재마다 점수를 적어 낸다.
MAIN_SIDE = r"""
import json, sys
sys.path.insert(0, ".")
from scripts import mine_pcy_rules as m, mine_pcy_bonferroni_rules as b, validate_scores as v
path = m.resolve_nfds_path()
props, records = b.load_building_records(path)
train = [r for r in records if r["year"] in v.TRAIN_YEARS]
p95 = b.p95_threshold([p for y, p in props if y in v.TRAIN_YEARS])
rules, info = b.derive_bonferroni_rules(train, p95, verbose=False)
out = []
for row in m.iter_nfds_rows(path):
    if (row.get("FIRE_TYPE_NM") or "").strip() != "건축,구조물":
        continue
    dt = m.parse_dt(row.get("RCPT_DT"))
    if dt.year not in v.TEST_YEARS:
        continue
    basket = m.build_pre_fire_basket(row)
    pcy = v.pcy_points(basket, rules, "max_lift", v.PCY_LOG_COEF_LIFT)
    weather = v.weather_delta(m.to_float(row.get("HR_UNIT_HUM")), m.to_float(row.get("HR_UNIT_WSPD_INFO")), basket)
    out.append([pcy, v.struct_points(basket), weather])
json.dump({"p95": p95, "rules": len(rules), "scores": out}, sys.stdout)
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", type=Path, required=True, help="minkipper 저장소의 final 폴더")
    args = ap.parse_args()
    print("[1/2] main 코드로 점수 매기기")
    run = subprocess.run([sys.executable, "-B", "-c", MAIN_SIDE], cwd=args.main, capture_output=True, text=True, encoding="utf-8")
    if run.returncode:
        sys.exit(f"main 코드 실행 실패:\n{run.stderr[-2000:]}")
    old = json.loads(run.stdout)

    print("[2/2] 같은 화재로 비교")
    _, fires = fire_data.load_building_fires()
    train, test = by_years(fires, TRAIN_YEARS), by_years(fires, TEST_YEARS)
    if len(old["scores"]) != len(test):
        sys.exit("두 쪽의 시험 화재 수가 다릅니다.")
    threshold = fire_data.large_damage_threshold(train)
    rules, _ = derive_rules(train, threshold)
    scoring.attach_property_scores(rules, [f["basket"] for f in train])
    indexed = scoring.index_rules(rules, "prop")
    new_scores = [scoring.property_result(f["basket"], indexed)[0] for f in test]
    pcy_only = [s[0] for s in old["scores"]]
    whole = [sum(s) for s in old["scores"]]

    def compare(limit: float) -> dict[str, Any]:
        y = labels_for(test, "prop", limit)
        return {
            "label": f"건축물 화재 재산피해 {limit:,.0f}천원 이상 ({sum(y):,}건, {sum(y) / len(y):.2%})",
            "main_pcy": summarize(pcy_only, y),
            "main_map": summarize(whole, y),
            "claude": summarize(new_scores, y),
            "claude_minus_main_map": bootstrap_diff(new_scores, whole, y),
            "claude_minus_main_pcy": bootstrap_diff(new_scores, pcy_only, y),
        }

    out = {
        "test_years": list(TEST_YEARS),
        "n_test": len(test),
        "main_threshold_thousand_krw": old["p95"],
        "main_rules": old["rules"],
        **compare(threshold),
        # 정답 기준을 이 폴더의 것으로만 재면 main에 불리할 수 있으므로 main 자신의 기준으로도 잰다.
        "on_main_threshold": compare(old["p95"]),
    }
    dest = fire_data.DATA_DIR / fire_data.COMPARE_NAME
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for part in (out, out["on_main_threshold"]):
        print(f"      정답: {part['label']}")
        for name in ("main_pcy", "main_map", "claude"):
            print(f"        {name:<9} {part[name]}")
        print(f"        claude - main 지도: {part['claude_minus_main_map']}")
    print(f"저장: data/{dest.name}")


if __name__ == "__main__":
    main()
