"""키 없이 화면을 써 볼 수 있는 가상 건물 35동. 위치·이름·속성이 모두 지어낸 값이다.

브이월드·건축HUB의 응답과 같은 모양으로 만들어 실제 지도와 똑같은 함수(merge_layers → build_features)를 거친다.
그래서 용도 코드 변환, 대장 연결, 모르는 값 처리까지 실제와 같은 방식으로 움직인다.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from scripts import bldg_hub_service, vworld_service

CENTER = (36.6, 127.3)
DONG = "9999900001"  # 실제로 없는 법정동 번호
TOWN = ("세종특별자치시", "조치원읍")  # 가상 건물의 발생률과 소방대 도착 시간은 세종시 조치원읍의 것으로 계산한다
STATION = 17  # 가운데 건물

# (이름, 용도 코드, 구조 코드, 지붕, 층수, 층당 면적, 세부 용도)
KINDS = (
    ("공동주택", "02", "21", "(철근)콘크리트", 12, 620, "아파트"),
    ("학교", "10", "21", "(철근)콘크리트", 4, 900, "초등학교"),
    ("단독주택", "01", "51", "기와", 1, 96, "단독주택"),
    ("공장", "17", "31", "샌드위치패널", 2, 760, "공장"),
    ("상가", "04", "11", "(철근)콘크리트", 3, 140, "일반음식점"),
    ("창고", "18", "32", "샌드위치패널", 1, 480, "창고"),
    ("축사", "21", "32", "칼라강판", 1, 850, "축사"),
)
SHAPES = (
    ((-1, -1), (1, -1), (1, 1), (-1, 1)),
    ((-1, -1), (1, -1), (1, 0.1), (0.1, 0.1), (0.1, 1), (-1, 1)),
    ((-1, -1), (1, -1), (1, 1), (0.4, 1), (0.4, 0.1), (-0.4, 0.1), (-0.4, 1), (-1, 1)),
    ((-1, -1), (1, -1), (1, 0.5), (0.5, 1), (-1, 1)),
)


def _rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    spbd, bldg, hub = [], [], []
    for n in range(35):
        row, col = divmod(n, 7)
        label, use, structure, roof, floors, footprint, detail = KINDS[(n * 3 + row) % len(KINDS)]
        if n == STATION:
            label, use, structure, roof, floors, footprint, detail = "역사", "08", "31", "(철근)콘크리트", 2, 1400, "철도역사"
        name = "시연역" if n == STATION else f"시연 {label} {n + 1}동"
        lat, lon = CENTER[0] + (row - 2) * 0.00057, CENTER[1] + (col - 3) * 0.00078
        half = (0.00035, 0.00022) if n == STATION else (0.00022 + (n % 5) * 0.000025, 0.00016 + (n % 4) * 0.000025)
        ring = [[lon + x * half[0], lat + y * half[1]] for x, y in SHAPES[0 if n == STATION else (row + col * 3) % 4]]
        shape = {"type": "Polygon", "coordinates": [[*ring, ring[0]]]}
        lot = f"{n + 1:04d}0000"
        year = f"{1978 + n * 7 % 46}0301"
        spbd.append({"geometry": shape, "properties": {"bd_mgt_sn": f"{DONG}1{lot}000001", "gu": "가상도시", "rd_nm": "시연로", "buld_no": str(n + 1), "buld_nm": name}})
        if n in (9, 23):  # 대장이 없는 건물 → 자료 부족
            continue
        # 네 채 중 한 채는 지붕을 확인하지 못한 것으로 둔다 → 점수 범위 표시
        bldg.append({"geometry": shape, "properties": {"pnu": f"{DONG}1{lot}", "usability": f"{use}000", "strct_cd": structure, "grnd_flr": str(floors), "totalarea": str(footprint * floors), "useapr_day": year}})
        if n % 4 != 3:
            hub.append({"sigunguCd": DONG[:5], "bjdongCd": DONG[5:], "platGbCd": "0", "bun": lot[:4], "ji": lot[4:], "platPlc": f"가상도시 시연동 {n + 1}번지", "roofCdNm": "기타지붕" if roof in ("샌드위치패널", "칼라강판") else roof, "etcRoof": roof, "etcPurps": detail})
    return spbd, bldg, hub


@lru_cache(maxsize=1)
def demo_data() -> dict[str, Any]:
    spbd, bldg, hub = _rows()
    records = vworld_service.merge_layers(spbd, bldg)
    dongs = {(DONG[:5], DONG[5:]): bldg_hub_service.index_dong([bldg_hub_service.simplify(r) for r in hub], True)}
    view = (CENTER[1] - 0.01, CENTER[0] - 0.01, CENTER[1] + 0.01, CENTER[0] + 0.01)
    shops = [{"title": "시연 식당", "type_label": "일반 음식점", "road_addr": f"가상도시 시연로 {n}", "lat": 0.0, "lon": 0.0} for n in (3, 12)]
    stations = [{"name": "시연119안전센터", "address": "가상도시 시연로 40 (가상 주소)", "lat": CENTER[0] - 0.00145, "lon": CENTER[1] + 0.0007}]
    features = vworld_service.build_features(records, view, stations, shops, dongs, TOWN)
    for f in features:
        f["properties"] |= {"demo": True, "address": f["properties"]["address"] + " (가상 주소)"}
    return {
        "demo": True,
        "center": list(CENTER),
        "station": next(f["properties"]["id"] for f in features if f["properties"]["name"] == "시연역"),
        "buildings": {"type": "FeatureCollection", "features": features},
        "stations": stations,
        "meta": {"total_buildings": len(features), "notices": []},
    }
