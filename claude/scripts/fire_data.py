"""소방청 화재현황 원자료를 읽어 '건축물 화재 장바구니'로 바꾸는 공통 모듈.

규칙 채굴, 점수, 시간 분할 검증, LSH 색인이 모두 이 파일 하나만 쓴다.
같은 화재가 단계마다 다른 기준으로 걸러지거나 다른 항목으로 바뀌는 일을 막기 위해서다.

기준
- 건축물 화재 = 원자료 FIRE_TYPE_NM(화재유형)이 '건축,구조물'인 화재.
- 항목은 불이 나기 전에 정해져 있고, 지도에서도 공식 자료(건축물대장·기상)로 같은 값을 얻을 수 있는 것만 쓴다.
  출동 후 현장 도착까지 걸린 시간처럼 불이 난 뒤에 생기는 값은 쓰지 않는다.
- 시간대·계절은 신고 접수 시각(RCPT_DT) 기준이다. 원자료에 발화 시각 칸이 없다.

피해 세 가지
- prop 재산피해: 건축물 화재 재산피해액 상위 5%
- cas  인명피해: 사상자 1명 이상
- burn 확산:     건축물 화재 소실면적 상위 5%
소방청의 '대형화재'(사망 5명·사상 10명·재산피해 50억 원 이상)와는 다른 기준이다. is_official_major() 참고.
"""

from __future__ import annotations

import csv
import gzip
import sys
from collections.abc import Iterable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from scripts import regions
from scripts.dataset import dataset

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
# 실행파일이면 자료가 풀린 임시 폴더, 아니면 프로젝트의 data
READ_DIR = Path(getattr(sys, "_MEIPASS", ROOT_DIR)) / "data"

BUILDING_FIRE_TYPE = "건축,구조물"

# '값이 없음'이나 '그 밖'을 뜻하는 칸. 발화요인·연소확대물 집계와 화면 표시에서 뺀다.
SKIP_VALUES = frozenset(
    {
        "",
        "미상",
        "미상(발화원인)",
        "해당없음",
        "기타",
        "기타(발화원인)",
        "기타 조",
        "기타 즙",
        "기타(건물구조조코드)",
        "기타(건물구조즙코드)",
        "N",
        "NONE",
    }
)

# ───────────── 원자료 표기 → 항목 이름. 같은 재료의 다른 표기를 하나로 합친다. ─────────────
WALL_ITEMS: dict[str, str] = {
    "철근콘크리트조": "철근콘크리트조",
    "철골철근콘크리트조": "철골철근콘크리트조",
    "철골조": "철골조",
    "벽돌조": "벽돌조",
    "시멘트벽돌조": "벽돌조",
    "치장벽돌조": "벽돌조",
    "블록조": "블록조",
    "블럭조": "블록조",
    "시멘트블럭조": "블록조",
    "석조": "석조",
    "목조": "목조",
    "간이목조": "목조",
    "샌드위치패널조": "샌드위치패널조",
    "컨테이너조": "컨테이너조",
}
ROOF_ITEMS: dict[str, str] = {
    "슬라브가": "슬라브가",
    "철근콘크리트조": "슬라브가",
    "샌드위치패널": "샌드위치패널",
    "샌드위치판넬": "샌드위치패널",
    "스레트가": "스레트가",
    "와가": "기와",
    "한식기와": "기와",
    "시멘트기와": "기와",
    "칼라피복철판": "칼라피복철판",
    "컨테이너": "컨테이너",
}
# 건축물대장 용도와 1:1로 대응하는 장소 분류 (대응표: building_codes.USE_ITEMS)
PLACE_LARGE = frozenset(
    {
        "주거",
        "산업시설",
        "생활서비스",
        "판매,업무시설",
        "의료,복지시설",
        "집합시설",
        "교육시설",
        "운수자동차시설",
    }
)
PLACE_MIDDLE: dict[str, str] = {
    **{
        name: name
        for name in (
            "단독주택",
            "공동주택",
            "음식점",
            "공장시설",
            "창고시설",
            "일반업무",
            "판매시설",
            "동식물시설",
            "숙박시설",
            "종교시설",
            "의료시설",
            "노유자시설",
            "운동시설",
            "위락시설",
            "자동차시설",
            "위생시설",
            "발전시설",
        )
    },
    # 건축법의 한 용도가 화재 통계에서는 여러 이름으로 나뉜 것
    "역사,터미널": "운수시설",
    "항공시설": "운수시설",
    "항만시설": "운수시설",
    "전시장": "문화집회시설",
    "공연장": "문화집회시설",
    "관람장": "문화집회시설",
    "청소년시설": "수련시설",
    "교정시설": "교정군사시설",
    "군사시설": "교정군사시설",
}
NEIGHBORHOOD_USE = "근린생활시설"
NEIGHBORHOOD_ITEM = "건물용도:근린생활시설"

SCALE_LOW, SCALE_MID, SCALE_HIGH = "건물규모:저층(1~2)", "건물규모:중층(3~5)", "건물규모:고층(6+)"
TIME_NIGHT, TIME_DAY, TIME_EVENING = "시간대:심야(00-06)", "시간대:주간(06-18)", "시간대:야간(18-24)"
SEASONS = ("계절:봄", "계절:여름", "계절:가을", "계절:겨울")
HUM_DRY, HUM_MID, HUM_WET = "습도:건조(<30)", "습도:보통(30-60)", "습도:습함(60+)"
WIND_ITEM = "풍속:5m/s이상"
WIND_CALM_VALUE = "0~4 m/s"

# 연면적 구간은 국토교통부 건축물통계의 면적별 구간과 똑같이 나눈다. 우리 자료에 맞춰 경계를 고르지 않았고, 구간마다 건물 수를 알 수 있다.
AREA_EDGES = (100, 200, 300, 500, 1_000, 3_000, 10_000)
AREA_ITEMS = ("연면적:100㎡미만", "연면적:100-200㎡", "연면적:200-300㎡", "연면적:300-500㎡", "연면적:500-1000㎡", "연면적:1000-3000㎡", "연면적:3000-10000㎡", "연면적:10000㎡이상")

TRAIN_YEARS, TEST_YEARS = (2020, 2021, 2022, 2023), (2024, 2025)
TARGETS = ("prop", "cas", "burn")
TARGET_NAMES = {"prop": "재산피해", "cas": "인명피해", "burn": "확산"}
TARGET_DEFS = {"prop": "재산피해액 상위 5%", "cas": "사상자 1명 이상", "burn": "소실면적 상위 5%"}

VOCABULARY: tuple[str, ...] = tuple(
    sorted(
        {f"장소대:{v}" for v in PLACE_LARGE}
        | {f"장소중:{v}" for v in PLACE_MIDDLE.values()}
        | {NEIGHBORHOOD_ITEM}
        | {f"구조(기둥벽):{v}" for v in WALL_ITEMS.values()}
        | {f"구조(지붕):{v}" for v in ROOF_ITEMS.values()}
        | {SCALE_LOW, SCALE_MID, SCALE_HIGH, TIME_NIGHT, TIME_DAY, TIME_EVENING}
        | set(SEASONS)
        | {HUM_DRY, HUM_MID, HUM_WET, WIND_ITEM}
        | set(AREA_ITEMS)
    )
)

# 규칙은 서로 다른 속성 두 개의 조합이어야 한다.
USE_DIMENSIONS = frozenset({"장소대", "장소중", "건물용도"})  # 모두 '건물이 무엇에 쓰이나'
ENV_DIMENSIONS = frozenset({"시간대", "계절", "습도", "풍속"})  # 건물이 아니라 그때의 조건


def dimension(item: str) -> str:
    return item.split(":", 1)[0]


def is_valid_pair(a: str, b: str) -> bool:
    """규칙이 될 수 있는 쌍인가.

    - 용도끼리의 쌍(장소대:주거 + 장소중:단독주택)은 한쪽이 다른 쪽을 포함하는 동어반복이라 뺀다.
    - 환경끼리의 쌍(심야 + 겨울)은 모든 건물에 똑같이 걸려서 건물을 구별하지 못하므로 뺀다.
    """
    da, db = dimension(a), dimension(b)
    if da == db:
        return False
    if da in USE_DIMENSIONS and db in USE_DIMENSIONS:
        return False
    return not (da in ENV_DIMENSIONS and db in ENV_DIMENSIONS)


# ───────────── 값 읽기 ─────────────
def to_float(val: str | None) -> float | None:
    try:
        return float((val or "").replace(",", "").strip())
    except ValueError:
        return None


def parse_dt(val: str | None) -> datetime | None:
    v = (val or "").strip()
    if not v:
        return None
    try:
        if v.isdigit() and len(v) >= 14:
            return datetime.strptime(v[:14], "%Y%m%d%H%M%S")
        if v.isdigit() and len(v) == 12:
            return datetime.strptime(v, "%Y%m%d%H%M")
        return datetime.strptime(v[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def cell(row: dict[str, str], key: str) -> str:
    return (row.get(key) or "").strip()


def known(row: dict[str, str], key: str) -> str:
    """값이 '미상·기타'류면 빈 문자열."""
    v = cell(row, key)
    return "" if v in SKIP_VALUES else v


def time_item(hour: int) -> str:
    return TIME_NIGHT if hour < 6 else TIME_DAY if hour < 18 else TIME_EVENING


def season_item(month: int) -> str:
    if month in (12, 1, 2):
        return SEASONS[3]
    return SEASONS[0] if month <= 5 else SEASONS[1] if month <= 8 else SEASONS[2]


def humidity_item(hum: float | None) -> str | None:
    """습도 구간. 원자료의 결측 표시(-999, 0)와 100% 초과 오류값은 항목을 만들지 않는다."""
    if hum is None or not 0 < hum <= 100:
        return None
    return HUM_DRY if hum < 30 else HUM_MID if hum < 60 else HUM_WET


def wind_item(raw: str | float | None) -> str | None:
    """원자료의 풍속 칸은 숫자가 아니라 '0~4 m/s', '5~8 m/s' 같은 구간 이름이다.

    9 m/s 이상 구간은 모두 합쳐도 건축물 화재의 1%가 안 돼 따로 검정할 수 없어서 5 m/s 이상으로 묶는다.
    실시간 기상처럼 숫자로 받은 값도 같은 경계로 바꾼다.
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return WIND_ITEM if raw >= 5 else None
    v = raw.strip()
    if v in SKIP_VALUES or v == WIND_CALM_VALUE:
        return None
    return WIND_ITEM if "m/s" in v else None


def scale_item(floors: float | None) -> str | None:
    if floors is None or floors < 1:
        return None
    return SCALE_LOW if floors <= 2 else SCALE_MID if floors <= 5 else SCALE_HIGH


def area_item(gfa: float | None) -> str | None:
    if gfa is None or gfa <= 0:
        return None
    return AREA_ITEMS[sum(gfa >= edge for edge in AREA_EDGES)]


# ───────────── 파일 읽기 ─────────────
def load_json(name: str) -> Any:
    import json

    for base in (READ_DIR, DATA_DIR):
        if (base / name).is_file():
            return json.loads((base / name).read_text(encoding="utf-8"))
    raise FileNotFoundError(f"결과 파일이 없습니다: data/{name}  (python reproduce.py로 다시 만들 수 있습니다)")


def save_json(name: str, value: dict[str, Any], packed: dict[str, Any] | None = None) -> None:
    """읽기 좋게 줄을 나눠 저장한다. packed는 사람이 읽을 일이 없는 큰 표라서 한 줄로 붙여 쓴다."""
    import json

    text = json.dumps(value, ensure_ascii=False, indent=1)
    for key, table in (packed or {}).items():
        text = text[:-2] + f',\n "{key}": ' + json.dumps(table, ensure_ascii=False, separators=(",", ":")) + "\n}"
    (DATA_DIR / name).write_text(text + "\n", encoding="utf-8")


def iter_rows(columns: Iterable[str] | None = None) -> Iterator[dict[str, str]]:
    """원자료를 한 줄씩. columns를 주면 그 칸만 담아 빠르게 읽는다."""
    with gzip.open(dataset(), "rt", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = [h.strip().upper() for h in next(reader)]
        names = list(columns) if columns else header
        where = [header.index(n) for n in names]
        for line in reader:
            yield {n: line[i] for n, i in zip(names, where)}


def is_building_fire(row: dict[str, str]) -> bool:
    return cell(row, "FIRE_TYPE_NM") == BUILDING_FIRE_TYPE


BASKET_COLUMNS = (
    "FIRE_TYPE_NM", "FCLT_PLC_LCLSF_NM", "FCLT_PLC_MCLSF_NM", "SPFPTG_NM", "BLDG_STRCTR_NM", "BLDG_SRTRF_NM",
    "GRND_NOFL", "BLDG_GFA", "RCPT_DT", "HR_UNIT_HUM", "HR_UNIT_WSPD_INFO",
)
FIRE_COLUMNS = (
    *BASKET_COLUMNS, "FCLT_PLC_SCLSF_NM", "PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT", "SO_AREA", "IGTN_DMNT_LCLSF_NM", "CMBS_EXPOBJ_LCLSF_NM", "CTPV_NM", "SGG_NM",
)


def build_basket(row: dict[str, str]) -> frozenset[str]:
    """화재 1건 → 항목 집합. 값이 없는 속성은 항목을 만들지 않는다."""
    items: set[str | None] = set()
    large, middle = cell(row, "FCLT_PLC_LCLSF_NM"), cell(row, "FCLT_PLC_MCLSF_NM")
    if large in PLACE_LARGE:
        items.add(f"장소대:{large}")
    if middle in PLACE_MIDDLE:
        items.add(f"장소중:{PLACE_MIDDLE[middle]}")
    if cell(row, "SPFPTG_NM") == NEIGHBORHOOD_USE:
        items.add(NEIGHBORHOOD_ITEM)
    wall = WALL_ITEMS.get(cell(row, "BLDG_STRCTR_NM"))
    if wall:
        items.add(f"구조(기둥벽):{wall}")
    roof = ROOF_ITEMS.get(cell(row, "BLDG_SRTRF_NM"))
    if roof:
        items.add(f"구조(지붕):{roof}")
    items |= {
        scale_item(to_float(row.get("GRND_NOFL"))),
        area_item(to_float(row.get("BLDG_GFA"))),
        humidity_item(to_float(row.get("HR_UNIT_HUM"))),
        wind_item(row.get("HR_UNIT_WSPD_INFO")),
    }
    received = parse_dt(row.get("RCPT_DT"))
    if received:
        items |= {time_item(received.hour), season_item(received.month)}
    return frozenset(i for i in items if i)


def load_building_fires() -> tuple[int, list[dict[str, Any]]]:
    """(전체 화재 수, 건축물 화재 목록)."""
    total = 0
    fires: list[dict[str, Any]] = []
    shared: dict[Any, Any] = {}  # 같은 장바구니·장소는 한 벌만 둔다
    for row in iter_rows(FIRE_COLUMNS):
        total += 1
        if not is_building_fire(row):
            continue
        basket = build_basket(row)
        received = parse_dt(row["RCPT_DT"])
        sido = regions.SIDO.get(cell(row, "CTPV_NM"), "")  # 강원도 → 강원특별자치도처럼 지금 이름으로
        dead, hurt = int(to_float(row["DTH_CNT"]) or 0), int(to_float(row["INJPSN_CNT"]) or 0)
        place = (cell(row, "FCLT_PLC_LCLSF_NM"), cell(row, "FCLT_PLC_MCLSF_NM"), cell(row, "FCLT_PLC_SCLSF_NM"))
        fires.append(
            {
                "basket": shared.setdefault(basket, basket),
                "prop": to_float(row["PRPT_DAM_AMT"]) or 0.0,  # 천원
                "cas": dead + hurt,
                "dead": dead,
                "burn": to_float(row["SO_AREA"]) or 0.0,  # ㎡
                "floors": to_float(row["GRND_NOFL"]),
                "area": to_float(row["BLDG_GFA"]) or None,  # 연면적 ㎡
                "year": received.year if received else None,
                "hour": received.hour if received else None,
                "month": received.month if received else None,
                "place": shared.setdefault(place, place),
                "sido": sido,
                "sgg": cell(row, "SGG_NM"),
                "cause": known(row, "IGTN_DMNT_LCLSF_NM"),
                "spread": known(row, "CMBS_EXPOBJ_LCLSF_NM"),
            }
        )
    return total, fires


# ───────────── 피해 기준 ─────────────
def top_share_limit(values: Iterable[float], share: float = 0.05) -> float:
    """이 값 이상이면 상위 share에 드는 경계."""
    ordered = sorted(values)
    return ordered[int(len(ordered) * (1 - share))]


def damage_limits(fires: list[dict[str, Any]], share: float = 0.05) -> dict[str, float]:
    """피해 종류별 기준값. 이 값 이상이면 '피해가 큰 화재'다. 반드시 학습에 쓰는 화재로만 계산한다."""
    return {"prop": top_share_limit((f["prop"] for f in fires), share), "cas": 1, "burn": top_share_limit((f["burn"] for f in fires), share)}


def labels(fires: list[dict[str, Any]], target: str, limits: dict[str, float]) -> list[bool]:
    limit = limits[target]
    return [f[target] >= limit for f in fires]


def is_official_major(f: dict[str, Any]) -> bool:
    """소방청 분류의 '대형화재': 사망 5명 이상, 사상자 10명 이상, 재산피해 50억 원 이상 가운데 하나."""
    return f["dead"] >= 5 or f["cas"] >= 10 or f["prop"] >= 5_000_000


def by_years(fires: list[dict[str, Any]], years: Iterable[int]) -> list[dict[str, Any]]:
    wanted = set(years)
    return [f for f in fires if f["year"] in wanted]
