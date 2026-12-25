"""Shared basket encoder and PCY k=2. The CLI rebuilds the map models."""
from __future__ import annotations

import csv
import gzip
import time
from collections import Counter
from collections.abc import Iterator
from datetime import datetime
from itertools import combinations
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"

SKIP_VALUES = {
    "",
    "미상",
    "미상(발화원인)",
    "해당없음",
    "기타",
    "기타(발화원인)",
    "기타 조",
    "기타 즙",
    "기타(건물구조조코드)",
    "기타(건물구조즙코드)",
    "N",
}

# 조치원읍 지도 건물 및 환경 시뮬레이터와 1:1 매핑 가능한 아이템 집합
TARGET_USAGES = (
    "단독주택",
    "공동주택",
    "음식점",
    "판매시설",
    "일반업무",
    "공장시설",
    "창고시설",
    "교육시설",
)

ROOF_NORMALIZE = {
    "슬라브가": "슬라브가",
    "샌드위치패널": "샌드위치패널",
    "스레트가": "스레트가",
    "와가": "기와",
    "한식기와": "기와",
    "시멘트기와": "기와",
}

MATCHABLE_ITEMS: set[str] = {
    # 장소대 / 장소중
    "장소대:주거",
    "장소대:생활서비스",
    "장소대:판매,업무시설",
    "장소대:산업시설",
    "장소대:교육시설",
    *(f"장소중:{u}" for u in TARGET_USAGES),
    # 건물 구조(기둥벽 / 지붕)
    "구조(기둥벽):철근콘크리트조",
    "구조(기둥벽):벽돌조",
    "구조(기둥벽):철골조",
    "구조(기둥벽):샌드위치패널조",
    "구조(기둥벽):목조",
    "구조(지붕):슬라브가",
    "구조(지붕):샌드위치패널",
    "구조(지붕):스레트가",
    "구조(지붕):기와",
    # 건물 규모 / 출동 도착
    "건물규모:저층(1~2)",
    "건물규모:중층(3~5)",
    "건물규모:고층(6+)",
    "출동도착:7분이상",
    "출동도착:7분미만",
    # 실시간 환경 조건 (시간대 / 계절 / 습도)
    "시간대:심야(00-06)",
    "시간대:주간(06-18)",
    "시간대:야간(18-24)",
    "계절:봄",
    "계절:여름",
    "계절:가을",
    "계절:겨울",
    "습도:건조(<30)",
    "습도:보통(30-60)",
    "습도:습함(60+)",
}


def to_float(val: str | None) -> float | None:
    try:
        return float((val or "").replace(",", "").strip())
    except ValueError:
        return None


def parse_dt(val: str | None) -> datetime | None:
    v = (val or "").strip()
    if not v:
        return None
    if v.isdigit():
        try:
            if len(v) >= 14:
                return datetime.strptime(v[:14], "%Y%m%d%H%M%S")
            if len(v) == 12:
                return datetime.strptime(v, "%Y%m%d%H%M")
        except ValueError:
            return None
    try:
        return datetime.strptime(v[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def col(row: dict[str, str], new_key: str, old_key: str) -> str:
    val = row.get(new_key)
    if val is None:
        val = row.get(old_key)
    return (val or "").strip()


def resolve_nfds_path() -> Path:
    from scripts.dataset import dataset
    return dataset()


def iter_nfds_rows(nfds_path: Path) -> Iterator[dict[str, str]]:
    """단일 CSV/.csv.gz 또는 연도별 CSV 폴더를 순회하며 컬럼명을 대문자로 정규화해 반환한다."""
    if nfds_path.is_dir():
        files = sorted(nfds_path.glob("*.csv"))
    else:
        files = [nfds_path]

    for fpath in files:
        is_legacy_cp949 = "20231231" in fpath.name
        enc = "cp949" if is_legacy_cp949 else "utf-8-sig"
        opener = (
            gzip.open(fpath, "rt", encoding=enc, errors="replace", newline="")
            if fpath.suffix == ".gz"
            else open(fpath, encoding=enc, errors="replace", newline="")
        )
        with opener as f:
            reader = csv.DictReader(f)
            if reader.fieldnames:
                reader.fieldnames = [h.strip().upper() for h in reader.fieldnames]
            for row in reader:
                yield row


def build_pre_fire_basket(row: dict[str, str]) -> set[str]:
    """CSV 한 행에서 지도 건물·환경과 매칭 가능한 사전 관측 아이템 장바구니를 생성한다."""
    items: set[str] = set()

    place_l = col(row, "FCLT_PLC_LCLSF_NM", "장소대분류")
    place_m = col(row, "FCLT_PLC_MCLSF_NM", "장소중분류")
    if place_l == "교육시설" and place_m in {"학교", "연구,학원"}:
        place_m = "교육시설"
    if place_l:
        candidate = f"장소대:{place_l}"
        if candidate in MATCHABLE_ITEMS:
            items.add(candidate)
    if place_m:
        candidate = f"장소중:{place_m}"
        if candidate in MATCHABLE_ITEMS:
            items.add(candidate)

    wall = col(row, "BLDG_STRCTR_NM", "건물구조조")
    if wall:
        candidate = f"구조(기둥벽):{wall}"
        if candidate in MATCHABLE_ITEMS:
            items.add(candidate)

    roof_raw = col(row, "BLDG_SRTRF_NM", "건물구조즙")
    roof_norm = ROOF_NORMALIZE.get(roof_raw)
    if roof_norm:
        items.add(f"구조(지붕):{roof_norm}")

    height = to_float(col(row, "GRND_NOFL", "건물층수(지상)"))
    if height is not None and height >= 1:
        items.add(
            "건물규모:"
            + ("저층(1~2)" if height <= 2 else "중층(3~5)" if height <= 5 else "고층(6+)")
        )

    dt = parse_dt(col(row, "RCPT_DT", "접수일시"))
    if dt:
        items.add(
            "시간대:"
            + ("심야(00-06)" if dt.hour < 6 else "주간(06-18)" if dt.hour < 18 else "야간(18-24)")
        )
        items.add(
            "계절:"
            + (
                "겨울"
                if dt.month in (12, 1, 2)
                else "봄"
                if dt.month <= 5
                else "여름"
                if dt.month <= 8
                else "가을"
            )
        )
        arr = parse_dt(col(row, "GRNDS_ARVL_DT", "도착일시"))
        if arr and arr >= dt:
            mins = (arr - dt).total_seconds() / 60.0
            items.add("출동도착:" + ("7분이상" if mins >= 7.0 else "7분미만"))

    hum = to_float(col(row, "HR_UNIT_HUM", "습도"))
    if hum is not None and hum > 0:
        items.add(
            "습도:"
            + ("건조(<30)" if hum < 30 else "보통(30-60)" if hum < 60 else "습함(60+)")
        )

    return items


# ───────────────────── PCY 단독 알고리즘 (k=2, 해시 버킷 + 비트맵 가지치기) ─────────────────────
def pair_hash(a: int, b: int, n_buckets: int) -> int:
    return (a * 10007 + b) % n_buckets


def pcy(
    baskets: list[tuple[int, ...]],
    min_count: int,
    n_buckets: int = 32_771,
) -> tuple[dict[tuple[int, ...], int], dict[str, Any]]:
    """PCY (Park-Chen-Yu) 단독 k=2 마이닝 (Pass 1 해시·비트맵 -> Pass 2 L2)."""
    t0 = time.perf_counter()

    # [Pass 1] 단일 아이템 C1 카운트 + 모든 2-쌍을 해시 버킷에 누적
    c1: Counter[int] = Counter()
    bucket = [0] * n_buckets
    for b in baskets:
        c1.update(b)
        for a, c in combinations(b, 2):
            bucket[pair_hash(a, c, n_buckets)] += 1

    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    frequent: dict[tuple[int, ...], int] = {(i,): c1[i] for i in l1}

    # 비트맵 생성 후 (a in L1 and c in L1 and bitmap[h(a,c)] == 1) 인 2-쌍만 C2 후보로 채택
    bitmap = [c >= min_count for c in bucket]
    naive_c2_pairs = len(l1) * (len(l1) - 1) // 2
    cand2 = {(a, c) for a, c in combinations(l1, 2) if bitmap[pair_hash(a, c, n_buckets)]}

    # [Pass 2] 가지치기된 C2 후보만 카운트하여 빈발 2-항목 쌍 L2 확정 (k=2)
    l1set = set(l1)
    c2: Counter[tuple[int, int]] = Counter()
    for b in baskets:
        fb = [i for i in b if i in l1set]
        for p in combinations(fb, 2):
            if p in cand2:
                c2[p] += 1
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    frequent.update(l2)

    c2_reduction = round(1.0 - (len(cand2) / naive_c2_pairs), 4) if naive_c2_pairs else 0.0
    stats: dict[str, Any] = {
        "algorithm": "PCY",
        "max_k": 2,
        "n_buckets": n_buckets,
        "c1_items": len(c1),
        "l1_frequent_items": len(l1),
        "naive_c2_pairs": naive_c2_pairs,
        "bitmap_frequent_buckets": sum(bitmap),
        "c2_candidates": len(cand2),
        "l2_frequent_pairs": len(l2),
        "c2_reduction": c2_reduction,
        "seconds": round(time.perf_counter() - t0, 3),
    }
    return frequent, stats


def is_valid_composite_rule(items: tuple[str, ...]) -> bool:
    """동어반복(장소대+장소중 동시 포함)을 배제하고 k=2 건물·환경 복합 쌍만 허용한다."""
    if len(items) != 2:
        return False
    has_place_l = any(i.startswith("장소대:") for i in items)
    has_place_m = any(i.startswith("장소중:") for i in items)
    if has_place_l and has_place_m:
        return False
    has_building_attr = any(i.startswith(("장소대:", "장소중:", "구조(", "건물규모:")) for i in items)
    return has_building_attr


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT_DIR))
    from scripts.mine_pcy_bonferroni_rules import mine_bonferroni_rules
    mine_bonferroni_rules()
