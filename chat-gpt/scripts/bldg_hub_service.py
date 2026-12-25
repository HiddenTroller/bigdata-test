"""국토교통부 건축HUB(건축물대장정보 서비스) 표제부 API 연동 및 법정동 단위 캐싱 모듈.

- 브이월드 `bd_mgt_sn` 앞 10자리(`sigunguCd` + `bjdongCd`)를 추출해 법정동 단위로 `getBrTitleInfo` 일괄 조회
- 조회한 법정동은 메모리 LRU + 로컬 디스크(`.json.gz`)에 캐싱해 재조회 비용을 줄인다
- 실측 지붕 재질(`roofCdNm` + `etcRoof` -> PCY 규칙 표준 지붕명), 실측 사용승인일(`useAprDay`),
  실측 주구조(`strctCdNm` + `etcStrct`), 실측 주용도(`mainPurpsCdNm`)를 제공한다.
"""

from __future__ import annotations

import gzip
from datetime import date
import time
import json
import os
import re
import sys
import threading
import urllib.parse
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
IS_FROZEN = getattr(sys, "frozen", False)
BLDG_HUB_URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrTitleInfo"
HTTP_HEADERS = {"User-Agent": "FireRiskMapBldgHub/1.0"}

# 구 행정구역 코드 -> 현행 시군구 코드 매핑 (예: 구 충남 연기군 44730 -> 세종시 36110)
OLD_SIGUNGU_REMAP: dict[str, str] = {
    "44730": "36110",
}

_MEM_LOCK = threading.Lock()
_DONG_MEM_CACHE: OrderedDict[tuple[str, str], dict[str, Any]] = OrderedDict()
_DONG_FETCH_LOCKS: dict[tuple[str, str], threading.Lock] = {}
MAX_MEM_DONGS = 128


def _get_cache_dir() -> Path:
    if IS_FROZEN:
        base = Path(sys.executable).resolve().parent / "bldg_hub_cache"
    else:
        base = ROOT_DIR / "data" / "bldg_hub_cache"
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base
    except OSError:
        import tempfile

        fallback = Path(tempfile.gettempdir()) / "fire_risk_bldg_hub_cache"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def load_bldg_hub_key() -> str:
    """시스템 환경변수 또는 외부 .env 파일에서 BLDG_HUB_API_KEY(또는 FIRE_API_KEY)를 읽어온다."""
    from scripts import vworld_service

    env_vals, _ = vworld_service.read_external_env()
    for key in ("BLDG_HUB_API_KEY", "DATA_GO_KR_API_KEY", "FIRE_API_KEY"):
        value = vworld_service.configured_key(os.environ.get(key) or env_vals.get(key) or "")
        if value:
            return value
    return ""


def normalize_hub_roof(roof_cd_nm: str, etc_roof: str) -> str | None:
    """건축HUB 지붕코드명·기타지붕 텍스트를 PCY 표준 지붕 분류로 정규화한다."""
    combined = f"{roof_cd_nm or ''} {etc_roof or ''}".strip()
    if not combined:
        return None
    if any(k in combined for k in ("샌드위치", "판넬", "패널", "조립식")):
        return "샌드위치패널"
    if any(k in combined for k in ("스레트", "스레이트", "슬레이트")):
        return "스레트가"
    if "기와" in combined:
        return "기와"
    if any(k in combined for k in ("콘크리트", "슬라브", "스라브", "라멘", "철근")):
        return "슬라브가"
    return None


def normalize_hub_structure(strct_cd_nm: str, etc_strct: str) -> str | None:
    """건축HUB 구조명·기타구조를 표준 주구조로 정규화한다."""
    combined = f"{strct_cd_nm or ''} {etc_strct or ''}".strip()
    if not combined:
        return None
    if any(k in combined for k in ("샌드위치", "판넬", "패널")):
        return "경량철골조(샌드위치패널)"
    if "목조" in combined or "목구조" in combined or "통나무" in combined:
        return "일반목구조"
    if "철골" in combined and "철근콘크리트" not in combined:
        return "일반철골조"
    if any(k in combined for k in ("벽돌", "조적", "블록", "시멘트벽돌", "연와")):
        return "벽돌조"
    if any(k in combined for k in ("철근콘크리트", "철골철근콘크리트", "프리캐스트", "PC")):
        return "철근콘크리트조"
    return None


def _norm_text(s: str) -> str:
    return re.sub(r"[\s()·\-]+", "", (s or "").strip()).lower()


def _extract_road_token(new_plat_plc: str) -> str:
    """'서울특별시 종로구 삼청로 37 (세종로)' -> '삼청로 37' 형태로 도로명+건물번호 추출."""
    s = (new_plat_plc or "").split("(")[0].strip()
    m = re.search(r"([가-힣0-9]+(?:로|길)\s*\d+(?:-\d+)?)", s)
    if m:
        return _norm_text(m.group(1))
    return ""


def _parse_apr_year(use_apr_day: str) -> int | None:
    s = (use_apr_day or "").strip()
    if len(s) >= 4 and s[:4].isdigit():
        yr = int(s[:4])
        if 1900 <= yr <= date.today().year:
            return yr
    return None


def _simplify_item(it: dict[str, Any]) -> dict[str, Any]:
    roof_cd_nm = (it.get("roofCdNm") or "").strip()
    etc_roof = (it.get("etcRoof") or "").strip()
    strct_cd_nm = (it.get("strctCdNm") or "").strip()
    etc_strct = (it.get("etcStrct") or "").strip()
    use_apr_day = (it.get("useAprDay") or "").strip()
    bld_nm = (it.get("bldNm") or "").strip()
    dong_nm = (it.get("dongNm") or "").strip()
    new_plat = (it.get("newPlatPlc") or "").strip()
    try:
        tot_area = float(it.get("totArea") or 0)
    except (TypeError, ValueError):
        tot_area = 0.0
    try:
        grnd_flr = int(float(it.get("grndFlrCnt") or 0))
    except (TypeError, ValueError):
        grnd_flr = 0

    return {
        "sigunguCd": str(it.get("sigunguCd") or "").strip(),
        "bjdongCd": str(it.get("bjdongCd") or "").strip(),
        "platGbCd": str(it.get("platGbCd") or "0").strip(),
        "bun": str(it.get("bun") or "").strip().zfill(4),
        "ji": str(it.get("ji") or "").strip().zfill(4),
        "bld_nm": bld_nm,
        "dong_nm": dong_nm,
        "road_tok": _extract_road_token(new_plat),
        "roof": normalize_hub_roof(roof_cd_nm, etc_roof),
        "roof_raw": etc_roof or roof_cd_nm,
        "structure": normalize_hub_structure(strct_cd_nm, etc_strct),
        "built_year": _parse_apr_year(use_apr_day),
        "grnd_flr": grnd_flr,
        "tot_area": tot_area,
        "purps": (it.get("mainPurpsCdNm") or "").strip(),
    }


def _build_dong_lookup(records: list[dict[str, Any]]) -> dict[str, Any]:
    by_lot: dict[str, list[dict[str, Any]]] = {}
    by_road: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        lot_key = f"{rec['sigunguCd']}{rec['bjdongCd']}{rec['platGbCd']}{rec['bun']}{rec['ji']}"
        by_lot.setdefault(lot_key, []).append(rec)
        if rec["road_tok"]:
            by_road.setdefault(rec["road_tok"], []).append(rec)
    return {"count": len(records), "by_lot": by_lot, "by_road": by_road}


def _fetch_dong_from_api(sigungu_cd: str, bjdong_cd: str, api_key: str) -> list[dict[str, Any]]:
    all_items: list[dict[str, Any]] = []
    max_pages = 25  # BldRgstHubService는 페이지당 최대 100건 반환 -> 최대 2,500건 수집
    for page in range(1, max_pages + 1):
        params = urllib.parse.urlencode({
            "serviceKey": api_key,
            "sigunguCd": sigungu_cd,
            "bjdongCd": bjdong_cd,
            "numOfRows": "100",
            "pageNo": str(page),
            "_type": "json",
        })
        url = f"{BLDG_HUB_URL}?{params}"
        req = urllib.request.Request(url, headers=HTTP_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        header = payload.get("response", {}).get("header", {})
        if str(header.get("resultCode")) not in ("00", "0"):
            raise RuntimeError("건축HUB 조회 오류")
        body = payload.get("response", {}).get("body", {})
        total_count = int(body.get("totalCount") or 0)
        items_obj = body.get("items") or {}
        if isinstance(items_obj, str) or not items_obj:
            break
        raw_items = items_obj.get("item") or []
        if isinstance(raw_items, dict):
            raw_items = [raw_items]
        if not raw_items:
            break
        for it in raw_items:
            all_items.append(_simplify_item(it))
        if len(all_items) >= total_count:
            break
    if len(all_items) < total_count:
        raise RuntimeError("건축HUB 조회 미완료")
    return all_items


def get_dong_index(sigungu_cd: str, bjdong_cd: str, api_key: str) -> dict[str, Any] | None:
    """법정동(sigunguCd, bjdongCd)의 건축HUB 표제부 인덱스를 메모리/디스크 캐시 또는 API에서 반환한다."""
    key = (sigungu_cd, bjdong_cd)
    with _MEM_LOCK:
        if key in _DONG_MEM_CACHE:
            _DONG_MEM_CACHE.move_to_end(key)
            return _DONG_MEM_CACHE[key]
        dong_lock = _DONG_FETCH_LOCKS.setdefault(key, threading.Lock())

    with dong_lock:
        with _MEM_LOCK:
            if key in _DONG_MEM_CACHE:
                _DONG_MEM_CACHE.move_to_end(key)
                return _DONG_MEM_CACHE[key]

        cache_file = _get_cache_dir() / f"{sigungu_cd}_{bjdong_cd}.json.gz"
        records: list[dict[str, Any]] | None = None
        if cache_file.is_file() and time.time() - cache_file.stat().st_mtime < 86400:
            try:
                with gzip.open(cache_file, "rt", encoding="utf-8") as f:
                    records = json.load(f)
            except Exception:
                records = None

        if records is None:
            if not api_key:
                return None
            try:
                records = _fetch_dong_from_api(sigungu_cd, bjdong_cd, api_key)
                if records:
                    try:
                        with gzip.open(cache_file, "wt", encoding="utf-8") as f:
                            json.dump(records, f, ensure_ascii=False, separators=(",", ":"))
                    except OSError:
                        pass
            except Exception:
                return None

        lookup = _build_dong_lookup(records)
        with _MEM_LOCK:
            _DONG_MEM_CACHE[key] = lookup
            if len(_DONG_MEM_CACHE) > MAX_MEM_DONGS:
                _DONG_MEM_CACHE.popitem(last=False)
        return lookup


def prefetch_dongs_for_spbd(spbd_raw: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """SPBD 피처 목록의 `bd_mgt_sn`에서 법정동 코드들을 추출해 병렬로 일괄 로드한다."""
    api_key = load_bldg_hub_key()
    if not api_key:
        return {}

    dong_keys: set[tuple[str, str]] = set()
    for feat in spbd_raw:
        props = feat.get("properties") or {}
        sn = str(props.get("bd_mgt_sn") or props.get("BD_MGT_SN") or "").strip()
        if len(sn) >= 19 and sn[:10].isdigit():
            sgg = OLD_SIGUNGU_REMAP.get(sn[:5], sn[:5])
            dong_keys.add((sgg, sn[5:10]))

    if not dong_keys:
        return {}

    result: dict[tuple[str, str], dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(6, len(dong_keys))) as pool:
        futs = {dk: pool.submit(get_dong_index, dk[0], dk[1], api_key) for dk in dong_keys}
        for dk, fut in futs.items():
            try:
                idx = fut.result()
                if idx is not None:
                    result[dk] = idx
            except Exception:
                continue
    return result


def match_building_hub_record(
    dong_indexes: dict[tuple[str, str], dict[str, Any]],
    bd_mgt_sn: str,
    rd_nm: str,
    buld_no: str,
    bld_nm: str,
    dong_nm: str,
) -> dict[str, Any] | None:
    """단일 건물에 대응하는 건축HUB 표제부 실측 레코드를 탐색한다."""
    if not dong_indexes:
        return None

    cands: list[dict[str, Any]] = []
    road_tok = _norm_text(f"{rd_nm} {buld_no}") if rd_nm and buld_no else ""
    q_full = _norm_text(f"{bld_nm} {dong_nm}")
    q_dong = _norm_text(dong_nm)
    q_bld = _norm_text(bld_nm)

    if len(bd_mgt_sn) >= 19 and bd_mgt_sn[:19].isdigit():
        sgg = OLD_SIGUNGU_REMAP.get(bd_mgt_sn[:5], bd_mgt_sn[:5])
        bjd = bd_mgt_sn[5:10]
        idx = dong_indexes.get((sgg, bjd))
        if idx:
            daeji_cd = bd_mgt_sn[10]
            plat_gb = "0" if daeji_cd == "1" else ("1" if daeji_cd == "2" else "0")
            lot_key = f"{sgg}{bjd}{plat_gb}{bd_mgt_sn[11:19]}"
            cands = idx["by_lot"].get(lot_key) or []
            if not cands and road_tok:
                cands = idx["by_road"].get(road_tok) or []
    elif q_full or q_bld:
        # BLDGINFO 단독 보완 건물(bd_mgt_sn 미보유)은 로드된 법정동 인덱스에서 건물명+동명으로 매칭
        for idx in dong_indexes.values():
            for lot_list in idx["by_lot"].values():
                for rec in lot_list:
                    c_full = _norm_text(f"{rec['bld_nm']} {rec['dong_nm']}")
                    if q_full and c_full == q_full:
                        cands.append(rec)
                    elif q_bld and q_dong and _norm_text(rec["bld_nm"]) == q_bld and _norm_text(rec["dong_nm"]) == q_dong:
                        cands.append(rec)

    if not cands:
        return None
    if len(cands) == 1:
        return cands[0]

    # 동일 필지 내 다수 건물(예: 경복궁, 아파트 단지)일 때 건물명·동명·도로명번호로 정밀 매칭
    q_full = _norm_text(f"{bld_nm} {dong_nm}")
    q_dong = _norm_text(dong_nm)
    q_bld = _norm_text(bld_nm)

    def _score_cand(c: dict[str, Any]) -> tuple[int, int, int, float]:
        c_full = _norm_text(f"{c['bld_nm']} {c['dong_nm']}")
        c_dong = _norm_text(c["dong_nm"])
        c_bld = _norm_text(c["bld_nm"])
        name_hit = 0
        if q_full and c_full == q_full:
            name_hit = 4
        elif q_dong and (c_dong == q_dong or q_dong in c_full or (c_bld and q_dong in c_bld)):
            name_hit = 3
        elif q_bld and c_bld and (c_bld == q_bld or q_bld in c_full):
            name_hit = 2
        road_hit = 1 if (road_tok and c["road_tok"] == road_tok) else 0
        has_roof = 1 if c["roof"] else 0
        return (name_hit, road_hit, has_roof, c["tot_area"])

    ordered = sorted(cands, key=_score_cand, reverse=True)
    # Area and data completeness cannot identify a building on a shared parcel.
    first, second = (_score_cand(r)[:2] for r in ordered[:2])
    return ordered[0] if any(first) and first != second else None
