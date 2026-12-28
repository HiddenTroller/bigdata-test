"""브이월드 공간자료·검색과 실시간 기상을 받아, 화면 안 건물마다 '확인된 사실'만 정리한다.

- LT_C_SPBD(도로명주소건물): 건물 모양, 주소, 건물명, 지상층수
- LT_C_BLDGINFO(GIS건물통합정보): 건축물대장의 사용승인일, 구조 코드, 용도 코드, 연면적
- 건축HUB 표제부: 지붕, 세부 용도, 브이월드에 빠진 값
- 검색 API: 장소·주소 검색, 소방서 위치, 불을 쓰는 업소

자료에 없는 값은 None으로 둔다. 난수나 짐작으로 채우지 않으며, 규칙에 쓰는 항목(static_basket)에도 확인된 값만 넣는다.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from scripts import annual, arrival, bldg_hub_service, building_codes, config, official_criteria, regions, register, scoring
from scripts.fire_data import area_item, scale_item, season_item, time_item

M_PER_DEG_LAT = 110968.0
HTTP_HEADERS = {"User-Agent": "FireRiskMap/2.0"}
SEARCH_URL = "https://api.vworld.kr/req/search?"
DATA_URL = "https://api.vworld.kr/req/data?"

_CACHE_LOCK = threading.Lock()
_VIEWPORT_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_STATION_CACHE: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
_WEATHER_CACHE: OrderedDict[tuple[float, float], tuple[float, dict[str, Any]]] = OrderedDict()
MAX_CACHE_ENTRIES = 64
WEATHER_CACHE_TTL_SEC = 600.0

# 불을 쓰는 업소 찾기: (검색어, 화면 이름, 업종 칸에 있어야 하는 말). 참고 정보이며 점수에 넣지 않는다.
FIRE_POI_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("고기", "직화구이·고기", ("음식", "한식", "고기", "갈비", "삼겹", "구이", "요식", "식당")),
    ("치킨", "튀김·치킨", ("음식", "치킨", "분식", "패스트푸드", "호프", "요식")),
    ("중식", "중식", ("음식", "중식", "중국", "요식")),
    ("주점", "주점", ("음식", "주점", "유흥", "호프", "요리주점")),
    ("식당", "일반 음식점", ("음식", "한식", "식당", "요식", "분식", "일식", "양식")),
    ("주유소", "주유소·가스", ("주유소", "가스", "충전소", "석유", "에너지")),
    ("세탁소", "세탁소", ("세탁", "개인서비스")),
)
STATION_NAME = re.compile(r"(소방서|119안전센터|119지역대|119구조대|119구급대|소방정대)$")


class MissingKey(RuntimeError):
    """필요한 API 키가 없음. 서버가 503으로 알린다."""


class NoData(RuntimeError):
    """응답은 왔지만 필요한 값이 없음."""


# 브이월드가 돌려주는 오류 코드 → 무엇을 하면 되는지
VWORLD_ERRORS = {
    "INVALID_KEY": "등록되지 않은 키입니다. .env의 VWORLD_API_KEY를 확인하세요.",
    "INCORRECT_KEY": "키와 도메인이 맞지 않습니다. 브이월드에 등록한 서비스 URL과 .env의 VWORLD_DOMAIN을 같게 하세요.",
    "UNAVAILABLE_KEY": "일시적으로 쓸 수 없는 키입니다. 브이월드 인증키 관리에서 상태를 확인하세요.",
    "OVER_REQUEST_LIMIT": "오늘 쓸 수 있는 요청 수를 넘었습니다. 내일 다시 시도하세요.",
}


def _raise_vworld(resp: dict[str, Any], what: str) -> None:
    error = resp.get("error") or {}
    code = str(error.get("code") or resp.get("status") or "")
    message = VWORLD_ERRORS.get(code) or error.get("text") or code or "알 수 없는 응답"
    if code == "OVER_REQUEST_LIMIT":
        config.pause("vworld", message)
    raise RuntimeError(config.mask_keys(f"브이월드 {what} 오류: {message}"))


def _remember(cache: OrderedDict, key: Any, value: Any) -> None:
    with _CACHE_LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > MAX_CACHE_ENTRIES:
            cache.popitem(last=False)


def _recall(cache: OrderedDict, key: Any) -> Any:
    with _CACHE_LOCK:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    return None


def vworld_key() -> str:
    key = config.api_key("vworld")
    if not key:
        raise MissingKey("브이월드 키(VWORLD_API_KEY)가 없습니다. .env 파일을 확인하세요.")
    return key


def _fetch_json(url: str, timeout: int = 18, retries: int = 2, source: str = "브이월드") -> dict[str, Any]:
    if source == "브이월드":
        config.check_pause("vworld")
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=HTTP_HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as exc:
            last = exc
            if attempt + 1 < retries:
                time.sleep(0.7 * (attempt + 1))
    raise RuntimeError(config.mask_keys(f"{source} 요청 실패: {last}"))


# ───────────── 실시간 기상 ─────────────
def fetch_live_weather(lat: float, lon: float) -> dict[str, Any]:
    """Open-Meteo의 현재 기온(℃)·습도(%)·풍속(m/s). 빠진 값을 기본값으로 채우지 않는다."""
    key = (round(lat, 2), round(lon, 2))
    cached = _recall(_WEATHER_CACHE, key)
    if cached and time.time() - cached[0] < WEATHER_CACHE_TTL_SEC:
        return dict(cached[1])
    query = urllib.parse.urlencode(
        {
            "latitude": f"{lat:.4f}",
            "longitude": f"{lon:.4f}",
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m",
            "wind_speed_unit": "ms",
            "timezone": "Asia/Seoul",
        }
    )
    current = _fetch_json(f"https://api.open-meteo.com/v1/forecast?{query}", timeout=8, retries=2, source="Open-Meteo").get("current") or {}
    try:
        observed = str(current["time"])
        result = {
            "source": "Open-Meteo",
            "observed_at": observed,
            "temperature_c": round(float(current["temperature_2m"]), 1),
            "humidity": round(float(current["relative_humidity_2m"])),
            "wind_ms": round(float(current["wind_speed_10m"]), 1),
            "time_item": time_item(int(observed[11:13])),
            "season_item": season_item(int(observed[5:7])),
        }
        if not (0 < result["humidity"] <= 100 and 0 <= result["wind_ms"] < 100 and -60 < result["temperature_c"] < 60):
            raise ValueError("있을 수 없는 값")
    except (KeyError, TypeError, ValueError) as exc:
        raise NoData("Open-Meteo 응답에 쓸 수 있는 기상값이 없습니다.") from exc
    _remember(_WEATHER_CACHE, key, (time.time(), result))
    return dict(result)


# ───────────── 좌표 계산 ─────────────
def to_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    mid_lat = (lat1 + lat2) * 0.5
    m_per_lon = 111320.0 * math.cos(math.radians(mid_lat))
    return math.hypot((lon2 - lon1) * m_per_lon, (lat2 - lat1) * M_PER_DEG_LAT)


def _moments(ring: list[list[float]], lon0: float, lat0: float, m_per_lon: float) -> tuple[float, float, float]:
    """고리 하나의 (넓이 ㎡, 넓이 × 중심의 x, 넓이 × 중심의 y). 도는 방향과 상관없이 넓이는 0 이상이다."""
    pts = [((c[0] - lon0) * m_per_lon, (c[1] - lat0) * M_PER_DEG_LAT) for c in ring]
    twice = mx = my = 0.0
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        cross = x0 * y1 - x1 * y0
        twice += cross
        mx += (x0 + x1) * cross
        my += (y0 + y1) * cross
    sign = -1.0 if twice < 0 else 1.0
    return sign * twice / 2, sign * mx / 6, sign * my / 6


def polygons_of(geom: dict[str, Any]) -> list[list[list[list[float]]]]:
    """덩어리마다의 고리들. 첫째가 바깥 테두리이고 나머지는 안뜰 같은 구멍이다."""
    return [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]


def round_geometry_and_metrics(geom: dict[str, Any]) -> tuple[dict[str, Any] | None, float, float, float]:
    """Polygon/MultiPolygon 좌표를 소수점 7자리로 정리하고 (도형, 위도, 경도, 바닥면적 ㎡)를 준다.

    바닥면적에서 안뜰(안쪽 고리)은 뺀다. 위치는 무게중심이고, 그것이 안뜰이나 건물 밖에 떨어지면 건물 안의 한 점이다.
    """
    nothing = None, 0.0, 0.0, 0.0
    if geom.get("type") not in ("Polygon", "MultiPolygon") or not geom.get("coordinates"):
        return nothing

    def round_ring(ring: list[list[float]]) -> list[list[float]]:
        pts = [[round(float(p[0]), 7), round(float(p[1]), 7)] for p in ring if len(p) >= 2]
        if len(pts) >= 3 and pts[0] != pts[-1]:
            pts.append(pts[0])
        return pts

    polys = []
    for poly in polygons_of(geom):
        outer, *holes = [round_ring(r) for r in poly] or [[]]
        if len(outer) >= 4:
            polys.append([outer, *(h for h in holes if len(h) >= 4)])
    if not polys:
        return nothing
    lon0, lat0 = polys[0][0][0]
    m_per_lon = 111320.0 * math.cos(math.radians(lat0))
    area = mx = my = 0.0
    for rings in polys:
        for k, ring in enumerate(rings):
            a, x, y = _moments(ring, lon0, lat0, m_per_lon)
            sign = -1 if k else 1
            area, mx, my = area + sign * a, mx + sign * x, my + sign * y
    if area < 1.0:  # 선이나 점에 가까운 도형
        return nothing
    clean = {"type": "Polygon", "coordinates": polys[0]} if len(polys) == 1 else {"type": "MultiPolygon", "coordinates": polys}
    lon, lat = _inner_point(clean, lon0 + mx / area / m_per_lon, lat0 + my / area / M_PER_DEG_LAT)
    return clean, lat, lon, area


def point_in_polygon(lon: float, lat: float, poly: list[list[float]]) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        intersects = ((yi > lat) != (yj > lat)) and (
            lon < (xj - xi) * (lat - yi) / ((yj - yi) if abs(yj - yi) > 1e-12 else 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def outer_rings(geom: dict[str, Any]) -> list[list[tuple[float, float]]]:
    """바깥 테두리들 (경도, 위도). 여러 덩어리 건물은 덩어리마다 따로 둔다."""
    return [[(float(x), float(y)) for x, y in p[0]] for p in polygons_of(geom)]


def all_rings(geom: dict[str, Any]) -> list[list[tuple[float, float]]]:
    """바깥 테두리와 안뜰의 테두리 (경도, 위도)."""
    return [[(float(x), float(y)) for x, y in ring] for p in polygons_of(geom) for ring in p]


def _point_to_seg_dist_sq(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0.0 if denom <= 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    return (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2


def _rings_distance_sq(a: list[list[tuple[float, float]]], b: list[list[tuple[float, float]]], enough: float = 0.0) -> float:
    """두 외곽선 사이의 거리의 제곱. enough 이하인 것을 찾으면 더 찾지 않는다."""
    best = math.inf
    for one, other in ((a, b), (b, a)):
        for ring in other:
            for (ax, ay), (bx, by) in zip(ring, ring[1:]):
                for pts in one:
                    for px, py in pts:
                        best = min(best, _point_to_seg_dist_sq(px, py, ax, ay, bx, by))
                        if best <= enough:
                            return best
    return best


def measure_neighbors(records: list[dict[str, Any]], radius_m: float = 20.0) -> list[tuple[int, float | None]]:
    """건물마다 (외곽선끼리의 거리가 radius_m 이하인 다른 건물 수, 가장 가까운 건물까지의 거리). 그 안에 다른 건물이 없으면 거리는 None."""
    if not records:
        return []
    m_per_lon = 111320.0 * max(0.2, math.cos(math.radians(records[0]["lat"])))
    shapes, boxes = [], []
    cells: dict[tuple[int, int], list[int]] = {}
    size = max(40.0, 2 * radius_m)
    for i, rec in enumerate(records):
        rings = [[(x * m_per_lon, y * M_PER_DEG_LAT) for x, y in ring] for ring in all_rings(rec["geom"])]  # 안뜰에 선 건물은 안쪽 벽이 더 가깝다
        xs, ys = [p[0] for r in rings for p in r], [p[1] for r in rings for p in r]
        box = (min(xs), min(ys), max(xs), max(ys))
        shapes.append(rings)
        boxes.append(box)
        for gx in range(int(box[0] // size), int(box[2] // size) + 1):
            for gy in range(int(box[1] // size), int(box[3] // size) + 1):
                cells.setdefault((gx, gy), []).append(i)
    exact: dict[tuple[int, int], float] = {}

    def apart(i: int, j: int) -> float:
        key = (min(i, j), max(i, j))
        if key not in exact:
            exact[key] = math.sqrt(_rings_distance_sq(shapes[i], shapes[j]))
        return exact[key]

    counts = [0] * len(records)
    around: list[list[tuple[float, int]]] = [[] for _ in records]  # (감싸는 네모끼리의 거리, 다른 건물)
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        near: set[int] = set()
        for gx in range(int((x0 - radius_m) // size), int((x1 + radius_m) // size) + 1):
            for gy in range(int((y0 - radius_m) // size), int((y1 + radius_m) // size) + 1):
                near.update(j for j in cells.get((gx, gy), ()) if j > i)
        for j in near:
            bx0, by0, bx1, by1 = boxes[j]
            gap = math.hypot(max(0.0, bx0 - x1, x0 - bx1), max(0.0, by0 - y1, y0 - by1))
            if gap <= radius_m:
                around[i].append((gap, j))
                around[j].append((gap, i))
                if _rings_distance_sq(shapes[i], shapes[j], radius_m * radius_m) <= radius_m * radius_m:
                    counts[i] += 1
                    counts[j] += 1
    out: list[tuple[int, float | None]] = []
    for i, n in enumerate(counts):
        nearest = math.inf
        for gap, j in sorted(around[i]) if n else ():
            if gap >= nearest:
                break
            nearest = min(nearest, apart(i, j))
        out.append((n, round(nearest, 1) if n else None))
    return out


# ───────────── 브이월드 조회 ─────────────
def _fetch_layer(layer: str, bbox: str, key: str, domain: str, max_pages: int = 8) -> tuple[list[dict[str, Any]], bool]:
    """(피처 목록, 너무 많음). 한도를 넘으면 일부만 보여 주는 대신 ([], True)를 돌려준다."""

    def ask(page: int) -> tuple[list[dict[str, Any]], int]:
        """(그 쪽의 피처, 전체 쪽수). 조회 범위가 너무 넓으면 쪽수를 한도보다 크게 돌려준다."""
        query = urllib.parse.urlencode(
            {
                "service": "data",
                "request": "GetFeature",
                "data": layer,
                "key": key,
                "domain": domain,
                "geomFilter": f"BOX({bbox})",
                "size": "1000",
                "page": str(page),
                "crs": "EPSG:4326",
                "format": "json",
            }
        )
        resp = _fetch_json(DATA_URL + query, timeout=20).get("response", {})
        status = resp.get("status")
        if status == "NOT_FOUND":
            return [], 0
        if status != "OK":
            message = str((resp.get("error") or {}).get("text") or status)
            if "유효한 범위" in message or "10km" in message:
                return [], max_pages + 1
            _raise_vworld(resp, layer)
        batch = ((resp.get("result") or {}).get("featureCollection") or {}).get("features") or []
        return batch, int((resp.get("page") or {}).get("total") or 1)

    features, pages = ask(1)
    if pages > max_pages:
        return [], True
    if pages > 1:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for batch, _ in pool.map(ask, range(2, pages + 1)):
                features = features + batch
    return features, False


def _search(query: str, key: str, *, kind: str = "place", category: str = "", bbox: str = "", size: int = 100, pages: int = 1) -> list[dict[str, Any]]:
    """검색 API 한 가지. 결과가 없으면 빈 목록, 요청이 실패하면 예외."""
    items: list[dict[str, Any]] = []
    for page in range(1, pages + 1):
        params = {
            "service": "search",
            "request": "search",
            "version": "2.0",
            "crs": "EPSG:4326",
            "size": str(size),
            "page": str(page),
            "query": query,
            "type": kind,
            "format": "json",
            "key": key,
        }
        if category:
            params["category"] = category
        if bbox:
            params["bbox"] = bbox
        resp = _fetch_json(SEARCH_URL + urllib.parse.urlencode(params), timeout=10).get("response", {})
        if resp.get("status") == "NOT_FOUND":
            break
        if resp.get("status") != "OK":
            _raise_vworld(resp, "검색")
        batch = (resp.get("result") or {}).get("items") or []
        items += batch
        if not batch or page >= int((resp.get("page") or {}).get("total") or 1):
            break
    return items


def _plain(text: Any) -> str:
    return " ".join(re.sub(r"</?b>", "", str(text or "")).split())


def _point(item: dict[str, Any]) -> tuple[float, float] | None:
    """(위도, 경도)."""
    p = item.get("point") or {}
    try:
        return round(float(p["y"]), 6), round(float(p["x"]), 6)
    except (KeyError, TypeError, ValueError):
        return None


def search_vworld_places(query: str, size: int = 8) -> list[dict[str, Any]]:
    """장소 → 도로명주소 → 지번주소 순으로 찾고, 이름이 찾는 말과 똑같은 곳을 먼저 놓는다. 셋 다 실패하면 '결과 없음'이 아니라 오류로 알린다."""
    key = vworld_key()
    results: list[dict[str, Any]] = []
    seen: set[tuple[str, Any]] = set()
    errors: list[Exception] = []
    kinds = (("place", "", ""), ("address", "road", "도로명주소"), ("address", "parcel", "지번주소"))
    for kind, category, label in kinds:
        if len(results) >= size:
            break
        try:
            items = _search(query, key, kind=kind, category=category, size=24)
        except RuntimeError as exc:
            errors.append(exc)
            continue
        for it in items:
            point = _point(it)
            address = it.get("address") or {}
            addr = _plain(address.get("road") or address.get("parcel"))
            title = _plain(it.get("title")) or addr
            if point is None or not title:
                continue
            marks = {(title, addr), (title, (round(point[0], 3), round(point[1], 3)))}
            if marks & seen:
                continue
            seen |= marks
            results.append({"title": title, "address": addr, "category": _plain(it.get("category")) or label, "lat": point[0], "lon": point[1]})
    if len(errors) == len(kinds):
        raise errors[0]
    return sorted(results, key=lambda r: bldg_hub_service.norm(r["title"]) != bldg_hub_service.norm(query))[:size]


def fetch_fire_stations(bounds: tuple[float, float, float, float], key: str) -> list[dict[str, Any]]:
    """화면 가운데에서 약 15km 안의 소방서·119안전센터. 못 찾으면 빈 목록이며, 가짜 위치를 만들지 않는다."""
    lon, lat = round((bounds[0] + bounds[2]) / 2, 2), round((bounds[1] + bounds[3]) / 2, 2)
    cache_key = f"{lat}:{lon}"
    cached = _recall(_STATION_CACHE, cache_key)
    if cached is not None:
        return cached
    box = f"{lon - 0.17:.5f},{lat - 0.135:.5f},{lon + 0.17:.5f},{lat + 0.135:.5f}"
    stations: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        batches = list(pool.map(lambda q: _search(q, key, bbox=box, pages=3), ("119안전센터", "소방서")))
    for it in (i for b in batches for i in b):
        name, point = _plain(it.get("title")), _point(it)
        # '소방서앞 정류장', '○○소방설비'처럼 이름에 소방만 들어간 곳은 뺀다
        if point is None or not STATION_NAME.search(name.replace(" ", "")):
            continue
        address = it.get("address") or {}
        stations.setdefault(name, {"name": name, "lat": point[0], "lon": point[1], "address": _plain(address.get("road") or address.get("parcel"))})
    found = list(stations.values())
    _remember(_STATION_CACHE, cache_key, found)
    return found


def fetch_fire_prone_pois(bounds: tuple[float, float, float, float], key: str) -> list[dict[str, Any]]:
    box = ",".join(f"{v:.5f}" for v in bounds)

    def one(spec: tuple[str, str, tuple[str, ...]]) -> list[dict[str, Any]]:
        word, label, categories = spec
        out = []
        for it in _search(word, key, bbox=box, pages=3):
            title, category, point = _plain(it.get("title")), _plain(it.get("category")), _point(it)
            if title and point and any(c in category for c in categories):
                out.append({"title": title, "type_label": label, "road_addr": _plain((it.get("address") or {}).get("road")), "lat": point[0], "lon": point[1]})
        return out

    unique: dict[tuple[str, float, float], dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=len(FIRE_POI_SPECS)) as pool:
        for batch in pool.map(one, FIRE_POI_SPECS):
            for p in batch:
                unique.setdefault((p["title"].replace(" ", ""), round(p["lat"], 3), round(p["lon"], 3)), p)
    return list(unique.values())


# ───────────── 건물 속성 정리 ─────────────
def _positive(value: Any) -> float | None:
    try:
        v = float(value or 0)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def assess(basket: list[str], sido: str, use_class: int | None, use_name: str, frame: str, floors: float | None, area: float | None, built_year: int | None) -> dict[str, Any]:
    """확인된 속성으로 계산하는 것들: 공식 기준 대조와 '1년 동안'의 위험. 시간·날씨에 따라 달라지는 '불이 났을 때' 점수는 화면이 계산한다."""
    cell, year = (use_class, register.floor_class(floors), register.area_class(area)), annual.load()
    result = year.result(basket, sido, cell, use_name, built_year, frame)
    return {"static_basket": basket, "use_class": use_class, "use_name": use_name, "frame": frame, "official": official_criteria.check(basket, floors, area, built_year), "annual": result, "annual_missing": "" if result else year.why_not(sido, cell)}


FILL = {"용도": "usage", "구조": "structure", "지붕": "roof", "층수": "floors", "연면적": "total_area_m2"}  # 화면의 속성 이름 → 값의 이름
VAGUE = frozenset({"기타구조", "기타지붕"})  # 적혀 있지만 무엇인지 말해 주지 않는 값


def fillable(basket: Collection[str], written: dict[str, Any]) -> list[str]:
    """사용자가 값을 넣을 수 있는 칸: 대장에 값이 없는 칸. written은 대장에 적힌 값이다.

    대장에 값은 있지만 화재 통계에 같은 분류가 없는 것(위험물저장및처리시설, 강파이프구조 등)은 넣지 않는다. 그 자리에 다른 값을 받으면
    같은 건물의 발생률은 대장의 값으로, 피해율은 넣은 값으로 계산하게 된다.
    """
    parts = dict(zip(scoring.BUILDING_GROUPS, scoring.split_groups(basket)))
    return [name for name, key in FILL.items() if not parts[name] and (not written.get(key) or written[key] in VAGUE)]


def fill_attributes(building: dict[str, Any], given: dict[str, Any]) -> dict[str, Any]:
    """대장에서 확인하지 못한 칸에 사용자가 적은 값을 넣어 다시 계산한다. 모든 계산이 같은 값을 쓴다. 확인된 칸은 바꾸지 않는다.

    values는 실제로 계산에 쓴, 사용자가 넣은 값이다. 화면의 카드, 표(CSV), 점검 목록이 모두 이것을 읽는다.
    """
    basket = list(building["static_basket"])
    values = {FILL[name]: given[FILL[name]] for name in fillable(basket, building) if given.get(FILL[name])}
    floors, area = (building.get(key) or values.get(key) for key in ("floors", "total_area_m2"))
    added = {
        "usage": building_codes.use_items(values.get("usage")),
        "structure": (building_codes.wall_item(values.get("structure")),),
        "roof": (building_codes.roof_item(values.get("roof")),),
        "floors": (scale_item(values.get("floors")),),
        "total_area_m2": (area_item(values.get("total_area_m2")),),
    }
    basket += [i for key in values for i in added[key] if i]
    use_class, use_name = (register.use_of_building(values["usage"]), values["usage"]) if "usage" in values else (building.get("use_class"), building.get("use_name") or "")
    frame = register.FRAME_OF_WALL.get(values["structure"], register.UNKNOWN) if "structure" in values else building.get("frame") or ""
    return {"filled": [name for name, key in FILL.items() if key in values], "values": values, **assess(basket, building["sido"], use_class, use_name, frame, floors, area, building["built_year"])}


def resolve_attributes(sp: dict[str, Any], bp: dict[str, Any], hub: dict[str, Any] | None, sido: str = "", crew: dict[str, Any] | None = None) -> dict[str, Any]:
    """대장 값을 한곳에 모은다. 브이월드 값이 먼저이고 비었을 때만 건축HUB 값을 쓴다. 둘 다 없으면 None. crew는 동네의 소방대 도착 시간(arrival.find)이다."""
    hub = hub or {}
    by_code, by_name = building_codes.use_from_code(bp.get("usability")), building_codes.use_from_name(hub.get("use"))
    # 두 자료가 같은 대장을 가리키는데 용도가 다른 분류이면(link_ledgers는 그럴 때만 용도가 다른 대장을 잇는다) 그사이 용도가 바뀐 것이다.
    # 건축HUB의 값이 지금 대장이므로 그것을 쓰고, 브이월드에 적힌 용도도 숨기지 않고 화면에 보여 준다 (근린생활시설 1종·2종처럼 항목이 같으면 같은 것으로 본다).
    changed = bool(by_code and by_name) and building_codes.use_items(by_code) != building_codes.use_items(by_name)
    use, conflict, code = (by_name, by_code, None) if changed else (by_code or by_name, None, bp.get("usability"))
    structure = building_codes.structure_from_code(bp.get("strct_cd"))
    if structure in (None, "기타구조") and hub.get("structure"):
        structure = hub["structure"]
    floors = next((int(v) for v in (_positive(bp.get("grnd_flr")), _positive(sp.get("gro_flo_co")), _positive(hub.get("floors"))) if v and v <= 200), None)
    area = _positive(bp.get("totalarea")) or hub.get("total_area")
    built_year = bldg_hub_service.parse_year(bp.get("useapr_day")) or hub.get("built_year")
    wall = building_codes.wall_item(structure, hub.get("structure_detail"))
    roof = building_codes.roof_item(hub.get("roof"), hub.get("roof_detail"))
    basket = [i for i in (*building_codes.use_items(use, hub.get("use_detail")), wall, roof, scale_item(floors), area_item(area), crew and crew["item"]) if i]
    written = {"usage": use, "structure": structure, "roof": hub.get("roof_detail") or hub.get("roof"), "floors": floors, "total_area_m2": area}
    return {
        **written,
        "usage_detail": hub.get("use_detail"),
        "usage_conflict": conflict,
        "built_year": built_year,
        "sido": sido,
        "arrival_min": crew and crew["minutes"],
        "fillable": fillable(basket, written),
        **assess(basket, sido, register.use_of_building(use, code), register.use_name(use or "", register.detail_of(use, code, hub.get("use_detail"))), register.frame_group(structure), floors, area, built_year),
    }


def _contains(geom: dict[str, Any], lon: float, lat: float) -> bool:
    return any(point_in_polygon(lon, lat, p[0]) and not any(point_in_polygon(lon, lat, hole) for hole in p[1:]) for p in polygons_of(geom))


def _spans(geom: dict[str, Any], lat: float) -> list[tuple[float, float]]:
    """같은 위도에서 도형 안에 드는 경도의 구간들. 도형의 구멍은 뺀다."""
    cuts = sorted(x1 + (lat - y1) * (x2 - x1) / (y2 - y1) for polygon in polygons_of(geom) for ring in polygon for (x1, y1), (x2, y2) in zip(ring, ring[1:]) if (y1 > lat) != (y2 > lat))
    return list(zip(cuts[::2], cuts[1::2]))


def _shared_area(a: dict[str, Any], b: dict[str, Any], lines: int = 24) -> float:
    """두 도형이 겹친 넓이. 가로줄마다 겹친 길이를 더해 어림한다. 크기만 견주므로 단위는 좌표 그대로다."""
    ys = [[y for ring in outer_rings(g) for _, y in ring] for g in (a, b)]
    low, high = max(map(min, ys)), min(map(max, ys))
    if low >= high:
        return 0.0
    step = (high - low) / lines
    return step * sum(max(0.0, min(e1, e2) - max(s1, s2)) for k in range(lines) for lat in (low + (k + 0.5) * step,) for s1, e1 in _spans(a, lat) for s2, e2 in _spans(b, lat))


def _parse_features(raw: list[dict[str, Any]], min_area: float) -> list[dict[str, Any]]:
    out = []
    for feat in raw:
        geom, lat, lon, area = round_geometry_and_metrics(feat.get("geometry") or {})
        if geom and area >= min_area:
            out.append({"geom": geom, "lat": lat, "lon": lon, "area": area, "props": feat.get("properties") or {}})
    return out


Box = tuple[float, float, float, float]  # 서쪽 경도, 남쪽 위도, 동쪽 경도, 북쪽 위도


def _box(geom: dict[str, Any]) -> Box:
    xs, ys = zip(*(p for ring in outer_rings(geom) for p in ring))
    return min(xs), min(ys), max(xs), max(ys)


class _Grid:
    """약 60m 칸으로 나눈 색인. 가까운 것만 비교하려고 쓴다."""

    LAT, LON = 60.0 / M_PER_DEG_LAT, 60.0 / 89000.0

    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.cells: dict[tuple[int, int], set[int]] = {}
        self.boxes = [_box(it["geom"]) for it in items]
        for i, box in enumerate(self.boxes):
            for cell in self._cells(box):
                self.cells.setdefault(cell, set()).add(i)

    def _cells(self, box: Box) -> list[tuple[int, int]]:
        return [(gx, gy) for gx in range(int(box[0] / self.LON), int(box[2] / self.LON) + 1) for gy in range(int(box[1] / self.LAT), int(box[3] / self.LAT) + 1)]

    def at(self, lon: float, lat: float) -> set[int]:
        return self.cells.get((int(lon / self.LON), int(lat / self.LAT)), set())

    def touching(self, box: Box) -> list[tuple[int, float]]:
        """감싸는 네모가 겹치는 것과, 겹친 네모의 넓이 (좌표의 단위)."""
        near = {i for cell in self._cells(box) for i in self.cells.get(cell, ())}
        shared = ((i, min(b[2], box[2]) - max(b[0], box[0]), min(b[3], box[3]) - max(b[1], box[1])) for i in sorted(near) for b in (self.boxes[i],))
        return [(i, w * h) for i, w, h in shared if w > 0 and h > 0]


def _same_shape(a: dict[str, Any], b: dict[str, Any], box_shared: float) -> bool:
    """두 도형이 같은 건물을 그린 것인가. 한쪽 안의 점이 다른 쪽 안에 있거나, 작은 쪽의 절반 넘게 겹친다."""
    if _contains(b["geom"], a["lon"], a["lat"]) or _contains(a["geom"], b["lon"], b["lat"]):
        return True
    unit = 111320.0 * math.cos(math.radians(a["lat"])) * M_PER_DEG_LAT  # 좌표의 넓이 → ㎡
    half = min(a["area"], b["area"]) / 2 / unit
    return box_shared > half and _shared_area(a["geom"], b["geom"]) > half


def merge_layers(spbd_raw: list[dict[str, Any]], bldg_raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """도로명건물 도형에 GIS건물통합정보(대장)를 붙인다.

    두 도형이 실제로 겹칠 때만 같은 건물로 본다 (_same_shape). 중심끼리 가깝다는 이유로 옆 건물의 대장을 붙이지 않는다.
    대장 하나에 도로명건물이 여럿 걸리면 가장 넓게 겹친 건물에만 붙인다. 안채와 창고가 한 도형으로 그려진 곳에서 창고까지 안채의 연면적과
    용도를 갖게 하지 않으려는 것이다. 거꾸로 건물 하나에 대장이 여럿이면 가장 넓게 겹친 것을 쓴다.
    """
    roads = _parse_features(spbd_raw, 10.0)
    ledgers = _parse_features(bldg_raw, 8.0)
    grid = _Grid(ledgers)
    claims: dict[int, list[int]] = {}  # 대장 → 겹치는 도로명건물
    for r, road in enumerate(roads):
        for i, shared in grid.touching(_box(road["geom"])):
            if _same_shape(road, ledgers[i], shared):
                claims.setdefault(i, []).append(r)

    def widest(pairs: list[tuple[int, int]]) -> tuple[int, int]:
        """(도로명건물, 대장) 가운데 가장 넓게 겹친 것."""
        return pairs[0] if len(pairs) == 1 else max(pairs, key=lambda p: (_shared_area(roads[p[0]]["geom"], ledgers[p[1]]["geom"]), -p[0], -p[1]))

    mine: dict[int, list[int]] = {}
    for i, wanted in claims.items():
        mine.setdefault(widest([(r, i) for r in wanted])[0], []).append(i)
    used, merged = set(claims), []
    for r, road in enumerate(roads):
        best = widest([(r, i) for i in mine[r]])[1] if r in mine else None
        merged.append({**road, "sp": road["props"], "bp": ledgers[best]["props"] if best is not None else {}})
    for i, led in enumerate(ledgers):
        if i not in used and led["area"] >= 35.0:
            merged.append({**led, "sp": {}, "bp": led["props"]})
    return merged


def _inner_point(geom: dict[str, Any], lon: float, lat: float) -> tuple[float, float]:
    """도형 안의 한 점 (경도, 위도). 중심이 안뜰이나 ㄷ자 건물의 바깥에 있으면 같은 위도에서 가장 넓은 부분의 가운데를 쓴다."""
    if _contains(geom, lon, lat):
        return lon, lat
    spans = [(right - left, (left + right) / 2) for left, right in _spans(geom, lat)]
    if not spans:  # 떨어진 덩어리들의 사이. 가장 긴 덩어리의 가운데 높이에서 다시 찾는다
        ys = max(([y for _, y in ring] for ring in outer_rings(geom)), key=lambda v: max(v) - min(v))
        lat = min(ys) + 0.4999 * (max(ys) - min(ys))
        spans = [(right - left, (left + right) / 2) for left, right in _spans(geom, lat)]
    return max(spans)[1], lat


def attach_parcels(records: list[dict[str, Any]], raw: list[dict[str, Any]]) -> None:
    """건물이 선 필지(연속지적도)의 번호와 지번을 붙인다. 건물 안의 점이 필지 하나에만 들 때만 붙인다."""
    parcels = _parse_features(raw, 0.0)
    grid = _Grid(parcels)
    for rec in records:
        lon, lat = rec["lon"], rec["lat"]
        found = [parcels[i]["props"] for i in grid.at(lon, lat) if _contains(parcels[i]["geom"], lon, lat)]
        if len(found) == 1:
            rec["parcel"] = found[0]


def _numbers(rec: dict[str, Any]) -> list[str]:
    """대장을 찾을 번호. 지적도의 필지 번호가 먼저다.

    건물관리번호 앞 19자리도 필지 번호의 모양이지만, 번호를 처음 붙일 때의 행정구역과 지번이라서 지금과 다를 수 있다
    (세종시 건물에 충남 연기군 번호가 남아 있다). 지적도를 쓰지 못했을 때만 도움이 된다.
    """
    found = (rec.get("parcel", {}).get("pnu"), rec["bp"].get("pnu"), rec["sp"].get("bd_mgt_sn"))
    return list(dict.fromkeys(n[:19] for n in (str(v or "").strip() for v in found) if len(n) >= 19 and n[:19].isdigit()))


def _names(rec: dict[str, Any]) -> tuple[str, str]:
    """(건물 이름, 동 이름)."""
    sp, bp = rec["sp"], rec["bp"]
    return str(sp.get("buld_nm") or bp.get("bld_nm") or "").strip(), str(sp.get("buld_nm_dc") or bp.get("dong_nm") or "").strip()


def ledger_queries(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """bldg_hub_service.link_ledgers에 넘길 모양."""
    out = []
    for rec in records:
        name, dong = _names(rec)
        out.append(
            {
                "numbers": _numbers(rec),
                "road": " ".join(x for x in _road_number(rec) if x) if all(_road_number(rec)) else "",
                "name": name,
                "dong": dong,
                "use": building_codes.use_items(building_codes.use_from_code(rec["bp"].get("usability"))),
                "day": re.sub(r"\D", "", str(rec["bp"].get("useapr_day") or "")),
                "area": _positive(rec["bp"].get("totalarea")),
                "footprint": rec["area"],
            }
        )
    return out


def _road_number(rec: dict[str, Any]) -> tuple[str, str]:
    return str(rec["sp"].get("rd_nm") or "").strip(), str(rec["sp"].get("buld_no") or "").strip()


def assign_pois(records: list[dict[str, Any]], pois: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    """업소를 건물에 붙인다: 도로명 건물번호가 정확히 같거나, 위치가 건물 도형 안에 있을 때만."""
    grid = _Grid(records)
    by_address: dict[str, list[int]] = {}
    for i, rec in enumerate(records):
        road, number = _road_number(rec)
        if road and number:
            by_address.setdefault(f"{road} {number}", []).append(i)
    out: dict[int, list[dict[str, Any]]] = {}
    for poi in pois:
        inside = [i for i in grid.at(poi["lon"], poi["lat"]) if _contains(records[i]["geom"], poi["lon"], poi["lat"])]
        same = by_address.get(bldg_hub_service.road_token(poi["road_addr"]), [])
        target = inside[0] if inside else same[0] if len(same) == 1 else None
        if target is not None:
            out.setdefault(target, []).append(poi)
    return out


def build_features(
    records: list[dict[str, Any]],
    view: tuple[float, float, float, float],
    stations: list[dict[str, Any]],
    pois: list[dict[str, Any]] | None,
    dongs: dict[Any, Any],
    town: tuple[str, str] = ("", ""),
) -> list[dict[str, Any]]:
    """화면 안 건물마다 확인된 사실을 모은다. pois가 None이면 업소를 조회하지 못한 것이고, 빈 목록이면 없는 것이다. town(시도, 읍면동)은 주소가 가짜인 시연 건물에만 쓴다."""
    neighbors = measure_neighbors(records, radius_m=20.0)
    shops = assign_pois(records, pois or [])
    ledgers = bldg_hub_service.link_ledgers(ledger_queries(records), dongs)
    this_year = date.today().year
    features = []
    for i, rec in enumerate(records):
        lat, lon = rec["lat"], rec["lon"]
        if not (view[0] <= lon <= view[2] and view[1] <= lat <= view[3]):
            continue
        sp, bp = rec["sp"], rec["bp"]
        road, number = _road_number(rec)
        base, dong = _names(rec)
        hub, linked_by = ledgers[i]
        lot = str(rec.get("parcel", {}).get("addr") or "").strip() or (hub or {}).get("lot_address")
        region = [str(sp.get(k) or "").strip() for k in ("sido", "sigungu", "gu")]
        address = " ".join(x for x in (*region, road, number) if x)
        sido = town[0] or regions.address_sido(address) or regions.address_sido(lot, next(iter(_numbers(rec)), ""))
        crew = arrival.find((), *town[:1], town=town[1]) if town[1] else arrival.find(_numbers(rec), region[0], region[1], region[2])
        attrs = resolve_attributes(sp, bp, hub, sido, crew)
        area_name = next((x for x in reversed(region) if x), "")
        name = f"{base} {dong}".strip() if dong and dong not in base else base
        if not name:
            name = f"{road} {number}".strip() or "이름 없는 건물"
        nearest = min(stations, key=lambda s: to_meters(lat, lon, s["lat"], s["lon"]), default=None)
        found = shops.get(i, [])
        types = Counter(p["type_label"] for p in found)
        features.append(
            {
                "type": "Feature",
                "geometry": rec["geom"],
                "properties": {
                    "id": str(sp.get("bd_mgt_sn") or "") + f"@{lat:.6f},{lon:.6f}",
                    "name": name,
                    "subdistrict": area_name,
                    "address": address or lot or f"위도 {lat:.5f}, 경도 {lon:.5f}",
                    "lot_address": lot,
                    **attrs,
                    "ledger": linked_by or None,
                    "age": this_year - attrs["built_year"] if attrs["built_year"] else None,
                    "footprint_area_m2": round(rec["area"], 1),
                    "neighbor_count_20m": neighbors[i][0],
                    "nearest_building_m": neighbors[i][1],
                    "nearest_fire_station": nearest["name"] if nearest else None,
                    "dist_fire_station_m": round(to_meters(lat, lon, nearest["lat"], nearest["lon"])) if nearest else None,
                    "fire_poi_count": None if pois is None else len(found),
                    "fire_poi_types": [f"{t} {n}곳" for t, n in types.most_common()],
                    "fire_poi_names": sorted({p["title"] for p in found})[:5],
                },
            }
        )
    return features


def get_viewport_dataset(min_lon: float, min_lat: float, max_lon: float, max_lat: float) -> dict[str, Any]:
    key = vworld_key()
    domain = config.setting("VWORLD_DOMAIN", "http://localhost:8000")
    view = (round(min_lon, 4), round(min_lat, 4), round(max_lon, 4), round(max_lat, 4))
    cache_key = ",".join(map(str, view))
    cached = _recall(_VIEWPORT_CACHE, cache_key)
    if cached is not None:
        return cached

    def too_many() -> dict[str, Any]:
        return {"too_many": True, "message": "지도를 더 확대하면 건물별 위험도를 볼 수 있습니다.", "buildings": {"type": "FeatureCollection", "features": []}, "stations": [], "meta": {}}

    # 가장자리 건물의 이웃을 빠뜨리지 않게 100m 넓게 받는다.
    cos = max(0.2, math.cos(math.radians((view[1] + view[3]) / 2)))
    pad_lat, pad_lon = 100.0 / M_PER_DEG_LAT, 100.0 / (111320.0 * cos)
    wide = (view[0] - pad_lon, view[1] - pad_lat, view[2] + pad_lon, view[3] + pad_lat)
    if (wide[2] - wide[0]) * 111.32 * cos * (wide[3] - wide[1]) * M_PER_DEG_LAT / 1000 > 9.6:  # 브이월드 한 번 조회 한도 10㎢
        return too_many()

    t0 = time.perf_counter()
    box = ",".join(f"{v:.5f}" for v in wide)
    notices: list[str] = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        f_spbd = pool.submit(_fetch_layer, "LT_C_SPBD", box, key, domain)
        # 필지는 건축물대장을 찾을 때만 필요하다.
        f_parcels = pool.submit(_fetch_layer, "LP_PA_CBND_BUBUN", box, key, domain) if config.api_key("building_hub") else None
        f_bldg = pool.submit(_fetch_layer, "LT_C_BLDGINFO", box, key, domain)
        f_stations = pool.submit(fetch_fire_stations, view, key)
        f_pois = pool.submit(fetch_fire_prone_pois, wide, key)
        spbd, over_a = f_spbd.result()
        bldg, over_b = f_bldg.result()
        # 소방서·업소는 참고 정보라 실패해도 지도는 보여 주고, 빠졌다는 사실을 알린다.
        extra: dict[str, list[dict[str, Any]] | None] = {}
        complete = True
        for label, fut in (("소방서", f_stations), ("업소", f_pois)):
            try:
                extra[label] = fut.result()
            except RuntimeError as exc:
                extra[label] = None
                complete = False
                notices.append(f"{label} 위치를 받지 못했습니다: {exc}")
        parcels: list[dict[str, Any]] = []
        if f_parcels:
            try:
                parcels, over_c = f_parcels.result()
                if over_c:
                    notices.append("필지가 많아 지적도를 쓰지 못했습니다. 더 확대하면 대장을 더 정확히 찾습니다.")
            except RuntimeError as exc:
                complete = False
                notices.append(f"지적도를 받지 못해 대장을 덜 찾았을 수 있습니다: {exc}")
    if over_a or over_b:
        payload = too_many()
        _remember(_VIEWPORT_CACHE, cache_key, payload)
        return payload

    records = merge_layers(spbd, bldg)
    attach_parcels(records, parcels)
    dongs, hub_status = bldg_hub_service.load_dongs([numbers[0] for r in records if (numbers := _numbers(r))])
    if hub_status["message"]:
        notices.append(hub_status["message"])
    features = build_features(records, view, extra["소방서"] or [], extra["업소"], dongs)
    payload = {
        "buildings": {"type": "FeatureCollection", "features": features},
        "stations": extra["소방서"] or [],
        "meta": {
            "total_buildings": len(features),
            "fire_poi_total": sum(f["properties"]["fire_poi_count"] or 0 for f in features),
            "building_hub": hub_status["state"],
            "parcels": {
                "buildings": sum("parcel" in r for r in records),
                "same_as_management_number": sum(str(r["sp"].get("bd_mgt_sn") or "")[:19] == r["parcel"].get("pnu") for r in records if "parcel" in r),
            },
            "notices": notices,
            "elapsed_sec": round(time.perf_counter() - t0, 2),
        },
    }
    # 일부가 빠진 결과는 저장하지 않아야 다음 조회에서 다시 시도한다.
    if complete and hub_status["state"] != "error":
        _remember(_VIEWPORT_CACHE, cache_key, payload)
    return payload
