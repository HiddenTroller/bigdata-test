"""국토교통부 건축HUB 건축물대장(표제부) 조회와 법정동 단위 캐시.

- 건물이 선 필지 번호의 앞 10자리(시군구 5 + 법정동 5)로 그 동의 표제부를 한꺼번에 받아 둔다.
- 받은 동은 메모리와 디스크(data/bldg_hub_cache)에 30일 동안 저장해 같은 동을 다시 묻지 않는다.
- 건물과 대장을 잇는 방법은 link_ledgers에 있다. 한 동으로 좁히지 못하면 같은 대지의 대장이 모두 같은 값만 쓴다.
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
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

from scripts import building_codes, config
from scripts.fire_data import NEIGHBORHOOD_ITEM

ROOT_DIR = Path(__file__).resolve().parent.parent
API_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
HTTP_HEADERS = {"User-Agent": "FireRiskMap/2.0"}
PAGE_SIZE, MAX_PAGES = 100, 25
CACHE_VERSION = "v4"  # 저장하는 항목이 바뀌면 올린다
CACHE_SECONDS = 30 * 86_400

# 도로명주소의 건물관리번호는 처음 붙을 때의 행정구역 번호를 그대로 갖고 있다. 지적도를 쓰지 못할 때만 이 표로 바꾼다.
OLD_SIGUNGU = {"44730": "36110", "47720": "27720"}  # 충남 연기군 → 세종, 경북 군위군 → 대구 군위군
OLD_SIDO = {"42": "51", "45": "52"}  # 강원도 → 강원특별자치도, 전라북도 → 전북특별자치도

DongKey = tuple[str, str]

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
        "day": text("useAprDay"),
        "built_year": parse_year(text("useAprDay")),
        "use": text("mainPurpsCdNm") or None,
        "use_detail": text("etcPurps") or None,
        "structure": text("strctCdNm") or None,
        "structure_detail": text("etcStrct") or None,
        "roof": text("roofCdNm") or None,
        "roof_detail": text("etcRoof") or None,
        "floors": int(_number(it.get("grndFlrCnt"))) or None,
        "total_area": _number(it.get("totArea")) or None,
        "arch_area": _number(it.get("archArea")) or None,  # 건축면적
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


# ───────────── 건물과 대장 잇기 ─────────────
def shared_values(records: list[dict[str, Any]]) -> dict[str, Any]:
    """여러 대장이 모두 같은 값을 적은 칸만 남긴다. 이름이 달라도 화재 통계에서 같은 분류면(일반철골·경량철골 → 철골조) 그 분류를 쓴다."""
    if len(records) == 1:
        return records[0]

    def same(values: Iterable[Any]) -> Any:
        found = set(values)
        return found.pop() if len(found) == 1 else None

    out = {k: same(r[k] for r in records) for k in ("built_year", "floors", "total_area", "lot_address", "use", "use_detail", "structure", "structure_detail", "roof", "roof_detail")}
    for name, detail, item in (("structure", "structure_detail", building_codes.wall_item), ("roof", "roof_detail", building_codes.roof_item)):
        if out[name] is None or out[detail] is None:
            agreed = same(item(r[name], r[detail]) for r in records)
            out[name], out[detail] = agreed.split(":", 1)[1] if agreed else None, None
    if out["use"] is None and same(building_codes.use_items(building_codes.use_from_name(r["use"])) for r in records) == (NEIGHBORHOOD_ITEM,):
        out["use"] = "근린생활시설"
    return out


def on_site(building: dict[str, Any], dongs: dict[DongKey, dict[str, Any]]) -> list[dict[str, Any]]:
    """같은 대지에 있는 대장들. 도로명주소가 똑같은 것이 먼저이고, 없으면 지번이 같은 것."""
    token = building["road"]
    lots = [(key, f"{key[0]}{key[1]}{land}{number[11:19]}") for number in building["numbers"] if (key := dong_key(number)) and (land := {"1": "0", "2": "1"}.get(number[10]))]
    if token:  # 번호의 11번째 자리: 1 = 대지, 2 = 산  /  건축HUB: 0 = 대지, 1 = 산
        for key, _ in lots:
            if found := dongs.get(key, {}).get("by_road", {}).get(token):
                mine = {lot for _, lot in lots}
                return [r for r in found if r["lot"] in mine] or found
    for key, lot in lots:
        # 지번은 같은데 도로명주소가 다르게 적힌 대장은 다른 건물이다
        found = [r for r in dongs.get(key, {}).get("by_lot", {}).get(lot, []) if not (token and r["road"] and r["road"] != token)]
        if found:
            return found
    return []


def link_ledgers(buildings: list[dict[str, Any]], dongs: dict[DongKey, dict[str, Any]]) -> list[tuple[dict[str, Any] | None, str]]:
    """건물마다 (대장의 값, 이은 근거).

    buildings의 칸: numbers(필지 번호와 건물관리번호), road('세종로 24'), name, dong, day와 area(브이월드에 적힌 사용승인일·연면적), footprint(도형 넓이).
    1. 같은 대지의 대장 가운데 사용승인일과 연면적이 브이월드 값과 똑같은 것. 같은 대장이라는 뜻이다.
    2. 동 이름이나 건물 이름이 똑같은 것.
    3. 대지에 대장이 하나뿐이면 그것. 건물이 여럿이면 건축면적이 가장 가까운 건물에만 붙인다. 창고나 차고가 안채의 대장을 가져가지 않게 하려는 것이다.
    4. 여러 개면 모두 같은 값만.
    """
    sites = [on_site(b, dongs) for b in buildings]
    out: list[tuple[dict[str, Any] | None, str]] = [(None, "") for _ in buildings]
    owned: set[int] = set()

    def equal(b: dict[str, Any], r: dict[str, Any]) -> dict[str, bool]:
        """서로 견줄 수 있는 칸마다 같은지."""
        checks = {}
        if b["day"] and r["day"]:
            checks["사용승인일"] = b["day"] == r["day"]
        if b["area"] and r["total_area"]:
            checks["연면적"] = abs(b["area"] - r["total_area"]) < 1
        return checks

    for i, (b, site) in enumerate(zip(buildings, sites)):
        same = [r for r in site if (checks := equal(b, r)) and all(checks.values())]
        named = [r for r in site if b["dong"] and norm(r["dong"]) == norm(b["dong"]) and (not b["name"] or norm(r["name"]) == norm(b["name"]))]
        if not named and b["name"] and not b["dong"]:
            named = [r for r in site if norm(r["name"]) == norm(b["name"]) and not norm(r["dong"])]
        found, why = (same, "·".join(equal(b, same[0]))) if same else (named, "이름")
        if found:
            out[i] = (shared_values(found), f"{why}이 같은 대장" + (f" {len(found)}건에서 같은 값만" if len(found) > 1 else ""))
            owned |= {id(r) for r in found} if len(found) == 1 else set()

    alone: dict[int, list[int]] = {}
    for i, site in enumerate(sites):
        if len(site) == 1 and not out[i][1]:
            alone.setdefault(id(site[0]), []).append(i)
        elif len(site) > 1 and not out[i][1]:
            out[i] = (shared_values(site), f"같은 대지의 대장 {len(site)}건에서 같은 값만")
    for key, members in alone.items():
        record = sites[members[0]][0]
        size = record["arch_area"] or (record["total_area"] / record["floors"] if record["total_area"] and record["floors"] else None)
        fits = [i for i in members for checks in [equal(buildings[i], record)] if any(checks.values()) or not checks]
        if key in owned:
            fits = []
        elif len(fits) > 1:
            fits = [min(fits, key=lambda i: abs(buildings[i]["footprint"] - size))] if size else []
        for i in members:
            out[i] = (record, "같은 주소의 하나뿐인 대장") if i in fits else (None, "같은 대지의 대장이 다른 건물 것이라 쓰지 않음")
    return out
