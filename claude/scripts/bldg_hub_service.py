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
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any, NoReturn

from scripts import building_codes, config
from scripts.fire_data import NEIGHBORHOOD_ITEM

ROOT_DIR = Path(__file__).resolve().parent.parent
API_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
HTTP_HEADERS = {"User-Agent": "FireRiskMap/2.0"}
PAGE_SIZE, MAX_PAGES = 100, 300  # 한 번에 받을 수 있는 최대, 한 동에서 받는 최대. 대장이 가장 많은 동(서울 신림동)이 17,795건이다
CACHE_VERSION = "v5"  # 저장하는 항목이 바뀌면 올린다
CACHE_SECONDS = 30 * 86_400

# 도로명주소의 건물관리번호는 처음 붙을 때의 행정구역 번호를 그대로 갖고 있다. 지적도를 쓰지 못할 때만 이 표로 바꾼다.
OLD_SIGUNGU = {"44730": "36110", "47720": "27720"}  # 충남 연기군 → 세종, 경북 군위군 → 대구 군위군
OLD_SIDO = {"42": "51", "45": "52"}  # 강원도 → 강원특별자치도, 전라북도 → 전북특별자치도

DongKey = tuple[str, str]

_LOCK = threading.Lock()
_MEMORY: OrderedDict[DongKey, dict[str, Any]] = OrderedDict()
_FETCH_LOCKS: dict[DongKey, threading.Lock] = {}
MAX_RECORDS = 150_000  # 메모리에 두는 대장의 수 (약 200MB). 넘으면 오래 쓰지 않은 동부터 지운다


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


LASTING = {"10", "11", "12", "20", "22", "30", "31", "32", "33"}  # 다시 물어도 같은 답이 오는 오류
WAITS = (0.7, 1.5, 3.0)  # 다시 묻기 전에 쉬는 시간(초)
GAP = 0.07  # 요청과 요청 사이의 최소 간격(초). 1초에 15번쯤 보냈을 때 알아볼 수 없는 답이 섞여 왔다
PATIENCE = 15  # 이만큼 지나면 다시 묻지 않는다(초)


class TryAgain(RuntimeError):
    """요청이 몰렸거나 포털이 잠깐 답하지 못함. 조금 쉬면 풀린다."""


def _parse(raw: str) -> dict[str, Any]:
    """정상 응답의 본문. 오류는 XML로 오기도 하고, 'response'가 없는 JSON으로 오기도 한다
    (2026년 12월 26일 실제 키로 조회했을 때 다섯 동이 한꺼번에 이렇게 답했고, 3초 뒤에는 정상이었다)."""
    try:
        answer = json.loads(raw)["response"]
        header = answer["header"]
        if str(header["resultCode"]).zfill(2) == "00":
            return answer.get("body") or {}
    except (ValueError, KeyError, TypeError):
        pass
    code = re.search(r"(?:returnReasonCode|resultCode)\W+(\d+)", raw)
    text = re.search(r"(?:returnAuthMsg|errMsg|resultMsg)[\">:\s]+([^\"<>{}]+)", raw)
    _fail(code.group(1).zfill(2) if code else "", text.group(1).strip() if text else "공공데이터포털의 답을 읽을 수 없습니다")


def _fail(code: str, text: str) -> NoReturn:
    message = HUB_ERRORS.get(code, text)
    if code == "22":
        config.pause("building_hub", message)
    raise (RuntimeError if code in LASTING else TryAgain)(f"건축HUB 응답 오류: {message}")


_TURN = threading.Lock()
_next_turn = 0.0


def _wait_turn(rest: float = 0.0) -> None:
    """모든 요청이 GAP만큼 떨어져 나가게 차례를 기다린다. rest를 주면 그만큼은 다른 요청도 보내지 않는다."""
    global _next_turn
    with _TURN:
        start = max(time.monotonic() + rest, _next_turn)
        _next_turn = start + GAP
    time.sleep(max(0.0, start - time.monotonic()))


def _ask(url: str) -> dict[str, Any]:
    req, started = urllib.request.Request(url, headers=HTTP_HEADERS), time.monotonic()
    for wait in (0.0, *WAITS):
        if wait and time.monotonic() - started > PATIENCE:
            break
        _wait_turn(wait)
        try:
            try:
                with urllib.request.urlopen(req, timeout=12) as resp:
                    raw = resp.read()
            except urllib.error.HTTPError as exc:  # 오류 코드가 본문에 들어 있을 수 있다
                raw = exc.read()
                if not raw.strip().startswith((b"{", b"<")):
                    if exc.code in (401, 403):
                        _fail("30", "")
                    raise TryAgain(f"건축HUB 응답 오류: HTTP {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError) as exc:
                raise TryAgain("건축HUB에 연결하지 못했습니다") from exc
            return _parse(raw.decode("utf-8", errors="replace"))
        except TryAgain as exc:
            last = exc
    raise last


def fetch_dong(key: DongKey, api_key: str) -> tuple[list[dict[str, Any]], bool]:
    """(표제부 목록, 다 받았는지). 첫 쪽에 적힌 전체 건수를 보고 나머지 쪽을 함께 받는다."""
    config.check_pause("building_hub")
    if "%" in api_key:  # 포털의 Encoding 키를 넣은 경우. 그대로 쓰면 두 번 인코딩되어 '등록되지 않은 키'가 된다
        api_key = urllib.parse.unquote(api_key)

    def page(number: int) -> tuple[list[dict[str, Any]], int]:
        query = urllib.parse.urlencode(
            {"serviceKey": api_key, "sigunguCd": key[0], "bjdongCd": key[1], "numOfRows": PAGE_SIZE, "pageNo": number, "_type": "json"}
        )
        body = _ask(f"{API_URL}?{query}")
        items = (body.get("items") or {}) if isinstance(body.get("items"), dict) else {}
        rows = items.get("item") or []
        return [simplify(r) for r in ([rows] if isinstance(rows, dict) else rows)], int(body.get("totalCount") or 0)

    records, total = page(1)
    pages = -(-total // PAGE_SIZE)
    if records and pages > 1:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for rows, _ in pool.map(page, range(2, min(pages, MAX_PAGES) + 1)):
                records += rows
    return records, pages <= MAX_PAGES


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
            while len(_MEMORY) > 1 and sum(d["count"] for d in _MEMORY.values()) > MAX_RECORDS:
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
        return dongs, {"state": "error", "message": f"건축물대장을 {len(keys)}개 동 가운데 {len(errors)}개 동에서 받지 못했습니다. {errors[0]}"}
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


APART = 2  # 도형의 넓이와 대장의 건축면적이 이만큼(배) 넘게 다르면, 같은 대지에 있다는 것만으로 같은 건물이라고 보지 않는다
SURE = "사용승인일·연면적이 같은 대장"


def link_ledgers(buildings: list[dict[str, Any]], dongs: dict[DongKey, dict[str, Any]]) -> list[tuple[dict[str, Any] | None, str]]:
    """건물마다 (대장의 값, 이은 근거).

    buildings의 칸: numbers(필지 번호와 건물관리번호), road('세종로 24'), name, dong, use(용도 항목), day와 area(브이월드에 적힌 사용승인일·연면적), footprint(도형 넓이).

    표제부 한 건은 건물 한 동이라서 대장 한 건은 건물 하나에만 붙인다. 근거가 확실한 것부터 차례로 붙이고, 붙인 대장은 그 뒤의 모든 차례에서 뺀다.
    1. 사용승인일과 연면적이 브이월드 값과 모두 같다. 두 자료가 같은 대장을 가리킨다는 뜻이다.
    2. 동 이름이나 건물 이름이 같다.
    3. 사용승인일과 연면적 가운데 견줄 수 있는 하나가 같다.
    4. 같은 대지에 있다. 대장이 여럿이던 대지에서 하나만 남았을 때는 크기까지 맞아야 쓴다. 건축면적이 없어 크기를 견줄 수 없으면 붙이지 않는다.
    2번부터는 사용승인일, 연면적, 용도 가운데 하나라도 브이월드 값과 다른 대장을 쓰지 않는다. 건축면적이 도형의 넓이와 APART배 넘게 다른 것과,
    크기를 견줄 수 없는데 이름이 다른 것도 쓰지 않는다. 동 이름까지 같을 때만 크기를 따지지 않는다. 건물 이름은 한 대지의 여러 건물이 함께 쓴다.
    근거가 똑같은 대장이 여럿이면 모두 같은 값만 쓴다.
    한 대장에 건물이 여럿 걸리면 도형의 넓이가 건축면적과 가장 가까운 건물에 붙이고, 견줄 넓이가 없으면 아무 데도 붙이지 않는다.
    창고나 차고가 안채의 대장을 가져가지 않게 하려는 것이다.
    """
    sites = [on_site(b, dongs) for b in buildings]
    out: list[tuple[dict[str, Any] | None, str]] = [(None, "") for _ in buildings]
    taken: set[int] = set()

    def compare(b: dict[str, Any], r: dict[str, Any]) -> dict[str, bool]:
        """서로 견줄 수 있는 칸마다 같은지."""
        checks = {}
        if b["day"] and r["day"]:
            checks["사용승인일"] = b["day"] == r["day"]
        if b["area"] and r["total_area"]:
            checks["연면적"] = abs(b["area"] - r["total_area"]) < 1
        return checks

    def fits(b: dict[str, Any], r: dict[str, Any]) -> bool:
        use = building_codes.use_items(building_codes.use_from_name(r["use"]))
        return all(compare(b, r).values()) and not (b["use"] and use and b["use"] != use)

    def same_name(b: dict[str, Any], r: dict[str, Any]) -> bool:
        if b["dong"]:
            return norm(r["dong"]) == norm(b["dong"]) and (not b["name"] or norm(r["name"]) == norm(b["name"]))
        return bool(b["name"]) and norm(r["name"]) == norm(b["name"]) and not norm(r["dong"])

    def near(b: dict[str, Any], r: dict[str, Any]) -> bool:
        """크기가 맞나. 건축면적이 없어 견줄 수 없으면 이름이 서로 다르지 않아야 한다."""
        if r["arch_area"]:
            return 1 / APART <= b["footprint"] / r["arch_area"] <= APART
        return not (b["name"] and r["name"] and norm(b["name"]) != norm(r["name"]) or b["dong"] and r["dong"] and norm(b["dong"]) != norm(r["dong"]))

    def size(r: dict[str, Any]) -> float | None:
        """여러 건물이 한 대장을 두고 겹칠 때 견줄 넓이. 건축면적이 없으면 한 층의 평균 면적으로 어림한다."""
        return r["arch_area"] or (r["total_area"] / r["floors"] if r["total_area"] and r["floors"] else None)

    def settle(options: dict[int, list[dict[str, Any]]], reason: Callable[[int, dict[str, Any]], str]) -> None:
        """건물마다의 후보에서 고른다. 후보가 하나인 건물끼리 같은 대장을 두고 겹치면 크기가 가장 가까운 건물에 붙인다."""
        claims: dict[int, tuple[dict[str, Any], list[int]]] = {}
        for i, found in options.items():
            if len(found) > 1:
                found = [r for r in found if same_name(buildings[i], r)] or found
            if len(found) > 1:
                out[i] = shared_values(found), f"{reason(i, found[0])} {len(found)}건에서 같은 값만"
            elif found:
                claims.setdefault(id(found[0]), (found[0], []))[1].append(i)
        for record, wanted in claims.values():
            if len(wanted) > 1:
                gaps = sorted((abs(buildings[i]["footprint"] - size(record)), i) for i in wanted) if size(record) else [(0, 0), (0, 0)]
                wanted = [gaps[0][1]] if gaps[0][0] < gaps[1][0] else []
            for i in wanted:
                out[i] = record, reason(i, record)
                taken.add(id(record))

    def left(accept: Callable[[dict[str, Any], dict[str, Any]], bool]) -> dict[int, list[dict[str, Any]]]:
        """아직 대장을 찾지 못한 건물마다, 아직 붙이지 않은 대장 가운데 조건에 맞는 것."""
        return {i: [r for r in site if id(r) not in taken and accept(b, r)] for i, (b, site) in enumerate(zip(buildings, sites)) if not out[i][0]}

    settle(left(lambda b, r: len(checks := compare(b, r)) == 2 and all(checks.values())), lambda i, r: SURE)
    settle(left(lambda b, r: fits(b, r) and same_name(b, r) and (bool(b["dong"]) or near(b, r))), lambda i, r: "이름이 같은 대장")
    settle(left(lambda b, r: fits(b, r) and near(b, r) and bool(compare(b, r))), lambda i, r: f"{next(iter(compare(buildings[i], r)))}이 같은 대장")
    rest = left(lambda b, r: fits(b, r) and near(b, r))
    # 여럿 가운데 하나만 남았는데 크기를 견줄 수 없으면, 남았다는 것만으로 이 건물의 대장이라고 하지 않는다. 대장이 없는 창고일 수 있다
    rest = {i: found if len(found) != 1 or len(sites[i]) == 1 or found[0]["arch_area"] else [] for i, found in rest.items()}
    settle(rest, lambda i, r: "같은 주소의 하나뿐인 대장" if len(sites[i]) == 1 else "크기가 맞는 하나뿐인 대장" if len(rest[i]) == 1 else "같은 대지의 대장")
    whole = Counter(id(r) for r, _ in out if r)
    out = [(None, "") if r and whole[id(r)] > 1 else (r, why) for r, why in out]  # 마지막 확인: 대장 한 건이 두 건물에 걸려 있으면 어느 쪽에도 붙이지 않는다
    return [(None, "같은 대지의 대장이 다른 건물 것이거나 값이 달라 쓰지 않음") if site and not found else (found, why) for site, (found, why) in zip(sites, out)]
