"""브이월드·건축HUB·Open-Meteo 응답을 흉내 낸다. 실제 건물이 아니라 시험용으로 만든 네 채다.

시험에서 쓰거나, 키 없이 화면을 확인할 때:  python -m tests.fake_upstream   (http://localhost:8020)
"""

from __future__ import annotations

import urllib.parse
from contextlib import contextmanager
from typing import Any
from unittest import mock

LON, LAT = 126.978, 37.5665
DONG = "9999912300"  # 실제로 없는 법정동 번호


def box(dx: float, dy: float, w: float = 0.00022, h: float = 0.00016) -> dict[str, Any]:
    x, y = LON + dx, LAT + dy
    return {"type": "Polygon", "coordinates": [[[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]]}


def road(no: str, lot: str, name: str, dx: float, dy: float, floors: str = "") -> dict[str, Any]:
    props = {"bd_mgt_sn": f"{DONG}1{lot}0000000001", "sido": "세종특별자치시", "sigungu": "", "gu": "시험동", "rd_nm": "시험로", "buld_no": no, "buld_nm": name, "gro_flo_co": floors}
    return {"type": "Feature", "geometry": box(dx, dy), "properties": props}


def ledger(dx: float, dy: float, use: str, structure: str, day: str, area: str) -> dict[str, Any]:
    """GIS건물통합정보. 실제 응답에 필지 번호도 건물관리번호도 없으므로 여기서도 넣지 않는다 (docs/API_발급.md 6절)."""
    return {"type": "Feature", "geometry": box(dx + 0.00001, dy + 0.00001), "properties": {"usability": use, "strct_cd": structure, "useapr_day": day, "totalarea": area}}


SPBD = [
    road("2", "0001", "시험역", 0, 0, "2"),
    road("24", "0002", "시험공장", 0.0004, 0, "1"),
    road("26", "0003", "", 0, 0.0004, "3"),
    road("28", "0004", "자료없는건물", 0.0004, 0.0004),
]
BLDG = [
    ledger(0, 0, "08000", "31", "19990315", "1200"),
    ledger(0.0004, 0, "17000", "32", "20080101", "800"),
    ledger(0, 0.0004, "04000", "21", "", ""),
]
# 연속지적도. 공장은 건물관리번호에 남은 옛 지번(2)과 지금 지번(12)이 다르다.
PARCELS = [
    {"type": "Feature", "geometry": box(dx - 0.00005, dy - 0.00005, 0.0003, 0.00025), "properties": {"pnu": f"{DONG}1{lot}0000", "addr": f"세종특별자치시 시험동 {int(lot)}"}}
    for lot, dx, dy in (("0001", 0, 0), ("0012", 0.0004, 0), ("0003", 0, 0.0004), ("0004", 0.0004, 0.0004))
]
HUB = [
    {"sigunguCd": "99999", "bjdongCd": "12300", "platGbCd": "0", "bun": "0012", "ji": "0000", "platPlc": "세종특별자치시 시험동 12번지", "roofCdNm": "기타지붕", "etcRoof": "샌드위치판넬", "strctCdNm": "경량철골구조", "mainPurpsCdNm": "공장", "useAprDay": "20080101", "grndFlrCnt": 1, "totArea": 800},
    # 대장은 옆 필지(33번지)로 올라 있고 도로명주소만 같다
    {"sigunguCd": "99999", "bjdongCd": "12300", "platGbCd": "0", "bun": "0033", "ji": "0000", "platPlc": "세종특별자치시 시험동 33번지", "newPlatPlc": "세종특별자치시 시험동 시험로 26", "roofCdNm": "(철근)콘크리트", "etcRoof": "평슬라브", "strctCdNm": "철근콘크리트구조", "mainPurpsCdNm": "제2종근린생활시설", "etcPurps": "일반음식점", "useAprDay": "20150707", "grndFlrCnt": 3, "totArea": 450},
    # 역과 지번은 같지만 도로명주소가 다른 대장. 쓰면 안 된다
    {"sigunguCd": "99999", "bjdongCd": "12300", "platGbCd": "0", "bun": "0001", "ji": "0000", "platPlc": "세종특별자치시 시험동 1번지", "newPlatPlc": "세종특별자치시 시험동 시험로 4", "roofCdNm": "기와", "strctCdNm": "일반목구조", "mainPurpsCdNm": "단독주택", "useAprDay": "19700101", "grndFlrCnt": 1, "totArea": 60},
]


def _place(title: str, category: str, dx: float, dy: float, address: str = "") -> dict[str, Any]:
    return {"title": title, "category": category, "address": {"road": address}, "point": {"x": str(LON + dx), "y": str(LAT + dy)}}


PLACES = {
    "119안전센터": [_place("시험119안전센터", "소방서", 0.004, 0.001)],
    "소방서": [_place("시험소방서", "소방서", 0.02, 0.01), _place("소방서앞 정류장", "버스정류장", 0.0003, 0.0002), _place("한빛소방설비", "소방시설업", 0.0004, 0.0002)],
    "식당": [_place("시험식당", "음식점 > 한식", 0.01, 0.01, "세종특별자치시 시험동 시험로 26")],
    "주유소": [_place("시험주유소", "주유소", 0.003, 0.003, "세종특별자치시 시험동 시험로 2-1")],
    "시험역": [_place("<b>시험역</b>", "교통시설", 0.0001, 0.0001, "세종특별자치시 시험동 시험로 2")],
}


def reply(url: str, **_: Any) -> dict[str, Any]:
    parts = urllib.parse.urlparse(url)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
    if "open-meteo" in parts.netloc:
        return {"current": {"time": "2026-12-25T02:15", "temperature_2m": -3.4, "relative_humidity_2m": 24, "wind_speed_10m": 7.2}}
    if parts.path == "/req/data":
        rows = {"LT_C_SPBD": SPBD, "LT_C_BLDGINFO": BLDG, "LP_PA_CBND_BUBUN": PARCELS}[q["data"]]
        return {"response": {"status": "OK", "page": {"total": "1"}, "result": {"featureCollection": {"features": rows}}}}
    items = PLACES.get(q["query"], []) if q["type"] == "place" else []
    return {"response": {"status": "OK", "page": {"total": "1"}, "result": {"items": items}} if items else {"status": "NOT_FOUND"}}


@contextmanager
def installed(solar: bool = False):
    from scripts import bldg_hub_service, config, vworld_service

    keys = {"vworld": "test-vworld-key", "building_hub": "test-hub-key", "solar": "test-solar-key" if solar else ""}
    records = [bldg_hub_service.simplify(r) for r in HUB]
    for cache in (vworld_service._VIEWPORT_CACHE, vworld_service._STATION_CACHE, vworld_service._WEATHER_CACHE, config._PAUSED):
        cache.clear()
    with (
        mock.patch.object(config, "api_key", lambda name: keys[name]),
        mock.patch.object(vworld_service, "_fetch_json", reply),
        mock.patch.object(bldg_hub_service, "get_dong", lambda key, api_key: bldg_hub_service.index_dong(records, True)),
    ):
        yield


if __name__ == "__main__":
    import server

    with installed():
        web = server.make_server("127.0.0.1", 8020)
        print(f"시험용 응답으로 실행 중: http://localhost:{web.server_address[1]}/")
        web.serve_forever()
