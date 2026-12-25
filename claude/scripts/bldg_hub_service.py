"""국토교통부 건축HUB 건축물대장(표제부) 조회와 법정동 단위 캐시.

- 건물이 선 필지 번호의 앞 10자리(시군구 5 + 법정동 5)로 그 동의 표제부를 한꺼번에 받아 둔다.
- 받은 동은 메모리와 디스크(data/bldg_hub_cache)에 저장해 다시 묻지 않는다.
- 건물과 대장을 잇는 데 확신이 없으면(한 필지에 여러 동이 있고 이름도 안 맞으면) 후보가 모두 같은 값만 쓴다.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
import threading
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

from scripts import config

ROOT_DIR = Path(__file__).resolve().parent.parent
API_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
HTTP_HEADERS = {"User-Agent": "FireRiskMap/2.0"}
PAGE_SIZE, MAX_PAGES = 100, 25
CACHE_VERSION = "v2"  # 저장하는 항목이 바뀌면 올린다

# 도로명주소의 건물관리번호는 처음 붙을 때의 행정구역 번호를 그대로 갖고 있다. 지적도를 쓰지 못할 때만 이 표로 바꾼다.
OLD_SIGUNGU = {"44730": "36110", "47720": "27720"}  # 충남 연기군 → 세종, 경북 군위군 → 대구 군위군
OLD_SIDO = {"42": "51", "45": "52"}  # 강원도 → 강원특별자치도, 전라북도 → 전북특별자치도

DongKey = tuple[str, str]
FIELDS = ("built_year", "use", "use_detail", "structure", "structure_detail", "roof", "roof_detail", "floors", "total_area")

_LOCK = threading.Lock()
_MEMORY: OrderedDict[DongKey, dict[str, Any]] = OrderedDict()
_FETCH_LOCKS: dict[DongKey, threading.Lock] = {}
MAX_MEMORY = 128


def _cache_dir() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent / "bldg_hub_cache"
    else:
        base = ROOT_DIR / "data" / "bldg_hub_cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


def parse_year(day: str | None) -> int | None:
    s = (day or "").strip()
    if len(s) >= 4 and s[:4].isdigit() and 1900 <= int(s[:4]) <= date.today().year:
        return int(s[:4])
    return None


def norm(s: str | None) -> str:
    return re.sub(r"[\s()·\-]+", "", s or "").lower()


def road_token(address: str | None) -> str:
    """'서울특별시 종로구 삼청로 37 (세종로)' → '삼청로 37'. 건물번호가 다르면 다른 값이 된다."""
    m = re.search(r"([가-힣0-9]+(?:로|길))\s*(\d+(?:-\d+)?)", (address or "").split("(")[0])
    return f"{m.group(1)} {m.group(2)}" if m else ""


def _number(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def simplify(it: dict[str, Any]) -> dict[str, Any]:
    def text(key: str) -> str:
        return str(it.get(key) or "").strip()

    return {
        "lot": f"{text('sigunguCd')}{text('bjdongCd')}{text('platGbCd') or '0'}{text('bun').zfill(4)}{text('ji').zfill(4)}",
        "road": road_token(text("newPlatPlc")),
        "name": text("bldNm"),
        "dong": text("dongNm"),
        "built_year": parse_year(text("useAprDay")),
        "use": text("mainPurpsCdNm") or None,
        "use_detail": text("etcPurps") or None,
        "structure": text("strctCdNm") or None,
        "structure_detail": text("etcStrct") or None,
        "roof": text("roofCdNm") or None,
        "roof_detail": text("etcRoof") or None,
        "floors": int(_number(it.get("grndFlrCnt"))) or None,
        "total_area": _number(it.get("totArea")) or None,
    }


def fetch_dong(key: DongKey, api_key: str) -> tuple[list[dict[str, Any]], bool]:
    """(표제부 목록, 다 받았는지)."""
    records: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        query = urllib.parse.urlencode(
            {"serviceKey": api_key, "sigunguCd": key[0], "bjdongCd": key[1], "numOfRows": PAGE_SIZE, "pageNo": page, "_type": "json"}
        )
        req = urllib.request.Request(f"{API_URL}?{query}", headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        header = payload.get("response", {}).get("header", {})
        if str(header.get("resultCode")) not in ("00", "0"):
            raise RuntimeError(f"건축HUB 응답 오류: {header.get('resultMsg') or header.get('resultCode')}")
        body = payload["response"].get("body") or {}
        items = (body.get("items") or {}) if isinstance(body.get("items"), dict) else {}
        rows = items.get("item") or []
        rows = [rows] if isinstance(rows, dict) else rows
        records += [simplify(r) for r in rows]
        if not rows or len(records) >= int(body.get("totalCount") or 0):
            return records, True
    return records, False


def index_dong(records: list[dict[str, Any]], complete: bool) -> dict[str, Any]:
    by_lot: dict[str, list[dict[str, Any]]] = {}
    by_road: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_lot.setdefault(r["lot"], []).append(r)
        if r["road"]:
            by_road.setdefault(r["road"], []).append(r)
    return {"by_lot": by_lot, "by_road": by_road, "count": len(records), "complete": complete}


def get_dong(key: DongKey, api_key: str) -> dict[str, Any]:
    with _LOCK:
        if key in _MEMORY:
            _MEMORY.move_to_end(key)
            return _MEMORY[key]
        lock = _FETCH_LOCKS.setdefault(key, threading.Lock())
    with lock:
        with _LOCK:
            if key in _MEMORY:
                return _MEMORY[key]
        path = _cache_dir() / f"{key[0]}_{key[1]}_{CACHE_VERSION}.json.gz"
        saved = None
        if path.is_file():
            try:
                with gzip.open(path, "rt", encoding="utf-8") as f:
                    saved = json.load(f)
            except (OSError, ValueError, EOFError):
                saved = None
        if saved is None:
            records, complete = fetch_dong(key, api_key)
            saved = {"records": records, "complete": complete}
            if records:
                with gzip.open(path, "wt", encoding="utf-8") as f:
                    json.dump(saved, f, ensure_ascii=False, separators=(",", ":"))
        found = index_dong(saved["records"], saved["complete"])
        with _LOCK:
            _MEMORY[key] = found
            while len(_MEMORY) > MAX_MEMORY:
                _MEMORY.popitem(last=False)
        return found


def dong_key(number: str) -> DongKey | None:
    """필지 번호(PNU)나 건물관리번호의 앞 10자리 → (시군구, 법정동)."""
    if len(number) < 19 or not number[:19].isdigit():
        return None
    sigungu = number[:5]
    return OLD_SIGUNGU.get(sigungu, OLD_SIDO.get(sigungu[:2], sigungu[:2]) + sigungu[2:]), number[5:10]


def load_dongs(numbers: list[str]) -> tuple[dict[DongKey, dict[str, Any]], dict[str, Any]]:
    """화면에 나온 건물들의 법정동을 모두 받아 온다. (동별 색인, 상태). 상태는 화면에 그대로 알린다."""
    api_key = config.api_key("building_hub")
    if not api_key:
        return {}, {"state": "no_key", "message": "건축HUB 키(BLDG_HUB_API_KEY)가 없어 지붕·세부 용도를 확인하지 못했습니다."}
    keys = sorted({k for k in map(dong_key, numbers) if k})
    dongs: dict[DongKey, dict[str, Any]] = {}
    errors: list[str] = []
    if keys:
        with ThreadPoolExecutor(max_workers=min(6, len(keys))) as pool:
            for key, fut in {k: pool.submit(get_dong, k, api_key) for k in keys}.items():
                try:
                    dongs[key] = fut.result()
                except Exception as exc:  # 한 동이 실패해도 나머지는 쓴다
                    errors.append(config.mask_keys(str(exc)))
    if errors:
        return dongs, {"state": "error", "message": f"건축HUB 조회 실패 {len(errors)}/{len(keys)}개 동: {errors[0]}"}
    partial = sum(not d["complete"] for d in dongs.values())
    if partial:
        return dongs, {"state": "partial", "message": f"건물이 많은 {partial}개 동은 대장을 {PAGE_SIZE * MAX_PAGES:,}건까지만 확인했습니다."}
    return dongs, {"state": "ok", "message": ""}


def consensus(records: list[dict[str, Any]]) -> dict[str, Any]:
    """후보 대장들이 모두 같은 값을 적은 항목만 남긴다."""
    out: dict[str, Any] = {}
    for field in FIELDS:
        values = {r[field] for r in records}
        out[field] = values.pop() if len(values) == 1 else None
    return out


def match_record(
    dongs: dict[DongKey, dict[str, Any]], numbers: list[str], road: str, number: str, name: str, dong_name: str
) -> dict[str, Any] | None:
    """numbers: 대장을 찾을 번호들. 지적도의 필지 번호가 먼저이고, 없을 때만 건물관리번호를 쓴다."""
    token = f"{road} {number}" if road and number else ""
    candidates: list[dict[str, Any]] = []
    for n in numbers:
        key = dong_key(n)
        found = dongs.get(key) if key else None
        if not found or key is None:
            continue
        # 건물관리번호·PNU의 11번째 자리: 1 = 대지, 2 = 산  /  건축HUB: 0 = 대지, 1 = 산
        land = {"1": "0", "2": "1"}.get(n[10])
        candidates = found["by_lot"].get(f"{key[0]}{key[1]}{land}{n[11:19]}", []) if land else []
        if not candidates and token:
            candidates = found["by_road"].get(token, [])
        if candidates:
            break
    if len(candidates) <= 1:
        return candidates[0] if candidates else None

    # 한 필지에 여러 동: 이름과 동 이름이 정확히 같은 것 → 도로명 건물번호가 같은 것 순으로 좁힌다.
    q_name, q_dong = norm(name), norm(dong_name)
    exact = [c for c in candidates if q_dong and norm(c["dong"]) == q_dong and (not q_name or norm(c["name"]) == q_name)]
    if not exact and q_name and not q_dong:
        exact = [c for c in candidates if norm(c["name"]) == q_name and not norm(c["dong"])]
    if not exact and token:
        exact = [c for c in candidates if c["road"] == token]
    return consensus(exact or candidates)
