"""docs/보고서.md를 만든다. 분석 숫자는 모두 data/의 결과 파일에서 읽어 넣으므로 결과와 보고서가 어긋나지 않는다.

실행: python scripts/build_report.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data  # noqa: E402

OUT = ROOT_DIR / "docs" / "보고서.md"


def load(name: str) -> dict[str, Any]:
    return json.loads((fire_data.DATA_DIR / name).read_text(encoding="utf-8"))


def table(head: list[str], rows: list[list[Any]]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "| " + " | ".join("---" for _ in head) + " |", *("| " + " | ".join(map(str, r)) + " |" for r in rows)])


def pct(x: float, d: int = 1) -> str:
    return f"{100 * x:.{d}f}%"


def signed(ci: list[float], scale: float = 1, d: int = 3) -> str:
    return f"{scale * ci[0]:+.{d}f} ~ {scale * ci[1]:+.{d}f}"


def main() -> None:
    data, tree, val = load(fire_data.RULES_NAME), load(fire_data.TREE_NAME), load(fire_data.VALIDATION_NAME)
    bench, lsh, cmp_ = load(fire_data.MINING_BENCH_NAME), load(fire_data.LSH_BENCH_NAME), load(fire_data.COMPARE_NAME)
    m, rules = data["metadata"], data["rules"]
    b, prop, cas = m["bonferroni"], val["targets"]["prop"], val["targets"]["cas"]
    pm, cm = prop["methods"], cas["methods"]
    top = sorted((r for r in rules if r["pass_prop"]), key=lambda r: -r["lift_prop"])
    top_cas = sorted((r for r in rules if r["pass_cas"]), key=lambda r: -r["lift_cas"])
    n, heavy = m["n_building_fires"], m["n_large_damage"]
    steel = next(r for r in rules if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    steel_in, steel_out = steel["count_prop"] / heavy, (steel["total_fires"] - steel["count_prop"]) / (n - heavy)
    kp, kc, rp = prop["retention"]["passed"], cas["retention"]["passed"], prop["retention"]["rejected"]
    chosen, own = bench["chosen"], cmp_["on_main_threshold"]

    def rule_rows(items: list[dict[str, Any]], key: str) -> list[list[Any]]:
        return [[i, " + ".join(r["items"]), f"{r['total_fires']:,}", f"{r[f'count_{key}']:,}", pct(r[f"rate_{key}"]), f"{r[f'lift_{key}']:.2f}배"] for i, r in enumerate(items[:5], 1)]

    def method_rows(ms: dict[str, Any], skip: tuple[str, ...]) -> list[list[Any]]:
        return [[r["label"], f"{r['auc']:.4f}", f"{r['pr_auc']:.4f}", f"{pct(r['top10_rate'])} ({r['top10_vs_base']:.2f}배)"] for k, r in ms.items() if k not in skip]

    def keep(r: dict[str, Any]) -> list[Any]:
        return [r["n"], f"{r['future_lift_above_1']} ({pct(r['future_lift_above_1'] / r['n'])})", f"{r['future_significant_again']} ({pct(r['future_significant_again'] / r['n'])})", f"{r['mean_lift_train']} → {r['mean_lift_future']}"]

    text = f"""# 대한민국 건물 화재 위험도 지도 — 보고서 (claude/ 수정본)

> `python scripts/build_report.py`가 만든 문서입니다. 분석 숫자는 `data/`의 결과 파일에서 읽었습니다.
> 비교 대상은 `minkipper/apriori-solar-fire-mining` main `339dd85`의 `final/`입니다.

## 1. 요약

- **주제는 그대로입니다.** PCY(k=2)로 위험 조건의 쌍을 찾고, 본페로니 보정으로 우연을 거르고, MinHash·LSH로 비슷한 실제 화재를 찾아 Upstage Solar의 예방 체크리스트에 근거로 씁니다.
- **사람이 정한 배점과 가중치를 없앴습니다.** 점수는 과거 건축물 화재 안에서의 백분위입니다.
- **같은 시험 화재, 같은 정답으로 견주면 main보다 정확합니다.** 대형 재산피해 ROC-AUC {cmp_['main_map']['auc']:.3f} → {cmp_['claude']['auc']:.3f} (차이의 95% 구간 {signed(cmp_['claude_minus_main_map']['auc_diff_ci95'])}).
- **"통과 규칙은 미래에도 100% 유지"를 이제 코드로 다시 만들 수 있습니다.** 재산피해 {kp['future_lift_above_1']}/{kp['n']}, 인명피해 {kc['future_lift_above_1']}/{kc['n']}.

{table(['대형 재산피해 예측 (2024–2025년, 정답 ' + cmp_['label'] + ')', 'ROC-AUC', 'PR-AUC', '상위 10% 실제 피해'], [
    ['main 지도 점수 (PCY + 구조 + 날씨)¹', f"{cmp_['main_map']['auc']:.4f}", f"{cmp_['main_map']['pr_auc']:.4f}", pct(cmp_['main_map']['top10_rate'])],
    ['main PCY 60점 부분만', f"{cmp_['main_pcy']['auc']:.4f}", f"{cmp_['main_pcy']['pr_auc']:.4f}", pct(cmp_['main_pcy']['top10_rate'])],
    ['**claude/ 지도 점수**', f"**{cmp_['claude']['auc']:.4f}**", f"**{cmp_['claude']['pr_auc']:.4f}**", f"**{pct(cmp_['claude']['top10_rate'])}**"],
])}

¹ main의 노후도·밀집도·업소 30점은 화재 기록에 값이 없어 넣지 못했습니다. main도 PCY 부분만 떼어 보면 상위 10%는 이 수정본과 비슷합니다. 구조 배점과 날씨 가감점이 그 결과를 떨어뜨렸습니다.

정답을 main 자신의 기준으로 바꿔도 결론은 같습니다. {own['label']}로 재면 ROC-AUC {own['main_map']['auc']:.3f} → {own['claude']['auc']:.3f}, 상위 10% {pct(own['main_map']['top10_rate'])} → {pct(own['claude']['top10_rate'])}입니다 (AUC 차이의 95% 구간 {signed(own['claude_minus_main_map']['auc_diff_ci95'])}).

## 2. 자료와 정의

{table(['항목', '값'], [
    ['원자료', f"소방청 화재현황 2020–2025년 {m['n_total_fires']:,}건"],
    ['건축물 화재', f"화재유형이 '건축,구조물'인 **{n:,}건**"],
    ['대형 재산피해', f"건축물 화재 피해액 상위 5% = {m['large_damage_threshold_thousand_krw']:,}천원 이상, {heavy:,}건"],
    ['인명피해', f"사상자 1명 이상, {m['n_casualty']:,}건 ({pct(m['casualty_rate'], 2)})"],
    ['조건(항목)', '용도, 구조, 지붕, 층수, 시간대, 계절, 습도, 풍속. 불이 나기 전에 정해져 있고 지도에서도 공식 자료로 확인되는 것만'],
    ['시간대·계절', '신고 접수 시각 기준 (원자료에 발화 시각이 없음)'],
    ['향상도(Lift)', '조건 쌍에 맞는 화재의 피해 비율 ÷ 전체 건축물 화재의 피해 비율'],
])}

점수와 등급은 **불이 났을 때 피해가 커질 가능성의 순위**입니다. 불이 날 확률이 아닙니다.

## 3. 방법과 결과

### 3.1 PCY로 빈발 쌍 찾기

최소 지지도 {pct(m['min_support'], 0)}({m['min_count']:,}건)에서 빈발 항목 {m['pcy']['l1_frequent_items']}개, 가능한 쌍 {bench['possible_pairs']:,}개를 PCY가 {chosen['c2_candidates']}개로 줄였고({pct(chosen['reduction_vs_possible'])} 절감), 그중 {bench['frequent_pairs']}쌍이 빈발입니다. 결과는 A-Priori와 같습니다.

{table(['알고리즘', '후보 쌍', '빈발 쌍', '시간(중앙값)', '2회차 메모리²'], [
    ['A-Priori', bench['possible_pairs'], bench['frequent_pairs'], f"{bench['apriori']['seconds']}초", f"{bench['apriori']['pass2_bytes']:,}바이트"],
    [f"PCY (버킷 {bench['chosen_n_buckets']:,})", chosen['c2_candidates'], chosen['l2_frequent_pairs'], f"{chosen['seconds']}초", f"{chosen['pass2_bytes']:,}바이트"],
])}

² 교재 §6.3.1의 계산: A-Priori는 삼각 행렬(쌍마다 4바이트), PCY는 비트맵 + 후보마다 12바이트.

**PCY의 한계도 확인했습니다.** 후보를 2/3 넘게 없애야 메모리에서 이기는데 항목이 {m['pcy']['l1_frequent_items']}개뿐인 이 자료에서는 그만큼 줄지 않아, PCY가 메모리를 {'덜' if bench['pcy_saves_memory'] else '더'} 쓰고 시간도 {'덜' if chosen['seconds'] < bench['apriori']['seconds'] else '더'} 걸립니다. 전체 화재 230,071건(항목 167종)으로 한 비교는 `python fire_pipeline.py --no-llm`로 다시 만들 수 있고, 후보는 3,321 → 1,267쌍(−61.85%)으로 기존 보고서·영상과 같습니다.

### 3.2 본페로니 보정

피해 여부를 보지 않고 고른 빈발 쌍 중 {b['n_pairs']}쌍을 두 가지 피해로 검정했습니다. 모두 {b['n_tests']}회이므로 유의수준은 0.05 ÷ {b['n_tests']} = {b['alpha_adjusted']:.2e}입니다. 전체 평균과 견준 피셔 검정과, 같은 해·시도의 화재끼리 견준 층화 검정을 모두 통과해야 하고, 통과한 규칙은 골라내지 않고 모두 씁니다.

{table(['피해', '향상도 > 1인 쌍', '통과', '기각', '기각 가운데 지역 차이로만 높았던 것'], [['대형 재산피해', b['prop']['lift_above_1'], b['prop']['passed'], b['prop']['rejected'], b['prop']['only_by_region']], ['인명피해', b['cas']['lift_above_1'], b['cas']['passed'], b['cas']['rejected'], b['cas']['only_by_region']]])}

대형 재산피해 향상도 상위 5개:

{table(['#', '조건 쌍', '화재', '대형 재산피해', '비율', '향상도'], rule_rows(top, 'prop'))}

인명피해 향상도 상위 5개:

{table(['#', '조건 쌍', '화재', '인명피해', '비율', '향상도'], rule_rows(top_cas, 'cas'))}

### 3.3 점수

{table(['', '대형 재산피해', '인명피해'], [
    ['무엇을 보나', '걸린 재산피해 규칙 중 가장 큰 향상도', f"결정 트리(깊이 {tree['max_depth']}, 잎 {tree['n_leaves']}개)에서 도착한 잎의 인명피해 비율"],
    ['점수 0–100', '과거 화재 중 향상도가 더 낮은 화재의 비율. 걸린 규칙이 없으면 0', '과거 화재 중 비율이 더 낮은 잎에 든 화재의 비율'],
    ['등급', '규칙에 걸린 화재를 4등분해 A–D, 없으면 E', '모든 화재를 5등분해 A–E'],
])}

트리 깊이는 2020–2023년 안에서 연도별 교차검증으로 골랐습니다. 확인된 건물 속성이 하나도 없으면 점수를 매기지 않고 '자료 부족'으로 표시합니다.

### 3.4 시간 분할 검증

2020–2023년 {val['n_train']:,}건으로 기준·규칙·점수표를 만들고 2024–2025년 {val['n_test']:,}건에 그대로 적용했습니다.

**대형 재산피해** (시험 기간 평균 {pct(prop['base_rate'], 2)})

{table(['방법', 'ROC-AUC', 'PR-AUC', '상위 10% 실제 피해(평균 대비)'], method_rows(pm, ('rules',)))}

지도 점수의 AUC 95% 구간은 {pm['map']['auc_ci95'][0]:.3f}–{pm['map']['auc_ci95'][1]:.3f}입니다. 조건 하나만 보는 단순 기준과의 차이는 AUC {signed(pm['map']['auc_diff_ci95'])}, 상위 10% 적중률 {signed(pm['map']['top10_diff_ci95'], 100, 1)}%p입니다. 쌍을 쓰는 이득은 전체 순위보다 **가장 위험한 쪽을 골라내는 데**서 나타납니다.

**인명피해** (시험 기간 평균 {pct(cas['base_rate'], 2)})

{table(['방법', 'ROC-AUC', 'PR-AUC', '상위 10% 실제 피해(평균 대비)'], method_rows(cm, ('tree',)))}

재산피해 점수를 인명피해에 그대로 쓰면 AUC {cm['other_target']['auc']:.3f}로 무작위(0.5)와 다름없습니다. 그래서 두 피해의 점수를 따로 둡니다.

**등급별 실제 피해 비율** (2024–2025년)

{table(['등급', *(g['grade'] for g in prop['grades'])], [['대형 재산피해', *(pct(g['rate']) for g in prop['grades'])], ['인명피해', *(pct(g['rate']) for g in cas['grades'])]])}

**규칙이 미래에도 유지되나**

{table(['규칙 묶음', '규칙 수', '미래에도 향상도 > 1', '미래 자료로 다시 유의', '평균 향상도'], [
    ['재산피해 통과', *keep(kp)], ['재산피해 기각', *keep(rp)], ['인명피해 통과', *keep(kc)], ['인명피해 기각', *keep(cas['retention']['rejected'])],
])}

기각된 규칙도 상당수가 방향은 유지했습니다. 기각은 '틀렸다'가 아니라 '우연을 배제할 만큼 확실하지 않다'는 뜻입니다. 차이는 미래 자료로 다시 검정했을 때 뚜렷합니다.

### 3.5 비슷한 화재 찾기 (MinHash · LSH)

{table(['방법', '질의 평균', '질의 중앙값'], [
    [f"화재 {lsh['indexed_fires']:,}건 전수 비교", f"{lsh['full_scan_fires']['mean_ms']}ms", f"{lsh['full_scan_fires']['median_ms']}ms"],
    [f"서로 다른 조건 {lsh['unique_patterns']:,}가지 전수 비교", f"{lsh['full_scan_patterns']['mean_ms']}ms", f"{lsh['full_scan_patterns']['median_ms']}ms"],
    [f"LSH ({lsh['hashes']}해시, {lsh['bands']}밴드 × {lsh['rows']}행)", f"{lsh['lsh']['mean_ms']}ms", f"{lsh['lsh']['median_ms']}ms"],
])}

무작위로 만든 질의 {lsh['n_queries']}개에서 화재의 평균 {lsh['skipped_pct_mean']}%를 건너뛰었고, 상위 {lsh['top_k']}건 재현율은 {pct(lsh['recall_at_k'])}입니다. 사례가 모자라 전체를 다시 본 질의는 {pct(lsh['full_scan_share'])}이며 그 시간도 포함했습니다. 측정 환경은 {lsh['environment']}이고 시간은 컴퓨터마다 다릅니다.

## 4. main에서 고친 것

### 4.1 분석

{table(['#', 'main의 문제', '고친 내용'], [
    [1, '재산피해 점수에 인명피해 향상도가 섞임 (`max_lift`). 심야 + 공동주택은 재산 0.58배인데 인명 2.08배로 가점', '피해 종류마다 그 검정을 통과한 규칙만 사용'],
    [2, "건축물 화재 150,893건에 쓰레기·선박·위험물 화재 2,555건이 섞임", f"화재유형 '건축,구조물' {n:,}건으로 통일"],
    [3, "'상위 5%'를 차량·임야까지 넣은 전체 화재로 계산해 건물에서는 6.55%", '건축물 화재 안에서 상위 5%'],
    [4, "출동 후 도착시간이 '사전' 조건에 들어가고, 지도에서는 소방서 직선거리로 대신함", '항목에서 제거'],
    [5, '피해가 난 화재에서 후보를 고른 뒤 같은 자료로 검정, 빈발 쌍 390개는 표시만 하고 쓰지 않음', 'PCY 빈발 쌍을 그대로 후보로 사용'],
    [6, '두 피해를 검정하면서 한 번만 보정', '검정 횟수 = 쌍 × 2'],
    [7, '통과 규칙을 용도별 16·12개, 전체 80개로 골라 93개를 버림', '모두 사용'],
    [8, '선별은 비율 배수, 표시는 향상도로 서로 다른 값', '향상도 하나로 통일'],
    [9, '배점 60/40, 계수 23, 겹침 +3/+6, 날씨 가감점, 등급 경계 30·45·60·75, 인명 3배 = 100점을 사람이 정함', '백분위와 등분으로 교체. 노후도·밀집도·업소는 참고 정보로만 표시'],
    [10, "원자료의 풍속은 `0~4 m/s` 같은 글자인데 숫자로 읽어 검증에 한 번도 들어가지 않음", '구간으로 읽어 조건으로 검정'],
    [11, "습도 996 같은 오류값을 '습함'으로 처리, `샌드위치판넬`·`시멘트벽돌조` 등 다른 표기를 버림", '범위를 확인하고 같은 재료의 표기를 합침'],
    [12, '`장소중:교육시설`과 `장소대:교육시설`이 완전히 같은 항목으로 중복', '중복 제거'],
    [13, '보고서의 미래 유지율·AUC 0.7607/0.4882·5분위·LSH 시간을 만드는 코드가 없음. 지도용 트리 생성 코드도 없음', '모두 스크립트로 추가 (`python reproduce.py`)'],
    [14, 'PCY 비트맵이 버킷당 1비트가 아니고 버킷 수의 근거가 없음', '1비트 비트맵, 버킷 수는 메모리가 가장 작은 값으로 결정'],
])}

### 4.2 지도와 서버

{table(['#', 'main의 문제', '고친 내용'], [
    [15, '용도·지붕·층수·준공연도·창고 여부를 난수로 채워 규칙에 사용. 조치원 동네별 확률이 전국 지도에 들어 있음', "확인된 값만 사용하고 나머지는 '미확인'"],
    [16, '원리·상리·명리의 근린생활시설 22%를 시장으로 바꾸고 실측으로 표시', '삭제'],
    [17, '용도 코드 오류: 08 운수시설 → 교육연구시설, 숙박·위락시설과 모든 근린생활시설 → 음식점 등', '건축법 별표 1 순서대로 대응표를 다시 작성'],
    [18, '구조 코드 오류: 33 강파이프 → 철근콘크리트, 12 블록 → 벽돌 등', '건축HUB 공식 코드표로 교체'],
    [19, '22m 안에 대장이 있으면 옆 건물 것이라도 붙임. 한 필지에 여러 동이면 아무 동이나 선택', '도형이 겹칠 때만 연결. 모호하면 후보가 모두 같은 값만 사용'],
    [20, '실시간 풍속·기온이 화면에 반영되지 않음 (서버 `wind_ms`, 화면 `wind_speed`)', '이름을 맞추고 테스트 추가'],
    [21, '날씨를 못 받아도 습도 50%, 풍속 2.5m/s를 실시간 값처럼 표시', "습도·풍속 조건 없이 계산하고 그렇게 표시"],
    [22, '조회 상태를 보여 줄 자리가 HTML에 없어 실패해도 아무 말이 없음', '상태·알림 줄 추가'],
    [23, '키가 없거나 검색이 실패해도 결과 없음으로 보임', '키 없음 503, 외부 오류 502로 구분해 안내'],
    [24, "소방서를 못 찾으면 가짜 '관할 119안전센터'를 만듦. 검색 15건 제한으로 가까운 곳을 놓침", '만들지 않음. 이름을 엄격히 확인하고 300건까지 조회'],
    [25, "업소 주소를 앞부분만 비교해 '세종로 2'에 '세종로 24'의 업소가 붙음", '건물번호가 정확히 같거나 도형 안에 있을 때만'],
    [26, '장소를 옮기는 동안, 그리고 조회가 실패했을 때 이전 건물 카드가 남음', '바로 닫음'],
    [27, '전남광주통합특별시, 인천 개편 구, 화성·부천 일반구, 군위군 주소에서 지역 이력을 못 찾거나 일부만 찾음', '옛 기록과 이어 줌'],
    [28, "'대형 사례' 기준이 규칙과 다르고, LSH가 모자라 전체를 본 양을 절감률에서 뺌", '같은 정의 사용. 전체 비교 여부와 양을 함께 표시'],
    [29, 'README의 키 이름(`DATA_GO_KR_API_KEY`)이 코드와 다름. 예시 값을 진짜 키로 판단', '두 이름 모두 지원. 예시 값은 키 없음으로 처리'],
    [30, '`top_k` 상한 없음, 없는 `index.html`을 공개 목록에 둠', '1–10으로 제한, 목록 정리'],
    [31, '스프링클러 설치 여부를 짐작해 표시', '근거 자료가 없어 삭제'],
    [32, '같은 코드가 세 벌씩 있고 쓰지 않는 함수가 남아 있음', "공통 모듈로 합침"],
])}

### 4.3 이 폴더의 첫 판에서 다시 고친 것

팀원 저장소 [seenos/fire-damage-analysis](https://github.com/seenos/fire-damage-analysis)(커밋 `b3953ef`)의 방법으로 이 폴더를 다시 점검해 찾았습니다. main에도 있던 문제입니다.

{table(['#', '문제', '고친 내용'], [
    [33, '규칙을 전체 평균하고만 견줌. 시도마다 건물의 구성과 피해 비율이 함께 달라 지역 차이만으로도 통과하는 쌍이 있음', f"같은 해·시도의 화재끼리 견주는 층화 검정을 더함. 재산피해 {b['prop']['only_by_region']}쌍, 인명피해 {b['cas']['only_by_region']}쌍이 걸러짐"],
    [34, "향상도가 높은 규칙을 '두 조건이 함께라서 위험하다'로 읽기 쉬움. 한 조건만으로 이미 위험한 쌍도 향상도가 높음", '조건 하나만 맞는 화재의 피해 비율을 규칙 카드에 함께 표시'],
    [35, '피해가 큰 사례 몇 건의 원인만 화면과 AI에 보냄. 비슷한 화재가 수백 건일 때 드문 원인이 대표처럼 보임', '비슷한 화재 전체의 발화요인 비율을 화면과 AI 근거에 더함'],
    [36, '건축물대장을 건물관리번호에 남은 옛 지번으로만 찾음. 지번이나 행정구역이 바뀐 건물은 대장이 0건', '연속지적도에서 지금의 필지 번호를 받아 먼저 찾음. 강원·전북·군위의 옛 번호도 이어 줌'],
])}

## 5. 영상과 기존 보고서에서 바꿀 곳

영상과 PDF는 고치지 않았습니다. 이 수정본에 맞추려면 아래를 바꾸면 됩니다.

### 5.1 영상

{table(['위치', '지금', '바꿀 내용'], [
    ['00:13 철골조 + 심야', '10.7% (1,061/9,878) 대 1.5%', f"{pct(steel_in)} ({steel['count_prop']:,}/{heavy:,}) 대 {pct(steel_out)}. 대형 피해 화재 가운데 이 조건의 비율이라는 설명을 함께"],
    ['00:26 자료', '건축물 화재 약 15만 (150,893)', f"{n:,}건"],
    ['00:53 PCY', '3,321 → 1,267 (−61.85%)', '그대로 써도 됨. 전체 화재 기준이고, 지도 규칙은 ' + f"{bench['possible_pairs']} → {chosen['c2_candidates']}쌍(−{pct(chosen['reduction_vs_possible'])})"],
    ['01:06 본페로니', '130/130, 기각 46개 중 12개 붕괴', f"재산 {kp['future_lift_above_1']}/{kp['n']}, 인명 {kc['future_lift_above_1']}/{kc['n']}. 기각 {rp['n']}개 중 {rp['n'] - rp['future_lift_above_1']}개는 효과가 사라짐"],
    ['인명피해 AUC', '0.4882 → 0.6257', f"{cm['other_target']['auc']:.3f} → {cm['map']['auc']:.3f}"],
    ['01:33~ AI 요약', "조치원역을 '교육연구시설'로 설명", 'main이 용도 코드 08(운수시설)을 교육연구시설로 바꾼 것이 원인으로 보임. 실제 키로 확인한 뒤 다시 찍기'],
    ['02:01 점수 변화', '59 → 87점', '점수식이 바뀌어 다시 찍어야 함. 날씨 가감점은 없어짐'],
    ['마지막 숫자', '−61.85% / 100% / 0.83ms', f"−61.85% / 100% ({kp['n']}개, {kc['n']}개) / {lsh['lsh']['median_ms']}ms"],
])}

### 5.2 Week 14 보고서 PDF

{table(['자리', '지금', '바꿀 내용'], [
    ['1장 1번, 3.2', '후보 98.33% 절감, 0.83ms, 43.7배, MAE 0.0388', f"{lsh['skipped_pct_mean']}% / {lsh['lsh']['median_ms']}ms / 조건별 전수 대비 {lsh['speedup_vs_patterns_median']}배, 화재별 전수 대비 {lsh['speedup_vs_fires_median']}배 (중앙값) / {lsh['minhash_mae']}, 재현율 {pct(lsh['recall_at_k'])}"],
    ['1장 2번, 4.1', '1위 5.03배, 로그 계수 23', f"1위 {top[0]['lift_prop']:.2f}배. 로그 계수는 쓰지 않음"],
    ['3장, 3.1', '150,893건, 666 → 390쌍, 14개 기각(125개 채택)', f"{n:,}건, {bench['possible_pairs']} → {chosen['c2_candidates']}쌍, 재산 {b['prop']['passed']}개·인명 {b['cas']['passed']}개 채택"],
    ['3.1 시간·메모리', 'PCY가 1.67배 빠름', f"A-Priori {bench['apriori']['seconds']}초, PCY {chosen['seconds']}초. 이 자료에서는 PCY가 빠르지 않음"],
    ['4.2', 'M=477, 130/46, 73.9%', f"검정 {val['bonferroni_train']['n_tests']}회, 재산 {kp['n']}/{rp['n']}, 기각 규칙 유지 {pct(rp['future_lift_above_1'] / rp['n'])}"],
    ['4.3 표', 'AUC 0.732 / 0.626 등', '3.4절 표로 교체. 결정 트리가 재산피해에서 더 정확하다는 사실도 적기'],
    ['4.3 인사이트 ③', 'Q5/Q1 8.9배, 3.1배', f"A등급/E등급 {prop['grades'][0]['rate'] / prop['grades'][-1]['rate']:.1f}배, {cas['grades'][0]['rate'] / cas['grades'][-1]['rate']:.1f}배"],
    ['5.1', "40점 + 60점 + 날씨, '(추정)' 표기, 스프링클러", "백분위 점수, '미확인' 표기, 스프링클러 삭제"],
    ['5.3', '`demo_videos/` 8종', '저장소에 없음. 올리거나 문장 삭제'],
    ['6장 1·2번', '기상 보정, 30점 미검증', '해당 항목이 없어졌으므로 7장 한계로 교체'],
])}

## 6. 확인하지 못한 것

- **실제 API 키로 한 시험**: 이 작업 환경에서는 브이월드·건축HUB·Solar에 연결할 수 없어, 응답을 흉내 낸 자료로만 시험했습니다. `python check_live.py --solar`로 확인할 수 있습니다.
- **Windows 실행파일**: 같은 스크립트(`build_exe.py`)로 Linux에서 만들어 실행하는 것까지 확인했습니다. main의 `FireRiskMap.exe`는 수정 전 코드입니다.
- **행정구역 번호**: 2026년 7월에 바뀐 지역의 법정동 번호가 브이월드와 건축HUB에서 같은지는 키로 확인해야 합니다.

## 7. 한계

- 재산피해는 결정 트리(AUC {pm['tree']['auc']:.4f})가 PCY 규칙({pm['map']['auc']:.4f})보다 정확합니다. 과제 주제이고 근거를 조건 두 개로 설명할 수 있어 PCY 규칙을 지도에 씁니다.
- 습도·풍속 규칙을 빼도 재산피해 AUC는 {pm['rules_no_weather']['auc']:.4f}로 거의 같습니다. 날씨 조건은 유의하지만 예측을 더 좋게 하지는 않습니다.
- 최소 지지도 1%, 유의수준 0.05, 시간대·습도·층수 구간은 기존 보고서의 값을 이어받은 약속이며 자료에서 정해진 값이 아닙니다.
- 화재가 난 건물의 기록만 있어 화재 발생 확률은 계산할 수 없고, 규칙은 원인이 아니라 함께 나타남을 뜻합니다.
- SON과 사고 경위 글에서 태그를 뽑는 단계는 기존 보고서와 같이 구현하지 않았습니다.

## 8. 다시 만들기

```bash
python reproduce.py --main <minkipper 저장소>/final --test   # 모든 결과 + 보고서 + 테스트
python server_lsh.py                                          # 지도 실행
```
"""
    OUT.write_text(text, encoding="utf-8")
    print(f"저장: docs/{OUT.name}")


if __name__ == "__main__":
    main()
