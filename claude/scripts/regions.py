"""주소와 화재 기록의 시도·시군구 이름 맞추기.

화재 기록은 2020-2025년에 적힌 이름이고 지도 주소는 지금 이름이라, 그사이 바뀐 행정구역을 이어 준다.
"""

from __future__ import annotations

Region = tuple[str, str]  # (시도, 시군구). 세종은 시군구가 ''

_SIDO_NAMES: dict[str, tuple[str, ...]] = {
    "서울특별시": ("서울시", "서울"),
    "부산광역시": ("부산시", "부산"),
    "대구광역시": ("대구시", "대구"),
    "인천광역시": ("인천시", "인천"),
    "광주광역시": ("광주",),
    "대전광역시": ("대전시", "대전"),
    "울산광역시": ("울산시", "울산"),
    "세종특별자치시": ("세종시", "세종"),
    "경기도": ("경기",),
    "강원특별자치도": ("강원도", "강원"),
    "충청북도": ("충북",),
    "충청남도": ("충남",),
    "전북특별자치도": ("전라북도", "전북"),
    "전라남도": ("전남",),
    "경상북도": ("경북",),
    "경상남도": ("경남",),
    "제주특별자치도": ("제주도", "제주"),
}
SIDO = {alias: name for name, aliases in _SIDO_NAMES.items() for alias in (name, *aliases)}

# 2026-07-01 광주광역시 + 전라남도 → 전남광주통합특별시
MERGED_SIDO = ("전남광주통합특별시", "전남광주특별시")
GWANGJU_GU = frozenset({"동구", "서구", "남구", "북구", "광산구"})
# 2026-07-01 인천 개편: 새 구 → 기록이 남아 있는 옛 구
INCHEON_NEW_GU: dict[str, tuple[str, ...]] = {
    "제물포구": ("중구", "동구"),
    "영종구": ("중구",),
    "서해구": ("서구",),
    "검단구": ("서구",),
}
# 기록 기간 중에 일반구가 새로 생긴 시. 앞뒤 기록을 한데 모으려고 시 단위로 본다.
CITY_LEVEL = ("부천시", "화성시")


# 필지 번호·건물관리번호의 앞 두 자리. 주소에 시도가 없을 때만 쓴다.
SIDO_CODES = {
    "11": "서울특별시", "26": "부산광역시", "27": "대구광역시", "28": "인천광역시", "29": "광주광역시", "30": "대전광역시", "31": "울산광역시", "36": "세종특별자치시", "41": "경기도",
    "42": "강원특별자치도", "51": "강원특별자치도", "43": "충청북도", "44": "충청남도", "45": "전북특별자치도", "52": "전북특별자치도", "46": "전라남도", "47": "경상북도", "48": "경상남도", "50": "제주특별자치도",
}


def address_sido(address: str | None, number: str | None = None) -> str:
    """지도 주소의 시도. 화재 기록과 공식 건물 수에 쓰는 이름으로 돌려주고, 모르면 ''."""
    first, *rest = (address or "").split() or [""]
    if first in MERGED_SIDO:
        return "광주광역시" if rest and rest[0] in GWANGJU_GU else "전라남도"
    return SIDO.get(first) or SIDO_CODES.get((number or "")[:2], "")


def record_region(sido: str, sigungu: str) -> Region | None:
    """화재 기록의 시도·시군구 → 하나로 통일한 이름."""
    name = SIDO.get(sido.strip())
    if not name:
        return None
    tokens = [t for t in sigungu.split() if t != name]
    gu = " ".join(tokens)
    if tokens and tokens[0] in CITY_LEVEL:
        gu = tokens[0]
    if gu == "군위군":  # 2023-07-01 경상북도 → 대구광역시
        name = "대구광역시"
    return name, gu


def address_regions(address: str, known: set[Region]) -> tuple[str, list[Region]]:
    """지도 주소 → (화면에 쓸 지역 이름, 찾아볼 기록 지역들). 모르는 주소면 ('', [])."""
    tokens = address.split()
    if not tokens:
        return "", []
    first, rest = tokens[0], tokens[1:]
    if first in MERGED_SIDO:
        sido = "광주광역시" if rest and rest[0] in GWANGJU_GU else "전라남도"
    else:
        sido = SIDO.get(first, "")
    if not sido:
        return "", []
    if sido == "세종특별자치시":
        return sido, [(sido, "")]
    if sido == "인천광역시" and rest and rest[0] in INCHEON_NEW_GU:
        old = INCHEON_NEW_GU[rest[0]]
        return f"{first} {rest[0]} (개편 전 {'·'.join(old)})", [(sido, g) for g in old]
    for size in (2, 1):
        region = record_region(sido, " ".join(rest[:size])) if len(rest) >= size else None
        if region in known:
            return f"{first} {region[1]}", [region]  # type: ignore[index,list-item]
    return first, sorted(r for r in known if r[0] == sido)
