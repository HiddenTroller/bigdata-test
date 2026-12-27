"""공식 기준 가운데 건물 단위로 확인할 수 있는 요건을 대조한다.

점수가 아니다. '해당 / 해당 없음 / 확인 불가'만 말하며, 공식 안전등급을 흉내 내지 않는다.
층수·면적·용도만으로 판단하므로 실제 지정·선임·설치 여부는 관할 소방서와 건축물대장에서 확인해야 한다.
근거와 대응표 전체는 docs/가중치_근거.md에 있다.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date

from scripts.fire_data import NEIGHBORHOOD_ITEM

YES, NO, UNKNOWN = "해당", "해당 없음", "확인 불가"

HOUSE, FLATS = "장소중:단독주택", "장소중:공동주택"
SALES, TRANSPORT, STORAGE, FACTORY = "장소중:판매시설", "장소중:운수시설", "장소중:창고시설", "장소중:공장시설"
CARE, WELFARE, LODGING, YOUTH, SCHOOL = "장소중:의료시설", "장소중:노유자시설", "장소중:숙박시설", "장소중:수련시설", "장소대:교육시설"
WOOD = "구조(기둥벽):목조"
REINFORCE_USES = frozenset({NEIGHBORHOOD_ITEM, CARE, SCHOOL, WELFARE, YOUTH, LODGING})


def _at_least(value: float | None, limit: float) -> str:
    return UNKNOWN if value is None else YES if value >= limit else NO


def _any(*states: str) -> str:
    return YES if YES in states else UNKNOWN if UNKNOWN in states else NO


def _use_known(items: Collection[str]) -> bool:
    return any(i.startswith(("장소", "건물용도")) for i in items)


def _whatever_the_use(floors: float | None, area: float | None, least_floors: float, least_area: float) -> tuple[str, str]:
    """용도를 모를 때. 기준이 용도마다 다르고 단독주택은 아예 빠지므로, 가장 낮은 기준에도 못 미칠 때만 '해당 없음'이라고 할 수 있다."""
    if _any(_at_least(floors, least_floors), _at_least(area, least_area)) == NO:
        return NO, "어느 용도라도 기준에 못 미침"
    return UNKNOWN, "용도에 따라 달라서 용도를 확인해야 함"


def management_class(items: Collection[str], floors: float | None, area: float | None) -> tuple[str, str]:
    """소방안전관리대상물 특급·1급 규모인가."""
    if not _use_known(items):
        return _whatever_the_use(floors, area, 11, 15_000)
    if HOUSE in items:
        return NO, "단독주택은 특정소방대상물이 아님"
    if FLATS in items:
        top, first = _at_least(floors, 50), _at_least(floors, 30)
    else:
        top = _any(_at_least(floors, 30), _at_least(area, 100_000))
        first = _any(_at_least(floors, 11), _at_least(area, 15_000))
    if top == YES:
        return YES, "특급 규모"
    if first == YES:
        return YES, "1급 규모" if top == NO else "1급 이상 규모"
    if first == UNKNOWN:
        return UNKNOWN, "층수나 연면적을 모름"
    return NO, "특급·1급 규모에 못 미침"


def sprinkler_size(items: Collection[str], floors: float | None, area: float | None) -> tuple[str, str]:
    """현행 기준에서 층수·면적만으로 스프링클러 설치 대상이 되는 규모인가."""
    if not _use_known(items):
        return _whatever_the_use(floors, area, 6, 600)
    if HOUSE in items:
        return NO, "단독주택은 특정소방대상물이 아님"
    tall = _at_least(floors, 6)
    if tall == YES:
        return YES, "지상 6층 이상"
    wide = NO
    if {SALES, TRANSPORT, STORAGE} & set(items):
        wide = _at_least(area, 5_000)
    elif {CARE, WELFARE, LODGING} & set(items):
        wide = _at_least(area, 600)
    if wide == YES:
        return YES, "용도별 면적 기준 이상"
    state = _any(tall, wide)
    return state, "층수나 연면적을 모름" if state == UNKNOWN else "층수·면적 기준에 못 미침 (수용인원·무창층 기준은 확인 불가)"


def district_type(items: Collection[str]) -> tuple[str, str]:
    """화재예방강화지구 지정 요건에 나오는 건물 유형인가 (구역으로 지정됐다는 뜻이 아님)."""
    found = [name for item, name in ((FACTORY, "공장"), (STORAGE, "창고"), (SALES, "판매시설(시장 여부는 확인 불가)"), (WOOD, "목조")) if item in items]
    if found:
        return YES, "·".join(found)
    known = {i.split(":", 1)[0] for i in items}
    use_settled = known & {"장소중", "건물용도"} or any(i.startswith("장소대:") and i not in ("장소대:산업시설", "장소대:판매,업무시설") for i in items)
    if use_settled and "구조(기둥벽)" in known:
        return NO, "공장·창고·판매시설·목조가 아님"
    return UNKNOWN, "용도나 구조를 모름"


def reinforcement(items: Collection[str], floors: float | None) -> tuple[str, str]:
    """화재안전성능보강 대상의 층수·용도 요건을 만족하나 (외장재·스프링클러 요건은 확인 불가)."""
    if not any(i.startswith(("장소", "건물용도")) for i in items):
        return UNKNOWN, "용도를 모름"
    if not REINFORCE_USES & set(items):
        return NO, "대상 용도가 아님"
    state = _at_least(floors, 3)
    return state, {YES: "대상 용도이고 3층 이상", NO: "대상 용도지만 3층 미만", UNKNOWN: "층수를 모름"}[state]


def aged(built_year: int | None) -> tuple[str, str]:
    if not built_year:
        return UNKNOWN, "사용승인일을 모름"
    years = date.today().year - built_year
    return (YES if years >= 30 else NO), f"사용승인 후 {years}년"


CRITERIA = (
    ("소방안전관리대상물 특급·1급 규모", "화재예방법 시행령 별표 4"),
    ("스프링클러 설치 대상 규모", "소방시설법 시행령 별표 4"),
    ("화재예방강화지구 요건의 건물 유형", "화재예방법 제18조"),
    ("화재안전성능보강의 층수·용도 요건", "건축물관리법 제27조"),
    ("사용승인 후 30년", "건축물관리법 제15조의 노후 건축물 연수"),
)


def check(items: Collection[str], floors: float | None, area: float | None, built_year: int | None = None) -> list[dict[str, str]]:
    results = (management_class(items, floors, area), sprinkler_size(items, floors, area), district_type(items), reinforcement(items, floors), aged(built_year))
    return [{"name": n, "basis": b, "state": s, "reason": r} for (n, b), (s, r) in zip(CRITERIA, results)]


def count_met(items: Collection[str], floors: float | None, area: float | None) -> int:
    """화재 기록에서 셀 수 있는 앞의 네 요건 가운데 해당하는 수. 비교 분석에만 쓴다."""
    return sum(r["state"] == YES for r in check(items, floors, area)[:4])
