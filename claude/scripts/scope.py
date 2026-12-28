"""앞의 판에 남아 있던 오류를 어떻게 없앴는지와, 이 지도가 답하지 않는 것을 정리한다. 숫자는 모두 data/의 결과에서 읽는다.

- review:  704f2b5 판을 검토한 글(2026년 12월 28일)이 짚은 스물한 가지. 하나씩 재현해 본 결과와 고친 내용
- removed: 그 앞의 판이 '고쳐도 남는다'고 적었던 것 가운데 없앤 것과, 없어졌다고 말할 수 있는 근거
- beyond:  지도가 답하지 않는 질문. 틀린 값을 보여 주는 것이 아니라 값을 내지 않는다. 답하려면 어떤 자료가 있어야 하는지도 적는다
- reading: 오류가 아니라 실험의 결과. 어떻게 읽어야 하는지 적는다

분석 리포트(report_lsh.html 9절)와 docs/없앤_오류와_범위.md가 이 파일의 결과를 그대로 보여 준다 (review는 문서에만 싣는다).
실행: python scripts/scope.py   →  data/scope.json   (다른 결과를 모두 만든 뒤에)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, shown  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS  # noqa: E402

SCOPE_NAME = "scope.json"


def pct(v: float, digits: int = 0) -> str:
    return shown.pct(v, digits)


def reviewed() -> list[dict[str, str]]:
    """검토한 글의 스물한 가지: 짚은 것, 고친 것, 고친 뒤에 확인한 값. 번호는 그 글의 번호이고 tests/test_review.py의 시험 이름과 같다."""
    report, occ, links, limits, outside, towns, check, lsh = (shown.load(f"{n}.json") for n in ("validation_report", "occurrence", "building_links", "limits_check", "outside_check", "regions", "lsh_check", "lsh_benchmark"))
    nation, on_map, blank, placed = report["nation"], report["map"]["targets"], report["selection"]["blank"], occ["metadata"]["placed"]
    compared, leak = shown.load("annual_model.json")["metadata"]["compared"], shown.load("leak_check.json")
    looks, tried, linked, lots, emd, new = links["looks"], links["inferred"], links["linked"]["recent"], outside["gyeongnam"], towns["emd"], check["new_queries"]["overall"]
    names = lambda get: ", ".join(f"{TARGET_NAMES[t]} {get(t)}" for t in TARGETS)  # noqa: E731
    gain = lambda *want: next(r for r in looks["rows"] if set(r["looks"]) == set(want))  # noqa: E731
    auc = lambda t: f"{nation['targets'][t]['ranking']['both']['auc']:.4f}"  # noqa: E731
    loss = lambda t: f"{blank[t]['year']['empty']:.4f} / {blank[t]['year']['average']:.4f}"  # noqa: E731
    again = lambda t: "{n}개 가운데 {fisher_again}개와 {both_again}개".format(**report["targets"][t]["retention"]["passed"])  # noqa: E731
    base, frame, by_size, cost, big, moved = gain("era", "use"), gain("era", "use", "frame"), tried["counts"]["by_size"], on_map["prop"]["ways"], lots["by_area"][-1], limits["moved"]
    some = sum(linked[k] for k in ("one", "alike", "several"))
    rows = [
        ("조건에 맞는 건물이 있어도 0으로 나눌 수 있음", "관측 기간에 건물이 없던 칸은 건물 수의 표에서 뺌. 그 시도에 조건이 같은 건물이 없으면 전국의 값을 쓰고, 전국에도 없으면 그 건물에만 '계산 불가'를 돌려줌", "시도·용도·층수·연면적의 조합 6,426가지를 모두 넣어도 멈추지 않음"),
        ("대장의 빈칸을 전국 계산과 지도가 다르게 다룸", f"전국 건물에도 지도와 같은 함수로 값을 매김. 빈칸은 조건이 같은 건물에서 난 화재의 비율대로 평균하고, 값을 낼 수 없는 {nation['excluded']['buildings']:,}동은 0으로 치지 않고 순위에서 뺌. 등급의 경계와 성능표를 모두 다시 만듦",
         f"전국 {compared['buildings']:,}동(빈칸이 있는 {compared['with_blanks']:,}동 포함)을 지도가 쓰는 함수로 모두 다시 매겨 보니 점수나 등급이 다른 건물이 {compared['different']:,}동. 앞의 판에서는 재산피해 91,196동, 인명피해 69,329동, 확산 182,588동의 등급이 달랐음. 전국 건물의 AUC는 {names(auc)}. 빈칸으로 두는 방법과 견주면 2020–2023년에서 한 해씩 빼고 잰 로그 손실이 거의 같음 (빈칸으로 둘 때 / 평균할 때: {names(loss)})"),
        ("보고한 화재 수에 배우지 않은 화재가 들어 있음", f"화재를 그 기간에 건물이 있던 칸에만 놓음. 같은 화재의 다른 칸으로 옮긴 몫 {placed['moved']:.1f}건, 놓을 칸이 없어 시도 전체에 나눈 몫 {placed['misfit']:.1f}건, 층수나 연면적이 없어 그렇게 한 몫 {placed['no_size']:,.1f}건을 결과에 적음. 화면의 안내도 '시도를 모름'과 '용도·층수·연면적을 모름'으로 나눔", f"나눠 놓은 것을 모두 더하면 센 화재 수({placed['total']:,.1f}건)와 같음"),
        ("한 대장의 공장 정보가 이름이 같은 옆 건물에도 붙음", "한 번 붙인 대장은 그 뒤의 모든 차례에서 뺌. 이름만 같고 크기가 두 배 넘게 다르거나, 크기를 견줄 수 없는데 이름이 다르거나, 여럿 가운데 남았을 뿐인 대장은 붙이지 않음. 마지막에 겹친 것이 없는지 다시 확인", "이름, 동, 크기를 아무렇게나 섞은 대지 500곳에서 대장 한 건이 두 건물에 붙은 일이 없음"),
        ("중정이 있는 건물 한 동을 두 동으로 셈", "바닥면적에서 안뜰을 빼고, 위치를 건물 안의 한 점으로 잡음. 두 도형이 겹치는지는 넓이로도 확인", "중정이 있는 건물과 ㄱ자 건물이 한 동으로 합쳐지고, 안뜰에 선 다른 건물과는 합쳐지지 않음"),
        ("직접 넣은 용도와 대장의 용도가 한 계산에 섞임", "대장에 적힌 값은 화재 통계에 같은 분류가 없어도 바꿔 넣지 못하게 함. 빈칸에 넣은 값은 발생률, 피해율, 공식 기준에 똑같이 쓰임", "빈칸에 '공장'을 넣은 결과가 대장에 공장으로 적힌 건물의 결과와 같음"),
        ("직접 입력한 값이 표(CSV)와 점검 목록에서 사라짐", "대장의 값과 넣은 값을 따로 보관하고, 카드·표·점검 목록이 '계산에 쓴 값'과 그 출처를 함께 읽음. 되돌리면 셋 다 돌아감", "실제 브라우저에서 저장한 표의 조건만으로 모든 건물의 점수를 다시 내서 표의 점수와 같은 것을 확인"),
        ("시연 구역을 벗어나도 앞의 35동이 저장됨", "건물 수를 세는 것, 눈금자, 표가 모두 지금 화면에 보이는 건물만 씀. 보이는 건물이 없으면 저장 단추를 끔", "실제 브라우저로 지도를 옮겨 확인"),
        ("발생률에 무엇을 넣을지 고를 때 시험 연도를 다시 봄", f"2020–2023년에서 한 해씩 빼고 잰 값만으로 고름. 그래서 앞의 판이 뺐던 골조가 들어감 ({base['chosen_on']:+.1f} → {frame['chosen_on']:+.1f}). 2024–2025년의 값({base['confirmed_on']:+.1f} → {frame['confirmed_on']:+.1f})은 적기만 함. 두 해의 성능은 '내부 비교'라고 부름", f"고르는 함수에 2024–2025년의 값을 아예 주지 않아도 같은 것을 고름. 그 두 해의 화재 {leak['mixed_fires']:,}건의 피해와 조건을 뒤섞어 넣고 규제 세기와 발생률의 칸 나누기를 다시 골라도, 고른 값과 근거 숫자 {leak['compared']:,}개가 모두 같음"),
        ("읍면동 정답률에 설정을 고를 때 본 화재가 들어 있음", f"설정은 채점하지 않는 해로 고름 ({tried['tried_on'][0]}년은 {tried['tried_on'][1]}년으로 고른 값으로, {tried['tried_on'][1]}년은 {tried['tried_on'][0]}년으로 고른 값으로 채점). 건수의 오차는 구역의 크기마다 적음",
         f"{pct(tried['right'], 2)}를 맞힘. 건수가 어긋난 정도의 중앙값은 " + ", ".join(f"화재 {r['label']}인 구역 {r['off']}건({pct(r['off_share'], 1)})" for r in by_size[1:])),
        ("대장에 이어진 화재도 건물 하나로 가려지지 않을 수 있음", f"2024–2025년 화재 {report['n_test']:,}건을 넷으로 나눠 적음: 건물 하나로 가려진 것 {linked['one']:,}건, 조건이 같은 여러 건물 {linked['alike']:,}건, 조건이 다른 여러 건물 {linked['several']:,}건, 못 이은 것 {linked['none']:,}건. 성능도 이어진 화재만으로 잰 값을 나란히 적음",
         f"이어진 {some:,}건 가운데 {pct(linked['several'] / some)}는 조건이 다른 여러 건물에 나뉨. 1년 인명피해의 AUC는 보정한 값 {nation['targets']['cas']['ranking']['both']['auc']:.3f}, 이어진 화재만 {nation['targets']['cas']['linked_only']['auc']:.3f}, 건물이 하나로 가려진 화재만 {nation['targets']['cas']['one_home']['auc']:.3f}"),
        ("A등급의 '실제 비율'이 무게를 주는 방법에 따라 달라짐", "'가중 추정 비율'로 바꿔 부르고, 실제로 이어진 화재 수와 다른 방법으로 잰 값을 함께 적음",
         f"재산피해 A등급은 지도의 방법 {pct(cost['apart']['grades'][0]['rate'], 1)}, 피해를 구별하지 않고 채우면 {pct(cost['together']['grades'][0]['rate'], 1)}, 이어진 화재만 세면 {pct(cost['linked']['grades'][0]['rate'], 1)}. 대장의 건물에서 난 화재의 피해율은 잇지 않아도 셀 수 있는데({pct(on_map['prop']['registered_rate'], 2)}), 전체의 비율이 이것과 맞는 것은 지도의 방법뿐임 ({pct(cost['apart']['observed'], 2)}, {pct(cost['together']['observed'], 2)}, {pct(cost['linked']['observed'], 2)})"),
        ("처음 통과한 규칙과 '다시 유의'의 판정 조건이 다름", "다시 검정할 때도 피셔 검정과 층화 검정을 모두 하고, 두 결과를 나란히 적음. 향상도가 1을 넘은 것과 유의한 것도 따로 적음",
         "2024–2025년에 피셔 검정을 다시 통과한 규칙과 두 검정을 모두 통과한 규칙은 " + names(again)),
        ("시도를 맞춘 재산피해에 자산 가치의 차이도 섞일 수 있음", "'시도 보정 재산피해'라고 밝히고, 보정 전후를 시도마다 적음. 번진 범위만, 시간만 맞춘 비교에서도 용도를 같은 구분(대분류)으로 맞춤", f"물가만 맞춘 전국 상위 5%와 견주면 {moved['out']:,}건이 빠지고 {moved['in']:,}건이 들어옴 (부산 {limits['sido']['부산광역시']['hits_price']} → {limits['sido']['부산광역시']['hits_after']}건, 제주 {limits['sido']['제주특별자치도']['hits_price']} → {limits['sido']['제주특별자치도']['hits_after']}건). 용도의 구분을 맞춘 뒤에도 고른 방법은 같음"),
        ("건물 수가 빠진 대지도 '한 동'으로 셀 수 있음", "건물 수가 정확히 1로 적힌 대지만 쓰고, 뺀 대지를 까닭마다 적음", f"원본을 열어 세어 보니 건물 수가 비었거나 0인 대지는 {sum(lots['left_out'].get(k, 0) for k in ('건물 수가 비어 있음', '0동으로 적힘'))}곳이라 쓴 대지는 {lots['single']:,}곳 그대로임. 여러 동인 대지 {lots['left_out'].get('여러 동', 0):,}곳을 뺐음"),
        ("경상남도의 17.3배와 연간 1,778곳을 잘못 읽을 수 있음", f"{big['actual']}배는 '표본에서 불이 난 대지 ÷ 나지 않은 대지'를 전체와 견준 비(표본 오즈의 비)라고 적음. 5년 동안 불이 난 대지 수를 다른 시기의 화재 건수와 견주던 것은 없앰", f"발생률의 AUC {lots['auc']:.4f}, 연면적만 쓰면 {lots['auc_area_only']:.4f}. 차이의 95% 구간이 {lots['auc_gap']['ci95'][0]:+.4f}에서 {lots['auc_gap']['ci95'][1]:+.4f}이라 {'더 낫다고 할 수 없음' if lots['auc_gap']['ci95'][0] <= 0 else '조금 나음'}"),
        ("한 해의 예상 건수를 불이 날 확률로 표시함", "건물 1만 동에서 한 해에 예상되는 건수만 적음. 첫 줄은 세부 용도, 지은 때, 골조의 배수를 곱하기 전의 '기준값'이라고 적음", "화면, 표, 문서에 '불이 날 확률'이나 '가능성 몇 %'라는 말이 없음"),
        ("읍면동 카드에 0건과 양수 비율이 함께 보임", "건수를 '추정 0.4건'처럼 소수로 적음. 95% 구간에 화재를 확률로 나눠 센 데서 오는 흔들림을 더함", f"구역 {emd['interval']['units']}곳에서 배분을 {emd['interval']['draws']:,}번 다시 뽑아 보니 구간이 평균 {emd['interval']['drawn']:.2f}배로 넓어짐. 더한 계산식으로는 {emd['interval']['formula']:.2f}배"),
        ("대장에 건물이 없는 구역에도 1년 값이 나옴", "대장에 건물이 없는 구역은 1년 값과 등급을 비우고, 화재 기록이 없는 구역은 두 값을 모두 비움. 시군구의 값은 참고로 따로 적음", f"건물이 없는 구역 {emd['blank']['no_homes']}곳, 화재 기록이 없는 구역 {emd['blank']['no_fires']}곳은 지도에서 색을 칠하지 않고 '값 없음'이라고 적음"),
        ("확산의 제목에 여러 층으로 번진 화재가 빠짐", "화면, 표, 보고서, 문서에서 모두 '여러 층·건물 전체·옆 건물로 번짐'으로 적음", "자료에서 세는 세 범주와 이름이 같음"),
        ("비슷한 화재 검색의 시험이 지도와 다른 용도로 찾음", "시험도 지도와 같은 함수로 용도를 고름. 사례를 찾으며 견준 수와, 발화요인을 세려고 견준 수를 나눠 적음. 두 번 하던 유사도 계산은 한 번으로 합침",
         f"번호까지 같은 화재를 찾은 비율 {pct(new['automatic_same_id'], 2)}. 질의 {new['n']}개 가운데 LSH를 쓴 것은 {new['through_lsh']['n']}개이고, 그것만으로는 {pct(new['through_lsh']['automatic_same_id'], 2)}"),
    ]
    return [{"no": f"{k:02d}", "problem": problem, "how": how, "check": done} for k, (problem, how, done) in enumerate(rows, 1)]


def main() -> None:
    rules, report, sens, mining, lsh, occ, links, limits, small, more, outside = (
        shown.load(f"{n}.json") for n in ("pcy_rules", "validation_report", "sensitivity", "mining", "lsh_benchmark", "occurrence", "building_links", "limits_check", "small_fires", "more_conditions", "outside_check")
    )
    meta, nation, matched = rules["metadata"], report["nation"]["targets"], limits["methods"][limits["best"]]
    inferred, arrival, used = links["inferred"], links["arrival"], occ["metadata"]
    few, many = inferred["counts"]["by_size"][1], inferred["counts"]["by_size"][-1]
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
         "check": f"답을 아는 {inferred['tried_on'][0]}–{inferred['tried_on'][-1]}년 화재 {inferred['n']:,}건으로 시험해 {pct(inferred['right'], 1)}를 맞힘. 구역마다 더한 건수는 실제와 상관 {inferred['counts']['correlation']:.2f}. 어긋난 정도의 중앙값은 화재 {few['label']}인 구역에서 {pct(few['off_share'])}, {many['label']}인 구역에서 {pct(many['off_share'], 1)}. 화재가 적은 구역은 지도에서 시군구의 값에 가깝게 칠함"},
        {"problem": "같은 화재라도 시도마다 피해를 다르게 적음",
         "how": "용도, 연면적, 번진 범위, 불을 끄는 데 걸린 시간이 모두 같은 화재끼리 견줘 시도마다의 배율을 구하고 금액을 맞춤",
         "check": f"지도에 쓰는 {limits['known_years'][0]}–{limits['known_years'][-1]}년 화재에서 시도마다의 차이가 {limits['map']['before']['all']:.2f}배에서 {limits['map']['after']['all']:.2f}배로 (우연히 벗어나는 몫을 뺀 값, 1이면 차이 없음). 배율을 구할 때 쓰지 않은 해에는 {matched['confirmed_on']['all']:.2f}배가 남으므로, 새 자료를 넣을 때마다 배율을 다시 구함"},
        {"problem": "대장과 화재 기록이 같은 건물을 다르게 적어 지도의 점수가 어긋남",
         "how": "화재 기록으로 배운 가중치를 옮겨 쓰지 않고, 화재를 대장의 건물에 이어 놓은 뒤 대장에 적힌 조건으로 새로 배움. '불이 났을 때'와 '1년 동안' 모두 그렇게 함. 가장 위험하게 매긴 건물의 1년 값이 부풀려진 만큼도 재어 당김",
         "check": f"배우지 않은 두 해의 화재에서 확산 A등급의 예상과 추정한 실제가 {grade_a(on_map['burn']['recorded'])}이던 것이 {grade_a(on_map['burn'])}로 맞음 (재산피해 {grade_a(on_map['prop'])}, 인명피해 {grade_a(on_map['cas'])}). 1년 위험이 전국 상위 1%인 건물의 예상 ÷ 실제는 {names(lambda t: ratio(nation[t]['recorded']['grades'][0]) + ' → ' + ratio(nation[t]['grades'][0]))}."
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
    ]
    beyond: list[dict[str, str]] = [
        {"question": "처음 보는 해의 화재도 이만큼 맞히나",
         "why": f"2024–2025년의 값으로는 아무것도 고르지 않지만, 여러 판을 만들며 그 두 해의 결과를 되풀이해 봤음. 그래서 처음 보는 자료의 시험이 아니라 내부 비교임. 만드는 데 쓰지 않은 자료로는 일부만 확인됨: 2015년 전국 건물 화재 {outside['fires2015']['fires']:,}건에서 장소와 소방대 도착만 쓰는 모형의 AUC가 재산피해 {before['prop']['before']['auc']:.3f}, 인명피해 {before['cas']['before']['auc']:.3f} (2024–2025년 {before['prop']['later']['auc']:.3f}, {before['cas']['later']['auc']:.3f}). 경상남도 대지 {lots['single']:,}곳에서는 발생률의 AUC {lots['auc']:.3f}이 연면적만 쓴 {lots['auc_area_only']:.3f}보다 뚜렷이 낫지 않음",
         "here": "2024–2025년의 성능을 '내부 비교'라고 적음",
         "needs": "2026년의 화재 기록. 모형을 그대로 둔 채 한 번만 매겨 봄"},
        {"question": "이 건물에 한 번이라도 불이 날 확률은 얼마인가",
         "why": "화재 기록에 번지가 없어 같은 건물에서 두 번 난 불을 구별할 수 없음. 그래서 '몇 건 나나'는 구할 수 있어도 '한 번이라도 날 확률'은 확인할 수 없음",
         "here": f"조건이 같은 건물 1만 동에서 한 해에 예상되는 건수로 적음 (전국 평균 {used['used_rate']:.1f}건). 확률로 바꿔 적지 않음",
         "needs": "번지나 건물 번호가 적힌 화재 기록"},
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
        "'점수가 높다'보다 '어디까지 믿을 수 있는지 확인했다'를 결과의 중심에 두기. 배우지 않은 해의 화재, 무작위로 섞은 자료, 만드는 데 쓰지 않은 2015년 화재로 확인한 것이 '신뢰성 검증'이라는 제목에 맞는 내용.",
        "2024–2025년의 성능은 '독립 시험'이 아니라 '내부 비교'라고 부르기. 배우고 고르는 데는 쓰지 않았지만 여러 판의 결과를 되풀이해 본 두 해이기 때문.",
    ]
    wording = [
        ["이 건물은 불이 날 확률이 87%다", f"이 건물과 조건이 같은 건물 1만 동에서 한 해에 화재 몇 건이 예상되고(전국 평균 {used['used_rate']:.0f}건), 1년 위험은 전국 상위 몇 %다"],
        ["A등급 건물의 18%에서 큰 피해가 났다", f"2024–2025년 화재로 추정하면 A등급의 {pct(on_map['prop']['grades'][0]['rate'], 1)}가 큰 재산피해로 이어졌다. 이어진 화재만 세면 {pct(on_map['prop']['ways']['linked']['grades'][0]['rate'], 1)}다"],
        ["철골조 + 심야면 위험이 7배다", f"그 조건의 화재 {steel['total_fires']:,}건 가운데 {pct(steel['rate_prop'], 1)}가 큰 재산피해로 이어져 평균의 {steel['lift_prop']:.1f}배였다"],
        ["PCY로 1.67배 빨라졌다", f"PCY는 후보 쌍을 {pct(mining['basic']['all']['reduction'])} 줄였고 결과는 A-Priori와 같았다. 시간은 이 자료에서 A-Priori가 짧았다"],
        ["건조하고 바람이 강하면 위험이 급등한다", "습도와 풍속의 영향은 작았고 시간대의 영향이 컸다"],
        ["공식 안전등급 A", "건축물대장으로 확인할 수 있는 공식 기준 다섯 가지와 대조했다"],
        ["AI가 위험을 분석했다", "프로그램이 자료의 값으로 만든 점검 문장 가운데 먼저 볼 것을 AI가 골랐다"],
    ]
    fire_data.save_json(SCOPE_NAME, {"review": reviewed(), "removed": removed, "beyond": beyond, "reading": reading, "direction": direction, "wording": wording})
    print(f"저장: data/{SCOPE_NAME} (없앤 것 {len(removed)}가지, 지도가 답하지 않는 것 {len(beyond)}가지, 읽는 법 {len(reading)}가지)")


if __name__ == "__main__":
    main()
