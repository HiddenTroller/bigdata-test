"""국토교통부 건축HUB 건축물대장(표제부) 조회와 법정동 단위 캐시.

- 브이월드 건물관리번호 앞 10자리(시군구 5 + 법정동 5)로 그 동의 표제부를 한꺼번에 받아 둔다.
- 받은 동은 메모리와 디스크(data/bldg_hub_cache)에 30일 동안 저장해 같은 동을 다시 묻지 않는다.
- 건물과 대장을 잇는 데 확신이 없으면(한 필지에 여러 동이 있고 이름도 안 맞으면) 후보가 모두 같은 값만 쓴다.
"""

from __future__ import annotations

import gzip
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

from scripts import config

ROOT_DIR = Path(__file__).resolve().parent.parent
API_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
HTTP_HEADERS = {"User-Agent": "FireRiskMap/2.0"}
PAGE_SIZE, MAX_PAGES = 100, 25
CACHE_VERSION = "v3"  # 저장하는 항목이 바뀌면 올린다
CACHE_SECONDS = 30 * 86_400

# 세종시 출범 전 충남 연기군 번호로 남아 있는 건물
OLD_SIGUNGU = {"44730": "36110"}

DongKey = tuple[str, str]
FIELDS = ("built_year", "use", "use_detail", "structure", "structure_detail", "roof", "roof_detail", "floors", "total_area", "lot_address")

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
        "lot_address": text("platPlc") or None,  # 지번 주소
    }


# 공공데이터포털 공통 오류 코드 (https://www.data.go.kr/tcs/dss/selectErrCodePopupView.do)
HUB_ERRORS = {
    "20": "이 키에는 건축HUB 건축물대장정보 서비스 권한이 없습니다. 공공데이터포털에서 활용신청을 확인하세요.",
    "22": "오늘 쓸 수 있는 요청 수를 넘었습니다. 내일 다시 시도하세요.",
    "23": "짧은 시간에 요청이 몰렸습니다. 잠시 뒤 다시 시도하세요.",
    "30": "등록되지 않은 키입니다. 공공데이터포털의 일반 인증키를 .env의 BLDG_HUB_API_KEY에 넣었는지, 활용신청이 끝났는지 확인하세요.",
    "31": "사용 기간이 지난 키입니다. 공공데이터포털에서 연장하세요.",
}


def _parse(raw: str) -> dict[str, Any]:
    """정상 응답의 JSON. 키 오류는 JSON을 달라고 해도 XML로 오므로 따로 읽는다."""
    try:
        payload = json.loads(raw)
    except ValueError:
        code = re.search(r"<returnReasonCode>(\d+)<", raw)
        text = re.search(r"<(?:returnAuthMsg|errMsg)>([^<]+)<", raw)
        _fail(code.group(1).zfill(2) if code else "", text.group(1) if text else "응답을 읽을 수 없습니다")
    header = payload.get("response", {}).get("header", {})
    code = str(header.get("resultCode", ""))
    if code.zfill(2) != "00":
        _fail(code.zfill(2), str(header.get("resultMsg") or code))
    return payload["response"].get("body") or {}


class TooFast(RuntimeError):
    """초당 요청 수를 넘음. 잠깐 쉬면 풀린다."""


def _fail(code: str, text: str) -> NoReturn:
    message = HUB_ERRORS.get(code, text)
    if code == "22":
        config.pause("building_hub", message)
    raise (TooFast if code == "23" else RuntimeError)(f"건축HUB 응답 오류: {message}")


def _ask(url: str) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=HTTP_HEADERS)
    for wait in (0.7, 1.5, None):
        try:
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    raw = resp.read()
            except urllib.error.HTTPError as exc:  # 오류 코드가 본문에 들어 있을 수 있다
                raw = exc.read()
                if not raw.strip().startswith((b"{", b"<")):
                    raise RuntimeError(f"건축HUB 응답 오류: HTTP {exc.code}") from exc
            return _parse(raw.decode("utf-8", errors="replace"))
        except TooFast:
            if wait is None:
                raise
            time.sleep(wait)
    raise AssertionError("여기에는 오지 않는다")


def fetch_dong(key: DongKey, api_key: str) -> tuple[list[dict[str, Any]], bool]:
    """(표제부 목록, 다 받았는지)."""
    config.check_pause("building_hub")
    if "%" in api_key:  # 포털의 Encoding 키를 넣은 경우. 그대로 쓰면 두 번 인코딩되어 '등록되지 않은 키'가 된다
        api_key = urllib.parse.unquote(api_key)
    records: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        query = urllib.parse.urlencode(
            {"serviceKey": api_key, "sigunguCd": key[0], "bjdongCd": key[1], "numOfRows": PAGE_SIZE, "pageNo": page, "_type": "json"}
        )
        body = _ask(f"{API_URL}?{query}")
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
        if path.is_file() and time.time() - path.stat().st_mtime < CACHE_SECONDS:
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


def dong_key(building_id: str) -> DongKey | None:
    if len(building_id) >= 19 and building_id[:19].isdigit():
        return OLD_SIGUNGU.get(building_id[:5], building_id[:5]), building_id[5:10]
    return None


def load_dongs(building_ids: list[str]) -> tuple[dict[DongKey, dict[str, Any]], dict[str, Any]]:
    """화면에 나온 건물들의 법정동을 모두 받아 온다. (동별 색인, 상태). 상태는 화면에 그대로 알린다."""
    api_key = config.api_key("building_hub")
    if not api_key:
        return {}, {"state": "no_key", "message": "건축HUB 키(BLDG_HUB_API_KEY)가 없어 지붕·세부 용도를 확인하지 못했습니다."}
    keys = sorted({k for k in map(dong_key, building_ids) if k})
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
    dongs: dict[DongKey, dict[str, Any]], building_id: str, road: str, number: str, name: str, dong_name: str
) -> dict[str, Any] | None:
    key = dong_key(building_id)
    found = dongs.get(key) if key else None
    if not found or key is None:
        return None
    # 건물관리번호·PNU의 11번째 자리: 1 = 대지, 2 = 산  /  건축HUB: 0 = 대지, 1 = 산
    land = {"1": "0", "2": "1"}.get(building_id[10])
    token = f"{road} {number}" if road and number else ""
    candidates = found["by_lot"].get(f"{key[0]}{key[1]}{land}{building_id[11:19]}", []) if land else []
    if not candidates and token:
        candidates = found["by_road"].get(token, [])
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
