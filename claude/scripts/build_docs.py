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

from scripts import baselines, official_criteria, register, similar_fire_lsh  # noqa: E402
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
    return f"{int(thousand // 10):,}만 원"


def short(items: Iterable[str]) -> str:
    return " + ".join(i.split(":", 1)[1] for i in items)


D = {name: load_json(f"{name}.json") for name in ("pcy_rules", "validation_report", "sensitivity", "comparison", "submission_check", "mining", "lsh_benchmark", "lsh_check", "small_fires", "audit", "score_model", "pair_checks", "occurrence", "building_links", "regions", "open_issues", "limits_check")}
META, REPORT, T = D["pcy_rules"]["metadata"], D["validation_report"], D["validation_report"]["targets"]
OCC, NATION, ISSUES, LINKS = D["occurrence"], D["validation_report"]["nation"], D["open_issues"], D["building_links"]
CHECK = D["limits_check"]
WAS, MATCHED, OWN = CHECK["methods"]["recorded"], CHECK["methods"][CHECK["best"]], CHECK["methods"]["own"]  # 시도를 맞추기 전, 지금, 시도마다 상위 5%
SHARES, UNITS, KNOWN = LINKS["registered"]["rows"], LINKS["registered"]["units"], LINKS["registered"]["known_area"]
ERAS = [k for k in register.ERAS if k in OCC["looks"]["era"]]
DETAILS = [(name, f"{v:.2f}") for name, v in OCC["use_averages"].items()] + [("", "")] * 2  # 세 단으로 나눠 적을 때 끝의 빈칸
TALL = len(DETAILS) // 3
USE_FIRES = {r["label"]: r["fires"] for r in LINKS["effects"]["near"]["use"]}
PLACES = {}  # 화재 기록의 장소 → 이어진 건물의 대장 용도 비율. 연면적 구간을 주면 그 구간만
for _group, _table in LINKS["building_use"].items():
    for _size in (None, *range(len(register.AREAS))):
        _n = [max(0.0, sum(row[a][u] for row in _table for a in range(len(row)) if _size in (None, a))) for u in range(len(register.USES))]
        PLACES[_group, _size] = (sum(_n), [v / (sum(_n) or 1) for v in _n])
SMALL_PLANT = PLACES["공장", 3][1][2]  # 300–500㎡ 공장의 화재 가운데 대장에도 공장인 것
LEVELS = {"A": "상위 1%", "B": "상위 1–5%", "C": "상위 5–20%", "D": "상위 20–50%", "E": "하위 50%"}


def slowdown() -> str:
    old = D["mining"]["before"]
    a, p = (old["with_tracemalloc"][k] / old["seconds"][k]["mean"] for k in ("apriori", "pcy"))
    return f"같은 코드를 같은 컴퓨터에서 재면 추적기를 켰을 때 A-Priori는 {a:.0f}배, PCY는 {p:.0f}배 느림"


# ═════════════ 보고서 ═════════════
SHUFFLED = D["pair_checks"]["shuffled"]
WIDE = next(g for g in D["lsh_benchmark"]["grid"] if (g["bands"], g["rows"]) == (20, 2))  # 1차 수정본의 LSH 구성
# (문제, 있던 판, 고친 내용). 원본: 팀 저장소 main, 1차: ChatGPT 수정본, 2차: claude 폴더 첫 판, 3차: chat-gpt 폴더 재수정판, 4차: claude 폴더 12월 26일 판
ANALYSIS_ERRORS = (
    ("재산피해 점수에 인명피해 향상도를 섞음 (`max_lift`). 심야 + 공동주택은 재산피해가 평균보다 적은데 인명 2.08배로 가점을 받음", "원본", "피해마다 그 피해의 검정을 통과한 규칙만 사용"),
    ("건축물 화재 150,893건에 쓰레기·선박·위험물 화재 2,555건이 섞임", "원본", f"화재유형이 '건축,구조물'인 {META['n_fires']:,}건만 사용"),
    ("'상위 5%'를 차량·임야까지 넣은 전체 화재로 계산. 건축물 화재에서는 상위 6.6%", "원본, 1차", "건축물 화재 안에서 계산"),
    (f"재산피해 기준이 물가와 함께 움직임. 상위 5%에 드는 금액이 {CHECK['price']['years'][0]['year']}년 {won(CHECK['price']['years'][0]['recorded'])}에서 {CHECK['price']['years'][-1]['year']}년 {won(CHECK['price']['years'][-1]['recorded'])}으로 올라, 같은 화재도 나중에 나면 '큰 피해'가 됨", "모든 이전 판", f"건설공사비지수로 {CHECK['price']['base_year']}년 가격으로 바꿈. 가장 큰 해와 가장 작은 해의 차이가 {CHECK['price']['largest_over_smallest']['recorded']:.2f}배에서 {CHECK['price']['largest_over_smallest']['real']:.2f}배로 줄어듦"),
    (f"피해액을 적는 방식이 시도마다 다른데 전국 한 기준을 씀. 조건과 진압 시간이 비슷한 화재도 시도마다 보통 {WAS['confirmed_on']['gap']:.2f}배씩 어긋남", "모든 이전 판", f"용도·연면적·번진 범위가 같은 화재끼리 견줘 시도마다의 배율을 구함. 배우지 않은 해에서 {MATCHED['confirmed_on']['gap']:.2f}배로 줄어듦. 다 없어지지는 않음"),
    (f"확산을 소실면적으로 잼. 0으로 적은 비율이 시도마다 달라, 넓게 탔다는 화재가 많은 시도와 진압이 오래 걸린 시도가 관계없음 (순위 상관 {CHECK['burn']['area']['confirmed_on']['rank_60']:.2f})", "3차, 4차", f"소방서가 적은 번진 범위로 바꿈 (순위 상관 {CHECK['burn']['reach']['confirmed_on']['rank_60']:.2f}). 2021년 화재부터 적혀 있어 그 화재로만 배움"),
    (f"컨테이너·비닐하우스처럼 건축물대장에 없는 건물의 화재까지 대장의 건물 수로 나눔. 작은 건물의 발생률이 실제보다 높게 나옴 (1만 동당 평균 {OCC['metadata']['recorded_rate']:.1f}건)", "4차", f"화재와 건물을 이어 대장에 있는 건물에서 난 몫을 구하고 그만큼만 셈 ({OCC['metadata']['used_rate']:.1f}건)"),
    (f"공장·축사 단지의 화재에 적힌 단지 전체의 연면적과, 고층 건물의 화재에 적힌 세대 하나의 면적을 건물 한 동의 연면적으로 봄. 큰 공장과 축사의 발생률이 실제보다 높게 나옴 (3,000–10,000㎡로 적힌 화재 가운데 건물 하나의 연면적인 것은 공장 {pct(OCC['own_size']['공장'][6], 0)}, 축사 {pct(OCC['own_size']['동물및식물관련시설'][6], 0)})", "4차", "그 비율을 용도와 연면적마다 구하고, 나머지는 용도와 층수가 같은 더 작은 건물(세대의 면적이면 더 큰 건물)에 나눠 넣음"),
    (f"화재 기록의 장소를 건물의 용도로 봄. 장소는 불이 난 곳의 쓰임이라 대장의 용도와 다를 때가 많음 (300–500㎡ 공장의 화재 가운데 대장에도 공장인 것은 {pct(SMALL_PLANT, 0)}). 작은 공장과 교육·사회용 건물의 발생률이 실제보다 높게 나옴", "4차", "이어진 화재에서 본 비율대로 대장의 용도에 나눠 넣음"),
    (f"발생률을 용도 × 층수 배수 × 연면적 배수로만 계산함. 연면적이 늘 때 화재가 느는 정도가 점포와 공장에서 달라, 1만㎡ 이상 공장의 발생률이 실제의 {OCC['shapes'][0]['ratio'][0]:.2f}배로 나옴", "4차", "셋이 만나는 칸마다 전국의 발생률을 구하고 시도 배수를 곱함"),
    ("건물 전체의 분포를 용도·층수·면적 표 셋에서 거꾸로 되돌려 씀. 그 분포로 잰 전국 건물 순위는 실제보다 좋게 나왔음", "4차", f"대장의 건물 {LINKS['register']['total']:,}동을 직접 셈. 전국 건물 순위도 실제 건물로 다시 잼 ([검증.md](검증.md) 3절)"),
    ("불이 난 뒤의 값인 도착 시간이 조건에 들어감. 지도에서는 소방서까지의 직선거리로 대신함", "원본", "조건에서 뺌"),
    ("피해가 난 화재에서 15건 이상 나온 쌍을 후보로 고름. PCY가 찾은 빈발 쌍은 표시만 하고 쓰지 않음", "원본, 1차", "PCY의 빈발 쌍을 그대로 검정"),
    ("두 피해를 검정하면서 한 번만 보정함", "원본", f"쌍 {META['n_pairs']}개 × 피해 3가지 = {META['n_tests']:,}번으로 보정"),
    ("비율 배수 1.15, 피해 5건, 항목 85% 이하, 용도별 16·12개와 전체 80개라는 선별 기준", "원본, 1차", "없앰. 향상도 1 초과와 두 검정만 씀"),
    (f"규칙을 전체 평균하고만 견줌. 같은 해·시도 안에서 피해를 무작위로 섞어도 재산피해 규칙이 평균 {SHUFFLED['fisher']['targets']['prop']['mean']:.0f}개 통과함", "원본, 1차", f"같은 해·시도의 화재끼리 견주는 층화 검정을 더함. 섞은 자료 {SHUFFLED['repeats']:,}번 가운데 하나라도 통과한 것은 {pct(SHUFFLED['both']['all']['share_with_any'])}"),
    ("향상도가 높으면 '두 조건이 함께라서 위험하다'고 설명함. 한 조건만으로 이미 위험해도 향상도는 높게 나옴", "원본, 1차", "조건 하나만 맞을 때의 비율을 규칙마다 함께 표시하고, 함께일 때 뚜렷이 더 잦은 규칙을 앞에 놓음"),
    ("배점 60/40, 로그 계수 23, 겹침 3·6점, 날씨 가감점, 등급 경계 30·45·60·75, 인명 3배 상한을 사람이 정함", "원본, 1차", "모두 없애고 가중치를 자료에서 추정. 점수는 백분위"),
    ("노후도·밀집도·업소 30점은 화재 기록에 값이 없어 맞는지 확인할 수 없음", "원본, 1차", "점수에서 빼고 참고 정보로만 표시"),
    ("점수가 이미 불이 난 화재끼리의 순위뿐이라, 불이 자주 나는 건물인지는 말하지 못함", "원본, 1차, 2차, 3차", "건물 수로 나눈 발생률을 구해 '1년 동안의 위험'을 더함"),
    (f"화재 기록의 조건으로 배운 피해율을 대장의 조건에 그대로 씀. 두 기록이 다르게 적힌 건물이 많아 전국에서 가장 위험한 1% 건물의 큰 재산피해를 실제의 {NATION['targets']['prop']['correction']['before']['grades'][0]['expected'] / NATION['targets']['prop']['correction']['before']['grades'][0]['observed']:.2f}배로 예상함", "4차", f"대장에 이어진 화재로 높낮이를 맞춤 ({NATION['targets']['prop']['grades'][0]['expected'] / NATION['targets']['prop']['grades'][0]['observed']:.2f}배)"),
    ("모르는 건물 속성을 '없는 것'으로 계산. 용도를 모르는 건물의 점수가 근거 없이 낮아짐", "원본, 1차, 2차", "조건이 같은 과거 화재의 비율대로 평균하고 점수 범위를 함께 표시"),
    ("연면적을 자료의 사분위수로 나눔. 자료가 바뀌면 경계가 달라지고 공식 통계와 이을 수 없음", "3차", "국토교통부 건축물통계의 여덟 구간 사용. 정확도는 같음"),
    ("풍속 칸은 `0~4 m/s` 같은 글자인데 숫자로 읽어 한 번도 조건에 들어가지 않음", "원본, 1차", "구간으로 읽음"),
    ("습도 996 같은 오류값을 '습함'으로 처리", "원본, 1차", "범위를 벗어난 값은 쓰지 않음"),
    ("`시멘트벽돌조`, `샌드위치판넬` 같은 표기 차이를 버림. 용도 11.2%, 구조 16.7%, 지붕 21.2%의 화재에서 값이 빠짐", "원본, 1차", "표기를 합치고 분류를 채워 7.1 / 8.2 / 13.6%로 줄임"),
    ("역사·터미널·공항·항만 화재에 용도 항목이 없음. 이런 건물의 비슷한 화재를 26.67%만 찾음", "원본, 1차", "`운수시설` 항목을 더함"),
    ("메모리 추적기를 켠 채 시간을 잼. " + slowdown(), "1차", "시간과 메모리를 따로 재고, 순서를 번갈아 5번 잰 평균과 표준편차를 적음"),
    ("PCY의 비트맵이 버킷마다 1비트가 아니고, 버킷 수를 정한 까닭이 없음", "원본", "1비트로 고치고, 버킷 수는 메모리가 가장 작은 값을 씀"),
    (f"LSH 20밴드 × 2행은 같은 용도 화재의 {pct(WIDE['candidate_share'], 0)}를 후보로 뽑아 전수 비교보다 느림", "1차", f"질의 {D['lsh_benchmark']['n_queries']}개로 다시 골라 {D['lsh_benchmark']['chosen']['bands']}밴드 × {D['lsh_benchmark']['chosen']['rows']}행"),
    ("LSH 재현율이 유사도가 똑같은 다른 화재도 맞은 것으로 센 값인데 설명이 없음", "3차", "뜻을 적고, 번호까지 같은 화재를 찾은 비율을 함께 표시"),
    ("보고서의 M=477·130/130, 인명 트리, LSH 시간을 만드는 코드가 저장소에 없음", "원본", "모두 스크립트로 만들고, 130/130은 조건을 찾아 열두 숫자를 재현 (`scripts/reproduce_submission.py`)"),
)
MAP_ERRORS = (
    ("용도·지붕·층수·준공연도를 난수로 채우고 규칙에 씀. 조치원 동네별 확률이 전국 지도에 들어 있음", "원본", "확인된 값만 씀. 나머지는 '미확인'"),
    ("조치원 일부 지역의 근린생활시설 22%를 시장으로 바꾸고 실측으로 표시", "원본", "삭제"),
    ("용도 코드 08(운수시설)을 교육연구시설로, 근린생활시설을 모두 음식점으로 읽음. 05·06·11~13·16·19~29는 모름으로 처리", "원본, 1차", "건축법 별표 1의 순서대로 대응표를 다시 작성"),
    ("구조 코드 12(블록)를 벽돌조로, 33(강파이프)을 철근콘크리트로 읽음", "원본, 1차", "건축HUB 코드표로 교체"),
    ("용도 코드 28(가설건축물)을 장례시설로, 29(장례시설)를 야영장으로 읽음. 30(자원순환)과 31(야영장)도 어긋남", "2차, 3차, 4차", "대장 전체 파일에 함께 적힌 이름으로 코드표를 다시 만들고 모두 대조"),
    ("철골철근콘크리트구조 건물을 화재 기록의 '철골철근콘크리트조'로 이음. 화재 기록에는 이런 건물의 81%가 '철근콘크리트조'로 적혀 있음", "2차, 3차, 4차", "확실히 이어진 짝에서 본 대로 '철근콘크리트조'로 이음"),
    ("읍면동을 눌러도 시군구의 값만 나옴", "3차, 4차", f"화재 {LINKS['emd']['building_joined']:,}건의 읍면동을 찾아 {len(D['regions']['emd']['rows']):,}구역의 통계를 만듦 (2020–2023년)"),
    ("거리가 가까우면 옆 건물의 대장이라도 붙임 (원본 22m, 1차 12m)", "원본, 1차", "도형이 겹칠 때만 이음. 여러 동이면 사용승인일·연면적·동 이름으로 가림"),
    ("대장을 옛 지번으로만 찾아, 지번이나 행정구역이 바뀐 건물은 0건", "원본, 1차", "연속지적도에서 지금의 필지번호를 받아 찾음"),
    ("이름이 '역'으로 끝나면 대장의 용도 대신 역사로 표시", "1차", "대장만 사용. 두 자료의 용도가 다르면 화면에 표시"),
    ("서버와 화면의 이름이 달라 실시간 풍속·기온이 반영되지 않음", "원본", "이름을 맞추고 테스트 추가"),
    ("날씨를 받지 못해도 습도 50%, 풍속 2.5m/s를 실시간 값처럼 표시", "원본", "'예시 조건'이라고 표시"),
    ("키가 없거나 조회가 실패해도 '결과 없음'으로 보임", "원본", "키 없음, 바깥 서비스 오류, 결과 없음을 나눠 안내"),
    ("소방서를 못 찾으면 '관할 119안전센터'를 지어냄. 소방설비 업체가 소방서로 섞임", "원본, 1차", "지어내지 않음. 이름과 분류를 엄격히 확인"),
    ("업소 주소를 앞부분만 견줘 '세종로 2'에 '세종로 24'의 업소가 붙음", "원본", "건물번호가 정확히 같을 때만"),
    ("장소를 옮기거나 조회가 실패해도 이전 건물의 카드와 CSV 행이 남음", "원본, 1차, 2차, 3차", "옮긴 화면에 그 건물이 있을 때만 카드를 두고, 조회에 실패하면 모두 비움"),
    ("구역 통계 파일이 비어 있으면 화면이 멈춤", "3차", "안내를 띄우고 건물 단계는 그대로 쓸 수 있게 함"),
    ("자료를 불러오는 동안 누른 단추가 먹지 않고 첫 화면으로 돌아감", "3차, 4차", "눌러 둔 단추를 모아 뒀다가 준비가 끝나면 차례로 누름"),
    ("범례의 '실제 비율'은 2020–2023년의 기준으로 잰 값인데 지도의 기준은 2020–2025년의 것. 다르다는 말이 없음", "3차", "잰 기간과 그때의 기준을 범례에 함께 적음"),
    ("키가 없어 보지 못한 서비스가 있어도 키 점검이 '모두 정상'으로 끝남", "2차, 3차", "'점검 못 함'으로 따로 적음"),
    ("2026년 7월 행정구역 개편을 몰라 전남광주통합특별시와 인천의 새 구에서 지역 이력이 0건", "원본, 1차", "옛 기록과 이어 줌"),
    ("'중대 사례'의 기준이 규칙과 다르고, LSH가 모자라면 덜 비슷한 화재를 뒤에 덧붙임", "원본, 1차", "같은 기준을 쓰고, 모자라면 처음부터 모두 비교"),
    ("피해가 큰 사례 몇 건의 원인만 화면과 AI에 보냄", "원본, 1차, 2차", "똑같이 비슷한 화재 전체의 발화요인 비율을 함께 보냄"),
    ("스프링클러 설치 여부를 짐작해 표시", "원본", "삭제. 공식 기준에서 확인할 수 있는 요건만 대조"),
    ("대장의 빈칸을 사용자가 채울 방법이 없음", "원본, 1차, 2차, 3차", "아는 값을 넣으면 다시 계산하고, 직접 넣은 값이라고 표시"),
    ("구역을 눌러도 '불이 났을 때의 비율'만 보여 줌", "3차", "연면적 100만㎡당·인구 10만 명당 발생률과 30년 이상 건축물의 비율을 더함"),
    ("화면이 제출 영상과 다르게 바뀜", "3차", "영상과 같은 배치로 되돌림 (검색 카드, 환경 시뮬레이터, 건물 카드의 순서)"),
    ("README의 키 이름이 코드와 다르고, 예시 값을 진짜 키로 봄", "원본", "두 이름을 모두 인식. 예시 값은 키 없음으로 처리"),
    ("같은 코드가 세 벌 있고, `hashlib`을 불러오지 않고 씀. `top_k`에 상한이 없음", "원본, 1차", "`scripts/fire_data.py`로 합치고 모든 파일을 정적 검사. 요청값의 범위를 확인"),
)


def report_doc() -> str:
    q, versions = D["comparison"]["questions"], D["comparison"]["versions"]
    keys = [k for k in ("main", "chatgpt", "claude", "revised", "before", "now") if k in q["prop_now"]["rows"]]
    before = q["prop_now"]["rows"]["before"]["now_minus_this"]["auc_diff"]
    m, all_ = T["prop"]["methods"], D["mining"]["basic"]["all"]
    kept, lsh, N = T["prop"]["retention"], D["lsh_benchmark"], NATION["targets"]
    steel = next(r for r in D["pcy_rules"]["pairs"] if set(r["items"]) == {"구조(기둥벽):철골조", "시간대:심야(00-06)"})
    inside = steel["count_prop"] / META["positives"]["prop"]
    outside = (steel["total_fires"] - steel["count_prop"]) / (META["n_fires"] - META["positives"]["prop"])

    def cell(name: str, k: str, what: str) -> str:
        row = q[name]["rows"].get(k)
        return "없음" if row is None else f"{row['auc']:.4f}" if what == "auc" else pct(row["top10_rate"])

    parts = [
        "# 수정 보고서",
        NOTE,
        "팀 원본은 [minkipper/apriori-solar-fire-mining](https://github.com/minkipper/apriori-solar-fire-mining/tree/339dd8506e3b79610dbc18d044ca71686f0e3599/final)의 main `339dd85`입니다. 읽기만 했고 고치지 않았습니다.",
        "## 1. 결과부터",
        table(["판", "재산피해 AUC (지금 기준)", "상위 10%", "재산피해 AUC (4차까지의 기준)", "재산피해 AUC (원본의 기준)", "인명피해 AUC", "상위 10%", "확산 AUC (번진 범위)", "확산 AUC (소실면적)"],
              [[versions[k]["label"], cell("prop_now", k, "auc"), cell("prop_now", k, "top"), cell("prop_before", k, "auc"), cell("prop_old", k, "auc"), cell("cas", k, "auc"), cell("cas", k, "top"), cell("burn", k, "auc"), cell("burn_before", k, "auc")] for k in keys]),
        f"각 판의 코드로 2020–2023년 화재를 배우게 하고, 2024–2025년 건축물 화재 {D['comparison']['n_test']:,}건을 같은 정답으로 채점했습니다. 이번에 피해의 기준을 바꿨기 때문에 지금의 정답 하나로만 재면 지금 판에 유리합니다. 그래서 예전 기준으로도 쟀습니다. "
        f"지금 기준으로 재산피해 AUC는 팀 원본보다 {q['prop_now']['rows']['main']['now_minus_this']['auc_diff']['value']:.3f} 높고 (95% 구간 {' ~ '.join(f'{v:.3f}' for v in q['prop_now']['rows']['main']['now_minus_this']['auc_diff']['ci95'])}), 물가와 시도를 맞추기 전과의 차이는 {before['value']:+.4f}입니다 ({' ~ '.join(f'{v:+.4f}' for v in before['ci95'])}). "
        f"화재를 줄 세운 순서도 맞추기 전과 거의 같습니다(순위 상관 {q['prop_now']['rows']['before']['spearman_with_now']:.3f}). 기준을 고친 목적은 점수를 올리는 것이 아니라, 어느 해 어느 시도의 화재든 '큰 피해'가 같은 뜻이 되게 하는 것입니다.",
        f"**확산은 뜻이 크게 달라졌습니다.** 예전 확산 점수로 지금의 정답을 맞히면 AUC가 {q['burn']['rows']['before']['auc']:.2f}로 거꾸로 갑니다. 소실면적(㎡)은 큰 건물일수록 넓고, 건물 전체로 번지는 일은 작은 건물일수록 잦기 때문입니다. 불이 나면 건물 전체나 옆 건물로 번지는 비율은 {CHECK['burn_by_area'][0]['label']} 건물에서 {pct(CHECK['burn_by_area'][0]['reach'])}, {CHECK['burn_by_area'][-1]['label']} 건물에서 {pct(CHECK['burn_by_area'][-1]['reach'])}입니다.",
        "여기까지는 '불이 난 화재끼리' 견준 값입니다. 아래는 불이 나는 빈도까지 넣어 건축물대장의 건물 전체에서 잰 값입니다. 이 폴더의 12월 27일 낮 판(`c871f2b`)은 공개된 표 셋에서 되돌린 건물 분포로 재산피해 0.858, 인명피해 0.750, 확산 0.747이라고 적었습니다. 실제 건물에 대장의 값으로 점수를 매겨 다시 재니 " + ", ".join(f"{TARGET_NAMES[t]} {NATION['targets'][t]['ranking']['both']['auc']:.3f}" for t in TARGETS) + "입니다. 되돌린 분포로는 재산피해와 확산을 실제보다 잘 가려내는 것처럼 보였습니다. 아래가 맞는 값입니다.",
        table(["전국 건물 가운데의 순위 (2024–2025년)", *(f"{TARGET_NAMES[t]} {x}" for t in TARGETS for x in ("AUC", "위쪽 10% 건물이 담은 피해"))],
              [[label, *(x for t in TARGETS for r in (N[t]["ranking"][k],) for x in (f"{r['auc']:.3f}", pct(r["capture"]["10%"], 0)))] for k, label in (("damage", "피해율만 ('불이 났을 때'의 점수)"), ("both", "**발생률 × 피해율 (지금의 '1년 동안')**"))]),
        "## 2. 이번 판에서 없앤 것과 더한 것",
        table(["", "내용", "까닭"], [
            ["더함", "**1년 동안의 위험** (발생률 × 피해율). 지도의 `불이 났을 때 / 1년 동안` 단추", "화재 기록만으로는 어느 건물에서 불이 자주 나는지 말할 수 없음. 건물 수를 분모로 써서 해결"],
            ["더함", f"**건축물대장의 건물 {LINKS['register']['total']:,}동**", "표 셋에서 되돌리던 건물 수를 직접 셈. 사용자가 건축HUB에서 받아 준 자료"],
            ["더함", "**화재와 건물 잇기**: 층수·연면적·건축면적이 같은 건물을 같은 동네에서 찾음", "대장에 없는 건물의 화재를 빼고, 지은 때와 세부 용도에 따라 불이 얼마나 자주 나는지 구함. 우연히 이어졌을 뿐인지는 엉뚱한 동네에서 찾아 확인"],
            ["더함", f"**읍면동 통계** {len(D['regions']['emd']['rows']):,}구역", "사용자가 받아 준 소방청 API 자료(2020–2023년)로 화재의 읍면동을 찾음"],
            ["고침", "**재산피해 기준에서 물가와 시도마다의 기록 방식을 맞춤**", "아래 3절의 분석 오류. 방법은 [검증.md](검증.md) 1절"],
            ["고침", "**확산을 소실면적 대신 번진 범위로**", "소실면적은 시도마다 0으로 적는 비율이 달라 견줄 수 없음"],
            ["더함", "소방청_화재 자료(2021–2025년)의 번진 범위와 초기소화활동", "사용자가 받아 준 공개 자료. 조사서번호로 이으면 " + f"{D['audit']['second_source']['matched']:,}건이 맞음"],
            ["더함", "아는 속성을 넣어 다시 계산하기", "대장의 빈칸 때문에 생기는 점수 범위를 사용자가 줄일 수 있음"],
            ["더함", "구역 카드의 연간 발생률, 1995년 이전 건물의 비율", "지역끼리 견줄 때 건물의 양을 맞추려고"],
            ["더함", "용도 + 발화요인 + 처음 불붙은 물건의 잦은 조합과 피해 비율", "두 항목으로는 어떤 장면의 불인지 보이지 않음. A-Priori·PCY를 세 항목까지 돌림"],
            ["더함", "[남는 오류와 해결 방법](남는_오류와_해결.md)", "고쳐도 없어지지 않는 것의 원인과, 주제를 어떻게 잡아야 하는지 정리"],
            ["없앰", "연면적 사분위수 구간", "공식 통계의 구간으로 바꿈"],
            ["없앰", "용도·층수·면적 표 셋을 번갈아 맞추던 계산", "건물을 직접 세게 되어 필요 없음. 공식 표는 확인에만 씀"],
            ["없앰", "인명피해 결정 트리 점수(`claude/` 첫 판), 규칙 하나의 향상도로 매기던 재산피해 점수", "세 피해를 같은 방법으로 계산. 결정 트리는 비교용으로만 남김"],
            ["없앰", "예전 화면으로 찍은 영상, 제출 당시 문서의 사본, 쓰지 않는 파일", "지금 프로그램과 숫자가 다름. git 기록에 남아 있음"],
            ["넣지 않음", "시도에 따른 피해율", f"넣으면 AUC가 {m['map']['auc']:.3f} → {m['with_region']['auc']:.3f}로 오르지만 같은 시도의 화재끼리는 {m['map']['auc_within_sido']:.3f} → {m['with_region']['auc_within_sido']:.3f}로 그대로임. 건물을 더 잘 가려낸 것이 아님. 기록 방식을 맞추기 전에는 {versions['before']['own_report']['prop']['map']:.3f} → {versions['before']['own_report']['prop']['with_region']:.3f}로 훨씬 크게 올랐음"],
        ]),
        "## 3. 찾은 오류와 고친 내용",
        "'원본'은 팀 저장소, '1차'는 ChatGPT 수정본(`58af05e`), '2차'는 `claude/` 폴더의 첫 판, '3차'는 `chat-gpt/` 폴더의 재수정판(`79b015a`), '4차'는 `claude/` 폴더의 12월 26일 판(`6ad940c`)입니다. 코드 위치까지 적은 원본 검토 기록은 저장소 맨 위의 `README.md`에도 있습니다.",
        "### 분석",
        table(["#", "문제", "있던 판", "고친 내용"], [[i, *e] for i, e in enumerate(ANALYSIS_ERRORS, 1)]),
        "### 지도와 서버",
        table(["#", "문제", "있던 판", "고친 내용"], [[i, *e] for i, e in enumerate(MAP_ERRORS, len(ANALYSIS_ERRORS) + 1)]),
        "## 4. 제출 영상과 PDF에서 바꿀 곳",
        "영상과 원본 PDF는 고치지 않았습니다. 새 보고서는 [Team01_새_보고서.pdf](Team01_새_보고서.pdf)입니다. 영상을 다시 만들 때는 아래를 바꾸면 됩니다.",
        table(["위치", "지금 내용", "바꿀 내용"], [
            ["영상 00:13", "철골조 + 심야 10.7% (1,061/9,878) 대 1.5%, '위험 배수 7.0배'", f"이 조건의 화재 {steel['total_fires']:,}건 가운데 {steel['count_prop']:,}건({pct(steel['rate_prop'])})이 큰 재산피해, 평균의 {steel['lift_prop']:.2f}배. 10.7%는 거꾸로 '큰 피해 화재 가운데 이 조건의 비율'이고(지금 자료로는 {pct(inside)} 대 {pct(outside)}), 7.0배는 그 두 비율을 나눈 값이라 '이 조건이면 7배 위험'이라는 뜻이 아님"],
            ["영상 00:26, PDF 1–2쪽", "건축물 화재 150,893건", f"{META['n_fires']:,}건"],
            ["영상 00:53, PDF 3.1", "3,321 → 1,267쌍 (−61.85%), PCY가 1.67배 빠름", f"앞의 숫자는 맞음 (전체 화재, {all_['possible_pairs']:,} → {all_['pcy_candidates']:,}). 뒤의 말은 빼야 함: A-Priori {all_['seconds']['apriori']['mean']:.2f}초, PCY {all_['seconds']['pcy']['mean']:.2f}초"],
            ["영상 01:06, PDF 4.2", "M=477, 130/130, 기각 46개 중 34개 유지", f"숫자는 재현됨. 다만 불이 난 뒤의 값이 들어간 별도 실험임. 지금 규칙은 재산피해 통과 {kept['passed']['n']}개 가운데 {kept['passed']['lift_above_1']}개 유지, 기각 {kept['rejected']['n']}개 가운데 {kept['rejected']['lift_above_1']}개 유지"],
            ["영상 01:15–01:28", "인명피해 AUC 0.4882 → 0.6257", f"{T['cas']['methods']['map']['auc']:.3f}. 0.4882는 재산피해 점수를 인명피해에 쓴 값이라 '개선'으로 부르기 어려움. 전국 건물 속 1년 위험으로는 {N['cas']['ranking']['both']['auc']:.3f}"],
            ["영상 01:33–01:56", "조치원역의 AI 요약에 '교육연구시설'", "용도 코드 08을 잘못 읽은 탓. 고친 뒤 실제 키로 다시 찍기"],
            ["영상 02:01", "조치원역 59 → 87점", "점수의 뜻이 바뀌어 다시 찍어야 함. 당시 입력값이 남아 있지 않아 재현할 수 없고, 87에 맞추려고 보정하지도 않았음"],
            ["영상 02:13", "장소를 옮겨도 이전 건물 카드가 남음", "고쳐짐. 다시 찍기"],
            ["새로 넣을 장면", "없음", "지도 오른쪽 위의 `1년 동안` 단추와 건물 카드의 '발생률 × 피해율' 계산"],
            ["PDF 4.3 AUC 표", "0.732, 0.7607, 0.626", f"재산피해 {m['map']['auc']:.3f}, 인명피해 {T['cas']['methods']['map']['auc']:.3f}, 확산 {T['burn']['methods']['map']['auc']:.3f}. 결정 트리({m['tree']['auc']:.3f})와 조건 하나({m['single']['auc']:.3f})도 함께 싣기"],
            ["PDF 3.2 LSH", "후보 98.33% 절감, 0.83ms, 43.7배", f"같은 용도 안 후보 {pct(lsh['chosen']['candidate_share'])}, {lsh['chosen']['median_ms']:.2f}ms, 전수 비교는 {lsh['exact']['median_ms']:.2f}ms"],
            ["PDF 5.1, 6장", "40점 + 60점 + 날씨, 30점은 미검증, 스프링클러", "모두 없어짐. 새 보고서의 4–5절로 바꾸기"],
            ["PDF 5.3", "`demo_videos/` 8개", "저장소에 없음. 올리거나 문장 삭제"],
        ]),
        "## 5. 주제에서 달라진 점",
        "\n".join([
            "- 제목과 큰 줄기는 그대로입니다. A-Priori·PCY로 피해 패턴을 찾고, 본페로니로 거르고, MinHash·LSH로 비슷한 화재를 찾고, 결정 트리와 비교하고, Solar로 점검 문장을 씁니다.",
            "- **건축물대장을 새 자료로 더했습니다.** 원래 기획에 없던 자료입니다. 이것이 없으면 '화재 위험도'가 불이 난 뒤의 피해만 뜻하게 됩니다.",
            "- 가중치를 정하는 데 로지스틱 회귀를 씁니다. 회귀에 들어가는 조건과 쌍은 PCY와 본페로니가 고른 것뿐입니다.",
            "- '확산'(건물 전체·여러 층·옆 건물까지 번진 화재)을 피해의 한 종류로 더했습니다. 전달받은 요구 사항에 있던 항목입니다.",
            "- 사고 경위 글에서 태그를 뽑는 단계(SON)는 원본 PDF와 같이 구현하지 않았습니다.",
        ]),
        "## 6. 팀원 저장소에서 배운 것",
        "[seenos/fire-damage-analysis](https://github.com/seenos/fire-damage-analysis)를 읽고 이 폴더의 방식으로 새로 만들었습니다. 그 저장소는 고치지 않았습니다.",
        table(["그 저장소의 것", "여기서 한 것"], [
            ["해·시도 안에서 피해를 섞는 무작위 대조", "같은 대조를 규칙 전체에 해 보고, 드러난 문제를 층화 검정으로 고침"],
            ["두 조건이 함께인 화재를 조건 하나만 맞는 화재와 비교", "모든 규칙에 조건 하나일 때의 피해율을 붙이고, 연도·시도·연면적·용도까지 맞춘 비교를 더함"],
            ["해마다 다시 배우는 검증", "전해까지로 규칙과 점수를 새로 만들어 다음 해를 맞히는 표를 더함"],
            ["연속지적도 필지번호로 건축HUB를 조회한 실제 기록", "건물 → 필지 → 대장 순서로 잇도록 바꿈"],
            ["조치원역 둘레 938동의 실제 용도·구조 코드", "코드 대응표의 시험 자료로 사용"],
        ]),
        "`chat-gpt/` 폴더의 12월 26일 수정(`bd91ad5`)도 읽었습니다. 거기서 찾은 문제 가운데 여기에도 있던 다섯 가지(실패 뒤에 남는 카드, 빈 통계 파일, 범례의 기준, 재현율의 뜻, 키 점검의 '정상')를 직접 재현해 보고 고쳤습니다. 장소·발화요인·착화물의 세 항목 분석은 원자료에서 따로 계산해 새 보고서 8절에 넣었습니다.",
        "## 7. 확인하지 못한 것",
        "브이월드·건축HUB·Solar에 실제 키로 접속하는 점검은 하지 못했습니다. 작업한 곳에 키가 없고 그 사이트로 나가는 길도 막혀 있었습니다. 응답의 모양은 팀원이 실제로 조회한 기록에 맞췄습니다([API_발급.md](API_발급.md) 6절). 키가 있는 컴퓨터에서 `python check_live.py --solar 3`을 돌리면 확인되고, 결과가 `out/live_check.txt`에 남습니다.",
    ]
    return "\n\n".join(parts) + "\n"


# ═════════════ 남는 오류 ═════════════
def issues_doc() -> str:
    parts = [
        "# 고쳐도 남는 오류와 해결 방법",
        NOTE,
        f"코드를 고쳐서 없앨 수 없는 것들입니다. 자료에서 오는 오류가 {ISSUES['n_data']}가지이고, 오류는 아니지만 알고 써야 하는 방법의 성질이 {ISSUES['n_method']}가지입니다. 지금 프로그램은 각각을 숨기지 않고 화면이나 보고서에 적어 둡니다.",
        "## 1. 주제를 어느 방향으로 잡아야 하나",
        "\n".join(f"{i}. {x}" for i, x in enumerate(ISSUES["direction"], 1)),
        "## 2. 자료를 더 받아 없앤 것",
        "앞의 판에서 '자료가 있어야 없앨 수 있다'고 적은 것들입니다. 사용자가 받아 준 건축물대장 표제부 전체 파일과 읍면동이 든 화재 자료로 없앴습니다.",
        table(["앞의 판에 남아 있던 오류", "지금"], [
            ["용도 × 층수 × 면적 건물 수를 추정함", f"대장의 건물 {LINKS['register']['total']:,}동을 직접 셈"],
            ["구조·지붕에 따라 불이 더 자주 나는지 모름", "구조는 2020–2023년에는 차이가 있지만 2024–2025년 화재를 맞히는 데는 거의 도움이 되지 않았고, 지붕은 처음부터 차이가 거의 없음 ([검증.md](검증.md) 3절)"],
            ["오래된 건물의 영향을 모름", f"같은 조건에서 1970년대 건물은 {OCC['looks']['era']['1970년대']:.2f}배, 2020년 이후 건물은 {OCC['looks']['era']['2020년 이후']:.2f}배. 발생률에 넣음"],
            ["읍면동마다의 화재 통계가 없음", f"2020–2023년 화재 {LINKS['emd']['building_joined']:,}건의 읍면동을 찾아 지도에 칠함"],
            ["'기타 건축물'·작업장 화재 10.7%를 발생률에서 뺌", "이어진 건물의 대장 용도를 보고 모두 넣음"],
        ]),
        "## 3. 남는 오류",
        *(x for g in ISSUES["issues"] for x in (f"### {g['kind']}", table(["남는 오류", "원인", "지금 프로그램의 처리", "없애는 방법"], [[f"**{r['problem']}**", r["why"], r["now"], r["fix"]] for r in g["rows"]]))),
        "## 4. 발표와 보고서에서 바꿔 말할 문장",
        table(["쓰면 안 되는 말", "이렇게 바꾸기"], ISSUES["wording"]),
        "## 5. 자료를 더 받으면",
        table(["순서", "자료", "어디서", "무엇이 해결되나"], [
            ["끝", "소방청_화재 (2021–2025년, 번진 범위·초기소화활동)", "공공데이터포털", "재산피해의 시도 차이를 맞추고 확산의 기준을 바꿈"],
            ["끝", "건축물대장 표제부 전체", "건축HUB → 대용량 제공", "위 2절"],
            ["끝", "읍면동이 든 화재 자료 (2020–2023년)", "공공데이터포털 '소방청_지역별 화재피해 현황' API", "위 2절"],
            ["1", "실제 API 키로 한 점검 결과", "`python check_live.py --solar 3`", "실제 주소에서 대장이 얼마나 이어지는지"],
            ["2", "2026년 화재", "소방안전 빅데이터 플랫폼 (2026-12-26에는 점검 중)", "처음 보는 자료로 다시 확인"],
            ["3", "시군구 고령 인구, 다중이용업소 명단, 특정소방대상물", "통계청 SGIS, 소방청 공개 자료", "인명피해 예측, 소방시설의 영향"],
        ]),
    ]
    return "\n\n".join(parts) + "\n"


# ═════════════ 가중치 ═════════════
def weights_doc() -> str:
    s, model = D["sensitivity"]["targets"], D["score_model"]["targets"]
    sel = REPORT["selection"]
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
        "## 2. 지금의 점수",
        "\n".join([
            f"1. 건축물 화재의 1% 이상에 나온 조건 {len(META['frequent_items'])}개를 PCY로 찾습니다.",
            f"2. 빈발 쌍 {META['n_pairs']}개를 피해마다 두 번 검정합니다. 전체 평균과 견준 피셔 검정과, 같은 해·시도의 화재끼리 견준 층화 검정입니다. 본페로니 보정을 하고도 둘 다 통과한 쌍만 남깁니다.",
            "3. 조건과 쌍을 로지스틱 회귀에 넣습니다. 계수가 가중치입니다. 크기가 지나치게 커지지 않게 누르는 정도(C)는 2020–2023년 안에서 고릅니다.",
            "4. 예측한 피해 비율이 과거 화재의 몇 %보다 높은지가 점수입니다. 등급은 20점씩 나눕니다. A는 과거 화재 가운데 예측이 높은 쪽 20%라는 뜻이라 경계를 따로 정할 필요가 없습니다.",
        ]),
        table(["C (2020–2023년 교차검증 AUC)", *next(iter(sel["c"].values()))["curve"], "고른 값"], [[TARGET_NAMES[t], *(f"{v:.4f}" for v in sel["c"][t]["curve"].values()), sel["c"][t]["chosen"]] for t in TARGETS]),
        "계수가 큰 조건입니다. 양수는 피해를 늘리는 쪽, 음수는 줄이는 쪽입니다. 쌍의 계수가 따로 더해지므로 이 표만으로 건물의 점수를 계산할 수는 없습니다.",
        table(["재산피해", "계수", "인명피해", "계수", "확산", "계수"], [[x for t in TARGETS for x in (top[t][k][0], f"{top[t][k][1]:+.2f}")] for k in range(6)]),
        "## 3. 1년 동안의 위험",
        "위의 점수는 불이 난 화재끼리의 순위입니다. 여기에 '불이 얼마나 자주 나는가'를 곱한 것이 1년 동안의 위험입니다. 사람이 정한 가중치는 여기에도 없습니다.",
        "\n".join([
            "1. 발생률 = 대장의 건물에서 난 화재 수 ÷ 건축물대장에서 센 건물 수. 용도·층수·연면적이 만나는 칸마다 전국의 발생률을 구하고, 시도 배수를 곱합니다. 시도마다, 칸마다 예상 화재 수가 실제와 같아질 때까지 고칩니다. 여기에 지은 때 배수와 세부 용도 배수를 곱합니다 (`scripts/occurrence.py`, `link_buildings.py`).",
            "2. 피해율 = 2절의 예측 비율을 과거의 시간대·계절·습도·풍속 비율로 평균한 값입니다. 화재 기록의 조건으로 배운 값을 대장의 조건에 쓰기 때문에, 대장에 이어진 화재로 로그 오즈의 세 수(절편, 예측에 곱하는 수, 발생률의 로그에 곱하는 수)를 맞춥니다 (" + ", ".join(f"{TARGET_NAMES[t]} {a:+.2f}, {b:.2f}, {c:+.2f}" for t, (a, b, c) in D["score_model"]["annual"]["correction"].items()) + "). 불이 잦은 건물일수록 작게 끝나는 불이 많아 셋째 수는 음수입니다.",
            "3. 둘을 곱해 건물 1만 동에서 한 해에 나는 건수로 적고, 전국 건물 가운데 몇 %보다 높은지를 점수로 씁니다.",
        ]),
        "용도와 연면적이 같은 전국 건물 1만 동에서 해마다 난 화재입니다. 화재가 30건보다 적은 칸은 비웠습니다.",
        table(["", *OCC["labels"]["area"]], [[use, *("" if v is None else f"{v:.0f}" if v >= 10 else f"{v:.1f}" for v in row)] for use, row in zip(OCC["labels"]["use"], OCC["by_use_and_area"])]),
        f"연면적이 늘 때 화재가 느는 정도가 용도마다 다릅니다. 그래서 용도·층수·연면적의 배수를 따로 곱하지 않고 셋이 만나는 칸마다 구했습니다. 배우지 않은 해의 화재가 난 건물을 짚는 힘(로그 가능도)이 따로 곱할 때보다 2020–2023년에서 한 해씩 뺀 검증에서 {OCC['shapes'][-1]['chosen_on']:+,.0f}, 2024–2025년에 {OCC['shapes'][-1]['confirmed_on']:+,.0f} 좋아집니다.",
        table(["지은 때", *ERAS], [["배수", *(f"{OCC['looks']['era'][k]:.2f}" for k in ERAS)]]),
        table(["세부 용도", "배수", "세부 용도", "배수", "세부 용도", "배수"], [[x for pair in DETAILS[r:3 * TALL:TALL] for x in pair] for r in range(TALL)]),
        "세부 용도의 값은 용도(다섯 가지)·층수·연면적이 같은 건물에 견준 배수의 평균입니다. 계산에는 층수와 연면적에 따라 조금씩 다른 값을 씁니다. 화재가 적은 용도일수록 1에 가깝게 당겼습니다. 예를 들어 경기도에 2005년에 지은 3층·1,500㎡ 숙박시설의 발생률은 전국의 상업용·2–4층·1000–3000㎡ 건물의 발생률 × 경기도 배수 × 숙박시설 배수 × 2000년대 배수입니다. 공장은 다섯 용도와 세부 용도가 같아 배수가 없습니다. 100㎡ 미만 건물에서는 하나로 가려지는 건물이 적어 세부 용도의 배수를 재지 못했고, 1로 둡니다.",
        f"등급은 전국 건물의 상위 1%·5%·20%·50%에서 나눕니다. 20%씩 나누지 않은 것은 위험이 적은 수의 건물에 몰려 있어서입니다. 시험 기간의 큰 재산피해 가운데 {pct(sum(g['hit_share'] for g in NATION['targets']['prop']['grades'][:2]), 0)}가 상위 5% 건물에서 났습니다.",
        "## 4. 없앤 배점",
        table(["예전 값", "판단"], [
            ["PCY 60 : 물리 40", f"교차검증에서 PCY 비중을 0부터 100%까지 바꿔도 재산피해 AUC는 최대 {max(s['prop']['weight'].values()):.3f}. 지금 방식은 {s['prop']['now']:.3f}"],
            [f"로그 계수 {baselines.OLD_LOG_COEF:.0f}, 겹침 3·6점, 상한 {baselines.OLD_CAP}점", f"계수를 10~40으로 바꾸면 {min(s['prop']['coef'].values()):.3f}~{max(s['prop']['coef'].values()):.3f}. 23을 고를 까닭이 없음"],
            ["노후도 10, 밀집도 8, 업소 12점", f"화재 기록에 값이 없어 확인할 수 없음. 이 30점만으로 화재의 {pct(unverified['changes_grade'], 0)}에서 등급이 바뀔 수 있고 {pct(unverified['two_or_more'], 0)}는 두 등급 이상 바뀔 수 있음. 지도에는 참고 정보로만 표시"],
            ["구조 10점 (목조 10, 샌드위치패널 9 …)", "구조를 조건으로 넣어 자료에서 추정"],
            ["날씨 가감점", "습도와 풍속을 조건으로 넣어 자료에서 추정"],
            ["등급 경계 30·45·60·75, 인명 평균의 3배 = 100점", "백분위와 5등분으로 바꿈"],
        ]),
        "## 5. 남아 있는 약속",
        "자료에서 정해지지 않고 사람이 정한 것은 아래뿐입니다. 바꿨을 때의 결과를 함께 적습니다.",
        table(["약속", "근거", "바꾸면"], [
            ["최소 지지도 1%", "팀 보고서의 값", ", ".join(f"{float(k):.1%} → {v:.4f}" for k, v in s["prop"]["support"].items()) + " (재산피해 AUC)"],
            ["유의수준 0.05", "통계의 관례", ", ".join(f"{k}: {v:.4f}" for k, v in s["prop"]["alpha"].items())],
            ["큰 피해 = 상위 5%", "팀 보고서의 기준을 건축물 화재 안에서, 물가와 시도마다의 기록 방식을 맞춘 금액으로 계산", "; ".join(f"상위 {float(k):.0%}로 배우면 순위 상관 {v['spearman']:.2f}, 같은 등급 {pct(v['same_grade'], 0)}" for k, v in s["prop"]["share"].items() if k != "0.05")],
            ["시간대·층수·습도 구간", "팀 보고서의 값", "바꾸지 않음"],
            ["연면적 구간", "국토교통부 건축물통계의 여덟 구간. 발생률과 피해율을 같은 구간으로 이으려고", f"자료의 사분위수로 나누면 {s['prop']['conditions']['연면적을 사분위수로 나눔']:.4f} (재산피해 AUC)"],
            ["화재가 적은 칸의 배수를 1 쪽으로 당기는 세기", f"우연히 크게 흔들리지 않게. 2020–2023년에서 한 해씩 빼 보고 고름: 시도·용도·층수·연면적은 화재 {register.PRIOR_FIRES:g}건어치, 지은 때와 세부 용도는 {LINKS['looks']['prior']:g}건어치", "[검증.md](검증.md) 3절의 표"],
            ["지은 때의 구간 (10년 단위, 2010년부터는 5년)", "화재가 구간마다 충분하도록", "바꾸지 않음"],
            ["1년 등급의 경계 1·5·20·50%", "위험이 적은 건물에 몰려 있음", "순위는 바뀌지 않음"],
            ["모르는 속성: 조건이 같은 화재 30건 이상", "비율을 낼 최소 표본", "-"],
        ]),
        f"본페로니 검정을 하지 않아도 AUC는 거의 같습니다. 층화 검정을 더하면 재산피해 AUC가 오히려 조금 낮아집니다 ({s['prop']['alpha']['층화 검정 없이']:.4f} → {s['prop']['now']:.4f}). 검정은 예측을 좋게 하려는 것이 아니라 화면에 보여 줄 규칙을 믿을 만한 것만 남기려고 씁니다.",
        "## 6. 넣지 않은 것: 시도에 따른 피해율",
        "시도를 피해율의 조건에 넣으면 교차검증 AUC가 조금 오릅니다. 그러나 같은 시도의 화재끼리만 견주면 오르지 않습니다.",
        table(["2020–2023년 교차검증 AUC", "지금", "시도를 더함", "지금 (같은 시도 안)", "시도를 더함 (같은 시도 안)"],
              [[TARGET_NAMES[t], *(f"{s[t][k][h]:.4f}" for k in ("conditions", "conditions_within_sido") for h in ("지금", "시도를 더함"))] for t in TARGETS]),
        f"건물을 더 잘 가려낸 것이 아니라 시도마다의 평균을 맞힌 것입니다. 기록 방식을 맞추기 전의 시험 기간 AUC는 시도를 넣으면 {D['comparison']['versions']['before']['own_report']['prop']['map']:.3f}에서 {D['comparison']['versions']['before']['own_report']['prop']['with_region']:.3f}로 크게 올랐는데, 맞춘 뒤에는 {T['prop']['methods']['map']['auc']:.3f}에서 {T['prop']['methods']['with_region']['auc']:.3f}로 조금만 오릅니다. 그때 오른 몫의 대부분은 피해를 적는 방식의 차이였다는 뜻입니다. "
        "그래서 피해율은 전국 공통으로 두고, 화재 수만 세면 되는 발생률에만 시도를 넣었습니다.",
        "습도와 풍속은 빼도 거의 같습니다 " + "(" + ", ".join(f"{TARGET_NAMES[t]} {s[t]['conditions']['지금']:.4f} → {s[t]['conditions']['습도·풍속을 뺌']:.4f}" for t in TARGETS) + "). 과제에서 다루던 조건이라 남겨 두되 화면에 영향이 작다고 적었습니다.",
        "## 7. 낮은 점수와 모르는 것을 구분합니다",
        "\n".join([
            "- 확인된 건물 속성이 하나도 없으면 점수를 내지 않고 '판정하지 않음'으로 표시합니다.",
            "- 일부만 모르면 과거 화재의 비율로 평균한 점수와 함께, 가능한 경우의 90%가 드는 점수 범위를 보여 줍니다. 범위가 두 등급 이상에 걸친 건물은 지도에서 점선으로 그립니다.",
            f"- 시험 기간 화재에서 용도를 일부러 가리면, 없는 것으로 볼 때 예측 평균이 {pct(T['prop']['hidden']['용도']['empty']['mean_predicted'])}로 실제 {pct(T['prop']['hidden']['용도']['empty']['observed'])}보다 크게 낮고, 평균하는 방법은 {pct(T['prop']['hidden']['용도']['average']['mean_predicted'])}입니다. AUC도 {T['prop']['hidden']['용도']['empty']['auc']:.3f} → {T['prop']['hidden']['용도']['average']['auc']:.3f}로 좋아집니다.",
        ]),
        "## 8. 공식 기준과의 대응표",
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
            "- 묶어서 세기는 두 알고리즘에 똑같이 적용했습니다. 메모리 추적기를 켜고 재면 메모리를 자주 잡는 쪽이 실제보다 훨씬 느려 보입니다. 1차 수정본 문서의 27.75초와 56.53초가 그렇게 잰 값입니다.",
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
        "재현율은 찾은 3건 가운데 전수 비교 3위의 유사도 이상인 것의 비율입니다. 유사도가 똑같은 화재는 어느 것이든 맞은 것으로 셉니다. '번호까지 일치'는 전수 비교가 고른 바로 그 화재를 찾은 비율입니다.",
        table(["밴드 × 행", "해시", "재현율", "번호까지 일치", "같은 용도 안 후보", "중앙값 (ms)", "평균 (ms)"], [[f"{g['bands']} × {g['rows']}" + (" **(선택)**" if (g["bands"], g["rows"]) == (lsh["chosen"]["bands"], lsh["chosen"]["rows"]) else ""), g["hashes"], pct(g["recall"]), pct(g["same_id"]), pct(g["candidate_share"]), g["median_ms"], g["mean_ms"]] for g in lsh["grid"]] + [["전수 비교 (같은 용도만)", "", "100%", "100%", "100%", lsh["exact"]["median_ms"], lsh["exact"]["mean_ms"]]]),
        f"집합이 {similar_fire_lsh.EXACT_LIMIT:,}개 이하인 용도는 LSH를 쓰지 않고 모두 비교합니다. 재 보니 {lsh['break_even_sets']:,}개쯤에서 두 방법의 시간이 같아집니다.",
        "### 밴드를 고를 때 쓰지 않은 질의로 다시 확인",
        table(["질의", "개수", "LSH만", "자동 (적은 용도는 전수)", "자동, 번호까지 일치", "전수 결과와 순서까지 같음"], [
            ["새로 만든 질의", new["overall"]["n"], pct(new["overall"]["lsh_only"], 2), pct(new["overall"]["automatic"], 2), pct(new["overall"]["automatic_same_id"], 2), new["overall"]["identical"]],
            ["1차 수정본을 점검하던 120개", old["overall"]["n"], pct(old["overall"]["lsh_only"], 2), pct(old["overall"]["automatic"], 2), pct(old["overall"]["automatic_same_id"], 2), old["overall"]["identical"]],
        ]),
        table(["점검 질의의 용도", "고치기 전 LSH만", "고치기 전 보충", "지금 LSH만", "지금 자동"], [[k, pct(r["before_lsh_only"], 0), pct(r["before_automatic"], 0), pct(r["lsh_only"], 0), pct(r["automatic"], 0)] for k, r in old["by_use"].items()]),
        f"LSH만 쓰면 몇몇 용도에서 고치기 전보다 조금 낮습니다. 같은 용도 안의 후보를 {pct(WIDE['candidate_share'], 0)}에서 {pct(lsh['chosen']['candidate_share'], 0)}로 줄인 대가입니다. 화면의 '모두 비교'를 켜면 언제나 정확한 결과를 봅니다.",
        "## 8. 피해 예측",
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
            ["두 번째 원자료(소방청_화재, 2021년 이후)와 잇기", f"조사서번호로 {a['second_source']['matched']:,}건이 맞음. 2021년 이후 화재 가운데 없는 것 {a['second_source']['missing_since_2021']}건, 사망자 수가 다른 것 {a['second_source']['different_deaths']}건"],
            ["화재번호 중복", f"{a['repeated_ids']}건"],
            ["번호만 다르고 내용이 같은 건축물 화재", f"{a['same_content_different_id']}건, 학습과 시험에 걸친 것 {a['same_content_across_split']}건"],
            ["학습과 시험에 함께 든 화재", f"{a['ids_in_train_and_test']}건"],
            ["불이 난 뒤의 값을 조건에 썼나", f"{len(a['after_fire_columns_used'])}개 (도착·진압 시각, 발화요인, 소실면적 등 {len(a['after_fire_columns'])}개 칸과 대조)"],
            ["습도 오류값", f"100% 초과 {a['weather']['humidity_over_100']}건, 0 이하 {a['weather']['humidity_zero_or_less']:,}건 → 항목을 만들지 않음"],
        ]),
        "### 물가 맞추기",
        table(["연도", "건축물 화재", "건설공사비지수", "그해 상위 5% (기록된 금액)", f"그해 상위 5% ({CHECK['price']['base_year']}년 가격)", "재산피해 비율", "인명피해 비율", "확산 비율"],
              [[r["year"], f"{r['fires']:,}", c["index"], won(r["recorded_top5"]), won(r["real_top5"]), pct(r["prop"], 2), pct(r["cas"], 2), "기록 없음" if r["burn"] is None else pct(r["burn"], 2)] for r, c in zip(a["by_year"], CHECK["price"]["years"])]),
        f"기록된 금액은 해마다 올라 가장 큰 해가 가장 작은 해의 {CHECK['price']['largest_over_smallest']['recorded']:.2f}배입니다. 건설공사비지수(한국건설기술연구원)로 {CHECK['price']['base_year']}년 가격으로 바꾸면 {CHECK['price']['largest_over_smallest']['real']:.2f}배로 줄어듭니다. 재산피해 비율은 물가와 시도를 모두 맞춘 뒤의 값입니다.",
        "### 시도마다 다른 기록 방식 맞추기",
        "같은 화재라도 시도마다 피해액을 다르게 적습니다. 용도(중분류)·연면적 구간·번진 범위가 같은 화재라면 어느 시도에서나 같은 비율로 큰 피해가 되도록, 시도마다의 기준 금액을 되풀이해 고쳤습니다(간접 표준화). 기준 금액이 전국 평균의 몇 배인지가 배율이고, 기록된 금액을 배율로 나누면 전국 평균의 방식으로 적은 금액이 됩니다 (`scripts/fire_data.py`의 `sido_ratios`).",
        "맞았는지는 배율을 구할 때 쓰지 않은 값으로 확인했습니다. 용도와 연면적이 같고 소방대가 도착해서 완진할 때까지 걸린 시간도 비슷한 화재끼리 견줘, 큰 피해의 비율이 시도마다 전국과 보통 몇 배 어긋나는지를 '남은 차이'로 적었습니다. 1배면 차이가 없습니다. 순위 상관은 큰 피해가 잦은 시도일수록 30분·60분 넘게 탄 화재도 많은지를 본 것입니다.",
        table(["기준을 정한 방법", f"남은 차이 ({CHECK['chosen_on_years'][0]}–{CHECK['chosen_on_years'][-1]}년, 한 해씩 빼고)", "남은 차이 (2024–2025년)", "순위 상관 30분 · 60분 (2024–2025년)"],
              [[f"**{r['label']}**" if k == CHECK["best"] else r["label"], f"{r['chosen_on']['gap']:.2f}배", f"{r['confirmed_on']['gap']:.2f}배", f"{r['confirmed_on']['rank_30']:.2f} · {r['confirmed_on']['rank_60']:.2f}"] for k, r in CHECK["methods"].items()]),
        f"방법은 앞의 세 해에서 남은 차이가 가장 작은 것으로 골랐습니다. '시도마다 상위 5%'도 차이는 줄지만 순위 상관은 {OWN['confirmed_on']['rank_60']:.2f}까지 떨어집니다. 시도마다 똑같이 5%를 큰 피해로 정해, 불이 정말 크게 번지는 시도와 그렇지 않은 시도의 차이까지 지워 버리기 때문입니다.",
        table(["시도", "건축물 화재", "배율", f"기준 금액 ({CHECK['price']['base_year']}년 가격)", "큰 피해 비율: 맞추기 전", "맞춘 뒤", "피해액을 0원으로 적음", "소실면적을 0으로 적음", "㎡당 피해액 중앙값 (천 원)", "건물 전체·옆 건물로 번짐", "60분 넘게 탐"],
              [[k, f"{r['fires']:,}", r["ratio"], won(r["limit"]), pct(r["before"]), f"**{pct(r['after'])}**", pct(r["zero"], 0), pct(a["recording_by_sido"][k]["zero_burnt_area"], 0), a["recording_by_sido"][k]["damage_per_m2_thousand_krw"], pct(r["wide"]), pct(r["over_hour"])] for k, r in CHECK["sido"].items()]),
        "맞춘 뒤 시도의 큰 피해 비율은 그 시도에서 난 화재의 용도·연면적·번진 범위로 정해집니다. 그래서 시도끼리의 차이는 '얼마나 비싸게 적었나'가 아니라 '얼마나 크게 번졌나'를 뜻합니다. 번진 범위도 소방서가 판단해 적은 값이라 차이가 다 없어지지는 않습니다.",
        "### 확산을 재는 값",
        table(["확산의 기준", "시험 기간의 비율", "남은 차이 (2024–2025년)", "순위 상관 30분 · 60분"], [[r["label"], pct(r["rate"]), f"{r['confirmed_on']['gap']:.2f}배", f"{r['confirmed_on']['rank_30']:.2f} · {r['confirmed_on']['rank_60']:.2f}"] for r in CHECK["burn"].values()]),
        table(["연면적", *(r["label"] for r in CHECK["burn_by_area"])], [["소실면적이 넓은 화재", *(pct(r["area"]) for r in CHECK["burn_by_area"])], ["건물 전체·여러 층·옆 건물까지 번진 화재", *(pct(r["reach"]) for r in CHECK["burn_by_area"])]]),
        f"두 기준이 가리키는 건물은 거의 반대입니다. 큰 건물은 조금만 번져도 ㎡가 크고, 작은 건물은 전체가 타기 쉽습니다. 소실면적으로 재면 넓게 탄 화재가 많은 시도와 진압이 오래 걸린 화재가 많은 시도가 관계없습니다. 번진 범위(연소확대범위)는 2021년 화재부터 공개돼 있어 확산은 {META['n_known']['burn']:,}건으로만 배우고 채점합니다.",
        "### 기록이 없는 값",
        table(["속성", "기록 없음", "그때의 재산피해", "인명피해", "확산"], [[k, pct(r["share"]), pct(r["prop"]), pct(r["cas"]), pct(r["burn"])] for k, r in a["missing"].items()]),
        "용도가 '기타'인 화재는 피해가 작습니다. 지도에서 용도를 모르는 건물을 이런 화재로 다루면 안 됩니다.",
        "## 2. 시간 분할 검증",
        f"2020–2023년 {REPORT['n_train']:,}건으로 피해 기준, 규칙, 가중치, 점수표를 만들고 2024–2025년 {REPORT['n_test']:,}건에 그대로 매겼습니다. 규제 세기, 비교용 트리의 깊이, 모르는 속성을 다루는 방법은 2020–2023년에서 한 해씩 빼 가며 골랐습니다. 방법별 성능은 [성능_비교.md](성능_비교.md)에 있습니다.",
        "다만 2024–2025년 화재는 여러 판을 견주느라 되풀이해 쓴 자료입니다. 처음 보는 자료라고 할 수는 없으니 2026년 자료가 나오면 다시 확인해야 합니다.",
        table(["등급", *(f"{TARGET_NAMES[t]} (95% 구간)" for t in TARGETS)], [[g, *(f"{pct(T[t]['grades'][k]['rate'])} ({pct(T[t]['grades'][k]['ci95'][0])}–{pct(T[t]['grades'][k]['ci95'][1])})" for t in TARGETS)] for k, g in enumerate("ABCDE")]),
        "### 다른 방법과의 차이",
        table(["피해", "견준 방법", "AUC 차이", "95% 구간 (화재 단위)", "95% 구간 (시군구 묶음)", "상위 10% 차이", "95% 구간 (시군구 묶음)"],
              [[TARGET_NAMES[t], T[t]["methods"][k]["label"], f"{v['by_fire']['auc_diff']['value']:+.4f}", " ~ ".join(f"{x:+.4f}" for x in v["by_fire"]["auc_diff"]["ci95"]), " ~ ".join(f"{x:+.4f}" for x in v["by_region"]["auc_diff"]["ci95"]), f"{100 * v['by_region']['top10_diff']['value']:+.1f}%p", " ~ ".join(f"{100 * x:+.1f}" for x in v["by_region"]["top10_diff"]["ci95"])] for t in TARGETS for k, v in T[t]["difference"].items()]),
        "구간은 같은 화재에 매긴 두 점수를 짝지은 DeLong 방법입니다. 시군구 묶음은 같은 지역의 화재끼리 닮은 만큼 구간을 넓힌 것입니다.",
        "### 규칙은 미래에도 유지되나",
        table(["피해", "검정", "규칙", "평균보다 높음", "두 해 모두 높음", "다시 유의", "평균 향상도"], [[TARGET_NAMES[t], name, r["n"], r["lift_above_1"], r["above_1_each_year"], r["significant_again"], f"{r['mean_lift_train']} → {r['mean_lift_test']}"] for t in TARGETS for k, name in (("passed", "통과"), ("rejected", "기각")) for r in (T[t]["retention"][k],)]),
        "기각한 규칙도 많은 수가 방향은 유지했습니다. 기각은 틀렸다는 뜻이 아니라 우연과 구별할 만큼 확실하지 않다는 뜻입니다.",
        "### 해마다 다시 배워도 맞나",
        "전해까지의 화재로 피해 기준, 규칙, 가중치를 새로 만들고 다음 해의 화재를 맞혔습니다. 규제 세기만 위에서 고른 값을 그대로 썼습니다.",
        table(["배운 해", "맞힌 해", *(f"{TARGET_NAMES[t]} {x}" for t in TARGETS for x in ("AUC", "상위 10%", "규칙 유지"))],
              [["–".join(map(str, y["train_years"])), y["test_year"], *(x for t in TARGETS for r in (y["targets"][t],) for x in (f"{r['map']['auc']:.3f}", pct(r["map"]["top10_rate"]), f"{r['rules']['lift_above_1']}/{r['rules']['n']}"))] for y in REPORT["yearly"]]),
        "같은 해들의 재산피해 AUC는 조건 하나만 쓰면 " + ", ".join(f"{y['targets']['prop']['single']['auc']:.3f}" for y in REPORT["yearly"]) + ", 예전 배점으로는 " + ", ".join(f"{y['targets']['prop']['team']['auc']:.3f}" for y in REPORT["yearly"]) + "입니다.",
        "### 용도 안에서만 견주면",
        table(["용도", "시험 화재", "재산피해 AUC"], [[r["group"], f"{r['n']:,}", f"{r['auc']:.3f}"] for r in T["prop"]["groups"]["use"]["rows"][:10]]),
        "전체 AUC의 많은 부분은 용도끼리의 차이에서 나옵니다. 같은 용도의 건물끼리는 덜 정확합니다.",
        "### 모르는 속성",
        table(["피해", "가린 속성", "없는 것으로 둠: AUC / 예측 평균", "비율로 평균: AUC / 예측 평균", "실제"], [[TARGET_NAMES[t], k, f"{r['empty']['auc']:.3f} / {pct(r['empty']['mean_predicted'])}", f"{r['average']['auc']:.3f} / {pct(r['average']['mean_predicted'])}", pct(r["average"]["observed"])] for t in TARGETS for k, r in T[t]["hidden"].items()]),
        "2020–2023년 교차검증에서 비율로 평균하는 쪽의 Brier가 작은 경우는 " + ", ".join(f"{TARGET_NAMES[t]} {c[t]['average_better']}/{c[t]['of']}" for t in TARGETS) + "입니다.",
        "## 3. 발생률과 1년 위험",
        "### 화재를 건물에 잇기",
        f"화재 기록에는 번지가 없습니다. 먼저 소방청의 '지역별 화재피해 현황' API와 접수 시각·피해액·사상자·소방서가 같은 화재끼리 이어 읍면동을 알아냈습니다. 2020–2023년 건축물 화재 {LINKS['emd']['building_fires']:,}건 가운데 {LINKS['emd']['building_joined']:,}건({pct(LINKS['emd']['building_joined'] / LINKS['emd']['building_fires'])})입니다. 그 읍면동의 건축물대장에서 지상층수가 같고 연면적이 1㎡ 안에서 같은 건물을 찾았습니다. 우연히 값이 같은 건물이 있었을 뿐인지는, 같은 시도에서 비슷한 크기의 건물 수가 비슷한 엉뚱한 읍면동을 골라 똑같이 찾아 확인했습니다.",
        table(["화재의 연면적", "화재", "같은 건물이 있음", "엉뚱한 읍면동에서는"], [[r["label"], f"{r['n']:,}", pct(r["here"]), pct(r["elsewhere"])] for r in LINKS["by_area"]] + [["전체", f"{LINKS['found']['n']:,}", pct(LINKS["found"]["here"]), pct(LINKS["found"]["elsewhere"])], ["건축면적까지 같은 건물이 딱 하나", f"{LINKS['found']['n']:,}", pct(LINKS["found"]["exact"]), pct(LINKS["found"]["exact_elsewhere"])]]),
        f"진짜 동네와 엉뚱한 동네의 차이로 '정말 대장에 있는 건물에서 난 화재'의 비율을 구했습니다. 작은 건물은 크기만 같은 건물이 어느 동네에나 있어서, 기록된 장소·구조와도 맞는 건물이 있는지를 봤습니다. 대장에 있는 건물도 면적이 조금만 다르게 적히면 찾아지지 않습니다. 그래서 장소와 층수가 같은 {KNOWN[0]:,}–{KNOWN[1]:,}㎡ 건물에서 찾아진 비율을 100%로 놓았습니다. ± 뒤는 표준오차(%p)입니다.",
        table(["화재의 종류", "층수", "50㎡ 미만", "50–100㎡", "100–200㎡", "200㎡ 이상"], [[r["group"], r["floors"] or "모두", *(pct(v, 0) + (f" ±{100 * e:.0f}" if e else "") for v, e in zip(r["share"], (*r["error"], *[0.0] * 4)))] for r in SHARES]),
        "3층 이상인 건물은 모두 대장에 있다고 봤습니다. 다만 3층 이상인데 200㎡가 안 되게 적힌 화재는 그런 건물이 잘 찾아지지 않습니다 (" + ", ".join(f"{r['floors']} 100㎡ 미만 {pct(r['share'][0], 0)}, 100–200㎡ {pct(r['share'][1], 0)}" for r in UNITS) + "). 불이 난 세대나 점포의 면적을 적은 것이라서, 나머지는 용도와 층수가 같은 더 큰 건물에 나눠 넣었습니다.",
        f"그래서 건축물 화재 {OCC['metadata']['n_building_fires']:,}건 가운데 {OCC['metadata']['n_used']:,}건({pct(OCC['metadata']['n_used'] / OCC['metadata']['n_building_fires'])})을 대장의 건물에서 난 화재로 셉니다. 나머지는 " + ", ".join(f"{k} {v:,}건" for k, v in OCC["metadata"]["outside"].items()) + "입니다.",
        "공장과 축사는 다릅니다. 대장에 틀림없이 있을 큰 건물인데도 면적이 같은 건물이 없는 화재가 많습니다. 화재 기록에 단지 전체의 연면적을 적었기 때문입니다. 아래는 적힌 연면적이 건물 하나의 것인 비율입니다. 나머지 화재는 용도와 층수가 같은 더 작은 건물에, 그 크기의 건물에서 난 화재의 비율대로 나눠 넣었습니다.",
        table(["용도", *OCC["labels"]["area"][2:]], [[g, *(pct(v, 0) for v in OCC["own_size"][g][2:])] for g in sorted(OCC["own_size"], key=lambda g: -sum(OCC["own_size"][g]))]),
        "화재 기록의 장소와 대장의 용도도 다릅니다. 장소는 불이 난 곳의 쓰임이고 대장의 용도는 건물의 용도입니다. 아래는 화재 기록의 장소마다, 이어진 건물이 대장에 어떤 용도로 적혀 있는지입니다(엉뚱한 동네에서 찾은 만큼은 뺐습니다). 발생률을 구할 때는 층수와 연면적 구간마다 따로 구한 이 비율대로 화재를 대장의 용도에 나눠 넣었습니다.",
        table(["화재 기록의 장소", "이어진 화재", *register.USES], [[g, f"{n:,.0f}", *(pct(v, 0) for v in shares)] for (g, size), (n, shares) in PLACES.items() if size is None and n >= 100]),
        f"층수·연면적·건축면적이 같은 건물이 여럿이면 기록된 장소·구조와 맞는 건물에 무게를 더 두었습니다. '대장에 이렇게 적힌 건물의 불이 화재 기록에는 어떤 장소와 구조로 적히나'를 확실한 짝에서 세어 정했고, 어떤 건물에서 불이 자주 나는지는 쓰지 않았습니다. 읍면동까지 알아서 어느 건물인지 아는 화재 {LINKS['several']['n']:,}건을 시군구 안에서 다시 찾아 확인하면, 진짜 건물과 용도가 같은 건물에 놓인 무게는 {pct(LINKS['several']['use_even'], 0)}에서 {pct(LINKS['several']['use'], 0)}로, 구조가 같은 건물에 놓인 무게는 {pct(LINKS['several']['wall_even'], 0)}에서 {pct(LINKS['several']['wall'], 0)}로 늘었습니다.",
        table(["값이 같은 건물이 여럿인 화재", *register.USES], [[name, *(f"{r[key]:,}" for r in LINKS["several"]["by_use"])] for key, name in (("actual", "진짜 건물의 용도"), ("even", "똑같이 나눌 때"), ("weighted", "**무게를 둘 때** (쓰는 방법)"))]),
        "### 건물 수로 나눈 발생률",
        f"건물 수는 2026년 11월 건축물대장의 {LINKS['register']['total']:,}동을 시도·용도·층수·연면적·사용승인 연도로 직접 셌습니다. 지역을 알 수 없는 {LINKS['register']['no_place']:,}동은 뺐습니다. 그사이 헐린 건물만큼은 국토교통부 연말 통계의 시도 × 용도 합계에 맞춰 늘렸습니다.",
        table(["구간", "기록된 화재", "대장 건물의 화재", "건물 (연평균)", "1만 동당 연간", "95% 구간", *(str(y) for y in OCC["by_year"]["years"])],
              [[r["label"], f"{r['recorded']:,}", f"{r['fires']:,}", f"{r['buildings']:,}", f"**{r['rate']}**", f"{r['ci95'][0]}–{r['ci95'][1]}", *(f"{year[k]}" for year in OCC["by_year"][name])] for name in ("use", "floors", "area") for k, r in enumerate(OCC["direct"][name])]),
        "용도 줄에서 기록된 화재는 화재 기록의 장소로, 대장 건물의 화재는 이어 본 건물의 용도로 센 것입니다. 해마다 따로 구해도 순서가 거의 같습니다. 큰 건물의 값이 높은 것은 한 동 안에 세대와 시설이 많기 때문입니다.",
        "### 계산에 쓰지 않은 값으로 확인",
        table(["공식 층수별·면적별 동수 (2025년 말)", "공식", "대장에서 센 주건축물", "배"], [[r["label"], f"{r['official']:,}", f"{r['counted']:,}", r["ratio"]] for name in ("floors", "area") for r in OCC["official"][name]]),
        f"시도마다 견주면 층수는 보통 {pct(OCC['official']['floors_typical_error'])}, 면적은 {pct(OCC['official']['area_typical_error'])} 어긋납니다. 대장은 2026년 11월, 공식 통계는 2025년 말의 것입니다.",
        f"2020–2023년으로 만든 발생률로 2024–2025년 화재 수를 예상하면 {OCC['future']['expected']:,}건이고 실제는 {OCC['future']['actual']:,}건입니다 ({OCC['future']['ratio']}배). 시도 × 구간마다 어긋난 정도의 평균은 용도 {pct(OCC['future']['use']['mean_error'])}, 층수 {pct(OCC['future']['floors']['mean_error'])}, 면적 {pct(OCC['future']['area']['mean_error'])}입니다. 화재가 우연히 많고 적은 것만으로도 {pct(OCC['future']['use']['chance_error'])}~{pct(OCC['future']['area']['chance_error'])}는 어긋납니다.",
        "### 속성을 따로 곱할까, 함께 볼까",
        table(["발생률을 만드는 방법", "2020–2023년 (한 해씩 빼고)", "2024–2025년", "1만㎡ 이상 공장: 예상 ÷ 실제", "100㎡ 미만 창고·축사: 예상 ÷ 실제"], [[("**" if k == len(OCC["shapes"]) - 1 else "") + r["label"] + ("** (고른 것)" if k == len(OCC["shapes"]) - 1 else ""), f"{r['chosen_on']:+,.1f}", f"{r['confirmed_on']:+,.1f}", *(f"{v:.2f}배" for v in r["ratio"])] for k, r in enumerate(OCC["shapes"])]),
        "앞의 두 값은 첫 줄보다 로그 가능도가 얼마나 좋아졌는지이고, 뒤의 두 값은 2024–2025년 화재 수입니다. 연면적이 늘 때 화재가 느는 정도가 용도마다 달라서, 배수를 따로 곱하면 큰 공장은 너무 많게, 작은 창고와 축사는 너무 적게 예상합니다.",
        "화재가 적은 칸은 우연히 크게 흔들리므로 배수를 1 쪽으로 당깁니다. 화재 몇 건어치로 당길지는 같은 방법으로 골랐습니다. 첫 줄과의 차이입니다.",
        table(["당기는 세기", "2020–2023년 (한 해씩 빼고)", "2024–2025년"], [[("**" if r["prior"] == register.PRIOR_FIRES else "") + f"화재 {r['prior']:g}건어치" + ("** (고른 것)" if r["prior"] == register.PRIOR_FIRES else ""), f"{r['chosen_on']:+,.1f}", f"{r['confirmed_on']:+,.1f}"] for r in OCC["priors"]]),
        "### 지은 때, 세부 용도, 구조, 지붕",
        f"같은 동네에 층수·연면적·건축면적이 같은 건물이 없어서, 불이 나면 반드시 하나로 가려지는 건물만 모아 견줬습니다. 2020–2023년에는 읍면동 안에서 {LINKS['effects']['near']['homes']:,}동에 {LINKS['effects']['near']['fires']:,}건, 2024–2025년에는 시군구 안에서 {LINKS['effects']['far']['homes']:,}동에 {LINKS['effects']['far']['fires']:,}건입니다. '예상'은 시도·용도·층수·면적이 같은 건물의 평균 발생률로 구한 화재 수입니다.",
        table(["구분", "", "2020–2023년: 화재 / 예상", "배 (95% 구간)", "2024–2025년: 화재 / 예상", "배 (95% 구간)"],
              [[name, r["label"], f"{r['fires']:,} / {r['expected']:,.0f}", f"**{r['ratio']:.2f}** ({r['ci95'][0]:.2f}–{r['ci95'][1]:.2f})", *((f"{q['fires']:,} / {q['expected']:,.0f}", f"{q['ratio']:.2f} ({q['ci95'][0]:.2f}–{q['ci95'][1]:.2f})") if q else ("", ""))]
               for look, name in (("era", "지은 때"), ("frame", "구조"), ("roof", "지붕"), ("use", "세부 용도")) for r in LINKS["effects"]["near"][look] if r["fires"] >= 50 for q in (next((x for x in LINKS["effects"]["far"][look] if x["label"] == r["label"]), None),)]),
        "발생률에 넣을 것은 2020–2023년에서 한 해씩 빼 보며 골랐고, 2024–2025년에도 나아지지 않으면 넣지 않았습니다. 값은 용도·층수·면적만 쓸 때보다 로그 가능도가 얼마나 좋아졌는지이고, 차이가 2보다 작으면 우연과 구별하지 않았습니다.",
        table(["더한 것", "2020–2023년 (한 해씩 빼고)", "2024–2025년"], [[("**" if r["looks"] == LINKS["looks"]["chosen"] else "") + (" + ".join({"era": "지은 때", "use": "세부 용도", "frame": "구조", "roof": "지붕"}[x] for x in r["looks"]) or "없음") + ("** (고른 것)" if r["looks"] == LINKS["looks"]["chosen"] else ""), f"{r['chosen_on']:+.1f}", f"{r['confirmed_on']:+.1f}"] for r in LINKS["looks"]["rows"]]),
        f"세부 용도의 배수는 층수와 연면적에 따라 조금씩 다르게 두었고, 화재가 적은 것은 1 쪽으로 당겼습니다. 당기는 세기는 화재 {LINKS['looks']['prior']:g}건어치가 가장 나았습니다 (" + ", ".join(f"{r['prior']:g}건 {r['chosen_on']:+.1f} / {r['confirmed_on']:+.1f}" for r in LINKS["looks"]["priors"]) + ").",
        "구조는 앞의 네 해에서 도움이 되지만 뒤의 두 해에서는 거의 그대로이고, 지붕은 차이가 거의 없습니다. 둘은 피해율에만 씁니다. 지은 때에는 배선과 설비의 노후, 거주자의 차이가 함께 들어 있어 원인이라고 부르지는 않습니다.",
        "### 전국 건물 속의 순위",
        f"발생률과 피해율을 2020–2023년으로 만들고, 대장의 건물 {NATION['buildings']:,}동(2024–2025년 평균)을 위험 순서로 놓았습니다. 점수는 지도와 같이 대장에 적힌 값으로 매겼습니다. 2024–2025년 화재 {NATION['n_test']:,}건 가운데 시군구·층수·연면적·건축면적이 같은 건물이 있는 {NATION['n_linked']:,}건을 그 건물에 놓고, 이어지지 않은 화재의 몫은 용도·연면적·층수가 같은 화재가 대신합니다. 이 방법으로 하나로 이어진 2020–2023년 화재 가운데 읍면동도 맞은 것은 {pct(LINKS['by_sgg']['right_emd'])}입니다. AUC는 피해가 난 건물이 아무 건물보다 앞에 있을 확률입니다.",
        table(["피해", "순서를 정한 방법", "AUC", "95% 구간", *(f"위쪽 {k} 건물의 몫" for k in NATION["every_fire"]["capture"])],
              [["모든 화재", "발생률만", f"{NATION['every_fire']['auc']:.4f}", f"{NATION['every_fire']['ci95'][0]:.3f}–{NATION['every_fire']['ci95'][1]:.3f}", *(pct(v) for v in NATION["every_fire"]["capture"].values())]]
              + [[TARGET_NAMES[t], name, f"{r['auc']:.4f}", f"{r['ci95'][0]:.3f}–{r['ci95'][1]:.3f}", *(pct(v) for v in r["capture"].values())] for t in TARGETS for name, r in (("**발생률 × 피해율**", NATION["targets"][t]["ranking"]["both"]), ("발생률만", NATION["targets"][t]["ranking"]["rate"]), ("피해율만", NATION["targets"][t]["ranking"]["damage"]))]),
        "이어지지 않은 화재의 몫을 대신하지 않고 이어진 화재만 하나씩 세면 발생률 × 피해율의 AUC와 위쪽 10%의 몫은 " + ", ".join(f"{TARGET_NAMES[t]} {r['auc']:.3f} · {pct(r['capture']['10%'], 0)}" for t in TARGETS for r in (NATION["targets"][t]["linked_only"],)) + "입니다. 이어진 화재는 작은 주택에 몰려 있어 앞의 표와 다릅니다.",
        "### 대장과 화재 기록의 차이 맞추기",
        f"같은 건물을 두 기록이 다르게 적습니다. 확실히 이어진 {LINKS['pairs']['n']:,}쌍에서 대장에 적힌 구조가 화재 기록에는 이렇게 적혀 있었습니다.",
        table(["대장의 구조", "건물", "화재 기록에 가장 많이 적힌 구조"], [[k, f"{v['합']:,}", ", ".join(f"{name} {pct(n / v['합'], 0)}" for name, n in list(v.items())[:3] if name != "합")] for k, v in list(LINKS["pairs"]["wall"].items())[:8]]),
        "피해율은 화재 기록의 조건으로 배웠는데 지도는 대장의 조건으로 매깁니다. 그래서 그대로 쓰면 높은 예측은 실제보다 높게 나옵니다. 배우는 기간에 대장과 이어진 화재로 로그 오즈의 세 수(절편, 예측에 곱하는 수, 발생률의 로그에 곱하는 수)를 맞췄습니다. 아래는 배우지 않은 2024–2025년에 건물 1만 동에서 해마다 난 건수입니다.",
        table(["전국 건물 중", *(x for t in TARGETS for x in (f"{TARGET_NAMES[t]} 예상 → 실제", "맞추기 전", "피해의 몫"))],
              [[LEVELS[g], *(x for t in TARGETS for r in (NATION["targets"][t]["grades"][k],) for b in (NATION["targets"][t]["correction"]["before"]["grades"][k],) for x in (f"{r['expected']} → {r['observed']}", f"{b['expected']} → {b['observed']}", pct(r["hit_share"], 0)))] for k, g in enumerate("ABCDE")]),
        "예상한 전체 건수와 실제 건수는 " + ", ".join(f"{TARGET_NAMES[t]} {r['expected_hits']:,}건과 {r['registered_hits']:,}건 (맞추기 전에는 {r['correction']['before']['expected_hits']:,}건으로 예상)" for t in TARGETS for r in (NATION["targets"][t],)) + "입니다. 순서는 거의 바뀌지 않습니다 (AUC " + ", ".join(f"{TARGET_NAMES[t]} {r['correction']['before']['auc']:.4f} → {r['ranking']['both']['auc']:.4f}" for t in TARGETS for r in (NATION["targets"][t],)) + ").",
        "### 해마다 다시 배우면",
        table(["배운 해", "맞힌 해", *(f"{TARGET_NAMES[t]} {x}" for t in TARGETS for x in ("AUC", "위쪽 10%의 몫"))],
              [["–".join(map(str, y["train_years"])), y["test_year"], *(x for t in TARGETS for r in (y["targets"][t]["nation"]["both"],) for x in (f"{r['auc']:.3f}", pct(r["capture_10%"], 0)))] for y in REPORT["yearly"]]),
        "이 표에서 대장에 있는 건물의 몫과 지은 때·세부 용도의 배수는 2020–2023년 화재로 정한 값을 그대로 썼습니다. 그래서 2022년과 2023년의 줄은 완전히 처음 보는 자료라고 할 수 없습니다.",
        "한계: 이어진 화재는 층수와 면적이 대장과 똑같이 적힌 화재입니다. 단지 전체의 연면적이 적힌 공장·축사의 화재는 어느 동에서 났는지 알 수 없어, 용도와 층수가 같은 더 작은 건물의 이어진 화재가 대신합니다. 단지 안의 건물이 홀로 있는 건물과 다르다면 그만큼 어긋납니다.",
        "## 4. 규칙을 따져 보기",
        "### 피해를 무작위로 섞으면",
        f"같은 해·같은 시도 안에서 화재의 피해를 무작위로 섞으면 건물 조건과 피해의 관계가 사라집니다. 이렇게 섞은 자료 {check['repeats']:,}벌에 똑같은 검정을 했습니다. 제대로 된 기준이라면 하나라도 통과하는 일이 100번에 5번을 넘지 않아야 합니다.",
        table(["검정", *(f"{TARGET_NAMES[t]}: 실제 / 섞은 자료 평균 / 최대" for t in TARGETS), "세 피해를 합쳐 하나라도 통과한 비율"],
              [[name, *(f"{r['observed']} / {r['mean']:g} / {r['max']}" for t in TARGETS for r in (check[k]["targets"][t],)), pct(check[k]["all"]["share_with_any"])] for k, name in (("fisher", "피셔 검정만 (전체 평균과 비교)"), ("both", "피셔 + 층화 검정 (지금 쓰는 기준)"))]),
        "피셔 검정만으로는 섞은 자료에서도 재산피해 규칙이 수십 개씩 통과합니다. 시도마다 건물의 구성과 피해 비율이 함께 다르기 때문입니다. 층화 검정은 같은 해·시도 안의 화재끼리만 견줘 이 차이를 없앱니다.",
        "### 두 조건이 함께라서 위험한가",
        table(["피해", "규칙", "조건 하나일 때 각각보다 높음", "연도·시도·연면적·용도를 맞춰도 높음", "맞추고 나면 둘 중 한쪽보다 높지 않음"], [[TARGET_NAMES[t], r["rules"], r["above_each"], r["above_each_matched"], r["not_above_one"]] for t in TARGETS for r in (D["pair_checks"]["matched"]["targets"][t],)]),
        "두 조건이 다 맞는 화재를 첫째 조건만 맞는 화재, 둘째 조건만 맞는 화재와 각각 견줬습니다. 많은 규칙은 한 조건의 효과가 이어진 것이고, 함께일 때 더 위험하다고 말할 수 있는 규칙은 일부입니다. 지도의 규칙 카드에는 조건 하나일 때의 피해율을 함께 적었습니다.",
        "## 5. 제출 실험 'M=477, 130/130'",
        "팀 저장소에는 결과만 있고 스크립트가 없습니다. 보고서에 적힌 학습 101,220건과 기준 48,492천 원에서 거꾸로 조건을 찾아 " + ("열두 숫자를 모두 재현했습니다." if all(s["reproduced"].values()) else f"재현을 시도했습니다. 일치 여부: {s['reproduced']}"),
        table(["조건", "학습 화재", "후보 쌍", "향상도 1.15 이상", "통과", "통과 유지", "통과 평균 향상도", "다시 유의", "기각", "기각 유지"], [[r["label"], f"{r['n_train']:,}", r["pairs"], r["above"], r["passed"], f"{r['passed_kept']}/{r['passed']}", f"{r['passed_train']} → {r['passed_test']}", r["passed_significant_again"], r["rejected"], f"{r['rejected_kept']}/{r['rejected']}"] for r in s["steps"].values()]),
        "이 실험의 '유지'는 향상도가 1.15 이상이라는 뜻입니다. 시험 기간의 화재만으로 다시 검정하면 130개 가운데 " + str(s["steps"]["submitted"]["passed_significant_again"]) + "개가 유의합니다. 지도에 쓰인 규칙 125개는 기준과 후보가 다른 별도의 목록이었습니다.",
    ]
    return "\n\n".join(parts) + "\n"


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    for name, make in (("보고서.md", report_doc), ("남는_오류와_해결.md", issues_doc), ("가중치_근거.md", weights_doc), ("성능_비교.md", performance_doc), ("검증.md", validation_doc)):
        (DOCS / name).write_text(make(), encoding="utf-8")
        print(f"저장: docs/{name}")


if __name__ == "__main__":
    main()
