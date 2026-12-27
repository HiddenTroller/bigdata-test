"""고쳐도 남는 오류를 원인·지금의 처리·없애는 방법으로 정리한다. 숫자는 모두 data/의 결과에서 읽는다.

분석 리포트(report_lsh.html 9절)와 docs/남는_오류와_해결.md가 이 파일의 결과를 그대로 보여 준다.
실행: python scripts/open_issues.py   →  data/open_issues.json   (다른 결과를 모두 만든 뒤에)
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, load_json  # noqa: E402

ISSUES_NAME = "open_issues.json"


def pct(v: float, digits: int = 0) -> str:
    return f"{100 * v:.{digits}f}%"


def main() -> None:
    rules, report, sens, mining, lsh, occ, links, limits, small = (load_json(f"{n}.json") for n in ("pcy_rules", "validation_report", "sensitivity", "mining", "lsh_benchmark", "occurrence", "building_links", "limits_check", "small_fires"))
    meta, T, nation = rules["metadata"], report["targets"], report["nation"]["targets"]
    was, now = (limits["methods"][k]["confirmed_on"]["gap"] for k in ("recorded", limits["best"]))
    blank = next(r["share"] for r in small["first_aid"]["rows"] if r["name"] == "빈칸")
    equipment = [not v for v in fire_data.read_detail("자동소화설비").values()]
    building, finest = mining["basic"]["building"], max(mining["details"], key=lambda r: r["apriori_bytes"])
    cond, used = sens["targets"]["prop"]["conditions"], occ["metadata"]
    steel = next(r for r in rules["pairs"] if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    walls = links["pairs"]["wall"]
    same = lambda frame, name: pct(walls[frame][name] / walls[frame]["합"])  # noqa: E731  # 대장에 frame이라고 적힌 건물이 화재 기록에도 name인 비율
    ratio = lambda r: r["expected"] / r["observed"]  # noqa: E731
    gap = ", ".join(f"{TARGET_NAMES[t]} {ratio(nation[t]['correction']['before']['grades'][0]):.2f} → {ratio(nation[t]['grades'][0]):.2f}" for t in TARGETS)
    era = occ["looks"]["era"]
    methods = [r["auc"] for r in T["cas"]["methods"].values()]
    both = ", ".join(f"{TARGET_NAMES[t]} {nation[t]['ranking']['both']['auc']:.3f}" for t in TARGETS)
    alone = " · ".join(f"{i.split(':', 1)[1].split('(')[0]}만 {pct(v, 1)}" for i, v in zip(steel["items"], steel["alone_prop"]))

    issues: list[dict[str, Any]] = [
        {"kind": "자료에 없는 값", "rows": [
            {"problem": "건물 한 동에 불이 날 확률",
             "why": f"화재 기록에 번지가 없음. 읍면동·층수·연면적·건축면적이 똑같은 건물이 하나뿐인 화재는 {pct(links['found']['exact'], 1)}임. 관리 상태나 거주자는 어느 자료에도 없음",
             "now": f"확률이라고 부르지 않고, 조건이 같은 건물 1만 동의 연간 건수와 전국 순위로 표시. 대장에 있는 전국 건물에서 잰 AUC {both}",
             "fix": "소방청에 번지가 든 화재 기록을 요청해야 함. 있어도 한 동의 미래는 조건이 같은 건물들의 평균으로만 말할 수 있음"},
            {"problem": f"대장에 없는 건물에서 난 화재 {pct(1 - used['n_used'] / used['n_building_fires'], 1)}",
             "why": "컨테이너와 비닐하우스는 건축물대장에 없고, 작은 창고와 점포도 일부는 없음. 몇 동이 있는지 센 자료가 없어 발생률을 구할 수 없음",
             "now": f"이런 화재의 몫을 진짜 동네와 엉뚱한 동네를 견줘 추정하고 발생률에서 뺌 (1만 동당 {used['recorded_rate']:.1f}건 → {used['used_rate']:.1f}건). 지도의 건물은 대장에 있는 건물이라 점수에는 문제가 없음",
             "fix": "지자체의 가설건축물 축조신고 자료를 받아 따로 셈"},
            {"problem": "사람이 다칠 화재를 가려내기",
             "why": "거주자 나이, 안에 사람이 있었는지, 경보기와 대피로가 자료에 없음",
             "now": f"불이 났을 때의 AUC는 {T['cas']['methods']['map']['auc']:.3f}이고, 견준 방법 {len(methods)}가지의 최댓값도 {max(methods):.3f}. 1년 기준으로는 {nation['cas']['ranking']['both']['auc']:.3f}",
             "fix": "시군구 고령 인구 비율과 다중이용업소 명단을 붙이면 나아질 수 있음. 그 전에는 1년 기준으로 봄"},
            {"problem": "소방시설·건물 간격의 영향",
             "why": f"화재 기록의 자동소화설비 칸은 {pct(sum(equipment) / len(equipment))}가 빈칸이라 시설이 없는 것인지 적지 않은 것인지 알 수 없고, 대장에는 소방시설 칸이 없음. 옆 건물과의 거리는 두 자료에 모두 없음",
             "now": f"점수에 넣지 않고 참고 정보로만 표시. 지은 때는 발생률에 넣었음 (같은 조건에서 1970년대 건물 {era['1970년대']:.2f}배, 2020년 이후 {era['2020년 이후']:.2f}배)",
             "fix": "소방시설은 소방청의 특정소방대상물 자료를 붙여야 함"},
            {"problem": "2024년 이후 화재의 읍면동",
             "why": "읍면동이 적힌 소방청 API에는 2023년까지만 있음",
             "now": "읍면동 단계는 2020–2023년 화재로만 칠하고 기간을 화면에 적음. 화재가 적은 구역은 우연히 크게 흔들려서 시군구의 값에 가깝게 당겨 칠함",
             "fix": "소방청이 다음 해를 공개하면 scripts/get_emd_fires.py로 이어 받음"},
            {"problem": "실내에서 시작됐는지, 누가 껐는지",
             "why": f"실내인지 적는 칸이 없음. 소방대가 오기 전의 초기소화활동은 2021년부터 적혀 있지만 {pct(blank)}가 빈칸임",
             "now": "초기소화의 종류마다 번진 비율을 보여 주되(8절), 일찍 꺼진 불을 실내 화재나 자체 진압으로 부르지 않음",
             "fix": "소방청에 화재조사 상세 자료를 요청"},
        ]},
        {"kind": "기록이 고르지 않은 값", "rows": [
            {"problem": "맞추고도 남은 시도 차이",
             "why": "피해액과 번진 범위를 소방서가 판단해 적음. 같은 화재라도 시도마다 다르게 적힘",
             "now": f"용도·연면적·번진 범위가 같은 화재끼리 견줘 시도마다의 배율을 구해 맞춤. 배우지 않은 2024–2025년에 시도마다의 차이가 보통 {was:.2f}배에서 {now:.2f}배로 줄었지만 없어지지는 않음",
             "fix": "소방청에 시도마다의 산정 방식을 확인. 그 전에는 시도끼리의 재산피해 비율을 순위 정도로만 읽음"},
            {"problem": "대장과 화재 기록이 서로 다름",
             "why": f"같은 건물을 다르게 적음. 확실히 이어진 {links['pairs']['n']:,}쌍에서 대장의 일반철골구조가 화재 기록에도 철골조인 것은 {same('일반철골구조', '철골조')}, 벽돌구조는 {same('벽돌구조', '벽돌조')}임. 화재 기록의 장소는 불이 난 곳의 쓰임이라 건물의 용도와 다를 때도 많음. 공장·축사 단지의 화재에는 단지 전체의 연면적이, 아파트 화재에는 불이 난 세대의 면적이 적히기도 함. 브이월드에는 지붕이 없음",
             "now": f"피해율은 화재 기록으로 배우고 지도는 대장으로 매겨서, 이어진 화재로 그 차이를 맞춤. 상위 1% 건물의 예상 ÷ 실제는 {gap}로 줄었지만 아직 1보다 큼. 장소가 다르거나 연면적이 건물 하나의 것이 아닌 화재는 이어 본 비율대로 나눠 셈. 모르는 값은 조건이 같은 과거 화재의 비율로 평균하고 점수 범위를 표시",
             "fix": "건축HUB 키로 지붕을 채우고, 현장에서 확인한 값을 직접 넣으면 다시 계산됨"},
        ]},
        {"kind": "오류가 아니라 방법의 성질", "rows": [
            {"problem": "PCY가 A-Priori보다 느림",
             "why": f"자주 나온 항목이 {len(meta['frequent_items'])}개라 가능한 쌍이 {building['possible_pairs']:,}개뿐임. 쌍을 버킷에 세는 시간이 후보를 줄인 이득보다 큼",
             "now": f"시간과 메모리를 그대로 공개 (건축물 화재 A-Priori {building['seconds']['apriori']['mean']:.2f}초, PCY {building['seconds']['pcy']['mean']:.2f}초). 두 결과가 같은지 매번 확인",
             "fix": f"항목이 많아지면 유리해짐. 항목을 {finest['items']:,}종으로 나누고 최소 지지도를 {pct(finest['support'], 1)}로 낮춘 실험에서는 메모리가 {finest['apriori_bytes'] / finest['pcy_bytes']:.0f}분의 1로 줄었음"},
            {"problem": "LSH의 시간 이득이 작음",
             "why": f"화재 {lsh['n_fires']:,}건은 같은 용도끼리 모두 비교해도 {lsh['exact']['median_ms']:.1f}ms면 끝남 (LSH {lsh['chosen']['median_ms']:.1f}ms)",
             "now": f"재현율 {pct(lsh['chosen']['recall'], 1)}와 시간을 함께 공개. 기록이 적은 용도는 처음부터 모두 비교하고, 화면에서 LSH를 끌 수 있음",
             "fix": "건물 수백만 동끼리 비교하는 문제로 넓히면 이득이 커짐"},
            {"problem": "습도·풍속의 영향이 작음",
             "why": f"둘을 빼도 재산피해 교차검증 AUC가 거의 같음 ({cond['지금']:.3f} → {cond['습도·풍속을 뺌']:.3f})",
             "now": "조절 단추는 두고, 영향이 작다고 화면에 적음",
             "fix": "건물 화재에서는 날씨보다 시간대를 봄. 날씨를 중심에 두려면 임야 화재까지 넓혀야 함"},
            {"problem": "규칙은 원인이 아님",
             "why": "일어난 화재를 본 자료라서, 조건을 바꾸면 어떻게 되는지는 알 수 없음",
             "now": f"같은 해·시도끼리 견준 검정을 통과한 규칙만 쓰고, 조건 하나일 때의 비율을 함께 표시 (철골조 + 심야 {pct(steel['rate_prop'], 1)}, {alone})",
             "fix": "'이 조건 때문에'가 아니라 '이런 화재에서 더 잦았다'로 읽음"},
            {"problem": "AI가 근거 없는 문장을 쓸 수 있음",
             "why": "언어 모형의 성질이라 완전히 없앨 수 없음",
             "now": "근거 번호·숫자·용도·시설을 검사해 어긋난 답은 버리고, 규칙과 사례로 만든 기본 체크리스트를 보여 줌",
             "fix": "사람이 확인한 뒤에 씀"},
            {"problem": "시험 자료를 여러 번 봄",
             "why": "여러 판을 견주느라 2024–2025년 화재를 되풀이해 씀",
             "now": "설정은 2020–2023년 화재로만 고르고, 2022–2025년을 해마다 따로 맞힌 결과도 공개",
             "fix": "2026년 자료가 나오면 고치지 않은 채로 다시 잼"},
        ]},
    ]
    n_method = len(issues[-1]["rows"])
    n_data = sum(len(g["rows"]) for g in issues) - n_method
    direction = [
        "제목과 방법(A-Priori·PCY, 본페로니, MinHash·LSH, 결정 트리 비교)은 그대로 두기.",
        f"'건물 화재 위험도'를 '1년 동안의 발생률 × 불이 났을 때의 피해율'로 정의하기. 전국 건물 속 인명피해 AUC가 피해율만으로는 {nation['cas']['ranking']['damage']['auc']:.2f}(거의 구별하지 못함), 발생률을 곱하면 {nation['cas']['ranking']['both']['auc']:.2f}.",
        "한 건물의 미래를 맞힌다고 하지 않고, 조건이 같은 건물들의 순위를 매긴다고 말하기.",
        "발표에서는 인명피해를 1년 기준으로 먼저 보이고, 날씨보다 시간대를 앞세우기.",
        "'점수가 높다'보다 '어디까지 믿을 수 있는지 확인했다'를 결과의 중심에 두기. 배우지 않은 해의 화재, 무작위로 섞은 자료, 계산에 쓰지 않은 공식 통계로 확인한 것이 '신뢰성 검증'이라는 제목에 맞는 내용.",
    ]
    wording = [
        ["이 건물은 불이 날 확률이 87%다", "이 건물과 조건이 같은 건물들의 1년 위험은 전국 상위 몇 %다"],
        ["철골조 + 심야면 위험이 7배다", f"그 조건의 화재 {steel['total_fires']:,}건 가운데 {pct(steel['rate_prop'], 1)}가 큰 재산피해로 이어져 평균의 {steel['lift_prop']:.1f}배였다"],
        ["PCY로 1.67배 빨라졌다", f"PCY는 후보 쌍을 {pct(mining['basic']['all']['reduction'])} 줄였고 결과는 A-Priori와 같았다. 시간은 이 자료에서 A-Priori가 짧았다"],
        ["건조하고 바람이 강하면 위험이 급등한다", "습도와 풍속의 영향은 작았고 시간대의 영향이 컸다"],
        ["공식 안전등급 A", "건축물대장으로 확인할 수 있는 공식 기준 다섯 가지와 대조했다"],
        ["AI가 위험을 분석했다", "규칙과 과거 사례를 근거로 AI가 점검 문장을 썼고, 근거와 어긋난 답은 버렸다"],
    ]
    fire_data.save_json(ISSUES_NAME, {"n_data": n_data, "n_method": n_method, "issues": issues, "direction": direction, "wording": wording})
    print(f"저장: data/{ISSUES_NAME} (자료 {n_data}가지, 방법의 성질 {n_method}가지)")


if __name__ == "__main__":
    main()
