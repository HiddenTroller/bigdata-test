"""소방청 화재현황 원자료를 읽어 '건축물 화재 장바구니'로 바꾸는 공통 모듈.

규칙 채굴, 점수, 시간 분할 검증, LSH 색인이 모두 이 파일 하나만 쓴다.
같은 화재가 단계마다 다른 기준으로 걸러지거나 다른 항목으로 바뀌는 일을 막기 위해서다.

기준
- 건축물 화재 = 원자료 FIRE_TYPE_NM(화재유형)이 '건축,구조물'인 화재.
- 항목은 불이 나기 전에 정해져 있고, 지도에서도 공식 자료(건축물대장·기상)로 같은 값을 얻을 수 있는 것만 쓴다.
  그 화재에서 도착까지 걸린 시간처럼 불이 난 뒤에 생기는 값은 쓰지 않는다. 대신 그 동네의 지난 화재들에서 평균 얼마나 걸렸는지를
  쓴다 (ARRIVAL_ITEMS). 불이 나기 전에 아는 값이고, 지도의 건물도 주소로 같은 값을 얻는다.
- 시간대·계절은 신고 접수 시각(RCPT_DT) 기준이다. 원자료에 발화 시각 칸이 없다.

피해 세 가지
- prop 재산피해: 재산피해액 상위 5%. 물가와 시도마다의 기록 방식을 맞춘 금액으로 잰다 (damage_limits)
- cas  인명피해: 사상자 1명 이상
- burn 확산:     건물 전체·여러 층·옆 건물까지 번짐. 원자료의 '연소확대범위'이며 2021년 화재부터 적혀 있다
소방청의 '대형화재'(사망 5명·사상 10명·재산피해 50억 원 이상)와는 다른 기준이다. is_official_major() 참고.
"""

from __future__ import annotations

import csv
import gzip
import io
import math
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO

from scripts import regions
from scripts.dataset import DETAIL, INFO, dataset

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
TARGET_DEFS = {"prop": "재산피해액 상위 5%", "cas": "사상자 1명 이상", "burn": "건물 전체·여러 층·옆 건물까지 번짐"}
LARGE_SHARE = 0.05
WIDE = frozenset({"발화건물 전체 연소", "다수층 연소", "인근 건물로 연소"})  # 나머지 둘은 '발화지점만 연소'와 '발화층만 연소'

# 건설공사비지수 (2020년 = 100, 한국건설기술연구원). 출처는 data/stock/README.md. 2025년은 열두 달의 평균이다.
# 화재 피해액은 건물을 새로 짓는 값에서 출발해 매기므로, 소비자물가가 아니라 공사비로 물가를 맞춘다.
COST_INDEX = {2020: 100.0, 2021: 111.5, 2022: 123.8, 2023: 127.9, 2024: 130.1, 2025: 131.4}
PRICE_YEAR = 2025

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

# 동네(읍면동 구역)마다 2020-2023년 화재의 접수부터 도착까지 걸린 시간을 평균해, 화재 수가 같은 다섯 구간으로 나눈 것 (link_buildings.py)
ARRIVAL_ITEMS = ("동네:소방대 도착 매우 빠름", "동네:소방대 도착 빠름", "동네:소방대 도착 보통", "동네:소방대 도착 늦음", "동네:소방대 도착 매우 늦음")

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


@contextmanager
def open_gzip(path: Path) -> Iterator[TextIO]:
    """쓸 때마다 같은 바이트가 나오는 gzip (만든 시각과 파일 이름을 적지 않는다)."""
    with open(path, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as packed, io.TextIOWrapper(packed, encoding="utf-8", newline="") as text:
        yield text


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


def read_detail(column: str) -> dict[str, str]:
    """조사서번호 → 2021년 이후 건축물 화재의 칸이 더 있는 두 원자료(DETAIL, INFO)의 한 칸."""
    for name in (DETAIL, INFO):
        with gzip.open(dataset(name), "rt", encoding="cp949", newline="") as f:
            reader = csv.reader(f)
            header = next(reader)
            if column in header:
                key, value = header.index("조사서번호"), header.index(column)
                return {line[key].strip(): sys.intern(line[value].strip()) for line in reader}
    raise KeyError(column)


SELF_OUT = {"자체진화": True, "상황종료": False}  # 진압결과: 소방대가 끄기 전에 꺼졌나. 빈칸은 모르는 것이다


def read_self_out() -> dict[str, bool]:
    """조사서번호 → 소방대가 끄기 전에 꺼졌나 (2021년부터). 저절로 꺼졌는지 사람이 껐는지는 구별하지 않는다."""
    return {k: SELF_OUT[v] for k, v in read_detail("진압결과").items() if v in SELF_OUT}


def is_building_fire(row: dict[str, str]) -> bool:
    return cell(row, "FIRE_TYPE_NM") == BUILDING_FIRE_TYPE


BASKET_COLUMNS = (
    "FIRE_TYPE_NM", "FCLT_PLC_LCLSF_NM", "FCLT_PLC_MCLSF_NM", "SPFPTG_NM", "BLDG_STRCTR_NM", "BLDG_SRTRF_NM",
    "GRND_NOFL", "BLDG_GFA", "RCPT_DT", "HR_UNIT_HUM", "HR_UNIT_WSPD_INFO",
)
FIRE_COLUMNS = (
    "WRINV_NO", *BASKET_COLUMNS, "FCLT_PLC_SCLSF_NM", "PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT", "SO_AREA", "IGTN_DMNT_LCLSF_NM", "CMBS_EXPOBJ_LCLSF_NM", "CTPV_NM", "SGG_NM",
    "GRNDS_ARVL_DT", "PRFECT_POTFR_DT",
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


Units = tuple[tuple[int, int], ...]  # 화재가 난 읍면동 구역의 번호와 무게


def read_stock(name: str) -> Iterator[dict[str, str]]:
    path = READ_DIR / "stock" / name
    with gzip.open(path, "rt", encoding="utf-8", newline="") if name.endswith(".gz") else open(path, encoding="utf-8", newline="") as f:
        yield from csv.DictReader(f)


def read_units() -> dict[str, Units]:
    """조사서번호 → 읍면동 구역. 2023년까지는 하나이고, 그 뒤는 출동 기록과 건물로 구한 확률만큼 나눠 적혀 있다 (find_unit.py)."""
    split = lambda text: tuple((int(u), int(n or 1)) for u, _, n in (part.partition(":") for part in text.split()))  # noqa: E731
    shared: dict[str, Units] = {}
    return {r["조사서번호"]: shared.setdefault(r["구역"], split(r["구역"])) for r in read_stock("fire_buildings.csv.gz")}


def read_arrivals() -> dict[int, tuple[float, int]]:
    """읍면동 구역 → (소방대 도착까지 걸린 시간의 평균(분), 그 구간)."""
    return {int(r["구역"]): (float(r["도착(분)"]), int(r["도착 구간"])) for r in read_stock("emd_units.csv")}


def likely_arrival(units: Units, classes: dict[int, tuple[float, int]]) -> str | None:
    """구역마다의 확률을 도착 구간마다 더해 가장 큰 것."""
    weight = [0] * len(ARRIVAL_ITEMS)
    for unit, n in units:
        weight[classes[unit][1]] += n
    return ARRIVAL_ITEMS[weight.index(max(weight))] if any(weight) else None


def load_building_fires(places: bool = True) -> tuple[int, list[dict[str, Any]]]:
    """(전체 화재 수, 건축물 화재 목록). places가 아니면 읍면동을 이은 결과를 읽지 않는다 (link_buildings.py가 그 결과를 만들 때)."""
    total = 0
    fires: list[dict[str, Any]] = []
    shared: dict[Any, Any] = {}  # 같은 장바구니·장소는 한 벌만 둔다
    reach = read_detail("연소확대범위")
    unit_of, classes = (read_units(), read_arrivals()) if places else ({}, {})
    arrival_of: dict[Units, str | None] = {}
    for row in iter_rows(FIRE_COLUMNS):
        total += 1
        if not is_building_fire(row):
            continue
        basket, units = build_basket(row), unit_of.get(cell(row, "WRINV_NO"), ())
        if units not in arrival_of:
            arrival_of[units] = likely_arrival(units, classes)
        if arrival_of[units]:
            basket |= {arrival_of[units]}
        received = parse_dt(row["RCPT_DT"])
        sido = regions.SIDO.get(cell(row, "CTPV_NM"), "")  # 강원도 → 강원특별자치도처럼 지금 이름으로
        dead, hurt = int(to_float(row["DTH_CNT"]) or 0), int(to_float(row["INJPSN_CNT"]) or 0)
        place = (cell(row, "FCLT_PLC_LCLSF_NM"), cell(row, "FCLT_PLC_MCLSF_NM"), cell(row, "FCLT_PLC_SCLSF_NM"))
        amount, year = to_float(row["PRPT_DAM_AMT"]) or 0.0, received.year if received else None
        arrived, done = parse_dt(row["GRNDS_ARVL_DT"]), parse_dt(row["PRFECT_POTFR_DT"])
        fires.append(
            {
                "id": cell(row, "WRINV_NO"),
                "units": units,
                "basket": shared.setdefault(basket, basket),
                "prop": amount,  # 기록된 금액, 천원
                "real": real_amount(amount, year),  # 2025년 가격, 천원
                "cas": dead + hurt,
                "dead": dead,
                "burn": to_float(row["SO_AREA"]) or 0.0,  # 소실면적 ㎡
                "reach": reach.get(cell(row, "WRINV_NO"), ""),  # 연소확대범위. 2020년 화재에는 없다
                "minutes": (done - arrived).total_seconds() / 60 if arrived and done and done >= arrived else None,  # 도착부터 완진까지
                "floors": to_float(row["GRND_NOFL"]),
                "area": to_float(row["BLDG_GFA"]) or None,  # 연면적 ㎡
                "year": year,
                "hour": received.hour if received else None,
                "month": received.month if received else None,
                "place": shared.setdefault(place, place),
                "wall": sys.intern(cell(row, "BLDG_STRCTR_NM")),  # 기록된 이름 그대로. 장바구니에는 WALL_ITEMS에 있는 것만 들어간다
                "sido": sido,
                "sgg": cell(row, "SGG_NM"),
                "cause": known(row, "IGTN_DMNT_LCLSF_NM"),
                "spread": known(row, "CMBS_EXPOBJ_LCLSF_NM"),
            }
        )
    return total, fires


# ───────────── 피해 기준 ─────────────
def real_amount(amount: float, year: int | None) -> float:
    """그해의 금액을 2025년 가격으로 바꾼다."""
    return amount * COST_INDEX[PRICE_YEAR] / COST_INDEX.get(year or PRICE_YEAR, COST_INDEX[PRICE_YEAR])


def top_share_limit(values: Iterable[float], share: float = LARGE_SHARE) -> float:
    """이 값 이상이면 상위 share에 드는 경계."""
    ordered = sorted(values)
    return ordered[int(len(ordered) * (1 - share))]


MINUTE_EDGES = (5, 10, 15, 20, 30, 45, 60, 90, 120, 240)  # 도착부터 완진까지 걸린 시간의 구간


def alike(f: dict[str, Any]) -> tuple[Any, ...]:
    """'같은 화재'로 볼 조건: 용도(대분류), 연면적, 번진 범위, 불을 끄는 데 걸린 시간."""
    return f["place"][0], area_item(f["area"]), f["reach"], None if f["minutes"] is None else bisect_right(MINUTE_EDGES, f["minutes"])


def sido_ratios(fires: Iterable[dict[str, Any]], same: Callable[[dict[str, Any]], Any] = alike) -> dict[str, float]:
    """시도마다 같은 화재의 재산피해를 전국 평균의 몇 배로 적는가.

    용도·연면적·번진 범위·진압 시간이 같은 화재라면 어느 시도에서나 같은 비율로 '큰 피해'가 되어야 한다고 본다 (same).
    그렇게 될 때까지 시도마다의 기준 금액을 고치고(간접 표준화), 그 금액이 전국 평균의 몇 배인지를 돌려준다.
    시도마다 상위 5%를 잘라 내는 방법은 쓰지 않는다. 불이 실제로 더 크게 번지는 시도의 차이까지 지워 버린다 (scripts/check_limits.py).
    """
    cells: dict[Any, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    amounts: dict[str, list[float]] = defaultdict(list)
    for f in fires:
        if f["reach"] and f["sido"]:
            cells[same(f)][f["sido"]].append(f["real"])
            amounts[f["sido"]].append(f["real"])
    if not amounts:
        return {}
    for values in (*amounts.values(), *(v for c in cells.values() for v in c.values())):
        values.sort()
    n = sum(map(len, amounts.values()))
    limit = dict.fromkeys(sorted(amounts), top_share_limit(v for values in amounts.values() for v in values))
    for _ in range(300):
        expected = dict.fromkeys(limit, 0.0)  # 조건이 같은 전국 화재만큼 기준을 넘는다면 시도마다 몇 건인가
        for part in cells.values():
            rate = sum(len(v) - bisect_left(v, limit[s]) for s, v in part.items()) / sum(map(len, part.values()))
            for s, v in part.items():
                expected[s] += rate * len(v)
        whole = LARGE_SHARE * n / sum(expected.values())
        moved = {s: math.sqrt(old * max(1.0, amounts[s][min(len(amounts[s]) - 1, max(0, round(len(amounts[s]) - whole * expected[s])))])) for s, old in limit.items()}
        change = max(abs(math.log(moved[s] / old)) for s, old in limit.items())
        limit = moved
        if change < 0.002:
            break
    usual = math.fsum(len(amounts[s]) * math.log(v) for s, v in limit.items()) / n
    return {s: round(math.exp(math.log(v) - usual), 3) for s, v in limit.items()}


def usual_amount(f: dict[str, Any], limits: dict[str, Any]) -> float:
    """물가와 기록 방식을 맞춘 재산피해: 2025년 가격으로, 전국 평균의 방식으로 적었을 때의 금액 (천원)."""
    return f["real"] / limits["ratio"].get(f["sido"], 1.0)


def damage_limits(fires: list[dict[str, Any]], share: float = LARGE_SHARE) -> dict[str, Any]:
    """피해 기준. 반드시 학습에 쓰는 화재로만 계산한다.

    prop은 맞춘 재산피해의 기준 금액(천원), ratio는 시도마다의 배율이다. 어느 시도의 기록된 금액으로는 prop × ratio가 기준이 된다.
    """
    limits = {"cas": 1, "ratio": sido_ratios(fires)}
    return {"prop": round(top_share_limit((usual_amount(f, limits) for f in fires), share), 1), **limits}


def labels(fires: list[dict[str, Any]], target: str, limits: dict[str, Any]) -> list[Any]:
    """화재마다 피해가 컸는지. 확산은 번진 범위가 적히지 않은 화재에서 None이다. 그런 화재를 빼려면 labelled를 먼저 쓴다."""
    if target == "prop":
        return [usual_amount(f, limits) >= limits["prop"] for f in fires]
    if target == "cas":
        return [f["cas"] >= limits["cas"] for f in fires]
    return [f["reach"] in WIDE if f["reach"] else None for f in fires]


def labelled(fires: list[dict[str, Any]], target: str) -> list[dict[str, Any]]:
    """그 피해가 컸는지 알 수 있는 화재."""
    return [f for f in fires if f["reach"]] if target == "burn" else fires


def is_official_major(f: dict[str, Any]) -> bool:
    """소방청 분류의 '대형화재': 사망 5명 이상, 사상자 10명 이상, 재산피해 50억 원 이상 가운데 하나."""
    return f["dead"] >= 5 or f["cas"] >= 10 or f["prop"] >= 5_000_000


def by_years(fires: list[dict[str, Any]], years: Iterable[int]) -> list[dict[str, Any]]:
    wanted = set(years)
    return [f for f in fires if f["year"] in wanted]
