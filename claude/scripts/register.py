"""건축물대장에서 한 동씩 센 건물 수와, 화재 기록을 대장에 이은 결과를 읽는다. 파일은 link_buildings.py가 만든다.

- 건물 수: data/stock/buildings.csv.gz. 시도·용도·골조·벽·지붕·층수·연면적이 같은 건물이 몇 동인지, 사용승인 연도별로 적혀 있다.
- 대장은 2026년 11월의 것이라 그사이 헐린 건물이 없다. 해마다의 건물 수는 '그해까지 승인된 건물'을 센 뒤
  국토교통부의 연말 통계(시도 × 다섯 용도)에 맞춰 늘린다.
- 화재 가운데 대장의 건물에서 난 몫(registered_share)은 이은 결과로 정한다. 컨테이너와 비닐하우스는 대장에 없고, 작은 창고와 점포도 일부는 없다.
- 공장과 축사의 화재에는 단지 전체의 연면적이 적힐 때가 많다. 적힌 연면적이 건물 하나의 것인 비율도 이은 결과로 정하고,
  나머지는 용도와 층수가 같은 더 작은 건물에 나눠 넣는다. 거꾸로 3층 이상 건물의 200㎡ 미만은 불이 난 세대나 점포의 면적일 때가 많아서
  더 큰 건물에 나눠 넣는다 (sizes).
- 화재 기록의 장소는 불이 난 곳의 쓰임이고 대장의 용도는 건물의 용도라서 다를 때가 많다. 300-500㎡ 공장의 화재라고 적힌 것의
  절반은 대장에 근린생활시설 등으로 적힌 건물이다. 그 비율대로 대장의 용도에 나눠 넣는다 (uses).
"""

from __future__ import annotations

import csv
import gzip
import math
import sys
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import building_codes, fire_data, regions  # noqa: E402
from scripts.fire_data import AREA_EDGES, AREA_ITEMS, TEST_YEARS, TRAIN_YEARS, WALL_ITEMS  # noqa: E402

STOCK_DIR = ROOT_DIR / "data" / "stock"
BUILDINGS_NAME, FIRES_NAME, UNITS_NAME, LINKS_NAME = "buildings.csv.gz", "fire_buildings.csv.gz", "emd_units.csv", "building_links.json"
YEARS = (*TRAIN_YEARS, *TEST_YEARS)
OLD_YEAR = 1995  # 2025년 말에 30년이 된 건물
MIN_FIRES = 30  # 비율을 낼 최소 화재 수
PRIOR_FIRES = 1.0  # 발생률의 배수를 1 쪽으로 당기는 세기(화재 수). 2020-2023년에서 한 해씩 빼 보고 골랐다 (occurrence.compare)

USES = ("주거용", "상업용", "공업용", "교육·사회용", "기타")
FLOOR_FROM = (1, 2, 3, 5, 6, 11, 21)  # 공식 통계의 구간(1, 2-4, 5, 6-10, 11-20, 21층 이상)과 지도의 구간(2층 이하, 3-5, 6층 이상)을 모두 나눌 수 있게
FLOORS = ("1층", "2-4층", "5층", "6-10층", "11-20층", "21층이상")
OFFICIAL_FLOOR = (0, 1, 1, 2, 3, 4, 5)  # FLOOR_FROM의 구간 → FLOORS의 구간
AREA_FROM = (0, *AREA_EDGES)
AREAS = ("100㎡미만", "100-200㎡", "200-300㎡", "300-500㎡", "500-1000㎡", "1000-3000㎡", "3000-10000㎡", "10000㎡이상")

Cell = tuple[int, int, int]  # (용도, 층수, 연면적) 구간 번호


# ───────────── 용도 맞추기 ─────────────
# 화재 기록에서 진료소·약국·목욕장은 의료,복지시설이지만 건축법에서는 근린생활시설이다.
CLINICS = frozenset({"의원", "한의원", "치과병원", "약국", "동물병원", "산후조리원"})
LARGE_USE = {"주거": 0, "생활서비스": 1, "운수자동차시설": 1, "집합시설": 3, "교육시설": 3}
MIDDLE_USE = {"공장시설": 2, "창고시설": 4, "동식물시설": 4, "발전시설": 4, "위생시설": 4, "공공기관": 4, "교정시설": 4, "군사시설": 4, "청소년시설": 3, "건강시설": 1}
NOT_REGISTERED = frozenset({"비닐하우스", "컨테이너(주거용)"})


def use_of_fire(place: Sequence[str]) -> int | None:
    """화재 기록의 장소 (대, 중, 소분류) → 공식 통계의 다섯 용도. 대응하는 용도가 없으면 None."""
    large, middle, small = place
    if small in NOT_REGISTERED:
        return None
    if small in ("납골당", "화장시설"):
        return 3  # 묘지 관련 시설
    if middle in MIDDLE_USE:
        return MIDDLE_USE[middle]
    if large == "판매,업무시설":
        return 1
    if large == "의료,복지시설":
        return 1 if small in CLINICS else 3
    return LARGE_USE.get(large)  # 작업장, 지중시설, 기타 건축물, 문화재는 여기에 없다


REGISTER_USE = {
    **dict.fromkeys(("단독주택", "공동주택"), 0),
    **dict.fromkeys(("제1종근린생활시설", "제2종근린생활시설", "근린생활시설", "판매시설", "판매및영업시설", "운수시설", "업무시설", "숙박시설", "위락시설", "위험물저장및처리시설", "자동차관련시설", "야영장시설"), 1),
    "공장": 2,
    **dict.fromkeys(("문화및집회시설", "종교시설", "의료시설", "교육연구시설", "교육연구및복지시설", "노유자시설", "수련시설", "운동시설", "묘지관련시설", "관광휴게시설", "장례시설"), 3),
    **dict.fromkeys(("창고시설", "동물및식물관련시설", "자원순환관련시설", "교정및군사시설", "방송통신시설", "발전시설", "공공용시설", "가설건축물"), 4),
}
assert set(REGISTER_USE) == set(building_codes.USE_CODES.values())
ONLY_USES = frozenset(use for use, five in REGISTER_USE.items() if list(REGISTER_USE.values()).count(five) == 1)  # 다섯 용도와 세부 용도가 같은 것 (공장)


def use_of_building(use: str | None, code: str | None = None) -> int | None:
    """건축물대장의 용도 → 공식 통계의 다섯 용도."""
    if (code or "").strip().startswith("141"):  # 업무시설 가운데 공공업무시설은 '기타'로 센다
        return 4
    return REGISTER_USE.get(use or "")


def detail_of(use: str | None, code: str | None, text: str | None) -> str:
    """발생률에서 따로 보는 세부 용도: 공공업무시설과, 대장의 세부 용도에 음식점이 적힌 근린생활시설."""
    if (code or "").strip().startswith("141"):
        return "공공업무"
    return "음식점" if (use or "").endswith("근린생활시설") and "음식점" in (text or "") else ""


def five_use(use: str, detail: str) -> int | None:
    return 4 if detail == "공공업무" else REGISTER_USE.get(use)


def floor_class(floors: float | None) -> int | None:
    return None if floors is None or floors < 1 else OFFICIAL_FLOOR[bisect_right(FLOOR_FROM, floors) - 1]


def area_class(area: float | None) -> int | None:
    return None if area is None or area <= 0 else bisect_right(AREA_EDGES, area)


# ───────────── 대장의 한 줄 → 조건 ─────────────
_WORDS = {"강판": "칼라강판"}  # get_register.py가 줄여 적은 낱말


def describe(use: str, use_text: str, wall: str, wall_text: str, roof: str, roof_text: str) -> tuple[str, str, str, str, str]:
    """(용도, 세부, 벽, 지붕, 대장의 구조). 벽과 지붕은 지도와 같은 대응표로 바꾼 화재 통계의 이름이고, 모르면 ''."""
    name = building_codes.use_from_code(use) or ""
    detail = detail_of(name, use, use_text)
    frame = building_codes.structure_from_code(wall) or ""
    wall_item = building_codes.wall_item(frame, wall_text)
    roof_item = building_codes.roof_item(building_codes.ROOF_CODES.get(roof.strip(), ""), _WORDS.get(roof_text, roof_text))
    return name, detail, *((item or ":").split(":", 1)[1] for item in (wall_item, roof_item)), frame


FRAME_GROUPS = {
    "철근콘크리트": ("철근콘크리트구조", "프리케스트콘크리트구조", "콘크리트구조", "기타콘크리트구조", "라멘조"),
    "철골철근콘크리트": ("철골철근콘크리트구조", "철골콘크리트구조", "기타철골철근콘크리트구조", "철골철근콘크리트합성구조"),
    "일반철골": ("일반철골구조", "철골구조"),
    "경량철골": ("경량철골구조",),
    "벽돌·조적": ("벽돌구조", "조적구조", "기타조적구조", "보강콘크리트조", "흙벽돌조"),
    "블록": ("블록구조", "시멘트블럭조"),
    "목구조": ("목구조", "일반목구조", "통나무구조", "트러스목구조", "한옥목구조"),
    "강파이프": ("강파이프구조", "철파이프조"),
}
_FRAME = {name: group for group, names in FRAME_GROUPS.items() for name in names}
UNKNOWN = "모름"
# 사용자가 직접 고른 벽(화재 통계의 이름) → 골조. 철골조는 일반철골인지 경량철골인지 알 수 없어 넣지 않는다
FRAME_OF_WALL = {"철근콘크리트조": "철근콘크리트", "벽돌조": "벽돌·조적", "블록조": "블록", "목조": "목구조"}


def frame_group(frame: str | None) -> str:
    """대장의 구조 이름 → 발생률에서 따로 보는 골조. 대장에 적혀 있지 않으면 '모름'."""
    return _FRAME.get(frame, "기타") if frame else UNKNOWN


def use_name(use: str, detail: str) -> str:
    """발생률의 배수를 찾을 때 쓰는 세부 용도의 이름."""
    return f"{use} ({detail})" if detail else use


OWN_DIMENSIONS = ("세부용도", "다섯용도", "지은때")  # 화재 기록에는 없고 대장에만 있는 항목


def register_items(use: str, use_class: int | None) -> set[str]:
    """대장에만 있는 용도 항목: 세부 용도(use_name)와 공식 통계의 다섯 용도."""
    return ({f"세부용도:{use}"} if use else set()) | ({f"다섯용도:{USES[use_class]}"} if use_class is not None else set())


def era_item(name: str) -> str:
    return f"지은때:{name}"


ERAS = ("모름", "1969년 이전", "1970년대", "1980년대", "1990년대", "2000년대", "2010–2014년", "2015–2019년", "2020년 이후")
_ERA_FROM = (1970, 1980, 1990, 2000, 2010, 2015, 2020)
# buildings.csv.gz에서 동수를 적은 칸: 2019년까지는 연대로, 그 뒤는 해마다
COLUMNS = (*ERAS[:-1], *(str(y) for y in range(YEARS[0], YEARS[-1] + 2)))


def era(year: int | None) -> str:
    return ERAS[0] if not year else ERAS[1 + bisect_right(_ERA_FROM, year)]


def column(year: int) -> int:
    """사용승인 연도 → COLUMNS의 번호."""
    return 0 if not year else 1 + bisect_right(_ERA_FROM, year) + max(0, year - YEARS[0])


def era_number(col: int) -> int:
    """COLUMNS의 번호 → ERAS의 번호."""
    return min(col, len(ERAS) - 1)


def era_of(col: int) -> str:
    return ERAS[era_number(col)]


assert [column(y) for y in (0, 1969, 1970, 2019, 2020, 2026)] == [0, 1, 2, 7, 8, 14] and len(COLUMNS) == 15


# ───────────── 화재 기록 한 건 → 조건 ─────────────
SOLID_WALLS = ("철근콘크리트조", "벽돌조")  # 대장에 없는 채로 있기 어려운 건물. 연면적이 대장과 똑같이 적히는 비율의 기준
TEMPORARY_WALLS = ("비닐하우스 파이프조", "컨테이너조")
SHEDS = ("창고시설", "동식물시설", "기타주택", "발전시설", "위생시설")
GROUPS = ("가설", "그 밖의 건물", "창고·축사 등", "점포·공장 등", "주택")
SHARE_EDGES = (50, 100, 200)  # 이보다 넓거나 3층 이상인 건물은 '가설'이 아니면 모두 대장에 있다고 본다
SHARE_FLOORS = ("1층", "2층")
UNIT_FLOORS = ("3층", "4층 이상")
SURE_CLASS = bisect_right(AREA_EDGES, SHARE_EDGES[-1])  # 이 연면적 구간부터는, 같은 건물을 찾지 못한 까닭이 '대장에 없어서'가 아니라 '연면적이 달라서'다
SIZE_GROUPS = {"공동주택": "공동주택", "단독주택": "단독주택", "공장시설": "공장", "창고시설": "창고시설", "동식물시설": "동물및식물관련시설", "위생시설": "자원순환관련시설"}  # 화재의 장소 → 대장의 용도


def wall_of(f: dict[str, Any]) -> str:
    """화재 기록의 벽. 같은 뜻의 이름은 하나로 (시멘트벽돌조 → 벽돌조)."""
    return WALL_ITEMS.get(f["wall"], f["wall"])


def roof_of(f: dict[str, Any]) -> str:
    return next((i.split(":", 1)[1] for i in f["basket"] if i.startswith("구조(지붕):")), "")


def fire_group(f: dict[str, Any]) -> str:
    if f["wall"] in TEMPORARY_WALLS or f["place"][2] in NOT_REGISTERED:
        return GROUPS[0]
    if use_of_fire(f["place"]) is None:
        return GROUPS[1]
    if f["place"][1] in SHEDS:
        return GROUPS[2]
    return GROUPS[4] if f["place"][0] == "주거" else GROUPS[3]


def size_group(f: dict[str, Any]) -> str:
    """적힌 연면적이 건물 하나의 것인지를 따로 센 묶음의 이름."""
    if f["place"][1] in SIZE_GROUPS:
        return SIZE_GROUPS[f["place"][1]]
    use = use_of_fire(f["place"])
    return GROUPS[1] if use is None else USES[use]


def place_group(f: dict[str, Any]) -> str:
    """건물이 대장에 어떤 용도로 적혀 있을지를 따로 센 묶음의 이름. 대응하는 용도가 없는 장소는 중분류마다 따로 본다."""
    group = size_group(f)
    return f["place"][1] if group == GROUPS[1] else group


def size_group_of_building(use: str, detail: str) -> str:
    five = five_use(use, detail)
    return use if use in SIZE_GROUPS.values() else GROUPS[1] if five is None else USES[five]


class Links:
    """화재 기록을 대장에 이은 결과에서 온 비율과 배수."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.share: dict[tuple[str, str], list[float]] = {(r["group"], r["floors"]): r["share"] for r in spec["registered"]["rows"]}
        self.unit_share: dict[str, list[float]] = {r["floors"]: r["share"] for r in spec["registered"]["units"]}
        sizes = spec["own_size"]
        solid = sizes["reference"]["beyond_chance"]  # 대장에 틀림없이 있는 건물도 면적까지 똑같이 적힌 비율은 이만큼이다
        self.own_size = {g: [1.0 if v is None else min(1.0, max(0.0, v) / solid) for v in values] for g, values in sizes["beyond_chance"].items()}
        self.by_size: dict[str, list[list[float]]] = sizes["fires"]  # 묶음 → 층수 구간 → 연면적 구간마다의 화재 수
        self.building_use: dict[str, list[list[list[float]]]] = spec["building_use"]  # 장소의 묶음 → 층수 구간 → 연면적 구간 → 대장의 다섯 용도마다의 화재 수
        self._uses: dict[tuple, list[tuple[int, float]]] = {}
        looks = spec["looks"]["multipliers"]
        self.use: dict[str, float] = looks.get("use", {})
        self.use_floors: dict[str, list[float]] = looks.get("use_floors", {})
        self.use_area: dict[str, list[float]] = looks.get("use_area", {})
        self.era: dict[str, float] = looks.get("era", {})
        self.frame: dict[str, float] = looks.get("frame", {})
        self.by_column = tuple(self.era.get(era_of(k), 1.0) for k in range(len(COLUMNS)))

    def of_use(self, name: str, floors: int, area: int) -> float:
        """세부 용도의 배수. 층수와 연면적에 따라 조금씩 다르다. 100㎡ 미만 건물에서는 재지 못해 1로 둔다."""
        if name not in self.use or area == 0:
            return 1.0
        return self.use[name] * self.use_floors[name][floors] * self.use_area[name][area]

    def registered_share(self, f: dict[str, Any]) -> float:
        """이 화재가 대장에 있는 건물에서 났을 비율. 같은 종류·층수의 넓은 건물보다 대장에서 얼마나 덜 찾아지는지로 정했다 (link_buildings.py)."""
        group, floors = fire_group(f), max(1, int(f["floors"] or 1))
        if group == GROUPS[0]:
            rows = self.share[group, ""]
        elif floors > len(SHARE_FLOORS):
            return 1.0
        else:
            rows = self.share[group, SHARE_FLOORS[floors - 1]]
        return rows[bisect_right(SHARE_EDGES, f["area"]) if f["area"] else -1]

    def uses(self, f: dict[str, Any], size: int | None = None) -> list[tuple[int, float]]:
        """이 화재가 난 건물의 대장 용도와 비율. size는 건물의 연면적 구간이고, 없으면 화재 기록에 적힌 것이다.

        장소·층수·연면적이 같은 화재를 대장에 이어 본 비율이다. 그런 화재가 적으면 층수, 연면적, 장소의 순서로 덜 맞춰 본다.
        """
        key = (place_group(f), floor_class(f["floors"]), area_class(f["area"]) if size is None else size)
        if key not in self._uses:
            group, floors, area = key
            counts = [0.0] * len(USES)
            for same_group, same_floors, same_area in ((True, True, True), (True, False, True), (True, False, False), (False, False, True), (False, False, False)):
                cells = [
                    cell
                    for name, table in self.building_use.items() if name == group or not same_group
                    for k, row in enumerate(table) if k == floors or not same_floors
                    for a, cell in enumerate(row) if a == area or not same_area
                ]
                counts = [max(0.0, sum(cell[u] for cell in cells)) for u in range(len(USES))]
                if sum(counts) >= MIN_FIRES:
                    break
            self._uses[key] = [(u, n / sum(counts)) for u, n in enumerate(counts) if n]
        return self._uses[key]

    def sizes(self, f: dict[str, Any]) -> list[tuple[int, float]]:
        """불이 난 건물의 연면적 구간과 비율. 층수와 연면적이 적힌 화재에만 쓴다."""
        a, floors, group = area_class(f["area"]), floor_class(f["floors"]), size_group(f)
        assert a is not None and floors is not None
        if fire_group(f) == GROUPS[0]:
            return [(a, 1.0)]
        if f["floors"] > len(SHARE_FLOORS) and a < SURE_CLASS:  # 불이 난 세대나 점포의 면적을 적은 몫은 더 큰 건물에
            own, others = self.unit_share[UNIT_FLOORS[f["floors"] > 3]][a], range(a + 1, len(AREAS))
        else:  # 단지 전체의 연면적을 적은 몫은 더 작은 건물에
            own, others = self.own_size[group][a], range(a + 1)
        rest = {k: self.by_size[group][floors][k] for k in others}
        if own == 1.0 or not sum(rest.values()):
            return [(a, 1.0)]
        return [(k, p) for k in sorted({a, *rest}) for p in ((1 - own) * rest.get(k, 0.0) / sum(rest.values()) + own * (k == a),) if p]


@lru_cache(maxsize=1)
def load_links() -> Links:
    return Links(fire_data.load_json(LINKS_NAME))


# ───────────── 건물 수 ─────────────
class Row:
    """조건이 같은 건물들. n[k]는 COLUMNS의 k번째 시기에 승인된 동수다."""

    __slots__ = ("sido", "use", "detail", "frame", "wall", "roof", "floors", "area", "arrival", "n", "cell")

    def __init__(self, line: list[str]) -> None:
        self.sido, self.use, self.detail, self.frame, self.wall, self.roof = line[:6]
        self.floors = bisect_right(FLOOR_FROM, int(line[6])) - 1 if line[6] else None
        self.area = bisect_right(AREA_FROM, int(line[7])) - 1 if line[7] else None
        self.arrival = int(line[8])  # 동네의 소방대 도착 시간의 구간 (fire_data.ARRIVAL_ITEMS)
        self.n = tuple(int(v or 0) for v in line[9:])
        self.cell: tuple[int | None, ...] = (five_use(self.use, self.detail), None if self.floors is None else OFFICIAL_FLOOR[self.floors], self.area)

    def basket(self, ledger: bool = True) -> frozenset[str]:
        """지도에서 이 건물을 눌렀을 때와 같은 항목. ledger가 거짓이면 대장이 붙지 않은 건물처럼 지붕과 음식점인지를 모르는 것으로 둔다."""
        items = {*building_codes.use_items(self.use, self.detail if ledger and self.detail == "음식점" else None), fire_data.ARRIVAL_ITEMS[self.arrival]}
        if self.wall:
            items.add(f"구조(기둥벽):{self.wall}")
        if ledger and self.roof:
            items.add(f"구조(지붕):{self.roof}")
        if self.floors is not None:
            items.add(fire_data.scale_item(FLOOR_FROM[self.floors]))
        if self.area is not None:
            items.add(AREA_ITEMS[self.area])
        return frozenset(i for i in items if i)

    def full_basket(self, ledger: bool = True) -> frozenset[str]:
        """대장으로 배운 피해율 모형(annual.py)이 쓰는 항목. 대장에서 빈칸인 속성은 빈 채로 둔다."""
        return self.basket(ledger) | register_items(use_name(self.use, self.known_detail(ledger)), self.cell[0])

    def known_detail(self, ledger: bool = True) -> str:
        return self.detail if ledger or self.detail != "음식점" else ""


@lru_cache(maxsize=1)
def load_rows() -> tuple[Row, ...]:
    with gzip.open(STOCK_DIR / BUILDINGS_NAME, "rt", encoding="utf-8", newline="") as f:
        lines = csv.reader(f)
        next(lines)
        return tuple(Row(line) for line in lines)


def read_official(name: str) -> dict[tuple[int, str], list[int]]:
    """국토교통부 건축물통계. (연도, 시도) → 구간별 연말 건물 수. 시도 '합계'는 전국이다."""
    out = {}
    with open(STOCK_DIR / f"{name}.csv", encoding="utf-8", newline="") as f:
        for row in csv.reader(f):
            if row[0] == "연도":
                continue
            total, *counts = map(int, row[2:])
            if sum(counts) != total:
                raise ValueError(f"{name}.csv {row[0]} {row[1]}: 구간의 합이 전체와 다릅니다.")
            if name == "floors":  # 21-30층과 31층 이상을 합치고, 층수 기록이 없는 0.25%는 비율대로 나눈다
                known, blank = [*counts[:5], counts[5] + counts[6]], counts[7]
                counts = [c * (1 + blank / sum(known)) for c in known]  # type: ignore[assignment]
            out[(int(row[0]), "합계" if row[1] == "합계" else regions.SIDO[row[1]])] = counts
    return out


@lru_cache(maxsize=1)
def growth() -> dict[tuple[str, int], tuple[float, ...]]:
    """(시도, 용도) → 연말마다 공식 동수 ÷ 대장에 남아 있는 주건축물 수. 그사이 헐린 건물만큼 1보다 크다."""
    mine, official = fire_data.load_json(LINKS_NAME)["main_buildings"]["sido"], read_official("use")
    return {(sido, u): tuple(official[(y, sido)][u] / n for y, n in zip(range(YEARS[0] - 1, YEARS[-1] + 1), counts[use])) for sido, counts in mine.items() for u, use in enumerate(USES)}


@lru_cache(maxsize=16)
def exposure(years: tuple[int, ...]) -> dict[tuple[str, int | None], tuple[float, ...]]:
    """(시도, 다섯 용도) → COLUMNS의 시기마다, 거기서 승인된 건물 한 동이 기간 동안 몇 건물·년인가.

    한 해의 건물 수는 그 전해 말과 그해 말의 평균으로 본다. 연말마다 growth를 곱해 그사이 헐린 건물을 채운다.
    """
    approved = [YEARS[0] - 1] * (len(ERAS) - 1) + list(range(YEARS[0], YEARS[-1] + 2))  # 시기마다의 마지막 해
    out = {}
    for key, scale in [*growth().items(), *(((sido, None), (1.0,) * (len(YEARS) + 1)) for sido in {s for s, _ in growth()})]:
        out[key] = tuple(sum((scale[k] * (built < y) + scale[k + 1] * (built <= y)) / 2 for y in years for k in (y - YEARS[0],)) for built in approved)
    return out


@lru_cache(maxsize=1)
def use_table() -> dict[str, list[list[float]]]:
    """세부 용도 → 층수 구간 → 연면적 구간의 배수. 용도·층수·연면적이 같은 전국 건물의 평균이 1이다. 맨 끝 칸은 그 속성을 모를 때의 값이다."""
    links, homes = load_links(), defaultdict(lambda: defaultdict(float))
    for row in load_rows():
        if None not in row.cell:
            homes[row.cell][use_name(row.use, row.detail)] += sum(row.n)
    out = {}
    for name in links.use:
        five = 4 if name.endswith("(공공업무)") else REGISTER_USE[name.split(" (")[0]]
        plain, count = ([[0.0] * (len(AREAS) + 1) for _ in range(len(FLOORS) + 1)] for _ in range(2))
        table = [[1.0] * (len(AREAS) + 1) for _ in range(len(FLOORS) + 1)]
        for f in range(len(FLOORS)):
            for a in range(len(AREAS)):
                alike = homes[(five, f, a)]
                if alike:
                    table[f][a] = links.of_use(name, f, a) * sum(alike.values()) / sum(n * links.of_use(other, f, a) for other, n in alike.items())
                n = alike.get(name, 0.0)
                for i, j in ((f, a), (f, -1), (-1, a), (-1, -1)):
                    plain[i][j] += n * table[f][a]
                    count[i][j] += n
        for i, j in (*((f, -1) for f in range(len(FLOORS))), *((-1, a) for a in range(len(AREAS))), (-1, -1)):
            if count[i][j]:
                table[i][j] = plain[i][j] / count[i][j]
        out[name] = [[round(v, 3) for v in line] for line in table]
    return out


@lru_cache(maxsize=16)
def cells(years: tuple[int, ...]) -> dict[str, dict[Cell, tuple[float, float]]]:
    """시도 → (용도, 층수, 연면적) → (건물·년, 세부 용도·연대·골조의 배수를 곱한 건물·년). 그 기간에 건물이 있던 칸만 넣는다.

    셋 가운데 하나라도 대장에 없는 건물(2%)은 셋을 다 아는 건물의 비율대로 나눠 넣는다.
    """
    known: dict[str, dict[Cell, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    total: dict[tuple[str, int | None], float] = defaultdict(float)
    each, looks, uses = exposure(years), load_links(), use_table()
    for row in load_rows():
        weights = each[(row.sido, row.cell[0])]
        n = sum(v * w for v, w in zip(row.n, weights))
        total[(row.sido, row.cell[0])] += n
        if None not in row.cell:
            part, table = known[row.sido][row.cell], uses.get(use_name(row.use, row.detail))  # type: ignore[index]
            part[0] += n
            part[1] += (table[row.cell[1]][row.cell[2]] if table else 1.0) * looks.frame.get(row.frame, 1.0) * sum(v * w * m for v, w, m in zip(row.n, weights, looks.by_column))  # type: ignore[index]
    out: dict[str, dict[Cell, tuple[float, float]]] = {}
    for sido, table in known.items():
        have: dict[int, float] = defaultdict(float)
        for cell, (n, _) in table.items():
            have[cell[0]] += n
        blank = 1 + total[(sido, None)] / sum(total[(sido, u)] for u in range(len(USES)))
        out[sido] = {cell: (n * k, m * k) for cell, (n, m) in table.items() if n for k in (total[(sido, cell[0])] / have[cell[0]] * blank,)}
    return out


Spot = tuple[int, int, int]  # (건물 조건의 줄 번호, 사용승인 시기의 번호, 무게)


@lru_cache(maxsize=1)
def load_fire_links() -> dict[str, tuple[Spot, ...]]:
    """조사서번호 → 불이 난 건물의 조건. 값이 같은 건물이 여럿이면 여러 줄이다."""
    return {r["조사서번호"]: tuple(tuple(map(int, x.split(":"))) for x in r["건물"].split()) for r in fire_data.read_stock(FIRES_NAME)}  # type: ignore[misc]


@lru_cache(maxsize=1)
def one_home() -> frozenset[str]:
    """값이 같은 건물이 하나뿐이라, 난 건물이 어느 것인지 가려진 화재의 조사서번호. 나머지 이어진 화재는 '이 가운데 하나'까지만 안다."""
    return frozenset(r["조사서번호"] for r in fire_data.read_stock(FIRES_NAME) if r["후보"] == "1")


MIN_LINKED = 10  # 이어진 화재가 이보다 적은 묶음은 조건 하나를 빼고 다시 묶는다


def stand_in(fires: Sequence[dict[str, Any]]) -> list[float]:
    """대장의 건물에 이어진 화재가 이어지지 않은 화재의 몫까지 대신하는 무게.

    작은 단독주택은 잘 이어지고, 연면적에 단지 전체의 값이 적힌 공장·축사의 화재는 이어지지 않는다. 그대로 쓰면 작은 주택 쪽으로 치우친다.
    그래서 화재 전체를 연면적(sizes)·용도·층수로 나눠, 묶음마다 이어진 화재의 무게를 더하면 그 묶음의 화재 수가 되게 한다.
    이어진 화재가 적은 묶음은 층수, 세부 용도, 용도의 순서로 덜 나눠 다시 묶는다. 대장에 없는 건물(컨테이너, 비닐하우스 등)에서 난 몫은 뺀다.
    """
    links, found = load_links(), load_fire_links()
    want: dict[tuple, float] = defaultdict(float)
    have: dict[tuple, list[int]] = defaultdict(list)
    share = []
    for i, f in enumerate(fires):
        share.append(links.registered_share(f))
        known = area_class(f["area"]) is not None and floor_class(f["floors"]) is not None
        rest = (use_of_fire(f["place"]), size_group(f), floor_class(f["floors"]))
        for a, p in links.sizes(f) if known else [(area_class(f["area"]), 1.0)]:
            want[(a, *rest)] += share[i] * p
        if found.get(f["id"]):
            have[(area_class(f["area"]), *rest)].append(i)
    out = [0.0] * len(fires)
    for depth in (4, 3, 2, 1, 0):
        groups: dict[tuple, list[tuple]] = defaultdict(list)
        for key in {**want, **have}:
            groups[key[:depth]].append(key)
        for keys in groups.values():
            members = [i for key in keys for i in have.get(key, ())]
            if depth and len(members) < MIN_LINKED or not members:
                continue
            scale = sum(want.get(key, 0.0) for key in keys) / sum(share[i] for i in members)
            for i in members:
                out[i] = share[i] * scale
            for key in keys:
                want.pop(key, None)
                have.pop(key, None)
    left = sum(want.values()) / (sum(out) or 1.0)  # 대신할 화재가 없는 몫(연면적이 적히지 않은 화재 등)은 모두가 조금씩 나눠 맡는다
    return [w * (1 + left) for w in out]


def spots(fires: Sequence[dict[str, Any]], alike: bool = True) -> list[tuple[dict[str, Any], int, int, float]]:
    """화재를 대장의 건물에 놓는다: (화재, 건물 조건의 줄 번호, 사용승인 시기의 번호, 무게).

    시군구·층수·연면적·건축면적이 모두 같은 건물에 놓는다. 그런 건물이 여럿이면 화재 기록의 장소·구조와 맞는 정도로 나눈다 (link_buildings.py).
    alike가 아니면 이어지지 않은 화재의 몫을 대신하지 않고, 이어진 화재만 하나씩 센다.
    """
    found, out = load_fire_links(), []
    for f, weight in zip(fires, stand_in(fires) if alike else [float(bool(found.get(f["id"]))) for f in fires]):
        if weight:
            places = found[f["id"]]
            total = sum(n for _, _, n in places)
            out += [(f, i, col, weight * n / total) for i, col, n in places]
    return out


def balance(homes: Sequence[float], fires: Sequence[float], groups: Sequence[Sequence[Any]], centered: Sequence[int] = (), prior: float = PRIOR_FIRES, tol: float = 1e-6, rounds: int = 2_000) -> tuple[float, list[dict[Any, float]]]:
    """발생률 = 평균 × 배수들의 곱. (평균, 배수마다의 표)를 돌려준다.

    homes[i]와 fires[i]는 칸마다의 건물·년과 화재 수, groups[d][i]는 d번째 배수에서 i번 칸이 속한 묶음이다. 묶음의 배수는
    (실제 화재 + prior) ÷ (그 배수를 뺀 예상 화재 + prior)이고, 배수를 번갈아 고쳐 더 움직이지 않을 때까지 되풀이한다. 배수마다 평균 1인
    감마 분포를 사전분포로 둔 포아송 모형의 답이다. 화재가 많은 묶음은 자료를 그대로 따르고, 적은 묶음은 나머지 배수로 정해진 값에 가깝다.
    이름이 None으로 끝나는 묶음의 배수는 1로 둔다. centered에 든 배수는 묶음 이름의 앞부분이 같은 것끼리 평균이 1이 되게 한다.
    """
    mean = sum(fires) / sum(homes)
    index = [{name: k for k, name in enumerate(dict.fromkeys(names))} for names in groups]
    places = [[at[name] for name in names] for at, names in zip(index, groups)]
    actual = []
    for at, where in zip(index, places):
        n = [0.0] * len(at)
        for k, y in zip(where, fires):
            n[k] += y
        actual.append(n)
    free = [[not (isinstance(name, tuple) and name[-1] is None) for name in at] for at in index]
    sets: list[dict[Any, list[int]]] = [defaultdict(list) for _ in groups]
    for d in centered:
        for name, k in index[d].items():
            if free[d][k]:
                sets[d][name[:-1]].append(k)
    factors = [[1.0] * len(at) for at in index]
    expected = [n * mean for n in homes]
    for _ in range(rounds):
        moved = 0.0
        for d, where in enumerate(places):
            n = [0.0] * len(index[d])
            for k, e in zip(where, expected):
                n[k] += e
            plain = [e / f for e, f in zip(n, factors[d])]  # 이 배수를 뺀 예상 화재 수
            new = [(a + prior) / (e + prior) if ok else 1.0 for a, e, ok in zip(actual[d], plain, free[d])]
            for members in sets[d].values():  # 배수의 평균이 1이 되게
                level = sum(plain[k] * new[k] for k in members) / sum(plain[k] for k in members)
                for k in members:
                    new[k] /= level
            step = [v / f for v, f in zip(new, factors[d])]
            factors[d] = new
            expected = [e * step[k] for k, e in zip(where, expected)]
            moved = max(moved, max(abs(x - 1) for x in step))
        if moved < tol:
            break
    return mean, [{name: factors[d][k] for name, k in at.items()} for d, at in enumerate(index)]


def poisson_interval(n: float) -> tuple[float, float]:
    """사건 수의 95% 구간 (Byar 근사)."""
    low = n * (1 - 1 / (9 * n) - 1.96 / (3 * math.sqrt(n))) ** 3 if n else 0.0
    m = n + 1
    return low, m * (1 - 1 / (9 * m) + 1.96 / (3 * math.sqrt(m))) ** 3
