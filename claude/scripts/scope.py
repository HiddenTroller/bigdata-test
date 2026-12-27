"""앞의 판에 남아 있던 오류를 어떻게 없앴는지와, 이 지도가 답하지 않는 것을 정리한다. 숫자는 모두 data/의 결과에서 읽는다.

- removed: 앞의 판이 '고쳐도 남는다'고 적었던 것 가운데 이번에 없앤 것과, 없어졌다고 말할 수 있는 근거
- beyond:  지도가 답하지 않는 질문. 틀린 값을 보여 주는 것이 아니라 값을 내지 않는다. 답하려면 어떤 자료가 있어야 하는지도 적는다
- reading: 오류가 아니라 실험의 결과. 어떻게 읽어야 하는지 적는다

분석 리포트(report_lsh.html 9절)와 docs/없앤_오류와_범위.md가 이 파일의 결과를 그대로 보여 준다.
실행: python scripts/scope.py   →  data/scope.json   (다른 결과를 모두 만든 뒤에)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, load_json  # noqa: E402

SCOPE_NAME = "scope.json"


def pct(v: float, digits: int = 0) -> str:
    return f"{100 * v:.{digits}f}%"


def main() -> None:
    rules, report, sens, mining, lsh, occ, links, limits, small, more, outside = (
        load_json(f"{n}.json") for n in ("pcy_rules", "validation_report", "sensitivity", "mining", "lsh_benchmark", "occurrence", "building_links", "limits_check", "small_fires", "more_conditions", "outside_check")
    )
    meta, nation, matched = rules["metadata"], report["nation"]["targets"], limits["methods"][limits["best"]]
    inferred, arrival, used = links["inferred"], links["arrival"], occ["metadata"]
    cond = {t: sens["targets"][t]["conditions"] for t in TARGETS}
    before, lots = outside["fires2015"]["targets"], outside["gyeongnam"]
    ratio = lambda r: f"{r['expected'] / r['observed']:.2f}"  # noqa: E731
    on_map, grade_a = report["map"]["targets"], lambda r: f"{pct(r['grades'][0]['predicted'], 1)}와 {pct(r['grades'][0]['rate'], 1)}"
    by_chance = [t for t in TARGETS for r in (nation[t]["grades"][0],) if abs(r["expected"] - r["observed"]) <= 2 * r["error"]]  # 예상과 실제의 차이가 표준오차의 두 배 안
    fewer = [t for t in TARGETS if t not in by_chance]
    narrow = {k: next(r["share"] for r in more["reasons"][k]["reasons"] if "이격거리" in r["reason"]) for k in ("spread", "next_door")}
    cas = {r["name"]: r["auc"] for r in more["targets"]["cas"]}
    early = small["self_out"]
    equipment = [not v for v in fire_data.read_detail("자동소화설비").values()]
    building, finest = mining["basic"]["building"], max(mining["details"], key=lambda r: r["apriori_bytes"])
    steel = next(r for r in rules["pairs"] if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    alone = ", ".join(f"{i.split(':', 1)[1].split('(')[0]}만 맞으면 {pct(v, 1)}" for i, v in zip(steel["items"], steel["alone_prop"]))
    names = lambda get: ", ".join(f"{TARGET_NAMES[t]} {get(t)}" for t in TARGETS)  # noqa: E731

    removed: list[dict[str, str]] = [
        {"problem": "2024–2025년 화재가 어느 읍면동에서 났는지 모름",
         "how": "출동한 119안전센터, 현장까지의 거리, 층수·연면적·건축면적이 같은 건물이 있는 곳으로 읍면동마다의 확률을 구해 그만큼 나눠 셈. 읍면동 지도를 2020–2025년으로 넓힘",
         "check": f"답을 아는 {inferred['tried_on'][0]}–{inferred['tried_on'][-1]}년 화재 {inferred['n']:,}건으로 시험해 {pct(inferred['right'], 1)}를 맞힘. 구역마다 더한 건수는 실제와 상관 {inferred['counts']['correlation']:.2f}, 어긋난 정도의 중앙값 {pct(inferred['counts']['median_off'], 1)}"},
        {"problem": "같은 화재라도 시도마다 피해를 다르게 적음",
         "how": "용도, 연면적, 번진 범위, 불을 끄는 데 걸린 시간이 모두 같은 화재끼리 견줘 시도마다의 배율을 구하고 금액을 맞춤",
         "check": f"지도에 쓰는 {limits['known_years'][0]}–{limits['known_years'][-1]}년 화재에서 시도마다의 차이가 {limits['map']['before']['all']:.2f}배에서 {limits['map']['after']['all']:.2f}배로 (우연히 벗어나는 몫을 뺀 값, 1이면 차이 없음). 배율을 구할 때 쓰지 않은 해에는 {matched['confirmed_on']['all']:.2f}배가 남으므로, 새 자료를 넣을 때마다 배율을 다시 구함"},
        {"problem": "대장과 화재 기록이 같은 건물을 다르게 적어 지도의 점수가 어긋남",
         "how": "화재 기록으로 배운 가중치를 옮겨 쓰지 않고, 화재를 대장의 건물에 이어 놓은 뒤 대장에 적힌 조건으로 새로 배움. '불이 났을 때'와 '1년 동안' 모두 그렇게 함. 가장 위험하게 매긴 건물의 1년 값이 부풀려진 만큼도 재어 당김",
         "check": f"배우지 않은 두 해의 화재에서 확산 A등급의 예상과 실제가 {grade_a(on_map['burn']['recorded'])}이던 것이 {grade_a(on_map['burn'])}로 맞음 (재산피해 {grade_a(on_map['prop'])}, 인명피해 {grade_a(on_map['cas'])}). 1년 위험이 전국 상위 1%인 건물의 예상 ÷ 실제는 {names(lambda t: ratio(nation[t]['recorded']['grades'][0]) + ' → ' + ratio(nation[t]['grades'][0]))}."
                  + (f" {', '.join(TARGET_NAMES[t] for t in by_chance)}에 남은 차이는 우연히 흔들리는 폭 안에 있음." if by_chance else "")
                  + "".join(f" {TARGET_NAMES[t]}은 그 두 해에 피해가 난 화재의 비율이 {pct(report['targets'][t]['base_rate_train'], 1)}에서 {pct(report['targets'][t]['base_rate_test'], 1)}로 바뀌었고, 위험을 높게 매긴 건물에서 더 달라졌음." for t in fewer)},
        {"problem": "소방대가 얼마나 빨리 오는지, 옆 건물과 얼마나 떨어져 있는지 보지 않음",
         "how": f"동네마다 지난 화재의 신고 접수부터 도착까지 걸린 시간을 평균해 조건에 넣음 (전국 평균 {arrival['mean']:.1f}분). 옆 건물까지의 거리는 지도에서 건물의 모양으로 재어 보여 줌",
         "check": f"이 조건을 빼면 교차검증 AUC가 재산피해 {cond['prop']['지금']:.3f} → {cond['prop']['소방대 도착을 뺌']:.3f}, 확산 {cond['burn']['지금']:.3f} → {cond['burn']['소방대 도착을 뺌']:.3f}. 소방서가 적은 번진 사유에서 건물 사이가 좁았던 것은 {pct(narrow['spread'])}, 옆 건물까지 번진 화재에서는 {pct(narrow['next_door'])}"},
        {"problem": "불이 소방대가 끄기 전에 꺼졌는지 알 수 없음",
         "how": "'소방청_화재 정보'의 진압결과를 조사서번호로 이음. '자체진화'로 적힌 화재만 골라 볼 수 있고, 건물마다 조건이 비슷한 화재의 몇 %가 일찍 꺼졌는지 보여 줌",
         "check": f"2021년부터의 건축물 화재 {early['n']:,}건에 적혀 있고(빈칸 {pct(early['blank'], 1)}) 그 가운데 {pct(early['share'], 1)}가 자체진화. 전에는 도착하자마자 다 꺼진 화재로 어림했는데, 맞춰 보니 자체진화의 {pct(early['guess']['found'])}만 찾아내던 것이라 버림"},
        {"problem": "AI가 근거 없는 문장을 쓸 수 있음",
         "how": "AI가 문장을 쓰지 않게 함. 점검 문장은 자료의 값을 정해진 틀에 넣어 만들고, AI는 그 가운데 먼저 볼 것을 번호로 고름",
         "check": "AI가 무엇을 답하든 화면의 문장은 모두 프로그램이 만든 후보에서 나온다는 것을 자동화 테스트로 확인"},
        {"problem": "2024–2025년 화재를 되풀이해 본 뒤라 처음 보는 자료의 결과가 아님",
         "how": f"만드는 동안 한 번도 쓰지 않은 자료 두 가지로 다시 확인: 2015년 전국 건물 화재 {outside['fires2015']['fires']:,}건, 경상남도의 대지마다 불이 났는지 적힌 2014–2018년 자료 {lots['lots']:,}곳",
         "check": f"같은 조건(장소와 소방대 도착)만 주면 2015년의 AUC는 재산피해 {before['prop']['before']['auc']:.3f}, 인명피해 {before['cas']['before']['auc']:.3f}로 2024–2025년의 {before['prop']['later']['auc']:.3f}, {before['cas']['later']['auc']:.3f}과 비슷함"},
        {"problem": "건물 한 동에 불이 날 가능성을 말하지 못함",
         "how": "건물마다 '한 해에 불이 날 가능성 몇 %'를 적음. 용도, 크기, 지은 때, 시도가 같은 건물들의 평균임",
         "check": f"번지까지 아는 경상남도 자료에서 건물이 하나뿐인 대지 {lots['single']:,}곳을 보면, 불이 난 정도가 연면적 {lots['by_area'][0]['label'].replace('미만', ' 미만')}에서 평균의 {lots['by_area'][0]['actual']}배, {lots['by_area'][-1]['label'].replace('이상', ' 이상')}에서 {lots['by_area'][-1]['actual']}배. 이 지도의 예상은 {lots['by_area'][0]['expected']}배와 {lots['by_area'][-1]['expected']}배"},
    ]
    beyond: list[dict[str, str]] = [
        {"question": "컨테이너와 비닐하우스는 얼마나 위험한가",
         "why": f"건축물대장에 없는 건물이라 몇 동인지 알 수 없음. 이런 건물에서 난 화재가 {pct(1 - used['n_used'] / used['n_building_fires'], 1)}",
         "here": f"건물 수에도 화재 수에도 넣지 않음 (1만 동당 {used['recorded_rate']:.1f}건 → {used['used_rate']:.1f}건). 대장에 있는 건물의 값은 이 때문에 치우치지 않음",
         "needs": "지자체의 가설건축물 축조신고 자료"},
        {"question": "불이 나면 누가 다칠까",
         "why": f"사람이 다치는지는 그때 누가 어디에 있었는지에 달려 있음. 화재 기록에서 쓰지 않던 칸을 모두 넣어도 교차검증 AUC가 {cas['지금']:.3f}에서 {cas[more['every']]:.3f}까지만 오르고, 어느 시군구인지를 그대로 넣어도 {cas[more['region']]:.3f}. 고령 인구나 업소 수 같은 지역 통계를 붙여도 크게 나아지기 어려움",
         "here": f"'불이 났을 때'의 인명피해 점수는 순위가 약하다고 적고, 1년 기준(전국 건물에서 AUC {nation['cas']['ranking']['both']['auc']:.3f})을 먼저 보여 줌",
         "needs": "건물에 있던 사람의 나이와 위치, 경보기가 울렸는지를 적은 조사 자료"},
        {"question": "이 건물에 소화기와 스프링클러가 있나",
         "why": f"화재 기록의 자동소화설비 칸은 {pct(sum(equipment) / len(equipment))}가 비어 있고 대장에는 칸이 없음",
         "here": "점수에 넣지 않음. 층수, 면적, 용도로 확인할 수 있는 공식 기준 다섯 가지에 해당하는지만 보여 줌",
         "needs": "소방청의 특정소방대상물 자료"},
        {"question": "불이 건물 안에서 시작됐나",
         "why": "발화 지점이 실내인지 적는 칸이 세 원자료 어디에도 없음. 발화층은 모든 건물 화재에 적혀 있어 근거가 되지 못함",
         "here": "일찍 꺼졌거나 피해가 작다는 이유로 실내 화재라고 부르지 않음",
         "needs": "발화 지점이 적힌 화재조사서 원본"},
    ]
    reading: list[dict[str, str]] = [
        {"result": "PCY가 A-Priori보다 오래 걸림",
         "why": f"자주 나온 항목이 {len(meta['frequent_items'])}개라 가능한 쌍이 {building['possible_pairs']:,}개뿐임. 쌍을 버킷에 세는 시간이 후보를 줄인 이득보다 큼 (A-Priori {building['seconds']['apriori']['mean']:.2f}초, PCY {building['seconds']['pcy']['mean']:.2f}초)",
         "how": f"찾은 쌍은 두 방법이 똑같음. 항목을 {finest['items']:,}종으로 나누고 최소 지지도를 {pct(finest['support'], 1)}로 낮추면 PCY의 메모리가 {finest['apriori_bytes'] / finest['pcy_bytes']:.0f}분의 1"},
        {"result": "LSH가 줄여 주는 시간이 작음",
         "why": f"화재 {lsh['n_fires']:,}건은 같은 용도끼리 모두 비교해도 {lsh['exact']['median_ms']:.1f}ms면 끝남 (LSH {lsh['chosen']['median_ms']:.1f}ms)",
         "how": f"재현율은 {pct(lsh['chosen']['recall'], 1)}. 기록이 적은 용도는 처음부터 모두 비교하고, 화면에서 LSH를 끌 수 있음"},
        {"result": "습도와 풍속의 영향이 작음",
         "why": f"둘을 빼도 재산피해의 교차검증 AUC가 {cond['prop']['지금']:.4f}에서 {cond['prop']['습도·풍속을 뺌']:.4f}로 거의 같음",
         "how": "건물 화재에서는 날씨보다 시간대를 봄. 날씨가 중요한 임야 화재는 이 분석에 들어 있지 않음"},
        {"result": "규칙은 원인이 아님",
         "why": "일어난 화재를 모아 본 자료라, 조건을 바꾸면 어떻게 되는지는 알 수 없음",
         "how": f"'이 조건 때문에'가 아니라 '이런 화재에서 더 잦았다'로 읽음 (철골조와 심야가 함께면 {pct(steel['rate_prop'], 1)}, {alone})"},
    ]
    direction = [
        "제목과 방법(A-Priori·PCY, 본페로니, MinHash·LSH, 결정 트리 비교)은 그대로 두기.",
        f"'건물 화재 위험도'를 '1년 동안의 발생률 × 불이 났을 때의 피해율'로 정의하기. 전국 건물 속 인명피해 AUC가 피해율만으로는 {nation['cas']['ranking']['damage']['auc']:.3f}, 발생률을 곱하면 {nation['cas']['ranking']['both']['auc']:.3f}.",
        "한 건물의 미래를 맞힌다고 하지 않고, 조건이 같은 건물들의 평균과 순위를 보여 준다고 말하기.",
        "발표에서는 1년 기준을 먼저 보이고, 날씨보다 시간대를 앞세우기.",
        "'점수가 높다'보다 '어디까지 믿을 수 있는지 확인했다'를 결과의 중심에 두기. 배우지 않은 해의 화재, 무작위로 섞은 자료, 만드는 동안 보지 않은 2015년 화재로 확인한 것이 '신뢰성 검증'이라는 제목에 맞는 내용.",
    ]
    wording = [
        ["이 건물은 불이 날 확률이 87%다", "이 건물과 조건이 같은 건물에서 한 해에 불이 날 가능성은 0.4%이고, 1년 위험은 전국 상위 몇 %다"],
        ["철골조 + 심야면 위험이 7배다", f"그 조건의 화재 {steel['total_fires']:,}건 가운데 {pct(steel['rate_prop'], 1)}가 큰 재산피해로 이어져 평균의 {steel['lift_prop']:.1f}배였다"],
        ["PCY로 1.67배 빨라졌다", f"PCY는 후보 쌍을 {pct(mining['basic']['all']['reduction'])} 줄였고 결과는 A-Priori와 같았다. 시간은 이 자료에서 A-Priori가 짧았다"],
        ["건조하고 바람이 강하면 위험이 급등한다", "습도와 풍속의 영향은 작았고 시간대의 영향이 컸다"],
        ["공식 안전등급 A", "건축물대장으로 확인할 수 있는 공식 기준 다섯 가지와 대조했다"],
        ["AI가 위험을 분석했다", "프로그램이 자료의 값으로 만든 점검 문장 가운데 먼저 볼 것을 AI가 골랐다"],
    ]
    fire_data.save_json(SCOPE_NAME, {"removed": removed, "beyond": beyond, "reading": reading, "direction": direction, "wording": wording})
    print(f"저장: data/{SCOPE_NAME} (없앤 것 {len(removed)}가지, 지도가 답하지 않는 것 {len(beyond)}가지, 읽는 법 {len(reading)}가지)")


if __name__ == "__main__":
    main()
