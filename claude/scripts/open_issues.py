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

from scripts import fire_data, metrics  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, load_json  # noqa: E402

ISSUES_NAME = "open_issues.json"


def pct(v: float, digits: int = 0) -> str:
    return f"{100 * v:.{digits}f}%"


def won(thousand: float) -> str:
    return f"{int(thousand // 10):,}만 원"


def main() -> None:
    rules, report, sens, mining, lsh, occ, regions, limits, small = (load_json(f"{n}.json") for n in ("pcy_rules", "validation_report", "sensitivity", "mining", "lsh_benchmark", "occurrence", "regions", "limits_check", "small_fires"))
    meta, T, nation = rules["metadata"], report["targets"], report["nation"]["targets"]
    was, now = (limits["methods"][k]["confirmed_on"]["gap"] for k in ("recorded", limits["best"]))
    blank = next(r["share"] for r in small["first_aid"]["rows"] if r["name"] == "빈칸")
    equipment = [not v for v in fire_data.read_detail("자동소화설비").values()]
    building, finest = mining["basic"]["building"], max(mining["details"], key=lambda r: r["apriori_bytes"])
    left, cond = occ["metadata"]["left_out"], sens["targets"]["prop"]["conditions"]
    steel = next(r for r in rules["pairs"] if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    places = regions["sgg"]["rows"]
    # 비슷한 지역끼리만 견준다: 구는 구끼리, 시는 시끼리, 군은 군끼리
    alike = {kind: [r for name, r in places.items() if name.endswith(kind)] for kind in "구시군"}
    aging = ", ".join(f"{kind}끼리 {metrics.spearman([r['old_share'] for r in rows], [r['year']['fires'] for r in rows]):.2f}" for kind, rows in alike.items())
    methods = [r["auc"] for r in T["cas"]["methods"].values()]
    both = ", ".join(f"{TARGET_NAMES[t]} {nation[t]['ranking']['both']['auc']:.3f}" for t in TARGETS)
    alone = " · ".join(f"{i.split(':', 1)[1].split('(')[0]}만 {pct(v, 1)}" for i, v in zip(steel["items"], steel["alone_prop"]))

    issues: list[dict[str, Any]] = [
        {"kind": "공개 자료에 없는 값", "rows": [
            {"problem": "건물 한 동에 불이 날 확률",
             "why": "화재 기록에 번지가 없어 어느 건물의 화재인지 알 수 없음. 공식 건물 수도 용도·층수·면적 표가 따로 있음",
             "now": f"확률이라고 부르지 않고, 조건이 같은 건물 1만 동의 연간 건수와 전국 순위로 표시. 시험 기간 전국 건물 AUC {both}",
             "fix": "건축HUB '대용량 제공'에서 건축물대장 표제부 전체를 받아 조건별 건물 수를 직접 셈. 읍면동·용도·층수·연면적이 모두 같은 건물이 한 동뿐인 화재는 건물까지 이을 수 있음"},
            {"problem": "구조·지붕에 따라 불이 더 자주 나는지",
             "why": "국토교통 통계누리에 시도별 구조·지붕 표가 없음",
             "now": "용도·층수·면적이 같으면 불이 나는 빈도는 같다고 봄. 구조와 지붕은 피해율에만 반영",
             "fix": "위의 표제부 전체 파일에 구조·지붕이 있어 함께 해결됨"},
            {"problem": "사람이 다칠 화재를 가려내기",
             "why": "거주자 나이, 안에 사람이 있었는지, 경보기와 대피로가 자료에 없음",
             "now": f"불이 났을 때의 AUC는 {T['cas']['methods']['map']['auc']:.3f}이고, 견준 방법 {len(methods)}가지의 최댓값도 {max(methods):.3f}. 1년 기준으로는 {nation['cas']['ranking']['both']['auc']:.3f}",
             "fix": "읍면동 고령 인구 비율과 다중이용업소 명단을 붙이면 나아질 수 있음. 그 전에는 1년 기준으로 봄"},
            {"problem": "노후도·건물 간격·소방시설의 영향",
             "why": f"화재 기록에 사용승인일이 없음. 소방시설 칸은 2021년부터 있지만 자동소화설비의 {pct(sum(equipment) / len(equipment))}가 빈칸이라, 시설이 없는 것인지 적지 않은 것인지 알 수 없음",
             "now": f"점수에 넣지 않고 참고 정보로만 표시. 30년 이상 건축물이 많은 시군구일수록 연면적당 화재가 많은 편이지만(순위 상관 {aging}), 작은 건물이 많은 곳이라는 차이와 구별할 수 없음",
             "fix": "표제부의 사용승인일로 시군구·용도·면적이 같은 건물끼리 견줌. 소방시설은 소방청의 소방대상물 자료를 붙여야 함"},
            {"problem": "읍면동마다의 화재 통계",
             "why": "분석에 쓴 원자료에 시군구까지만 있음",
             "now": "읍면동은 경계만 그리고 색은 시군구 값으로 칠함",
             "fix": "소방청의 '지역별 화재피해 현황' API에는 읍면동이 있음(2019–2023년). 신고 시각·소방서·피해액·사상자가 모두 같은 화재끼리 이으면 됨"},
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
            {"problem": "건축물대장의 빈칸",
             "why": "브이월드에는 지붕이 없고, 대장과 이어지지 않는 건물이 있음",
             "now": "조건이 같은 과거 화재의 비율로 평균하고 점수 범위를 표시. 아는 값을 넣으면 다시 계산",
             "fix": "건축HUB 키로 지붕을 채우고, 현장에서 확인한 값을 입력"},
            {"problem": f"발생률 계산에서 빠진 화재 {pct(1 - occ['metadata']['n_used'] / occ['metadata']['n_building_fires'], 1)}",
             "why": f"'기타 건축물'·작업장처럼 건축법의 용도와 이을 수 없는 화재 {left['용도를 대응시킬 수 없음 (기타 건축물, 작업장 등)']:,}건, 층수나 연면적이 없는 화재 {left['층수나 연면적 기록이 없음']:,}건, 대장에 없는 시설 {left['대장에 없는 시설 (주거용 비닐하우스·컨테이너)']:,}건",
             "now": f"뺀 만큼 발생률이 실제보다 낮음 (1만 동당 {occ['metadata']['mean_rate']:.1f}건 가운데 {occ['metadata']['used_rate']:.1f}건만 반영)",
             "fix": "표제부 전체 파일에서 같은 분류의 건물 수를 세면 대부분 넣을 수 있음"},
        ]},
        {"kind": "방법의 성질", "rows": [
            {"problem": "PCY가 A-Priori보다 느림",
             "why": f"자주 나온 항목이 {len(meta['frequent_items'])}개라 가능한 쌍이 {building['possible_pairs']:,}개뿐임. 쌍을 버킷에 세는 시간이 후보를 줄인 이득보다 큼",
             "now": f"시간과 메모리를 그대로 공개 (건축물 화재 A-Priori {building['seconds']['apriori']['mean']:.2f}초, PCY {building['seconds']['pcy']['mean']:.2f}초). 두 결과가 같은지 매번 확인",
             "fix": f"항목이 많아지면 유리해짐. 항목을 {finest['items']:,}종으로 나누고 최소 지지도를 {pct(finest['support'], 1)}로 낮춘 실험에서는 메모리가 {finest['apriori_bytes'] / finest['pcy_bytes']:.0f}분의 1로 줄었음"},
            {"problem": "LSH의 시간 이득이 작음",
             "why": f"화재 {lsh['n_fires']:,}건은 같은 용도끼리 모두 비교해도 {lsh['exact']['median_ms']:.1f}ms면 끝남 (LSH {lsh['chosen']['median_ms']:.1f}ms)",
             "now": f"재현율 {pct(lsh['chosen']['recall'], 1)}와 시간을 함께 공개. 기록이 적은 용도는 처음부터 모두 비교하고, 화면에서 LSH를 끌 수 있음",
             "fix": "건물 수백만 동끼리 비교하는 문제로 넓히면 이득이 커짐"},
            {"problem": "습도·풍속의 영향이 작음",
             "why": f"둘을 빼도 재산피해 교차검증 AUC가 {cond['지금']:.3f}에서 {cond['습도·풍속을 뺌']:.3f}로 거의 같음",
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
    count = sum(len(g["rows"]) for g in issues)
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
    fire_data.save_json(ISSUES_NAME, {"n": count, "issues": issues, "direction": direction, "wording": wording})
    print(f"저장: data/{ISSUES_NAME} ({count}가지)")


if __name__ == "__main__":
    main()
