"""건축물대장 코드 → 소방청 화재 통계의 항목 대응표.

원칙: 두 자료의 분류가 실제로 같은 뜻일 때만 잇는다. 대응이 없거나 자료가 비어 있으면 '모름'으로 두고 추측하지 않는다.

근거
- 구조·지붕 코드: 국토교통부 건축HUB '건축물대장(표제부)' 용어 설명
  https://www.hub.go.kr/portal/opn/tyb/idx-bdrg-ttlldr.do
- 주용도 코드: 앞 두 자리가 건축법 시행령 별표 1의 호 번호와 같다 (08 = 운수시설, 10 = 교육연구시설 …)
"""

from __future__ import annotations

import re

from scripts.fire_data import NEIGHBORHOOD_ITEM, ROOF_ITEMS, WALL_ITEMS

USE_CODES: dict[str, str] = {
    "01": "단독주택",
    "02": "공동주택",
    "03": "제1종근린생활시설",
    "04": "제2종근린생활시설",
    "05": "문화및집회시설",
    "06": "종교시설",
    "07": "판매시설",
    "08": "운수시설",
    "09": "의료시설",
    "10": "교육연구시설",
    "11": "노유자시설",
    "12": "수련시설",
    "13": "운동시설",
    "14": "업무시설",
    "15": "숙박시설",
    "16": "위락시설",
    "17": "공장",
    "18": "창고시설",
    "19": "위험물저장및처리시설",
    "20": "자동차관련시설",
    "21": "동물및식물관련시설",
    "22": "자원순환관련시설",
    "23": "교정및군사시설",
    "24": "방송통신시설",
    "25": "발전시설",
    "26": "묘지관련시설",
    "27": "관광휴게시설",
    "28": "장례시설",
    "29": "야영장시설",
    "Z3": "근린생활시설",
}

# 용도 이름 → 화재 통계 항목. 여기 없는 용도(위험물·방송통신·묘지·관광휴게·야영장)는 화재 통계에 같은 뜻의 분류가 없다.
USE_ITEMS: dict[str, tuple[str, ...]] = {
    "단독주택": ("장소대:주거", "장소중:단독주택"),
    "공동주택": ("장소대:주거", "장소중:공동주택"),
    "제1종근린생활시설": (NEIGHBORHOOD_ITEM,),
    "제2종근린생활시설": (NEIGHBORHOOD_ITEM,),
    "근린생활시설": (NEIGHBORHOOD_ITEM,),
    "문화및집회시설": ("장소대:집합시설", "장소중:문화집회시설"),
    "종교시설": ("장소대:집합시설", "장소중:종교시설"),
    "판매시설": ("장소대:판매,업무시설", "장소중:판매시설"),
    "운수시설": ("장소대:운수자동차시설", "장소중:운수시설"),
    "의료시설": ("장소대:의료,복지시설", "장소중:의료시설"),
    "교육연구시설": ("장소대:교육시설",),
    "노유자시설": ("장소대:의료,복지시설", "장소중:노유자시설"),
    "수련시설": ("장소대:판매,업무시설", "장소중:수련시설"),
    "운동시설": ("장소대:집합시설", "장소중:운동시설"),
    "업무시설": ("장소대:판매,업무시설", "장소중:일반업무"),
    "숙박시설": ("장소대:판매,업무시설", "장소중:숙박시설"),
    "위락시설": ("장소대:생활서비스", "장소중:위락시설"),
    "공장": ("장소대:산업시설", "장소중:공장시설"),
    "창고시설": ("장소대:산업시설", "장소중:창고시설"),
    "자동차관련시설": ("장소대:운수자동차시설", "장소중:자동차시설"),
    "동물및식물관련시설": ("장소대:산업시설", "장소중:동식물시설"),
    "자원순환관련시설": ("장소대:산업시설", "장소중:위생시설"),
    "교정및군사시설": ("장소대:판매,업무시설", "장소중:교정군사시설"),
    "발전시설": ("장소대:산업시설", "장소중:발전시설"),
    "장례시설": ("장소대:의료,복지시설",),
}
RESTAURANT_ITEMS = ("장소대:생활서비스", "장소중:음식점")

# 대장에 옛 이름·다른 표기로 적힌 용도
USE_ALIASES: dict[str, str] = {
    "동식물관련시설": "동물및식물관련시설",
    "분뇨쓰레기처리시설": "자원순환관련시설",
    "분뇨및쓰레기처리시설": "자원순환관련시설",
    "교육연구및복지시설": "",  # 학교와 복지시설이 섞인 옛 분류라 하나로 정할 수 없다
    "판매및영업시설": "",  # 상점과 터미널이 섞인 옛 분류
}

STRUCTURE_CODES: dict[str, str] = {
    "10": "조적구조",
    "11": "벽돌구조",
    "12": "블록구조",
    "13": "석구조",
    "19": "기타조적구조",
    "20": "콘크리트구조",
    "21": "철근콘크리트구조",
    "22": "프리케스트콘크리트구조",
    "29": "기타콘크리트구조",
    "30": "철골구조",
    "31": "일반철골구조",
    "32": "경량철골구조",
    "33": "강파이프구조",
    "39": "기타강구조",
    "40": "철골철근콘크리트구조",
    "41": "철골콘크리트구조",
    "42": "철골철근콘크리트구조",
    "49": "기타철골철근콘크리트구조",
    "50": "목구조",
    "51": "일반목구조",
    "52": "통나무구조",
    "99": "기타구조",
}
# 구조 이름 → 화재 통계의 기둥벽 분류. 없는 것(조적·콘크리트 일반, 강파이프 등)은 대응하는 분류가 하나로 정해지지 않는다.
STRUCTURE_WALL: dict[str, str] = {
    "벽돌구조": "벽돌조",
    "블록구조": "블록조",
    "석구조": "석조",
    "철근콘크리트구조": "철근콘크리트조",
    "프리케스트콘크리트구조": "철근콘크리트조",
    "철골구조": "철골조",
    "일반철골구조": "철골조",
    "경량철골구조": "철골조",
    "철골철근콘크리트구조": "철골철근콘크리트조",
    "기타철골철근콘크리트구조": "철골철근콘크리트조",
    "목구조": "목조",
    "일반목구조": "목조",
    "통나무구조": "목조",
}
ROOF_CODE_NAMES: dict[str, str] = {"철근콘크리트": "슬라브가", "기와": "기와", "슬레이트": "스레트가"}

WALL_CLASSES, ROOF_CLASSES = frozenset(WALL_ITEMS.values()), frozenset(ROOF_ITEMS.values())

assert set(STRUCTURE_WALL.values()) <= WALL_CLASSES
assert set(ROOF_CODE_NAMES.values()) <= ROOF_CLASSES


def _hangul(s: str | None) -> str:
    return re.sub(r"[^가-힣0-9]", "", s or "")


def use_from_code(code: str | None) -> str | None:
    """'08000' → '운수시설'."""
    c = (code or "").strip()
    return USE_CODES.get(c[:2]) if len(c) >= 2 else None


def use_from_name(name: str | None) -> str | None:
    """대장에 적힌 용도 이름을 표준 이름으로. 표에 없으면 적힌 그대로 돌려준다(화면 표시용)."""
    n = _hangul(name)
    if not n:
        return None
    if n in USE_ALIASES:
        return USE_ALIASES[n] or (name or "").strip()
    return n


def use_items(use: str | None, detail: str | None = None) -> tuple[str, ...]:
    """용도 → 항목. 근린생활시설인데 대장의 세부 용도가 음식점뿐이면 음식점 항목을 함께 쓴다."""
    items = USE_ITEMS.get(use or "", ())
    if items == (NEIGHBORHOOD_ITEM,) and _only_restaurants(detail):
        return items + RESTAURANT_ITEMS
    return items


def _only_restaurants(detail: str | None) -> bool:
    inner = re.sub(r"(제?\s*[12]종\s*)?근린생활시설", " ", detail or "")
    parts = [p for p in re.split(r"[\s,./·()\[\]및]+", inner) if p]
    return bool(parts) and all(p.endswith("음식점") for p in parts)


def _wall_from_text(text: str | None) -> str | None:
    """코드가 '기타구조'이거나 비었을 때만 쓰는, 대장의 구조 설명 글."""
    t = _hangul(text)
    if not t:
        return None
    for keys, wall in (
        (("철골철근콘크리트",), "철골철근콘크리트조"),
        (("철근콘크리트",), "철근콘크리트조"),
        (("철골",), "철골조"),
        (("샌드위치", "판넬", "패널"), "샌드위치패널조"),
        (("컨테이너",), "컨테이너조"),
        (("블록", "블럭"), "블록조"),
        (("벽돌", "연와"), "벽돌조"),
        (("목구조", "목조", "통나무"), "목조"),
        (("석조",), "석조"),
    ):
        if any(k in t for k in keys):
            return wall
    return None


def structure_from_code(code: str | None) -> str | None:
    return STRUCTURE_CODES.get((code or "").strip())


def wall_item(structure: str | None, detail: str | None = None) -> str | None:
    """구조 이름(+ 설명 글) → '구조(기둥벽):…' 항목. 정해지지 않으면 None."""
    name = _hangul(structure)
    wall = name if name in WALL_CLASSES else STRUCTURE_WALL.get(name)
    if wall is None and name in ("", "기타구조"):
        wall = _wall_from_text(detail)
    return f"구조(기둥벽):{wall}" if wall else None


def roof_item(roof_name: str | None, detail: str | None = None) -> str | None:
    """지붕 이름(+ 설명 글) → '구조(지붕):…' 항목. 구조를 보고 지붕을 짐작하지 않는다."""
    roof = _hangul(roof_name) if _hangul(roof_name) in ROOF_CLASSES else ROOF_CODE_NAMES.get(_hangul(roof_name))
    if roof is None and _hangul(roof_name) in ("", "기타지붕"):
        t = _hangul(detail)
        for keys, value in (
            (("샌드위치", "판넬", "패널"), "샌드위치패널"),
            (("칼라강판", "컬러강판", "칼라철판", "컬러철판", "칼라시트", "컬러시트"), "칼라피복철판"),
            (("슬레이트", "스레트", "스레이트"), "스레트가"),
            (("기와",), "기와"),
            (("슬라브", "슬래브", "스라브", "철근콘크리트"), "슬라브가"),
            (("컨테이너",), "컨테이너"),
        ):
            if any(k in t for k in keys):
                roof = value
                break
    return f"구조(지붕):{roof}" if roof else None
