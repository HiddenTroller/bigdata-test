"""docs/의 문서를 만든다. 숫자는 모두 data/의 결과 파일에서 읽으므로 문서와 프로그램이 어긋나지 않는다.

실행: python scripts/build_docs.py
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import baselines, official_criteria, similar_fire_lsh  # noqa: E402
from scripts.fire_data import TARGET_NAMES, TARGETS, load_json  # noqa: E402

DOCS = ROOT_DIR / "docs"
NOTE = "> 이 문서는 `python scripts/build_docs.py`가 `data/`의 결과로 만듭니다. 숫자를 손으로 고치지 마세요."


def table(head: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head)]
    return "\n".join(lines + ["| " + " | ".join(str(c) for c in r) + " |" for r in rows])


def pct(v: float, digits: int = 1) -> str:
    """화면의 toFixed처럼 딱 가운데 값은 올린다. 그래야 문서와 보고서 화면의 숫자가 같다."""
    return f"{Decimal(100 * v).quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)}%"


def sec(s: dict[str, float]) -> str:
    return f"{s['mean']:.2f} ± {s['sd']:.2f}"


def won(thousand: float) -> str:
    return f"{thousand / 10:,.1f}만 원"


def short(items: Iterable[str]) -> str:
    return " + ".join(i.split(":", 1)[1] for i in items)


D = {name: load_json(f"{name}.json") for name in ("pcy_rules", "validation_report", "sensitivity", "comparison", "submission_check", "mining", "lsh_benchmark", "lsh_check", "small_fires", "audit", "score_model", "pair_checks", "place_patterns")}
META, REPORT, T = D["pcy_rules"]["metadata"], D["validation_report"], D["validation_report"]["targets"]


def slowdown() -> str:
    old = D["mining"]["before"]
    a, p = (old["with_tracemalloc"][k] / old["seconds"][k]["mean"] for k in ("apriori", "pcy"))
    return f"같은 코드를 같은 컴퓨터에서 재면 추적기를 켰을 때 A-Priori는 {a:.0f}배, PCY는 {p:.0f}배 느림"


# ═════════════ 보고서 ═════════════
ERRORS = (
    ("역사·터미널·공항·항만 화재에 용도 항목이 없음", "이런 건물의 비슷한 화재를 26.67%만 찾음 (전수 보충을 해도 80%)", "`운수시설` 항목을 더해 역사·터미널·공항·항만 화재 233건에서 찾음"),
    ("풍속 칸은 `0~4 m/s` 같은 글자인데 숫자로 읽음", "기상 실험에 풍속이 한 번도 들어가지 않음", "구간으로 읽어 조건으로 검정"),
    ("시간을 `tracemalloc`을 켠 채로 잼", "문서의 A-Priori 27.75초, PCY 56.53초가 그렇게 잰 값. " + slowdown(), "시간과 메모리를 따로 잼. 순서를 번갈아 5번, 평균 ± 표준편차"),
    ("LSH 20밴드 × 2행", "같은 용도 화재의 83%가 후보가 되어 전수 비교보다 느림", "질의 270개로 다시 골라 20 × 4"),
    ("용도 11.2%, 기둥벽 16.7%, 지붕 21.2%의 화재에서 값을 버림", "`시멘트벽돌조`, `샌드위치판넬` 같은 표기 차이와 빠진 분류", "표기를 합치고 분류를 채움. 지금 버리는 비율은 7.1 / 8.2 / 13.6%"),
    ("습도 100%를 넘는 기록 37건을 '습함'으로 처리", "센서 오류를 날씨로 씀", "항목을 만들지 않음"),
    ("항목이 3개 미만인 화재 1건을 뺌", "건수가 다른 문서와 1건 다름 (148,337)", "모두 사용 (148,338)"),
    ("규칙 후보를 15건 이상 나온 쌍으로 뽑음", "PCY가 사실상 아무것도 거르지 않음", "PCY의 빈발 쌍(1% 이상)을 그대로 검정"),
    ("비율 배수 1.15, 피해 5건, 항목 85% 이하라는 조건", "근거를 찾을 수 없는 추가 기준", "없앰. 향상도 1 초과와 본페로니 보정을 한 두 검정만 씀"),
    ("규칙을 전체 평균하고만 견줌", f"시도마다 건물의 구성과 피해 비율이 함께 다름. 같은 해·시도 안에서 피해를 무작위로 섞어도 재산피해 규칙이 평균 {D['pair_checks']['shuffled']['fisher']['targets']['prop']['mean']:.0f}개 통과 (네 판에 모두 있던 문제)", f"같은 해·시도의 화재끼리 견주는 층화 검정을 더함. 섞은 자료 {D['pair_checks']['shuffled']['repeats']:,}번 가운데 하나라도 통과한 것은 {pct(D['pair_checks']['shuffled']['both']['all']['share_with_any'])}"),
    ("향상도가 높으면 '두 조건이 함께라서 위험하다'고 설명", "한 조건만으로 이미 위험한 쌍도 향상도가 높게 나옴", "조건 하나만 맞는 화재의 피해율을 규칙마다 함께 보여 주고, 각각보다 뚜렷하게 높은 규칙만 따로 표시"),
    ("'상위 5%'를 차량·임야까지 넣은 전체 화재로 계산", "건축물 화재에서는 상위 6.57%", "건축물 화재 안에서 계산"),
    ("60/40 배점, 로그 계수 23, 겹침 3·6점, 등급 경계 30·45·60·75, 인명 3배 상한, 노후·밀집·업소 30점", "사람이 정한 값. 30점은 자료로 확인할 수 없음", "모두 없애고 가중치를 자료에서 추정"),
    ("건축물대장 구조 코드 12(블록)와 33(강파이프), 용도 코드 05·06·11~13·16·19~29", "블록조를 벽돌조로, 강파이프를 철근콘크리트로 읽고, 용도 17가지를 모름으로 처리", "건축HUB 코드표와 건축법 별표 1로 대응표를 다시 작성"),
    ("용도 07(판매시설)을 '전통시장/상점가'로 바꿔 부름", "대형 상점도 전통시장으로 표시", "대장의 이름 그대로 표시"),
    ("`hashlib`을 불러오지 않고 사용, 쓰지 않는 함수의 반환형 오류", "그 경로를 타면 멈춤", "삭제하고 모든 파일을 정적 검사"),
    ("이름이나 분류에 '소방'이 들면 모두 소방서로 보고 15건까지만 조회", "소방설비 업체가 섞이고 가까운 곳을 놓침", "이름과 분류를 엄격히 보고 300건까지 조회"),
    ("대장과 건물을 중심 거리 12m로 이음", "옆 건물의 대장이 붙을 수 있음", "도형이 겹칠 때만 이음. 여러 동이면 사용승인일·연면적·동 이름으로 가리고, 못 가리면 모든 대장에 같은 값만 사용"),
    ("대장을 옛 건물관리번호의 지번으로만 찾음", "번호를 받은 뒤 행정구역이나 지번이 바뀐 건물은 대장이 0건", "연속지적도에서 지금의 필지번호를 받아 찾고 옛 번호도 함께 봄"),
    ("이름이 '역'으로 끝나거나 '터미널'이 들면 대장의 용도 대신 역사로 표시", "'○○역'이라는 이름의 상가도 역사가 되고 용도 조건이 빠짐", "대장만 사용. 두 자료의 용도가 다르면 화면에 표시"),
    ("LSH가 모자랄 때 찾은 것 뒤에 덧붙임", "더 비슷한 화재가 뒤로 밀림", "처음부터 모두 비교해 순위를 다시 매김"),
    ("피해가 큰 사례 몇 건의 원인만 보여 주고 AI에도 그것만 보냄", "똑같이 비슷한 화재가 수백 건일 때 드문 원인이 대표처럼 보임", "똑같이 비슷한 화재 전체의 발화요인 비율을 화면과 AI 근거에 더함"),
    ("'중대 사례'의 기준이 규칙의 기준과 다름", "규칙과 사례가 다른 화재를 가리킴", "같은 기준 사용"),
    ("모르는 속성을 '없는 것'으로 계산", "용도를 모르는 건물의 예측이 1.9%로 실제 5.8%보다 훨씬 낮음", "조건이 같은 과거 화재의 비율대로 평균 (claude 폴더에도 있던 문제)"),
    ("같은 어휘·읽기 코드가 규칙·검색·명령줄에 세 벌", "한쪽만 고쳐져 서로 어긋남", "`scripts/fire_data.py` 하나로 합침"),
    ("2026년 7월 행정구역 개편을 모름", "전남광주통합특별시, 인천 제물포·영종·서해·검단구 주소에서 지역 이력이 0건", "옛 기록과 이어 줌"),
    ("제출 보고서의 M=477, 130/130을 '재현할 수 없음'으로 적음", "재현 조건을 찾지 못했을 뿐 숫자는 맞음", "조건을 찾아 열두 숫자를 모두 재현 (`scripts/reproduce_submission.py`)"),
)


def map_results() -> str:
    v = D["score_model"]["verification"]
    groups = v["targets"]
    near = groups["prop"]["near"]
    return "\n\n".join([
        "## 지도 계산 재검증",
        f"2020–2023년 {v['train_n']:,}건에서 규칙, 계수, 백분위와 결측 속성 보완 분포를 정했습니다. 2024–2025년 {v['test_n']:,}건 중 건물 속성이 전부 빈 {groups['prop']['common']['held']}건은 세 비교에서 모두 제외했습니다. 첫 세 수치는 백분위 점수의 AUC입니다. 확률 AUC는 변환 전의 순위를 쓰므로 동점 처리에 따라 약간 달라집니다.",
        table(["피해", "원기록", "결측 보완", "앞 두 방식 등급 차이", "지도 재학습", "확률 AUC", "Brier", "A등급 관측률"],
              [[TARGET_NAMES[t], f"{r['raw']['score_auc']:.4f}", f"{r['imputed']['score_auc']:.4f}", f"{r['changed']:,}건",
                f"{r['common']['score_auc']:.4f}", f"{r['common']['auc']:.4f}", f"{r['common']['brier']:.5f}",
                pct(r['common']['grades'][0]['rate'],2)] for t,r in groups.items()]),
        f"지도에서 만들 수 없는 용도 조합은 {v['unsupported_before']:,}건에서 {v['unsupported_after']}건으로 줄었습니다. {v['dropped_use']:,}건은 용도를 미상 처리했고 미상 합계는 {v['unknown_use']:,}건입니다. 미상 값까지 알아낸 것은 아닙니다.",
        f"음식점 항목이 없는 근린생활시설 {near['n']:,}건의 재산피해율은 실제 {pct(near['observed'],2)}, 원기록에 결측 보완 적용 {pct(near['old'],2)}, 상세 용도 삭제만 적용 {pct(near['stripped'],2)}, 공통 용도 재학습 {pct(near['new'],2)}입니다. 단순 삭제보다 개선됐지만 과소 추정이 남습니다.",
        table(["확인 속성", "시험 건수", *(TARGET_NAMES[t]+" 예측 / 관측" for t in TARGETS)],
              [[f"{row['known']}/5", row["n"], *((pct(a["predicted"],2) if a["predicted"] is not None else "보류")+" / "+pct(a["hits"]/a["n"],2) for a in block)]
               for block in zip(*(groups[t]["coverage"] for t in TARGETS), strict=True) for row in block[:1]]),
        "아래 연도별 확률 AUC는 각 시험 직전 해까지의 기록으로 면적 경계, 규칙, 피해 기준과 보완 분포를 다시 계산한 결과입니다. C는 이전 연도로 학습하고 다음 연도에 평가한 내부 시험의 평균 AUC로 골랐습니다.",
        table(["시험", "학습 종료", "C 선택 종료", "면적 종료", "면적 경계(㎡)", *(TARGET_NAMES[t]+" AUC (C)" for t in TARGETS)],
              [[y["test_year"], y["train_end"], y["selection_end"], y["area_end"], " / ".join(map(str,y["edges"])),
                *(f"{r['auc']:.4f} ({r['c']})" for t in TARGETS for r in [y["targets"][t]])] for y in v["yearly"]]),
        "규칙은 2020–2023년 목록을 고정해 2024–2025년을 합쳐 평가했습니다. 매년 초과는 두 해 모두 각 연도 평균을 넘은 수입니다. 미통과는 학습 때 평균을 넘은 쌍에 한합니다. 피셔와 연도·시도 층화 검정의 문턱은 각각 행별 0.05 ÷ n입니다.",
        table(["피해", "집단", "n", "평균 초과", "1.15배 이상", "매년 초과", "피셔", "피셔와 층화"],
              [[TARGET_NAMES[t], label, r["n"], r["lift_above_1"], r["lift_at_least_115"], r["above_1_each_year"], r["significant_again"], r["both_again"]]
               for t in TARGETS for label,r in [("원기록 통과",T[t]["retention"]["passed"]),("원기록 미통과",T[t]["retention"]["rejected"]),("지도 통과",groups[t]["retention"]["passed"])]]),
        "이 검증은 화재 기록을 지도와 같은 분류로 바꾼 시험입니다. 실주소·대장 연결 오류와 현장 날씨 오차는 측정하지 못했습니다. 동일 시험 기간을 여러 번 확인해 다음 연도에 독립 검증이 필요합니다. PCY는 자주 나온 쌍을 찾고, 회귀 모형이 화재 발생 시 피해율을 추정합니다.",
    ])


def report_doc() -> str:
    q, versions = D["comparison"]["questions"], D["comparison"]["versions"]
    keys = [k for k in ("main", "chatgpt", "claude", "now") if k in q["prop_now"]["rows"]]
    gap = {k: q["prop_now"]["rows"][k]["now_minus_this"]["auc_diff"] for k in keys if k != "now"}
    m, all_, bld = T["prop"]["methods"], D["mining"]["basic"]["all"], D["mining"]["basic"]["building"]
    sub = D["submission_check"]["steps"]
    kept = T["prop"]["retention"]
    best = max((r for r in D["pcy_rules"]["pairs"] if r["pass_prop"]), key=lambda r: r["lift_prop"])
    steel = next(r for r in D["pcy_rules"]["pairs"] if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    inside = steel["count_prop"] / META["positives"]["prop"]
    outside = (steel["total_fires"] - steel["count_prop"]) / (META["n_fires"] - META["positives"]["prop"])
    lsh, check = D["lsh_benchmark"], D["lsh_check"]
    parts = [
        "# 수정 전후 비교 보고서",
        NOTE,
        map_results(),
        "## 기존 연구 비교 · 화재 원기록 기준",
        "아래 표에서 지금 판은 비교용 원기록 분석을 뜻합니다. 실제 지도의 검증 결과는 위 표를 사용하세요.",
        "비교하는 판은 팀 원본(minkipper main `339dd85`), ChatGPT 수정본(`58af05e`), `claude/` 폴더(`a6963bc`), 그리고 `chat-gpt/`의 원기록 대조군입니다. 팀 원본 저장소는 읽기만 했습니다.",
        "## 1. 결과부터",
        table(["판", f"재산피해 AUC ({won(META and D['comparison']['versions']['now']['limit'])} 기준)", "상위 10%", f"재산피해 AUC ({won(versions['chatgpt']['limit'])} 기준)", "상위 10%", "인명피해 AUC", "상위 10%"],
              [[versions[k]["label"], *(x for name in ("prop_now", "prop_old", "cas") for x in (f"{q[name]['rows'][k]['auc']:.4f}", pct(q[name]["rows"][k]["top10_rate"])))] for k in keys]),
        f"각 판의 코드로 2020–2023년 화재를 배우게 하고, 2024–2025년 건축물 화재 {D['comparison']['n_test']:,}건을 같은 정답으로 채점했습니다. "
        f"지금 판과 ChatGPT 수정본의 재산피해 AUC 차이는 {gap['chatgpt']['value']:+.4f} (95% 구간 {gap['chatgpt']['ci95'][0]:+.4f} ~ {gap['chatgpt']['ci95'][1]:+.4f})입니다.",
        "인명피해는 조금만 좋아졌고 여전히 약합니다. 이유는 5절에 있습니다.",
        "### 지도와 검증에 적용한 피해 기준",
        f"지도는 2020–2025년 건축물 화재로 다시 학습해 재산피해 {won(META['limits']['prop'])} 이상, 소실면적 {META['limits']['burn']:g}㎡ 이상을 구분합니다. "
        f"검증은 2020–2023년에 정한 재산피해 {won(REPORT['limits']['prop'])} 이상, 소실면적 {REPORT['limits']['burn']:g}㎡ 이상으로 2024–2025년 화재를 평가했습니다. 두 경우 모두 사상자 1명 이상을 인명피해로 분류합니다. 소실면적으로 인접 건물 전파나 확산 속도를 알 수 없습니다.",
        "### 장소 대분류 × 발화요인 × 최초착화물",
        f"세 항목이 확인된 {D['place_patterns']['used']:,}건을 분석했습니다. 미상·기타 등 {D['place_patterns']['excluded']:,}건을 제외했습니다. "
        f"최소 지지도 1%인 {D['place_patterns']['minimum']:,}건 이상 조합 {len(D['place_patterns']['patterns'])}개가 Apriori·PCY·직접 집계 모두 일치했습니다. 발화요인과 최초착화물은 사후 분석에만 사용합니다.",
        "지지도는 세 조건이 함께 나온 비율입니다. 신뢰도는 장소와 발화요인이 같을 때 해당 물건에 먼저 불이 붙은 비율입니다. 이를 전체에서 그 물건이 처음 탄 비율로 나누면 향상도입니다.",
        table(["장소", "발화요인", "최초착화물", "건수", "지지도", "신뢰도", "향상도"],
              [[r["place"], r["cause"], r["first"], f"{r['count']:,}", pct(r["support"],2), pct(r["confidence"],2), f"{r['lift']:.2f}"] for r in D["place_patterns"]["patterns"]]),
        "## 2. 달라진 것",
        table(["항목", "ChatGPT 수정본", "지금"], [
            ["점수", "PCY 60점 + 구조·노후·밀집·업소 40점, 사람이 정한 계수와 경계", f"PCY 빈발 항목 {len(META['frequent_items'])}개와 본페로니를 통과한 쌍을 로지스틱 회귀에 넣어 가중치를 추정. 점수는 과거 화재 안의 백분위"],
            ["피해", "재산피해, 인명피해", "재산피해, 인명피해, 대규모 소실(소실면적 상위 5%)"],
            ["인명피해 모형", "깊이 6 결정 트리", "세 피해 모두 같은 방법. 결정 트리는 비교용"],
            ["모르는 건물 속성", "가능 범위만 표시하고 규칙은 걸리지 않은 것으로 봄", "과거 화재의 비율로 평균하고, 가능한 경우의 90%가 드는 점수 범위를 함께 표시"],
            ["규칙 검정", "441쌍 × 2 = 882번, 추가 조건 있음", f"{META['n_pairs']}쌍 × 3 = {META['n_tests']:,}번. 전체 평균과 견준 피셔 검정과 같은 해·시도끼리 견준 층화 검정을 모두 통과해야 함"],
            ["통과한 규칙", "재산 125, 인명 72", ", ".join(f"{TARGET_NAMES[t]} {META['tally'][t]['passed']}" for t in TARGETS)],
            ["LSH", "20밴드 × 2행, 후보 83%", f"{lsh['chosen']['bands']}밴드 × {lsh['chosen']['rows']}행, 후보 {pct(lsh['chosen']['candidate_share'], 0)}, 재현율 {pct(lsh['chosen']['recall'])}. 기록이 적은 용도는 전수 비교"],
            ["지도", "건물 16단계 이상에서만", "시도 → 시군구 → 읍면동 → 건물. 구역 통계, 화면 CSV, 공식 기준 대조, 점수의 근거 막대"],
            ["AI", "용도와 근거 번호 확인", "숫자·용도·피해 종류·시설 단정·근거 번호 확인, 한 번 재시도, 실패하면 규칙과 사례로 만든 기본 점검표"],
        ]),
        "## 3. ChatGPT 수정본에서 더 찾은 오류",
        table(["#", "문제", "영향", "고친 내용"], [[i, *e] for i, e in enumerate(ERRORS, 1)]),
        "## 4. 원본 영상 및 PDF와의 차이",
        "아래 시각은 원래 제출본 기준입니다. [새 시연 영상](Team01-revised.mp4)과 [새 보고서](Team01-revised.pdf)는 현재 프로그램으로 만들었습니다. 실주소 시연은 인증키가 없어 가상 건물로 대체했습니다.",
        table(["위치", "지금 내용", "바꿀 내용"], [
            ["영상 00:13", "철골조 + 심야 10.7% (1,061/9,878) 대 1.5%, '위험 배수 7.0배'", f"같은 조건의 화재 {steel['total_fires']:,}건 가운데 {steel['count_prop']:,}건({pct(steel['rate_prop'])})이 큰 재산피해, 평균의 {steel['lift_prop']:.2f}배. 10.7%는 반대로 '큰 피해 화재 가운데 이 조건의 비율'이고, 7.0배는 그것을 나머지 화재 속 비율로 나눈 값이라 '이 조건이면 큰 피해가 7배'라는 뜻이 아님. 같은 방법으로 지금 자료를 세면 {pct(inside)} 대 {pct(outside)}"],
            ["영상 00:26, PDF 1–2쪽", "건축물 화재 150,893건", f"{META['n_fires']:,}건. 원래 숫자에는 쓰레기·선박 화재가 섞여 있음"],
            ["영상 00:53", "3,321 → 1,267쌍 (−61.85%)", f"그대로 써도 됨 (전체 화재 기준, {all_['possible_pairs']:,} → {all_['pcy_candidates']:,}). 'PCY가 1.67배 빠르다'는 말은 빼야 함: A-Priori {all_['seconds']['apriori']['mean']:.2f}초, PCY {all_['seconds']['pcy']['mean']:.2f}초"],
            ["영상 01:06, PDF 2쪽", "M=477, 130/130, 기각 46개 중 34개 유지", f"숫자는 재현됨. 다만 불이 난 뒤의 값인 '출동도착'이 들어간 별도 실험. 원기록에서 고른 재산피해 규칙 {kept['passed']['n']}개 중 두 해 합산 평균 초과 {kept['passed']['lift_above_1']}개, 평균의 1.15배 이상 {kept['passed']['lift_at_least_115']}개. 미통과 {kept['rejected']['n']}개 중 각각 {kept['rejected']['lift_above_1']}개와 {kept['rejected']['lift_at_least_115']}개"],
            ["영상 01:15–01:28", "인명피해 AUC 0.4882 → 0.6257", f"{T['cas']['methods']['map']['auc']:.3f}. 0.4882는 재산피해 점수를 인명피해에 쓴 값이라 '개선'으로 부르기 어려움"],
            ["영상 01:33–01:56", "조치원역의 AI 요약에 '교육연구시설'", "용도 코드 08(운수시설)을 교육연구시설로 바꾼 오류 때문. 고친 뒤 실제 키로 다시 찍기"],
            ["영상 02:01", "조치원역 59 → 87점", "새 영상에서는 가상 시연역을 사용함. 당시 입력값이 남아 있지 않아 87점은 재현할 수 없고, 87에 맞추려고 보정하지도 않았음"],
            ["영상 02:13", "장소를 옮겨도 이전 건물 카드가 남음", "이동 시 카드·조회 상태를 지우고 실패 시 건물 CSV 저장을 막음"],
            ["PDF 3쪽 AUC 표", "0.732, 0.7607, 0.626", "지도용 백분위 AUC는 " + ", ".join(f"{TARGET_NAMES[t]} {D['score_model']['verification']['targets'][t]['common']['score_auc']:.4f}" for t in TARGETS) + f". 원기록 비교 실험에서는 재산피해 {m['map']['auc']:.3f}, 인명피해 {T['cas']['methods']['map']['auc']:.3f}, 대규모 소실 {T['burn']['methods']['map']['auc']:.3f}. 결정 트리({m['tree']['auc']:.3f})와 조건 하나({m['single']['auc']:.3f})도 함께 싣기"],
            ["PDF 3쪽 LSH", "후보 98.33% 절감, 0.83ms, 43.7배", f"같은 용도 안 후보 {pct(lsh['chosen']['candidate_share'])}, {lsh['chosen']['median_ms']:.2f}ms, 전수 비교는 {lsh['exact']['median_ms']:.2f}ms. 43.7배는 화재 148,338건을 하나씩 비교한 것과 견준 값"],
            ["PDF 5.3", "`demo_videos/` 8개", "저장소에 없음. 올리거나 문장 삭제"],
            ["PDF 1쪽", "사고 경위 글 태깅(SON)", "구현하지 않음. 그대로 '미구현'으로 두기"],
        ]),
        "## 5. 해결하지 못한 것",
        table(["문제", "왜 못 했나", "해결 방법"], [
            ["실제 API 키로 하는 점검", "작업한 곳에서 브이월드·건축HUB·Solar에 연결할 수 없고 키도 없음. 응답의 모양은 팀원이 실제로 조회한 기록으로 맞췄지만([API_발급.md](API_발급.md) 6절) 이 프로그램으로 직접 부르지는 못함", "키가 있는 컴퓨터에서 `python check_live.py --solar 3`. 서울·세종·대전·부산·충청·농촌을 자동으로 점검하고 `out/live_check.txt`를 남김"],
            ["인명피해 예측이 약함", f"거주자 나이, 대피 시간, 경보기 작동 같은 값이 자료에 없음. 견준 방법 {len(T['cas']['methods'])}가지 가운데 시험 기간 AUC의 최댓값이 {max(r['auc'] for r in T['cas']['methods'].values()):.3f}", "소방청에 인명피해 상세 자료를 요청하거나, 인구총조사의 고령 인구 비율을 읍면동으로 붙이기"],
            ["불이 날 확률", "불이 나지 않은 건물의 자료가 없음", "건축물대장 전체를 받아 시군구·용도별 건물 수를 분모로 쓰기"],
            ["실내·실외, 자체 진압", "원자료에 칸이 없음", "소방청 국가화재정보시스템의 상세 조사서 요청"],
            ["노후도·건물 간격·소방시설의 효과", "화재 기록에 값도 주소도 없음", "번지가 있는 화재 자료를 받아 건축물대장과 잇기"],
            ["시도별 기록 차이", f"소실면적을 0으로 적은 비율이 시도마다 {pct(min(r['zero_burnt_area'] for r in D['audit']['recording_by_sido'].values()), 0)}~{pct(max(r['zero_burnt_area'] for r in D['audit']['recording_by_sido'].values()), 0)}로 다름", "소방서마다의 산정 기준을 확인한 뒤 시도를 조건에 넣을지 결정"],
        ]),
        "## 6. 두 수정본을 합치는 방법",
        "\n".join([
            "- 최종본은 `chat-gpt/` 폴더로 하면 됩니다. ChatGPT의 화면 구성, 시연 모드, 검색 범위 선택, 근거 번호가 있는 AI 답과, `claude/`의 용도·구조 대응표, 대장 연결, 서버 보안, 행정구역 처리를 모두 옮겼습니다.",
            "- `claude/` 폴더는 이전 판의 기록입니다. 두 폴더의 점수 방식이 다르므로 섞어 쓰면 안 됩니다.",
            "- 팀 저장소에 올릴 때는 `chat-gpt/`의 내용을 `final/`에 통째로 넣고, 예전 `FireRiskMap.exe`와 `data/`의 옛 JSON은 지우세요. 예전 exe는 고치기 전 점수를 보여 줍니다.",
            "- 발표 자료의 숫자는 `report_lsh.html`(또는 `docs/Team01-revised.pdf`)에서 가져오면 프로그램과 일치합니다.",
        ]),
        "## 7. 팀원 저장소에서 배운 것",
        "[seenos/fire-damage-analysis](https://github.com/seenos/fire-damage-analysis)(커밋 `b3953ef`)를 읽고 아래를 이 폴더의 방식으로 새로 만들었습니다. 그 저장소는 고치지 않았습니다.",
        table(["그 저장소의 것", "여기서 한 것"], [
            ["해·시도 안에서 피해를 섞는 무작위 대조", "같은 대조를 우리 규칙 전체에 해 보고, 드러난 문제를 층화 검정으로 고침"],
            ["두 조건이 함께인 화재를 조건 하나만 맞는 화재와 비교", "모든 규칙에 조건 하나일 때의 피해율을 붙이고, 연도·시도·연면적·용도까지 맞춘 비교를 더함"],
            ["해마다 다시 배우는 검증", "전해까지로 규칙과 점수를 새로 만들어 다음 해를 맞히는 표를 더함"],
            ["연속지적도 필지번호로 건축HUB를 조회한 실제 기록", "건물 → 필지 → 대장 순서로 잇도록 바꿈"],
            ["조치원역 둘레 938동의 실제 용도·구조 코드", "코드 대응표의 시험 자료로 사용. 화재 통계에 대응하는 분류가 없는 두 코드(기타조적, 강파이프) 말고는 모두 읽음"],
        ]),
        "## 8. 주제에서 달라진 점",
        "\n".join([
            "- 주제는 그대로입니다. A-Priori·PCY로 피해 패턴을 찾고, 본페로니로 거르고, MinHash·LSH로 비슷한 화재를 찾고, 결정 트리와 비교합니다.",
            "- 점수의 가중치를 정하는 데 로지스틱 회귀를 더했습니다. 배점을 없애려면 가중치를 자료에서 정하는 방법이 필요했습니다. 회귀에 들어가는 조건과 쌍은 PCY와 본페로니가 고른 것뿐입니다.",
            f"- '대규모 소실'(소실면적)을 피해의 한 종류로 더했습니다. 전달받은 요구 사항에 있던 항목입니다. 가장 큰 향상도는 재산피해에서 {short(best['items'])}의 {best['lift_prop']:.2f}배입니다.",
        ]),
        f"참고: 제출 실험은 후보 {sub['submitted']['pairs']}쌍, 통과 {sub['submitted']['passed']}개였고, 새 질의 {check['new_queries']['overall']['n']}개에서 LSH 자동 방식의 재현율은 {pct(check['new_queries']['overall']['automatic'])}, 건축물 화재의 PCY 후보는 {bld['possible_pairs']:,} → {bld['pcy_candidates']:,}쌍입니다.",
    ]
    return "\n\n".join(parts) + "\n"


# ═════════════ 가중치 ═════════════
def weights_doc() -> str:
    s, model = D["sensitivity"]["targets"], D["score_model"]["targets"]
    v = D["score_model"]["verification"]
    META = D["score_model"]["map_rules"]["metadata"]
    sel = {"c": {t: {"curve":v["cv"][t], "chosen":v["c"][t]} for t in TARGETS}}
    unverified = s["prop"]["unverified_30"]
    top = {t: sorted(model[t]["items"].items(), key=lambda kv: -abs(kv[1]))[:6] for t in TARGETS}
    parts = [
        "# 가중치를 정한 근거",
        NOTE,
        "## 1. 정해진 배점이 있는지 먼저 찾았습니다",
        "건축물대장과 날씨만으로 건물의 화재 위험을 몇 점씩 매기라고 정한 공공 기준은 찾지 못했습니다. 공식 제도는 관리 대상을 정하거나 현장을 조사해 평가합니다.",
        table(["자료", "무엇을 정하나", "이 지도에 배점으로 쓸 수 없는 까닭"], [
            ["[화재예방법 시행령 별표 4](https://law.go.kr/flDownload.do?flSeq=140204569&bylClsCd=110201)", "소방안전관리대상물 특급·1급·2급·3급", "규모로 관리 의무를 나눔. 피해의 크기를 점수로 매기지 않음"],
            ["[다중이용업소법의 화재위험평가](https://www.nepla.ai/law/%EB%8B%A4%EC%A4%91%EC%9D%B4%EC%9A%A9%EC%97%85%EC%86%8C%EC%9D%98-%EC%95%88%EC%A0%84%EA%B4%80%EB%A6%AC%EC%97%90-%EA%B4%80%ED%95%9C-%ED%8A%B9%EB%B3%84%EB%B2%95)", "다중이용업소가 밀집한 지역·건물의 위험 등급", "평가 대행자가 현장에서 피난·방화 시설을 조사해야 함"],
            ["[건물별 화재 위험도 예측 및 분석 (2021)](https://koreascience.or.kr/article/JAKO202130053216369.pdf)", "서울 건물의 재산피해액과 화재 발생 여부를 기계학습으로 예측", "배점이 아니라 자료에서 배움"],
            ["[화재 확대 및 연면적을 고려한 용도별 화재위험분석 (2021)](https://doi.org/10.9798/KOSHAM.2021.21.6.141)", "층수·연면적과 화재 확대의 관계", "연면적과 층수를 조건에 넣은 근거로 씀"],
            ["[Firebird, KDD 2016](https://arxiv.org/abs/1602.09067)", "애틀랜타 상업 건물의 화재 위험 점수", "과거 자료로 배우고 다음 기간의 화재로 검증하는 절차를 따름"],
        ]),
        "그래서 배점을 사람이 정하지 않고 과거 화재에서 추정한 뒤, 배우지 않은 기간의 화재로 확인했습니다.",
        "## 2. 지도 점수",
        "학습과 입력에서 건축물대장과 공통으로 표현할 수 있는 용도만 사용합니다. 세부 업종과 발화 장소 설명은 과거 사례에 남깁니다. 대장 간 용도 충돌은 미상 처리합니다.",
        "\n".join([
            f"1. 건축물 화재의 1% 이상에 나온 조건 {len(META['frequent_items'])}개를 PCY로 찾습니다.",
            f"2. 빈발 쌍 {META['n_pairs']}개를 피해마다 두 번 검정합니다. 전체 평균과 견준 피셔 검정과, 같은 해·시도의 화재끼리 견준 층화 검정입니다. 본페로니 보정을 하고도 둘 다 통과한 쌍만 남깁니다.",
            "3. 조건과 쌍을 로지스틱 회귀에 넣습니다. 계수가 가중치입니다. 크기가 지나치게 커지지 않게 누르는 정도(C)는 2020–2023년 안에서 고릅니다.",
            "4. 예측한 피해 비율이 과거 화재의 몇 %보다 높은지가 점수입니다. 등급은 20점씩 나눕니다. A는 과거 화재 가운데 예측이 높은 쪽 20%라는 뜻이라 경계를 따로 정할 필요가 없습니다.",
        ]),
        table(["C (2020–2023년 교차검증 AUC)", *next(iter(sel["c"].values()))["curve"], "고른 값"], [[TARGET_NAMES[t], *(f"{v:.4f}" for v in sel["c"][t]["curve"].values()), sel["c"][t]["chosen"]] for t in TARGETS]),
        "계수가 큰 조건입니다. 양수는 피해를 늘리는 쪽, 음수는 줄이는 쪽입니다. 쌍의 계수가 따로 더해지므로 이 표만으로 건물의 점수를 계산할 수는 없습니다.",
        table(["재산피해", "계수", "인명피해", "계수", "대규모 소실", "계수"], [[x for t in TARGETS for x in (top[t][k][0], f"{top[t][k][1]:+.2f}")] for k in range(6)]),
        "## 3. 없앤 배점",
        table(["예전 값", "판단"], [
            ["PCY 60 : 물리 40", f"교차검증에서 PCY 비중을 0부터 100%까지 바꿔도 재산피해 AUC는 최대 {max(s['prop']['weight'].values()):.3f}. 원기록 회귀는 {s['prop']['now']:.3f}"],
            [f"로그 계수 {baselines.OLD_LOG_COEF:.0f}, 겹침 3·6점, 상한 {baselines.OLD_CAP}점", f"계수를 10~40으로 바꾸면 {min(s['prop']['coef'].values()):.3f}~{max(s['prop']['coef'].values()):.3f}. 23을 고를 까닭이 없음"],
            ["노후도 10, 밀집도 8, 업소 12점", f"화재 기록에 값이 없어 확인할 수 없음. 이 30점만으로 화재의 {pct(unverified['changes_grade'], 0)}에서 등급이 바뀔 수 있고 {pct(unverified['two_or_more'], 0)}는 두 등급 이상 바뀔 수 있음. 지도에는 참고 정보로만 표시"],
            ["구조 10점 (목조 10, 샌드위치패널 9 …)", "구조를 조건으로 넣어 자료에서 추정"],
            ["날씨 가감점", "습도와 풍속을 조건으로 넣어 자료에서 추정"],
            ["등급 경계 30·45·60·75, 인명 평균의 3배 = 100점", "백분위와 5등분으로 바꿈"],
        ]),
        "## 4. 남아 있는 약속",
        "연구팀이 정한 선택과 원기록 실험에서 확인한 민감도입니다. 용도 분류와 등급 수 역시 설계 선택입니다.",
        table(["약속", "근거", "바꾸면"], [
            ["최소 지지도 1%", "팀 보고서의 값", ", ".join(f"{float(k):.1%} → {v:.4f}" for k, v in s["prop"]["support"].items()) + " (재산피해 AUC)"],
            ["유의수준 0.05", "통계의 관례", ", ".join(f"{k}: {v:.4f}" for k, v in s["prop"]["alpha"].items())],
            ["큰 피해 = 상위 5%", "팀 보고서의 기준을 건축물 화재 안에서 계산", "; ".join(f"상위 {float(k):.0%}로 배우면 순위 상관 {v['spearman']:.2f}, 같은 등급 {pct(v['same_grade'], 0)}" for k, v in s["prop"]["share"].items() if k != "0.05")],
            ["시간대·층수·습도 구간", "팀 보고서의 값", "바꾸지 않음"],
            ["연면적 구간", "2020–2023년 연면적의 사분위수", "자료에서 계산"],
            ["모르는 속성: 조건이 같은 화재 30건 이상", "비율을 낼 최소 표본", "-"],
        ]),
        f"본페로니 검정을 하지 않아도 AUC는 거의 같습니다. 층화 검정을 더하면 재산피해 AUC가 오히려 조금 낮아집니다 ({s['prop']['alpha']['층화 검정 없이']:.4f} → {s['prop']['now']:.4f}). 검정은 예측을 좋게 하려는 것이 아니라 화면에 보여 줄 규칙을 믿을 만한 것만 남기려고 씁니다.",
        "## 5. 넣지 않은 것: 시도",
        f"시도를 조건에 넣으면 교차검증 AUC가 오릅니다 (재산피해 {s['prop']['now']:.3f} → {s['prop']['with_sido']:.3f}, 대규모 소실 {s['burn']['now']:.3f} → {s['burn']['with_sido']:.3f}). 그래도 넣지 않았습니다. "
        f"시도마다 소실면적을 0으로 적은 비율이 {pct(min(r['zero_burnt_area'] for r in D['audit']['recording_by_sido'].values()), 0)}~{pct(max(r['zero_burnt_area'] for r in D['audit']['recording_by_sido'].values()), 0)}, ㎡당 피해액의 중앙값이 {min(r['damage_per_m2_thousand_krw'] for r in D['audit']['recording_by_sido'].values()):.0f}~{max(r['damage_per_m2_thousand_krw'] for r in D['audit']['recording_by_sido'].values()):.0f}천 원으로 달라, 건물의 위험이 아니라 기록하는 방식을 배울 수 있기 때문입니다. 대신 지도를 축소하면 구역마다 실제 비율과 조건으로 예상한 비율을 함께 보여 줍니다.",
        "## 6. 낮은 점수와 모르는 것을 구분합니다",
        "\n".join([
            "- 확인된 건물 속성이 하나도 없으면 점수를 내지 않고 '판정하지 않음'으로 표시합니다.",
            "- 일부만 모르면 과거 화재의 비율로 평균한 점수와 함께, 가능한 경우의 90%가 드는 점수 범위를 보여 줍니다. 범위가 두 등급 이상에 걸친 건물은 지도에서 점선으로 그립니다.",
            f"- 시험 기간 화재에서 용도를 일부러 가리면, 없는 것으로 볼 때 예측 평균이 {pct(T['prop']['hidden']['용도']['empty']['mean_predicted'])}로 실제 {pct(T['prop']['hidden']['용도']['empty']['observed'])}보다 크게 낮고, 평균하는 방법은 {pct(T['prop']['hidden']['용도']['average']['mean_predicted'])}입니다. AUC도 {T['prop']['hidden']['용도']['empty']['auc']:.3f} → {T['prop']['hidden']['용도']['average']['auc']:.3f}로 좋아집니다.",
        ]),
        "## 7. 공식 기준과의 대응표",
        "안전등급이 아닙니다. 건축물대장으로 확인할 수 있는 요건만 '해당 / 해당 없음 / 확인 불가'로 보여 주고 점수에는 넣지 않습니다.",
        table(["지도에 보이는 이름", "근거", "대조하는 값", "확인할 수 없는 것"], [
            [*official_criteria.CRITERIA[0], "아파트는 지상 30층(특급 50층) 이상. 그 밖은 11층(특급 30층) 또는 연면적 1만 5천㎡(특급 10만㎡) 이상", "건물 높이, 지하층을 더한 층수, 가스 저장량"],
            [*official_criteria.CRITERIA[1], "지상 6층 이상. 판매·운수·창고는 5천㎡, 의료·노유자·숙박은 600㎡ 이상", "법은 해당 용도의 바닥면적 합계로 정하지만 대장의 연면적으로 대신함. 수용인원, 무창층, 실제 설치 여부"],
            [*official_criteria.CRITERIA[2], "공장, 창고, 판매시설, 목조인지", "밀집 지역인지, 실제로 지정됐는지"],
            [*official_criteria.CRITERIA[3], "3층 이상이고 근린생활·의료·교육·노유자·수련·숙박시설인지", "가연성 외장재, 스프링클러 유무, 다중이용업소 여부"],
            [*official_criteria.CRITERIA[4], "사용승인 후 30년이 지났는지", "보수 여부, 지금의 상태"],
        ]),
        f"공식 기준에 해당하는 개수로 시험 기간의 화재를 줄 세우면 AUC가 재산피해 {T['prop']['methods']['official']['auc']:.3f}, 인명피해 {T['cas']['methods']['official']['auc']:.3f}입니다. 피해를 예측하려고 만든 기준이 아니므로 틀렸다는 뜻이 아닙니다.",
        "법령: [화재예방법](https://www.nepla.ai/law/화재의-예방-및-안전관리에-관한-법률), [건축물관리법](https://www.nepla.ai/law/건축물관리법). 스프링클러 기준은 소방시설법 시행령 별표 4입니다.",
    ]
    return "\n\n".join(parts) + "\n"


# ═════════════ 성능 ═════════════
def performance_doc() -> str:
    m, lsh, check = D["mining"], D["lsh_benchmark"], D["lsh_check"]
    all_, bld, before, hc = m["basic"]["all"], m["basic"]["building"], m["before"], m["hash_cost"]
    ap, pp = bld["pass_seconds"]["apriori"], bld["pass_seconds"]["pcy"]
    new, old = check["new_queries"], check["previous_queries"]
    parts = [
        "# 알고리즘 성능 비교",
        NOTE,
        f"측정한 곳: {m['environment']}, 2코어. 시간은 컴퓨터마다 다릅니다. 모든 비교에서 두 알고리즘의 빈발 쌍과 횟수가 같은지 확인하고, 다르면 멈추게 했습니다.",
        "## 1. A-Priori와 PCY",
        table(["자료", "화재", "항목", "가능한 쌍", "PCY 후보", "감소", "빈발 쌍", "A-Priori (초)", "PCY (초)", "2회차 메모리 A-Priori / PCY"],
              [[r["label"], f"{r['n']:,}", r["items"], f"{r['possible_pairs']:,}", f"{r['pcy_candidates']:,}", pct(r["reduction"]), f"{r['frequent_pairs']:,}", sec(r["seconds"]["apriori"]), sec(r["seconds"]["pcy"]), f"{r['apriori_bytes']:,} / {r['pcy_bytes']:,}B"] for r in (all_, bld)]),
        "\n".join([
            "- 둘 다 장바구니를 두 번 훑습니다.",
            "- 메모리는 교재 §6.3.1의 셈법입니다. A-Priori는 삼각 행렬(쌍마다 4바이트)과 표(쌍마다 12바이트) 가운데 작은 쪽, PCY는 비트맵과 후보마다 12바이트입니다.",
            f"- PCY가 메모리에서 이기려면 후보가 가능한 쌍의 3분의 1보다 적어야 합니다. 건축물 화재에서는 빈발 쌍만 {bld['frequent_pairs']}개라 {bld['apriori_bytes'] // 12}개 아래로 줄일 수 없습니다.",
            f"- 시간은 PCY가 더 깁니다. 건축물 화재에서 첫 번째 훑기는 A-Priori {ap[0]:.2f}초, PCY {pp[0]:.2f}초입니다. PCY는 여기서 모든 쌍을 해시합니다. 두 번째 훑기는 {ap[1]:.2f}초와 {pp[1]:.2f}초입니다. 쌍의 종류가 적어 덜 세는 이득이 작고, 후보인지 확인하는 일이 더해집니다.",
        ]),
        table(["파이썬이 실제로 쓴 메모리 (최고)", "A-Priori", "PCY"], [[r["label"], *(f"{r['python_peak_bytes'][k] / 1e6:.1f}MB" for k in ("apriori", "pcy"))] for r in (all_, bld)]),
        "실제 메모리는 장바구니를 묶어 둔 표가 대부분이라 두 알고리즘이 비슷합니다. 위의 셈법은 두 번째 훑기에서 쌍을 세는 표만 견준 것입니다.",
        "## 2. 무엇을 빠르게 했나",
        table(["건축물 화재", "고치기 전 (초)", "지금 (초)", "고치기 전 코드를 tracemalloc을 켜고 재면"],
              [[name, sec(before["seconds"][k]), sec(bld["seconds"][k]), f"{before['with_tracemalloc'][k]:.1f}초"] for k, name in (("apriori", "A-Priori"), ("pcy", "PCY"))]),
        "\n".join([
            f"- 같은 장바구니를 한 번만 계산합니다. {bld['n']:,}건에서 서로 다른 장바구니는 {bld['distinct_baskets']:,}개이고, 만들어야 할 쌍은 {hc['pairs_all']:,}개에서 {hc['pairs_distinct']:,}개로 줄었습니다.",
            f"- PCY의 해시 (a × 10007 + b) mod n에서 곱셈과 나머지를 항목마다 한 번만 계산합니다. 쌍마다 계산하면 {hc['hash_each_pair']:.2f}초, 미리 계산하면 세는 것까지 {hc['count_buckets']:.2f}초입니다.",
            f"- PCY의 비트맵은 파이썬 목록 대신 바이트 배열에 버킷마다 1비트로 둡니다. 버킷 {bld['n_buckets']:,}개에 {(bld['n_buckets'] + 7) // 8}바이트입니다.",
            "- 묶어서 세기는 두 알고리즘에 똑같이 적용했습니다. 메모리 추적기를 켜고 재면 메모리를 자주 잡는 쪽이 실제보다 훨씬 느려 보입니다. ChatGPT 문서의 27.75초와 56.53초가 그렇게 잰 값입니다.",
        ]),
        "## 3. 버킷 수",
        table(["버킷", "빈발 버킷", "후보", "빈발이 아닌데 남은 후보", "2회차 메모리", "시간 (초)"], [[f"{r['n_buckets']:,}", f"{r['frequent_buckets']:,}", f"{r['candidates']:,}", r["false_candidates"], f"{r['pass2_bytes']:,}B", r["seconds"]] for r in m["buckets"]]),
        f"메모리가 가장 작은 {m['chosen_buckets']['smallest_memory']:,}개를 씁니다.",
        "## 4. 최소 지지도",
        table(["최소 지지도", "빈발 항목", "가능한 쌍", "PCY 후보", "감소", "A-Priori (초)", "PCY (초)", "메모리 A-Priori / PCY"],
              [[pct(r["support"]), r["frequent_items"], f"{r['possible_pairs']:,}", f"{r['pcy_candidates']:,}", pct(r["reduction"]), sec(r["seconds"]["apriori"]), sec(r["seconds"]["pcy"]), f"{r['apriori_bytes']:,} / {r['pcy_bytes']:,}B"] for r in m["supports"]]),
        "## 5. 자료 크기 (전체 화재)",
        table(["화재", "PCY 후보 감소", "A-Priori (초)", "PCY (초)"], [[f"{r['n']:,}", pct(r["reduction"]), sec(r["seconds"]["apriori"]), sec(r["seconds"]["pcy"])] for r in m["sizes"]]),
        "## 6. PCY가 유리해지는 조건",
        table(["항목", "종류", "최소 지지도", "가능한 쌍", "PCY 후보", "메모리 A-Priori / PCY", "A-Priori (초)", "PCY (초)"],
              [[r["label"], f"{r['items']:,}", pct(r["support"]), f"{r['possible_pairs']:,}", f"{r['pcy_candidates']:,}", f"{r['apriori_bytes']:,} / {r['pcy_bytes']:,}B", sec(r["seconds"]["apriori"]), sec(r["seconds"]["pcy"])] for r in m["details"]]),
        "항목을 소분류·시군구·센터까지 잘게 나누면 메모리에서는 PCY가 크게 유리해집니다. 시간은 이 실험의 어느 조건에서도 PCY가 짧지 않았습니다.",
        "## 7. MinHash · LSH",
        f"화재 {lsh['n_fires']:,}건은 서로 다른 집합 {lsh['distinct_sets']:,}개입니다. 질의 {lsh['n_queries']}개에서 상위 3건을 전수 비교와 견줬습니다. 고르는 규칙: {lsh['rule']}.",
        table(["밴드 × 행", "해시", "재현율", "같은 용도 안 후보", "중앙값 (ms)", "평균 (ms)"], [[f"{g['bands']} × {g['rows']}" + (" **(선택)**" if (g["bands"], g["rows"]) == (lsh["chosen"]["bands"], lsh["chosen"]["rows"]) else ""), g["hashes"], pct(g["recall"]), pct(g["candidate_share"]), g["median_ms"], g["mean_ms"]] for g in lsh["grid"]] + [["전수 비교 (같은 용도만)", "", "100%", "100%", lsh["exact"]["median_ms"], lsh["exact"]["mean_ms"]]]),
        f"집합이 {similar_fire_lsh.EXACT_LIMIT:,}개 이하인 용도는 LSH를 쓰지 않고 모두 비교합니다. 이번 환경에서는 {lsh['break_even_sets']:,}개쯤에서 두 방법의 시간이 같아집니다.",
        "### 밴드를 고를 때 쓰지 않은 질의로 다시 확인",
        "ID 재현율은 전수 검색 상위 3건과 같은 사례 ID를 찾은 비율의 질의별 평균입니다. 전수로 3건을 못 채우면 찾은 건수를 분모로 씁니다. 동점 허용은 마지막 사례와 유사도가 같은 다른 사례도 정답으로 인정합니다.",
        f"새 질의 {new['overall']['generated']}개 중 전수 결과도 없는 {new['overall']['no_match']}개를 제외했습니다. 밴드 선택과 아래 두 실험 모두 ID 재현율을 기본으로 사용합니다. 자동은 기록이 적거나 후보가 부족할 때 전수 검색합니다.",
        table(["질의", "평가 수", "LSH만", "자동", "자동 중 전수", "순서까지 일치", "동점 허용 LSH", "동점 허용 자동"],
              [[name, r["n"], pct(r["lsh_only"],2), pct(r["automatic"],2), r["exact_searches"], r["identical"], pct(r["tie_lsh_only"],2), pct(r["tie_automatic"],2)] for name,r in (("새 질의",new["overall"]), ("기존 조건",old["overall"]))]),
        table(["기존 조건의 용도", "LSH만", "자동", "전수 사용"], [[k, pct(r["lsh_only"], 2), pct(r["automatic"], 2), r["exact_searches"]] for k, r in old["by_use"].items()]),
        "기존 조건은 현재의 용도 분류를 사용하고 주소 우선순위를 적용하지 않아 과거 수치와 직접 비교하지 않습니다. 화면에서 ‘모두 비교’를 켜면 모든 후보를 비교합니다.",
        map_results(),
        "## 8. 피해 예측 · 원기록 비교 실험",
        *(f"**{TARGET_NAMES[t]}** (시험 기간 {T[t]['n_test_hits']:,}건, {pct(T[t]['base_rate_test'], 2)})\n\n" + table(["방법", "ROC-AUC", "배운 자료의 AUC", "PR-AUC", "상위 10%", "Brier", "RMSE", "MAE", "보정 오차"], [[r["label"], f"{r['auc']:.4f}", f"{r['train_auc']:.4f}", f"{r['pr_auc']:.4f}", pct(r["top10_rate"]), f"{r['brier']:.5f}", f"{r['rmse']:.4f}", f"{r['mae']:.4f}", f"{100 * r['calibration_error']:.2f}%p"] for r in T[t]["methods"].values()]) for t in TARGETS),
        "확률이 아닌 점수(규칙 하나, 조건 하나, 예전 배점, 공식 기준)는 학습 기간의 피해 비율로 바꾼 뒤 Brier·RMSE·MAE를 쟀습니다. 척도가 다른 값을 100점으로 바꿔 견주지 않았습니다.",
    ]
    return "\n\n".join(parts) + "\n"


# ═════════════ 검증 ═════════════
def validation_doc() -> str:
    a, s = D["audit"], D["submission_check"]
    c = REPORT["selection"]["unknown"]
    check = D["pair_checks"]["shuffled"]
    parts = [
        "# 자료 점검과 검증 결과",
        NOTE,
        "다시 만들기: `python reproduce.py` (전부, 약 20분) · `python reproduce.py --only 지도` (지도에 쓰는 결과만) · `python reproduce.py --test` (테스트까지)",
        "## 1. 자료 점검",
        table(["확인한 것", "결과"], [
            ["원자료", f"{a['rows']:,}건. 읽을 때마다 SHA-256을 확인하고 다르면 멈춤"],
            ["화재번호 중복", f"{a['repeated_ids']}건"],
            ["번호만 다르고 내용이 같은 건축물 화재", f"{a['same_content_different_id']}건, 학습과 시험에 걸친 것 {a['same_content_across_split']}건"],
            ["학습과 시험에 함께 든 화재", f"{a['ids_in_train_and_test']}건"],
            ["불이 난 뒤의 값을 조건에 썼나", f"{len(a['after_fire_columns_used'])}개 (도착·진압 시각, 발화요인, 소실면적 등 {len(a['after_fire_columns'])}개 칸과 대조)"],
            ["습도 오류값", f"100% 초과 {a['weather']['humidity_over_100']}건, 0 이하 {a['weather']['humidity_zero_or_less']:,}건 → 항목을 만들지 않음"],
        ]),
        "### 해마다 달라지는 기준",
        table(["연도", "건축물 화재", "그해만의 상위 5% 기준", "재산피해 비율", "인명피해 비율", "대규모 소실 비율"], [[r["year"], f"{r['fires']:,}", won(r["own_limit_prop"]), pct(r["prop"], 2), pct(r["cas"], 2), pct(r["burn"], 2)] for r in a["by_year"]]),
        "피해액의 상위 5% 기준이 해마다 오릅니다. 학습 기간의 기준을 시험 기간에 쓰면 비율이 5%보다 높아지고, 예측 비율은 실제보다 조금 낮게 나옵니다.",
        "### 기록이 없는 값",
        table(["속성", "기록 없음", "그때의 재산피해", "인명피해", "대규모 소실"], [[k, pct(r["share"]), pct(r["prop"]), pct(r["cas"]), pct(r["burn"])] for k, r in a["missing"].items()]),
        "용도가 '기타'인 화재는 피해가 작습니다. 지도에서 용도를 모르는 건물을 이런 화재로 다루면 안 됩니다.",
        "### 시도마다 다른 기록 방식",
        table(["시도", "건축물 화재", "소실면적을 0으로 적은 비율", "㎡당 피해액 중앙값 (천 원, 10㎡ 이상 탄 화재)"], [[k, f"{r['fires']:,}", pct(r["zero_burnt_area"], 0), r["damage_per_m2_thousand_krw"]] for k, r in a["recording_by_sido"].items()]),
        map_results(),
        "## 2. 시간 분할 검증 · 원기록 대조군",
        f"2020–2023년 {REPORT['n_train']:,}건으로 피해 기준, 규칙, 가중치, 점수표를 만들고 2024–2025년 {REPORT['n_test']:,}건에 그대로 매겼습니다. 규제 세기, 비교용 트리의 깊이, 모르는 속성을 다루는 방법은 2020–2023년에서 한 해씩 빼 가며 골랐습니다. 방법별 성능은 [성능_비교.md](성능_비교.md)에 있습니다.",
        "다만 2024–2025년 화재는 여러 판을 견주느라 되풀이해 쓴 자료입니다. 처음 보는 자료라고 할 수는 없으니 2026년 자료가 나오면 다시 확인해야 합니다.",
        table(["등급", *(f"{TARGET_NAMES[t]} (95% 구간)" for t in TARGETS)], [[g, *(f"{pct(T[t]['grades'][k]['rate'])} ({pct(T[t]['grades'][k]['ci95'][0])}–{pct(T[t]['grades'][k]['ci95'][1])})" for t in TARGETS)] for k, g in enumerate("ABCDE")]),
        "### 다른 방법과의 차이",
        table(["피해", "견준 방법", "AUC 차이", "95% 구간 (화재 단위)", "95% 구간 (시군구 묶음)", "상위 10% 차이", "95% 구간 (시군구 묶음)"],
              [[TARGET_NAMES[t], T[t]["methods"][k]["label"], f"{v['by_fire']['auc_diff']['value']:+.4f}", " ~ ".join(f"{x:+.4f}" for x in v["by_fire"]["auc_diff"]["ci95"]), " ~ ".join(f"{x:+.4f}" for x in v["by_region"]["auc_diff"]["ci95"]), f"{100 * v['by_region']['top10_diff']['value']:+.1f}%p", " ~ ".join(f"{100 * x:+.1f}" for x in v["by_region"]["top10_diff"]["ci95"])] for t in TARGETS for k, v in T[t]["difference"].items()]),
        "구간은 같은 화재에 매긴 두 점수를 짝지은 DeLong 방법입니다. 시군구 묶음은 같은 지역의 화재끼리 닮은 만큼 구간을 넓힌 것입니다.",
        "### 규칙은 미래에도 유지되나",
        table(["피해", "검정", "규칙", "평균보다 높음", "두 해 모두 높음", "피셔 재통과", "평균 향상도"], [[TARGET_NAMES[t], name, r["n"], r["lift_above_1"], r["above_1_each_year"], r["significant_again"], f"{r['mean_lift_train']} → {r['mean_lift_test']}"] for t in TARGETS for k, name in (("passed", "통과"), ("rejected", "기각")) for r in (T[t]["retention"][k],)]),
        "기각한 규칙도 많은 수가 방향은 유지했습니다. 기각은 틀렸다는 뜻이 아니라 우연과 구별할 만큼 확실하지 않다는 뜻입니다.",
        "### 해마다 다시 배워도 맞나",
        "전해까지의 화재로 피해 기준, 규칙, 가중치를 새로 만들고 다음 해의 화재를 맞혔습니다. 원기록 대조군은 규제 세기와 연면적 경계를 2023년까지의 값으로 고정해 2022·2023년 결과는 탐색용으로만 봅니다. 지도용 연도별 검증은 위 표에 있습니다.",
        table(["배운 해", "맞힌 해", *(f"{TARGET_NAMES[t]} {x}" for t in TARGETS for x in ("AUC", "상위 10%", "규칙 유지"))],
              [["–".join(map(str, y["train_years"])), y["test_year"], *(x for t in TARGETS for r in (y["targets"][t],) for x in (f"{r['map']['auc']:.3f}", pct(r["map"]["top10_rate"]), f"{r['rules']['lift_above_1']}/{r['rules']['n']}"))] for y in REPORT["yearly"]]),
        "같은 해들에서 조건 하나만 쓴 재산피해 AUC는 " + ", ".join(f"{y['targets']['prop']['single']['auc']:.3f}" for y in REPORT["yearly"]) + ", 예전 배점은 " + ", ".join(f"{y['targets']['prop']['team']['auc']:.3f}" for y in REPORT["yearly"]) + "이었습니다.",
        "### 용도 안에서만 견주면",
        table(["용도", "시험 화재", "재산피해 AUC"], [[r["group"], f"{r['n']:,}", f"{r['auc']:.3f}"] for r in T["prop"]["groups"]["use"]["rows"][:10]]),
        "전체 AUC의 많은 부분은 용도끼리의 차이에서 나옵니다. 같은 용도의 건물끼리는 덜 정확합니다.",
        "### 모르는 속성",
        table(["피해", "가린 속성", "없는 것으로 둠: AUC / 예측 평균", "비율로 평균: AUC / 예측 평균", "실제"], [[TARGET_NAMES[t], k, f"{r['empty']['auc']:.3f} / {pct(r['empty']['mean_predicted'])}", f"{r['average']['auc']:.3f} / {pct(r['average']['mean_predicted'])}", pct(r["average"]["observed"])] for t in TARGETS for k, r in T[t]["hidden"].items()]),
        "2020–2023년 교차검증에서 비율로 평균하는 쪽의 Brier가 작은 경우는 " + ", ".join(f"{TARGET_NAMES[t]} {c[t]['average_better']}/{c[t]['of']}" for t in TARGETS) + "입니다.",
        "## 3. 규칙을 따져 보기",
        "### 피해를 무작위로 섞으면",
        f"같은 해·같은 시도 안에서 화재의 피해를 무작위로 섞으면 건물 조건과 피해의 관계가 사라집니다. 이렇게 섞은 자료 {check['repeats']:,}벌에 똑같은 검정을 했습니다. 제대로 된 기준이라면 하나라도 통과하는 일이 100번에 5번을 넘지 않아야 합니다.",
        table(["검정", *(f"{TARGET_NAMES[t]}: 실제 / 섞은 자료 평균 / 최대" for t in TARGETS), "세 피해를 합쳐 하나라도 통과한 비율"],
              [[name, *(f"{r['observed']} / {r['mean']:g} / {r['max']}" for t in TARGETS for r in (check[k]["targets"][t],)), pct(check[k]["all"]["share_with_any"])] for k, name in (("fisher", "피셔 검정만 (전체 평균과 비교)"), ("both", "피셔 + 층화 검정 (지금 쓰는 기준)"))]),
        "피셔 검정만으로는 섞은 자료에서도 재산피해 규칙이 수십 개씩 통과합니다. 시도마다 건물의 구성과 피해 비율이 함께 다르기 때문입니다. 층화 검정은 같은 해·시도 안의 화재끼리만 견줘 이 차이를 없앱니다.",
        "### 두 조건이 함께라서 위험한가",
        table(["피해", "규칙", "조건 하나일 때 각각보다 높음", "연도·시도·연면적·용도를 맞춰도 높음", "맞추고 나면 둘 중 한쪽보다 높지 않음"], [[TARGET_NAMES[t], r["rules"], r["above_each"], r["above_each_matched"], r["not_above_one"]] for t in TARGETS for r in (D["pair_checks"]["matched"]["targets"][t],)]),
        "두 조건이 다 맞는 화재를 첫째 조건만 맞는 화재, 둘째 조건만 맞는 화재와 각각 견줬습니다. 많은 규칙은 한 조건의 효과가 이어진 것이고, 함께일 때 더 위험하다고 말할 수 있는 규칙은 일부입니다. 지도의 규칙 카드에는 조건 하나일 때의 피해율을 함께 적었습니다.",
        "## 4. 제출 실험 'M=477, 130/130'",
        "팀 저장소에는 결과만 있고 스크립트가 없습니다. 보고서에 적힌 학습 101,220건과 기준 48,492천 원에서 거꾸로 조건을 찾아 " + ("열두 숫자를 모두 재현했습니다." if all(s["reproduced"].values()) else f"재현을 시도했습니다. 일치 여부: {s['reproduced']}"),
        table(["조건", "학습 화재", "후보 쌍", "향상도 1.15 이상", "통과", "통과 유지", "통과 평균 향상도", "다시 유의", "기각", "기각 유지"], [[r["label"], f"{r['n_train']:,}", r["pairs"], r["above"], r["passed"], f"{r['passed_kept']}/{r['passed']}", f"{r['passed_train']} → {r['passed_test']}", r["passed_significant_again"], r["rejected"], f"{r['rejected_kept']}/{r['rejected']}"] for r in s["steps"].values()]),
        "이 실험의 '유지'는 향상도가 1.15 이상이라는 뜻입니다. 시험 기간의 화재만으로 다시 검정하면 130개 가운데 " + str(s["steps"]["submitted"]["passed_significant_again"]) + "개가 유의합니다. 지도에 쓰인 규칙 125개는 기준과 후보가 다른 별도의 목록이었습니다.",
    ]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    for name, make in (("보고서.md", report_doc), ("가중치_근거.md", weights_doc), ("성능_비교.md", performance_doc), ("검증.md", validation_doc)):
        (DOCS / name).write_text(make(), encoding="utf-8")
        print(f"저장: docs/{name}")


if __name__ == "__main__":
    main()
