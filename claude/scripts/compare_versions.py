"""앞선 판들과 지금 판을 '같은 시험 화재, 같은 정답'으로 견준다 (수정 전후 비교).

판마다 검증 문서에 적힌 숫자를 그냥 나란히 놓으면 안 된다. 큰 피해의 기준과 건물 화재의 정의가 달라 문제의 난이도 자체가 다르다.
여기서는 각 판의 코드로 2020-2023년 화재를 배우고 2024-2025년 건축물 화재 48,865건에 점수를 매기게 한 뒤, 같은 정답으로 채점한다.
정답을 지금 기준 하나로만 두면 지금 판에 유리하다. 그래서 예전 판들의 기준으로도 똑같이 채점한다.
- 재산피해: 물가와 기록 방식을 맞춘 기준(지금), 기록된 금액의 건축물 화재 상위 5%(4차 판), 기록된 금액의 전체 화재 상위 5%(처음 두 판)
- 확산: 번진 범위(지금), 소실면적 상위 5%(4차 판까지)

- 앞선 판의 코드는 이 저장소의 git 기록에서 꺼내 임시 폴더에서 그대로 돌린다. 고치지 않는다.
- 예전 판의 물리 배점 30점(노후도·밀집도·업소)은 화재 기록에 값이 없어 계산할 수 없다.

실행: python scripts/compare_versions.py [--main <minkipper 저장소의 final 폴더>]   →  data/comparison.json   (약 4분)
--main을 주지 않으면 팀 원본과의 비교는 저장된 결과를 그대로 둔다.
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, metrics, scoring  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, TEST_YEARS, TRAIN_YEARS  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import derive_rules, passed_rules  # noqa: E402

COMPARE_NAME = "comparison.json"

# 고치기 전 폴더에서 도는 코드. 그 판의 함수로 배우고, 시험 기간의 건축물 화재마다 [재산피해 점수, 인명피해 점수]를 적어 낸다.
OLD_FORMULA = r"""
import json, sys
sys.path.insert(0, ".")
from scripts import mine_pcy_rules as m, mine_pcy_bonferroni_rules as b, validate_scores as v
from scripts.decision_tree import casualty_basket, predict
MAIN = {main}
path = m.resolve_nfds_path()
damages, records = b.load_building_records(path)
train = [r for r in records if r["year"] in v.TRAIN_YEARS]
limit = b.p95_threshold([p for y, p in damages if y in v.TRAIN_YEARS])
rules, _ = b.derive_bonferroni_rules(train, limit, verbose=False)
tree, vocab = v.train_tree([casualty_basket(r) for r in train], [r["cas"] > 0 for r in train], 6)
out = []
for row in m.iter_nfds_rows(path):
    if (row.get("FIRE_TYPE_NM") or "").strip() != "건축,구조물" or m.parse_dt(row.get("RCPT_DT")).year not in v.TEST_YEARS:
        continue
    basket = m.build_pre_fire_basket(row)
    if not MAIN:
        basket = {{i for i in basket if not i.startswith("출동도착:")}}
    points = v.pcy_points(basket, rules, "max_lift" if MAIN else "lift_prop", v.PCY_LOG_COEF_LIFT) + v.struct_points(basket)
    if MAIN:  # 팀 원본의 지도는 날씨 가감점까지 더해 보여 준다
        points += v.weather_delta(m.to_float(row.get("HR_UNIT_HUM")), m.to_float(row.get("HR_UNIT_WSPD_INFO")), basket)
    area = b.floor_area_item(m.to_float(row.get("BLDG_GFA")))
    out.append([points, predict(tree, casualty_basket({{"basket": basket, "area_item": area}}), vocab)])
json.dump({{"limit": limit, "rules": len(rules), "scores": out}}, sys.stdout)
"""
CLAUDE_FOLDER = r"""
import json, sys
sys.path.insert(0, ".")
from scripts import decision_tree as d, fire_data as f, scoring as s, validate_scores as v
from scripts.mine_pcy_bonferroni_rules import derive_rules
_, fires = f.load_building_fires()
train, test = v.by_years(fires, v.TRAIN_YEARS), v.by_years(fires, v.TEST_YEARS)
limit = f.large_damage_threshold(train)
rules, _ = derive_rules(train, limit)
s.attach_property_scores(rules, [r["basket"] for r in train])
indexed = s.index_rules(rules, "prop")
depth = json.loads((f.DATA_DIR / f.VALIDATION_NAME).read_text(encoding="utf-8"))["tree_depth"]["chosen"]["cas"]
tree, vocab = d.train([d.casualty_basket(r) for r in train], [r["cas"] > 0 for r in train], depth)
json.dump({"limit": limit, "rules": len(rules), "scores": [[s.property_result(r["basket"], indexed)[0], d.predict(tree, d.casualty_basket(r), vocab)] for r in test]}, sys.stdout)
"""
REVISED_FOLDER = r"""
import json, sys
sys.path.insert(0, ".")
from scripts import compare_versions as c, fire_data as f
limits, scores, rules = c.current(f.load_building_fires()[1])
json.dump({"limit": limits["prop"], "rules": rules, "scores": [list(row) for row in zip(*(scores[t] for t in f.TARGETS))]}, sys.stdout)
"""
VERSIONS = {
    "main": ("팀 원본 (minkipper main 339dd85)", None, OLD_FORMULA.format(main=True)),
    "chatgpt": ("ChatGPT 수정본 (58af05e)", ("58af05e", "chat-gpt"), OLD_FORMULA.format(main=False)),
    "claude": ("claude 폴더 첫 판 (79b015a)", ("79b015a", "claude"), CLAUDE_FOLDER),
    "revised": ("chat-gpt 폴더 재수정판 (79b015a)", ("79b015a", "chat-gpt"), REVISED_FOLDER),
    "before": ("물가·시도를 맞추기 전 (6ad940c)", ("6ad940c", "claude"), REVISED_FOLDER),
    "linked": ("동네를 넣기 전 (4a2acbd)", ("4a2acbd", "claude"), REVISED_FOLDER),
}


def run_old(folder: Path, code: str) -> dict[str, Any]:
    done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", code], cwd=folder, capture_output=True, text=True, encoding="utf-8")
    if done.returncode:
        sys.exit(f"앞선 판의 코드 실행 실패:\n{done.stderr[-2000:]}")
    return json.loads(done.stdout)


def from_git(commit: str, folder: str, where: Path) -> Path:
    packed = subprocess.run(["git", "archive", commit, folder], cwd=ROOT_DIR.parent, capture_output=True)
    if packed.returncode:
        sys.exit(f"git 기록에서 {commit}을 꺼내지 못했습니다. git으로 받은 저장소에서 실행하세요.\n{packed.stderr.decode(errors='replace')}")
    with tarfile.open(fileobj=io.BytesIO(packed.stdout)) as tar:
        tar.extractall(where, filter="data")
    return where / folder


def own_report(folder: Path) -> dict[str, Any]:
    """4차 판이 자기 기준으로 적어 둔 검증 결과에서, 기준을 고치면 달라져야 할 것만 옮긴다: 시도를 넣었을 때의 AUC와 예측 평균."""
    targets = json.loads((folder / "data" / "validation_report.json").read_text(encoding="utf-8"))["targets"]
    return {t: {**{k: r["methods"][k]["auc"] for k in ("map", "with_region")}, **{k: r["methods"]["map"][k] for k in ("mean_predicted", "observed")}} for t, r in targets.items()}


def current(fires: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, list[float]], int]:
    train, test = fire_data.by_years(fires, TRAIN_YEARS), fire_data.by_years(fires, TEST_YEARS)
    limits = fire_data.damage_limits(train)
    tests, info = derive_rules(train, limits)
    chosen = fire_data.load_json("validation_report.json")["selection"]["c"]
    scores = {}
    for t in TARGETS:
        known = fire_data.labelled(train, t)
        model, _ = scoring.fit_model(known, fire_data.labels(known, t, limits), info["frequent_items"], passed_rules(tests, t), chosen[t]["chosen"])
        scores[t] = [model.linear(f["basket"]) for f in test]
    return limits, scores, info["rules_adopted"]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", type=Path, help="minkipper 저장소의 final 폴더")
    args = ap.parse_args()
    fires = fire_data.load_building_fires()[1]
    test = fire_data.by_years(fires, TEST_YEARS)
    limits, now, n_rules = current(fires)
    versions: dict[str, Any] = {}
    kept: dict[str, Any] = {}
    if not args.main and (fire_data.DATA_DIR / COMPARE_NAME).is_file():
        kept = fire_data.load_json(COMPARE_NAME)
    scores: dict[str, dict[str, list[float]]] = {}
    for key, (label, source, code) in VERSIONS.items():
        if key == "main" and not args.main:
            continue
        print(f"{label}: 그 판의 코드로 배우고 채점하는 중")
        with tempfile.TemporaryDirectory() as tmp:
            folder = args.main if source is None else from_git(*source, Path(tmp))
            result = run_old(folder, code)
            own = own_report(folder) if key == "before" else None
        if len(result["scores"]) != len(test):
            sys.exit(f"{label}: 시험 화재 수가 다릅니다.")
        scores[key] = dict(zip(TARGETS, zip(*result["scores"])))  # 확산은 재수정판부터 있다
        versions[key] = {"label": label, "limit": result["limit"], "rules": result["rules"], **({"own_report": own} if own else {})}
    versions["now"] = {"label": "지금 판", "limit": limits["prop"], "rules": n_rules}
    scores["now"] = now

    before, oldest = versions["before"]["limit"], versions["chatgpt"]["limit"]
    area = fire_data.top_share_limit(f["burn"] for f in fire_data.by_years(fires, TRAIN_YEARS))
    questions = {
        "prop_now": ("prop", f"재산피해 상위 5%, 물가와 시도마다의 기록 방식을 맞춘 금액 ({limits['prop']:,.0f}천원 이상, 지금 기준)", fire_data.labels(test, "prop", limits)),
        "prop_before": ("prop", f"재산피해 상위 5%, 기록된 금액 ({before:,.0f}천원 이상, 4차 판의 기준)", [f["prop"] >= before for f in test]),
        "prop_old": ("prop", f"재산피해 전체 화재의 상위 5%, 기록된 금액 ({oldest:,.0f}천원 이상, 처음 두 판의 기준)", [f["prop"] >= oldest for f in test]),
        "cas": ("cas", "사상자 1명 이상", fire_data.labels(test, "cas", limits)),
        "burn": ("burn", "건물 전체·여러 층·옆 건물까지 번짐 (지금 기준)", fire_data.labels(test, "burn", limits)),
        "burn_before": ("burn", f"소실면적 {area:,.0f}㎡ 이상 (상위 5%, 4차 판까지의 기준)", [f["burn"] >= area for f in test]),
    }
    out: dict[str, Any] = {"train_years": list(TRAIN_YEARS), "test_years": list(TEST_YEARS), "n_test": len(test), "versions": {**kept.get("versions", {}), **versions}, "questions": {}}
    for q, (target, text, flags) in questions.items():
        known = [i for i, flag in enumerate(flags) if flag is not None]
        y = [flags[i] for i in known]
        saved = kept.get("questions", {}).get(q, {})
        rows = dict(saved["rows"]) if saved.get("label") == text else {}  # 정답이 달라졌으면 저장해 둔 결과는 쓸 수 없다
        for key in scores:
            if target not in scores[key]:
                continue
            values = [scores[key][target][i] for i in known]
            rows[key] = metrics.rank_summary(values, y)
            if key != "now":
                rows[key]["spearman_with_now"] = round(metrics.spearman([now[target][i] for i in known], values), 3)
                rows[key]["now_minus_this"] = {k: v for k, v in metrics.compare([now[target][i] for i in known], values, y).items() if k != "auc"}
        out["questions"][q] = {"target": target, "label": text, "hits": sum(y), "base_rate": round(sum(y) / len(y), 4), "rows": {k: rows[k] for k in (*VERSIONS, "now") if k in rows}}
        print(f"[{TARGET_NAMES[target]}] {text}: {sum(y):,}건 ({sum(y) / len(y):.2%})")
        for key, r in out["questions"][q]["rows"].items():
            gap = r.get("now_minus_this")
            print(f"  {out['versions'][key]['label']:<32} AUC {r['auc']:.4f}  PR {r['pr_auc']:.4f}  상위10% {r['top10_rate']:.1%}" + (f"  (지금 − 이 판: {gap['auc_diff']['value']:+.4f} {gap['auc_diff']['ci95']})" if gap else ""))
    fire_data.save_json(COMPARE_NAME, out)
    print(f"저장: data/{COMPARE_NAME}")


if __name__ == "__main__":
    main()
