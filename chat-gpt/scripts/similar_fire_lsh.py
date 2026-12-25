"""본페로니 검증 PCY 규칙 + MinHash · LSH 기반 유사 과거 화재 사례 및 지역 화재 이력 탐색 모듈.

교재(Mining of Massive Datasets) 1장(본페로니 원리) · 3장(MinHash & LSH) · 6장(PCY) 결합 파이프라인:
1) PCY(k=2) + 본페로니 다중검정 보정을 통과한 타깃별 규칙을 특징(Shingle/Token)으로 확장
2) 소방청 6개년(2020-2025) 건축물 화재 중 출동도착 제외 후 3개 이상 품목이 있는 사건을 40-해시 MinHash 서명으로 압축하고
   20개 밴드 × 2행(b=20, r=2) LSH 버킷에 인덱싱
3) 브이월드 건물 클릭 시:
   - 도로명주소(시도·시군구·읍면동/관할센터) 기반 해당 지역의 실제 유사 화재 이력 조회
   - LSH 후보군 고속 추출 후 자카드 유사도(Jaccard) 및 MinHash 추정 유사도 기반 전국 유사 대형 화재 Top 3 반환
"""

from __future__ import annotations

import csv
import gzip
import json
import os
import random
import sys
import threading
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

IS_FROZEN = getattr(sys, "frozen", False)
ROOT_DIR = Path(__file__).resolve().parent.parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", ROOT_DIR)).resolve()

MERSENNE_PRIME = (1 << 31) - 1  # 2,147,483,647
NUM_HASHES = 40
NUM_BANDS = 20
ROWS_PER_BAND = NUM_HASHES // NUM_BANDS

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

ROOF_NORMALIZE = {
    "슬라브가": "슬라브가",
    "샌드위치패널": "샌드위치패널",
    "스레트가": "스레트가",
    "와가": "기와",
    "한식기와": "기와",
    "시멘트기와": "기와",
}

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

MATCHABLE_ITEMS: set[str] = {
    "장소대:주거",
    "장소대:생활서비스",
    "장소대:판매,업무시설",
    "장소대:산업시설",
    "장소대:교육시설",
    *(f"장소중:{u}" for u in TARGET_USAGES),
    "구조(기둥벽):철근콘크리트조",
    "구조(기둥벽):벽돌조",
    "구조(기둥벽):철골조",
    "구조(기둥벽):샌드위치패널조",
    "구조(기둥벽):목조",
    "구조(지붕):슬라브가",
    "구조(지붕):샌드위치패널",
    "구조(지붕):스레트가",
    "구조(지붕):기와",
    "건물규모:저층(1~2)",
    "건물규모:중층(3~5)",
    "건물규모:고층(6+)",
    "출동도착:7분이상",
    "출동도착:7분미만",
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

PROVINCE_ALIASES: dict[str, tuple[str, ...]] = {
    "서울특별시": ("서울특별시", "서울시", "서울"),
    "부산광역시": ("부산광역시", "부산시", "부산"),
    "대구광역시": ("대구광역시", "대구시", "대구"),
    "인천광역시": ("인천광역시", "인천시", "인천"),
    "광주광역시": ("광주광역시", "광주시", "광주"),
    "대전광역시": ("대전광역시", "대전시", "대전"),
    "울산광역시": ("울산광역시", "울산시", "울산"),
    "세종특별자치시": ("세종특별자치시", "세종시", "세종"),
    "경기도": ("경기도", "경기"),
    "강원특별자치도": ("강원특별자치도", "강원도", "강원"),
    "충청북도": ("충청북도", "충북"),
    "충청남도": ("충청남도", "충남"),
    "전북특별자치도": ("전북특별자치도", "전라북도", "전북"),
    "전라남도": ("전라남도", "전남"),
    "경상북도": ("경상북도", "경북"),
    "경상남도": ("경상남도", "경남"),
    "제주특별자치도": ("제주특별자치도", "제주시", "제주도", "제주"),
}

CSV_CTPV_NORMALIZE: dict[str, str] = {
    "강원도": "강원특별자치도",
    "전라북도": "전북특별자치도",
}


def _to_float(val: str | None) -> float | None:
    try:
        return float((val or "").replace(",", "").strip())
    except ValueError:
        return None


def _parse_dt(val: str | None) -> datetime | None:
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


def _clean(val: str | None) -> str:
    s = (val or "").strip()
    return "" if s in SKIP_VALUES else s


def _format_damage_krw(thousand_krw: int) -> str:
    """천원 단위 재산피해액을 읽기 쉬운 한국어 금액으로 변환한다."""
    if thousand_krw <= 0:
        return "기록액 0원"
    if thousand_krw < 10:
        return f"{thousand_krw:,}천원"
    man = thousand_krw / 10.0  # 만원 단위
    if man >= 10000:
        eok = man / 10000.0
        return f"{eok:.1f}억원"
    return f"{round(man):,}만원"


def _resolve_data_file(rel_name: str) -> Path:
    for base in (BUNDLE_DIR / "data", ROOT_DIR / "data"):
        p = base / rel_name
        if p.exists():
            return p
    raise FileNotFoundError(f"데이터 파일을 찾을 수 없습니다: {rel_name}")


def _build_row_basket(row: dict[str, str]) -> tuple[set[str], datetime | None]:
    from scripts.mine_pcy_rules import build_pre_fire_basket
    return ({t for t in build_pre_fire_basket(row) if not t.startswith("출동도착:")},
            _parse_dt(row.get("RCPT_DT")))


class SimilarFireLSHIndex:
    """소방청 6개년 건축물 화재에 대한 본페로니 특징 확장 + MinHash · LSH 및 지역 인덱스."""

    def __init__(self) -> None:
        t0 = time.perf_counter()
        bonf_path = _resolve_data_file("jochiwon_pcy_bonferroni_rules.json")
        bonf_data = json.loads(bonf_path.read_text(encoding="utf-8"))
        self.bonf_rules: list[dict[str, Any]] = bonf_data.get("rules", [])
        if not self.bonf_rules or bonf_data["metadata"].get("version") != 2:
            raise ValueError("규칙 자료 형식 오류")
        self.p95_prop_krw = int(bonf_data["metadata"]["p95_property_damage_thousand_krw"])

        # 어휘 사전(Vocabulary): 기본 아이템 + 본페로니 검증 규칙 토큰
        vocab_list = sorted(MATCHABLE_ITEMS)
        self.bonf_rule_pairs: list[tuple[str, str, str, float]] = []
        for idx, r in enumerate(self.bonf_rules):
            its = r.get("items") or []
            if len(its) == 2:
                tok = f"BONF#{idx:03d}"
                vocab_list.append(tok)
                self.bonf_rule_pairs.append((its[0], its[1], tok, 1.0))

        self.token_to_id: dict[str, int] = {tok: i for i, tok in enumerate(vocab_list)}
        self.id_to_token: list[str] = vocab_list
        self.bonf_pair_ids: list[tuple[int, int, int]] = [
            (self.token_to_id[a], self.token_to_id[b], self.token_to_id[tok])
            for a, b, tok, _ in self.bonf_rule_pairs
            if a in self.token_to_id and b in self.token_to_id
        ]

        # 아이템별 단일 적용 본페로니 규칙 빠른 역인덱스
        self.item_to_bonf: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for id_a, id_b, id_tok in self.bonf_pair_ids:
            self.item_to_bonf[id_a].append((id_b, id_tok))

        # MinHash 해시 함수 계수 (h_k(x) = (a_k * x + b_k) mod P) 및 아이템별 해시 테이블 사전 계산
        rng = random.Random(20261208)
        self.hash_coeffs: list[tuple[int, int]] = [
            (rng.randint(1, MERSENNE_PRIME - 1), rng.randint(0, MERSENNE_PRIME - 1))
            for _ in range(NUM_HASHES)
        ]
        n_vocab = len(vocab_list)
        self.item_hashes: list[tuple[int, ...]] = []
        for item_id in range(n_vocab):
            self.item_hashes.append(
                tuple((a * item_id + b) % MERSENNE_PRIME for a, b in self.hash_coeffs)
            )

        # 원본 6개년 CSV 로드 -> 고유 특징집합(Pattern) 단위 MinHash 서명 + LSH 밴드 버킷 구축
        from scripts.dataset import dataset
        csv_path = dataset()
        self.records: list[tuple[Any, ...]] = []
        self.pattern_sets: list[frozenset[int]] = []
        self.pattern_sigs: list[tuple[int, ...]] = []
        self.pattern_records: list[list[int]] = []
        pattern_map: dict[frozenset[int], int] = {}

        self.band_buckets: list[dict[tuple[int, ...], list[int]]] = [
            defaultdict(list) for _ in range(NUM_BANDS)
        ]
        self.by_ctpv_sgg: dict[tuple[str, str], list[int]] = defaultdict(list)
        self.by_ctpv: dict[str, list[int]] = defaultdict(list)
        self.known_sgg_by_ctpv: dict[str, set[str]] = defaultdict(set)

        with gzip.open(csv_path, "rt", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if (row.get("FIRE_TYPE_NM") or "").strip() != "건축,구조물":
                    continue
                base_items, dt = _build_row_basket(row)
                if len(base_items) < 3:
                    continue

                fset = self._encode_feature_ids(base_items)
                pid = pattern_map.get(fset)
                if pid is None:
                    pid = len(self.pattern_sets)
                    pattern_map[fset] = pid
                    sig = self._compute_minhash(fset)
                    self.pattern_sets.append(fset)
                    self.pattern_sigs.append(sig)
                    self.pattern_records.append([])
                    for b_idx in range(NUM_BANDS):
                        start = b_idx * ROWS_PER_BAND
                        band_key = sig[start : start + ROWS_PER_BAND]
                        self.band_buckets[b_idx][band_key].append(pid)

                raw_ctpv = (row.get("CTPV_NM") or "").strip()
                ctpv = CSV_CTPV_NORMALIZE.get(raw_ctpv, raw_ctpv)
                sgg = (row.get("SGG_NM") or "").strip()
                frstn = _clean(row.get("FRSTN_NM"))
                cntr = _clean(row.get("CNTR_NM"))
                prop_krw = int(_to_float(row.get("PRPT_DAM_AMT")) or 0)
                dth = int(_to_float(row.get("DTH_CNT")) or 0)
                inj = int(_to_float(row.get("INJPSN_CNT")) or 0)

                place_l_clean = _clean(row.get("FCLT_PLC_LCLSF_NM"))
                place_m_clean = _clean(row.get("FCLT_PLC_MCLSF_NM"))
                place_s_clean = _clean(row.get("FCLT_PLC_SCLSF_NM"))
                place_parts = [place_l_clean, place_m_clean, place_s_clean]
                place_str = " > ".join(p for p in place_parts if p) or "건축물"

                wall = _clean(row.get("BLDG_STRCTR_NM"))
                roof = _clean(row.get("BLDG_SRTRF_NM"))
                flr = _clean(row.get("GRND_NOFL"))
                struct_str = " / ".join(x for x in (wall, roof) if x) or "구조 미상"
                if flr:
                    struct_str = f"{struct_str} · 지상 {flr.split('.')[0]}층"

                cause_l = _clean(row.get("IGTN_DMNT_LCLSF_NM")) or "원인 미상"
                cause_s = _clean(row.get("IGTN_DMNT_SCLSF_NM"))
                igobj = _clean(row.get("FRST_IGOBJ_SCLSF_NM")) or _clean(row.get("FRST_IGOBJ_LCLSF_NM"))
                cause_str = f"{cause_l}({cause_s})" if cause_s and cause_s != cause_l else cause_l
                spread_str = _clean(row.get("CMBS_EXPOBJ_SCLSF_NM")) or _clean(row.get("CMBS_EXPOBJ_LCLSF_NM")) or "미상"
                dt_str = dt.strftime("%Y-%m-%d %H:%M") if dt else (row.get("RCPT_DT") or "")[:8]

                end = _parse_dt(row.get("PRFECT_POTFR_DT"))
                minutes = (end - dt).total_seconds() / 60 if dt and end and end >= dt else None
                rec_id = len(self.records)
                # 튜플로 경량 저장 (메모리 절감)
                self.records.append(
                    (
                        pid,        # 0: pattern_id
                        dt_str,     # 1: 발생일시
                        ctpv,       # 2: 시도
                        sgg,        # 3: 시군구
                        frstn,      # 4: 소방서
                        cntr,       # 5: 안전센터
                        place_str,  # 6: 장소분류
                        struct_str, # 7: 건물구조·층수
                        cause_str,  # 8: 발화요인
                        igobj,      # 9: 최초착화물
                        spread_str, # 10: 연소확대물
                        prop_krw,      # 11: 재산피해(천원)
                        dth,           # 12: 사망
                        inj,           # 13: 부상
                        place_l_clean, # 14: 장소대분류
                        place_m_clean, # 15: 장소중분류
                        place_s_clean, # 16: 장소소분류
                        minutes,       # 17: 접수 ~ 완진
                    )
                )
                self.pattern_records[pid].append(rec_id)
                if ctpv:
                    self.by_ctpv[ctpv].append(rec_id)
                    if sgg:
                        self.by_ctpv_sgg[(ctpv, sgg)].append(rec_id)
                        self.known_sgg_by_ctpv[ctpv].add(sgg)

        self.build_elapsed_sec = round(time.perf_counter() - t0, 3)

    def _encode_feature_ids(self, base_items: set[str]) -> frozenset[int]:
        ids = {self.token_to_id[it] for it in base_items if it in self.token_to_id}
        bonf_ids: set[int] = set()
        for id_a in ids:
            for id_b, id_tok in self.item_to_bonf.get(id_a, ()):
                if id_b in ids:
                    bonf_ids.add(id_tok)
        return frozenset(ids | bonf_ids)

    def _compute_minhash(self, fset: frozenset[int]) -> tuple[int, ...]:
        if not fset:
            return (MERSENNE_PRIME,) * NUM_HASHES
        ih = self.item_hashes
        it = iter(fset)
        first = list(ih[next(it)])
        for item_id in it:
            row_h = ih[item_id]
            for k in range(NUM_HASHES):
                v = row_h[k]
                if v < first[k]:
                    first[k] = v
        return tuple(first)

    def _parse_region(self, address: str, subdistrict: str, nearest_station: str) -> tuple[str, str, list[str]]:
        """브이월드 주소에서 (표준 시도명, 매칭 시군구명, 읍면동·센터 힌트 목록)을 추출한다."""
        addr = (address or "").strip()
        tokens = addr.split()
        ctpv = ""
        if tokens:
            first = tokens[0]
            for canon, aliases in PROVINCE_ALIASES.items():
                if first in aliases:
                    ctpv = canon
                    break
        if not ctpv:
            for canon, aliases in PROVINCE_ALIASES.items():
                if any(a in addr for a in aliases):
                    ctpv = canon
                    break

        sgg = ""
        if ctpv and ctpv != "세종특별자치시":
            known = self.known_sgg_by_ctpv.get(ctpv, set())
            if len(tokens) >= 3:
                two = f"{tokens[1]} {tokens[2]}"
                if two in known:
                    sgg = two
            if not sgg and len(tokens) >= 2 and tokens[1] in known:
                sgg = tokens[1]
            if not sgg:
                for cand in sorted(known, key=len, reverse=True):
                    if cand in addr:
                        sgg = cand
                        break

        raw_hints: list[str] = []
        for tok in tokens[1:4]:
            if tok.endswith(("읍", "면", "동")):
                raw_hints.append(tok)
        if subdistrict:
            raw_hints.append(subdistrict.strip())
        if nearest_station:
            st_clean = (
                nearest_station.replace("119안전센터", "")
                .replace("119지역대", "")
                .replace("소방서", "")
                .strip()
            )
            if st_clean:
                raw_hints.append(st_clean)

        hints: list[str] = []
        for h in raw_hints:
            stem = h
            for suffix in ("읍", "면", "동", "가", "리"):
                if len(stem) >= 3 and stem.endswith(suffix):
                    stem = stem[:-1]
                    break
            if len(stem) >= 2 and stem not in hints:
                hints.append(stem)
        return ctpv, sgg, hints

    def _is_major_case(self, rec: tuple[Any, ...]) -> bool:
        """소형 사고 제외 기준: 대형 재산피해(상위 5%, 약 3,795만원↑) 또는 중대 인명피해(사망 1명↑, 사상 2명↑, 또는 부상+1,000만원↑)."""
        prop_krw, dth, inj = rec[11], rec[12], rec[13]
        if prop_krw >= self.p95_prop_krw:
            return True
        if dth >= 1 or (dth + inj) >= 2:
            return True
        if inj >= 1 and prop_krw >= 10_000:
            return True
        return False

    def _build_purpose_matcher(
        self,
        usage: str,
        building_name: str,
        fire_poi_types: list[str],
        static_basket: list[str],
    ) -> tuple[str, Any]:
        """클릭한 건물과 동일한 목적(용도·세부목적)을 가진 화재 기록만 통과시키는 필터 함수를 생성한다."""
        nm = (building_name or "").strip()
        u = (usage or "").strip()
        poi_joined = " ".join(fire_poi_types or [])
        base_token = nm.split("(")[0].strip()
        is_station = (
            len(base_token) >= 2
            and (base_token.endswith("역") or "역 " in nm)
            and not base_token.endswith(("무역", "방역", "용역"))
        ) or any(k in nm for k in ("지하철", "전철", "터미널"))

        if "오피스텔" in nm:
            return "오피스텔", lambda r: r[16] == "오피스텔"
        if is_station or u == "역사·터미널":
            return "역사·터미널", lambda r: r[15] == "역사,터미널"
        if any(k in nm for k in ("호텔", "모텔", "여관", "펜션", "리조트", "숙박")):
            return "숙박시설", lambda r: r[15] == "숙박시설"
        if any(k in nm for k in ("병원", "요양병원", "의료원")):
            return "의료시설", lambda r: r[14] == "의료,복지시설"
        if any(
            k in nm
            for k in ("시청", "구청", "주민센터", "행정복지", "소방서", "안전센터", "치안센터", "파출소", "지구대", "경찰서", "우체국", "세무서", "법원")
        ):
            return "공공기관", lambda r: r[15] == "공공기관"

        if u == "단독주택":
            return "단독주택", lambda r: r[15] == "단독주택"
        if u == "공동주택":
            if "아파트" in nm:
                return "아파트", lambda r: r[15] == "공동주택" and "아파트" in r[16]
            return "공동주택", lambda r: r[15] == "공동주택"
        if u == "전통시장/상점가":
            return "전통시장·판매시설", lambda r: r[15] == "판매시설"
        if u == "교육연구시설":
            if any(k in nm for k in ("초등학교", "중학교", "고등학교", "대학교", "학교")):
                return "학교", lambda r: r[15] == "학교"
            return "교육·연구시설", lambda r: r[14] == "교육시설"
        if u in ("공장시설", "창고시설", "숙박시설", "의료시설", "운수시설"):
            return u, lambda r: r[15] == u or (u == "의료시설" and r[14] == "의료,복지시설")
        if u == "창고/공장시설":
            if "창고" in nm or "물류" in nm or "장소중:창고시설" in static_basket:
                return "창고시설", lambda r: r[15] == "창고시설"
            return "공장시설", lambda r: r[15] in {"공장시설", "작업장"}
        if u == "업무/공공시설":
            return "일반업무·빌딩", lambda r: r[14] == "판매,업무시설" and r[15] in {"일반업무", "공공기관"} and r[16] != "오피스텔"
        if u == "제1·2종 근린생활시설":
            has_dining = any(k in poi_joined for k in ("직화구이", "치킨", "중식", "주점", "음식점")) or any(
                k in nm for k in ("식당", "음식", "갈비", "회관", "치킨", "카페")
            )
            if has_dining:
                return "음식점", lambda r: r[15] == "음식점"
            return "근린생활·상가", lambda r: (r[14] == "생활서비스" and r[15] in {"일상서비스", "음식점"}) or (
                r[15] == "판매시설" and r[16] in {"상가빌딩", "기타 판매시설"}
            )

        for tok in static_basket:
            if tok.startswith("장소중:"):
                target_m = tok.split(":", 1)[1]
                if target_m == "교육시설":
                    return "교육시설", lambda r: r[14] == "교육시설"
                return target_m, lambda r, tm=target_m: r[15] == tm
        return "용도 제한 없음", lambda r: True

    def _format_record(
        self,
        rec_id: int,
        q_set: frozenset[int],
        q_sig: tuple[int, ...],
        is_same_region: bool,
    ) -> dict[str, Any]:
        rec = self.records[rec_id]
        pid = rec[0]
        c_set = self.pattern_sets[pid]
        c_sig = self.pattern_sigs[pid]
        inter = q_set & c_set
        union_len = len(q_set | c_set) or 1
        jaccard = len(inter) / union_len
        minhash_est = sum(1 for a, b in zip(q_sig, c_sig) if a == b) / NUM_HASHES

        matched_base = []
        matched_bonf_cnt = 0
        for tid in sorted(inter):
            tok = self.id_to_token[tid]
            if tok.startswith("BONF#"):
                matched_bonf_cnt += 1
            else:
                matched_base.append(tok)

        prop_krw = rec[11]
        dth, inj = rec[12], rec[13]
        cas_str = f"사망 {dth}명 · 부상 {inj}명" if (dth or inj) else (
            f"사망 {dth}명" if dth else f"부상 {inj}명" if inj else "인명피해 없음"
        )
        region_str = f"{rec[2]} {rec[3]}".strip()
        center_str = " · ".join(x for x in (rec[4], rec[5]) if x)
        return {
            "case_id": rec_id,
            "minutes": None if rec[17] is None else round(rec[17], 2),
            "date": rec[1],
            "region": region_str,
            "center": center_str,
            "place": rec[6],
            "structure": rec[7],
            "cause": rec[8],
            "ignition_obj": rec[9] or "미상",
            "spread": rec[10],
            "property_krw_thousand": prop_krw,
            "property_display": _format_damage_krw(prop_krw),
            "casualties": cas_str,
            "has_casualty": (dth + inj) > 0,
            "is_heavy_property": prop_krw >= self.p95_prop_krw,
            "jaccard": round(jaccard, 3),
            "minhash_est": round(minhash_est, 3),
            "matched_items": matched_base[:6],
            "matched_bonferroni_rules": matched_bonf_cnt,
            "is_same_region": is_same_region,
        }

    def query(
        self,
        static_basket: list[str],
        env_items: list[str],
        address: str = "",
        subdistrict: str = "",
        nearest_station: str = "",
        usage: str = "",
        building_name: str = "",
        fire_poi_types: list[str] | None = None,
        top_k: int = 3,
        prefer_casualty: bool = False,
        scope: str = "major",
        exact: bool = False,
        *, allow_fallback: bool = True,
    ) -> dict[str, Any]:
        if scope not in {"major", "all", "small", "quick"} or not 1 <= top_k <= 10:
            raise ValueError("사례 범위 또는 개수 오류")
        t0 = time.perf_counter()
        base_items = {it for it in (*static_basket, *env_items) if it in MATCHABLE_ITEMS}
        q_set = self._encode_feature_ids(base_items)
        q_sig = self._compute_minhash(q_set)
        q_bonf_cnt = sum(1 for tid in q_set if self.id_to_token[tid].startswith("BONF#"))

        purpose_label, purpose_match = self._build_purpose_matcher(
            usage=usage,
            building_name=building_name,
            fire_poi_types=fire_poi_types or [],
            static_basket=static_basket,
        )
        ctpv, sgg, center_hints = self._parse_region(address, subdistrict, nearest_station)

        # 인명피해 우선 모드: 사상자가 1명이라도 있는 화재를 대형 재산피해 없이도 후보에 포함하고 앞에 배치한다.
        def _has_cas(rec: tuple[Any, ...]) -> bool:
            return (rec[12] + rec[13]) > 0

        def _eligible(rec: tuple[Any, ...]) -> bool:
            if scope == "all":
                return True
            if scope in ("small", "quick"):
                return (not _has_cas(rec) and 0 <= rec[11] < 1000 and
                        (scope == "small" or (rec[17] is not None and 0 < rec[17] <= 10)))
            return self._is_major_case(rec) or (prefer_casualty and _has_cas(rec))

        def _cas_rank(rec: tuple[Any, ...]) -> tuple[int, int, int]:
            # (사상자 있음, 사망자 수, 사상자 합)
            return (1 if _has_cas(rec) else 0, rec[12], rec[12] + rec[13])

        # 1) 해당 지역(시도·시군구 및 관할 센터 힌트) 실제 과거 화재 이력 탐색
        if ctpv and sgg and (ctpv, sgg) in self.by_ctpv_sgg:
            region_pool = self.by_ctpv_sgg[(ctpv, sgg)]
            region_label = f"{ctpv} {sgg}"
        elif ctpv and ctpv in self.by_ctpv:
            region_pool = self.by_ctpv[ctpv]
            region_label = ctpv
        else:
            region_pool = []
            region_label = "지역 미상"

        matched_hint = ""
        sub_matched_pool: list[int] = []
        if region_pool and center_hints:
            for h in center_hints:
                cand_pool = [
                    rid for rid in region_pool if h in self.records[rid][5] or h in self.records[rid][4]
                ]
                if len(cand_pool) >= 5:
                    sub_matched_pool = cand_pool
                    matched_hint = h
                    break

        active_region_pool = sub_matched_pool if sub_matched_pool else region_pool
        if matched_hint:
            region_label = f"{region_label} ({matched_hint} 관서명 일치)"

        region_causes: Counter[str] = Counter()
        region_purpose_total = 0
        region_heavy_cnt = 0
        scored_regional: list[tuple[float, int, int]] = []
        for rid in active_region_pool:
            rec = self.records[rid]
            if not purpose_match(rec):
                continue
            region_purpose_total += 1
            c_l = rec[8].split("(")[0]
            if c_l and c_l != "원인 미상":
                region_causes[c_l] += 1
            is_heavy = rec[11] >= self.p95_prop_krw or (rec[12] + rec[13]) > 0
            if is_heavy:
                region_heavy_cnt += 1
            if _eligible(rec):
                c_set = self.pattern_sets[rec[0]]
                jacc = len(q_set & c_set) / (len(q_set | c_set) or 1)
                severity_rank = (3 if rec[12] > 0 else 0) + (2 if rec[11] >= self.p95_prop_krw else 1)
                scored_regional.append((round(jacc, 4), severity_rank, rid))

        # 관할 센터 내 동일 목적 중·대형 사례가 부족하면 동일 시군구/시도 전체의 동일 목적 중·대형 사례에서 보충
        if len(scored_regional) < 2 and region_pool and active_region_pool is not region_pool:
            seen_reg_rids = {rid for _, _, rid in scored_regional}
            for rid in region_pool:
                if rid in seen_reg_rids:
                    continue
                rec = self.records[rid]
                if purpose_match(rec) and _eligible(rec):
                    c_set = self.pattern_sets[rec[0]]
                    jacc = len(q_set & c_set) / (len(q_set | c_set) or 1)
                    severity_rank = (3 if rec[12] > 0 else 0) + (2 if rec[11] >= self.p95_prop_krw else 1)
                    scored_regional.append((round(jacc, 4), severity_rank, rid))

        if prefer_casualty:
            scored_regional.sort(
                key=lambda x: (
                    *(-v for v in _cas_rank(self.records[x[2]])[:1]),
                    -x[0],
                    -_cas_rank(self.records[x[2]])[2],
                    -x[1],
                    -self.records[x[2]][11],
                )
            )
        else:
            scored_regional.sort(key=lambda x: (-x[0], -x[1], -self.records[x[2]][11]))
        subset = set(active_region_pool)
        regional_cases = [
            dict(self._format_record(rid, q_set, q_sig, is_same_region=True), expanded=rid not in subset)
            for _, _, rid in scored_regional[:2]
        ]
        top_region_cause = ""
        if region_causes and region_purpose_total:
            cname, ccnt = region_causes.most_common(1)[0]
            top_region_cause = f"{cname} ({round(ccnt / region_purpose_total * 100)}%)"

        # 2) 전국 MinHash + LSH (b=20, r=2) 후보 버킷 조회 -> 유사 대형 화재 사례 Top K 추출
        candidate_pids: set[int] = set()
        for b_idx in range(NUM_BANDS):
            start = b_idx * ROWS_PER_BAND
            band_key = q_sig[start : start + ROWS_PER_BAND]
            pids = self.band_buckets[b_idx].get(band_key)
            if pids:
                candidate_pids.update(pids)

        used_fallback = False
        initial_count = len(candidate_pids)
        if exact or (allow_fallback and not candidate_pids):
            # LSH 버킷 충돌이 전혀 없는 희귀 조합일 경우에만 전체 패턴 폴백
            candidate_pids = set(range(len(self.pattern_sets)))
            used_fallback = not exact

        candidate_fire_count = sum(len(self.pattern_records[pid]) for pid in candidate_pids)
        scored_patterns: list[tuple[float, int]] = []
        for pid in candidate_pids:
            c_set = self.pattern_sets[pid]
            jacc = len(q_set & c_set) / (len(q_set | c_set) or 1)
            scored_patterns.append((jacc, pid))
        scored_patterns.sort(key=lambda x: (-x[0], x[1]))

        regional_rids_set = {scored_regional[i][2] for i in range(min(2, len(scored_regional)))}
        lsh_top_cases: list[dict[str, Any]] = []
        seen_signatures: set[tuple[str, str, str]] = set()
        def _collect_lsh_cases(pid_iterable: Any, require_casualty: bool = False) -> None:
            for jacc, pid in pid_iterable:
                if len(lsh_top_cases) >= top_k:
                    break
                major_rids = [
                    rid
                    for rid in self.pattern_records[pid]
                    if rid not in regional_rids_set and purpose_match(self.records[rid])
                    and _eligible(self.records[rid])
                    and (not require_casualty or _has_cas(self.records[rid]))
                ]
                if not major_rids:
                    continue
                if prefer_casualty:
                    best_rid = max(
                        major_rids,
                        key=lambda rid: (
                            *_cas_rank(self.records[rid]),
                            1 if (ctpv and self.records[rid][2] == ctpv) else 0,
                            min(self.records[rid][11], 5_000_000),
                        ),
                    )
                else:
                    best_rid = max(
                        major_rids,
                        key=lambda rid: (
                            1 if self.records[rid][12] > 0 else 0,
                            1 if self.records[rid][11] >= self.p95_prop_krw else 0,
                            1 if (ctpv and self.records[rid][2] == ctpv) else 0,
                            min(self.records[rid][11], 5_000_000),
                        ),
                    )
                if best_rid in regional_rids_set:
                    continue
                rec = self.records[best_rid]
                dedup_key = (rec[2], rec[6], rec[8])
                if dedup_key in seen_signatures:
                    continue
                seen_signatures.add(dedup_key)
                same_reg = bool(ctpv and rec[2] == ctpv and (not sgg or rec[3] == sgg))
                lsh_top_cases.append(self._format_record(best_rid, q_set, q_sig, is_same_region=same_reg))
                if len(lsh_top_cases) >= top_k:
                    break

        remaining_sorted: list[tuple[float, int]] | None = None

        def _remaining() -> list[tuple[float, int]]:
            nonlocal remaining_sorted
            if remaining_sorted is None:
                remaining_sorted = [
                    (len(q_set & self.pattern_sets[pid]) / (len(q_set | self.pattern_sets[pid]) or 1), pid)
                    for pid in range(len(self.pattern_sets))
                    if pid not in candidate_pids
                ]
                remaining_sorted.sort(key=lambda x: (-x[0], x[1]))
            return remaining_sorted

        can_expand = allow_fallback and not exact and not used_fallback
        if prefer_casualty and scope not in ("small", "quick"):
            # 인명피해 있는 사례를 먼저 (LSH 후보 → 전체), 그래도 부족하면 일반 대형 사례로 보충
            _collect_lsh_cases(scored_patterns, require_casualty=True)
            if len(lsh_top_cases) < top_k and can_expand:
                _collect_lsh_cases(_remaining(), require_casualty=True)
            if len(lsh_top_cases) < top_k:
                _collect_lsh_cases(scored_patterns)
            if len(lsh_top_cases) < top_k and can_expand:
                _collect_lsh_cases(_remaining())
        else:
            _collect_lsh_cases(scored_patterns)
            if len(lsh_top_cases) < top_k and can_expand:
                _collect_lsh_cases(_remaining())

        if remaining_sorted is not None:
            used_fallback = True
            candidate_fire_count = len(self.records)
        total_fires = len(self.records)
        reduction_pct = round((1.0 - candidate_fire_count / max(1, total_fires)) * 100.0, 2)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        return {
            "purpose_label": purpose_label,
            "prefer_casualty": prefer_casualty,
            "scope": scope,
            "period": "2020–2025",
            "regional": {
                "region_label": region_label,
                "purpose_label": purpose_label,
                "total_fires_6yr": region_purpose_total,
                "heavy_or_casualty_fires": region_heavy_cnt,
                "top_cause": top_region_cause or "집계 데이터 없음",
                "cases": regional_cases,
            },
            "lsh_similar_cases": lsh_top_cases,
            "lsh_stats": {
                "num_hashes": NUM_HASHES,
                "bands": NUM_BANDS,
                "rows_per_band": ROWS_PER_BAND,
                "query_feature_count": len(q_set),
                "query_bonferroni_rules": q_bonf_cnt,
                "total_indexed_fires": total_fires,
                "total_unique_patterns": len(self.pattern_sets),
                "initial_patterns": initial_count,
                "lsh_candidate_patterns": len(self.pattern_sets) if used_fallback else len(candidate_pids),
                "lsh_candidate_fires": candidate_fire_count,
                "candidate_reduction_pct": reduction_pct,
                "used_fallback": used_fallback,
                "query_ms": elapsed_ms,
                "index_build_sec": self.build_elapsed_sec,
            },
        }


_INDEX_LOCK = threading.Lock()
_INDEX_SINGLETON: SimilarFireLSHIndex | None = None


def get_lsh_index() -> SimilarFireLSHIndex:
    global _INDEX_SINGLETON
    if _INDEX_SINGLETON is None:
        with _INDEX_LOCK:
            if _INDEX_SINGLETON is None:
                _INDEX_SINGLETON = SimilarFireLSHIndex()
    return _INDEX_SINGLETON
