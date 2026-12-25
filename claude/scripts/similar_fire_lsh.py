"""MinHash + LSH로 지금 건물·조건과 비슷한 과거 건축물 화재를 찾는다 (교재 3장).

1. 화재마다 항목 집합에 '걸린 통과 규칙' 표시를 더한 집합을 만든다. 규칙이 함께 걸린 화재끼리 더 비슷해진다.
2. 집합마다 40개 해시의 MinHash 서명을 만들고 10밴드 × 4행으로 나눠 버킷에 넣는다 (S-곡선 문턱 ≈ (1/10)^(1/4) = 0.56).
3. 질의가 들어오면 같은 버킷에 든 집합만 실제 자카드 유사도로 비교한다.
   조건에 맞는 사례가 모자라면 나머지도 비교하고, 그 사실(full_scan)과 실제로 비교한 양을 함께 돌려준다.

보여 주는 사례: 재산피해 보기 = 대형 재산피해 화재, 인명피해 보기 = 사상자가 나온 화재. 규칙과 점수에 쓰는 정의와 같다.
같은 용도: 규칙에 쓰는 용도 항목이 같은 화재.
"""

from __future__ import annotations

import json
import random
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, regions  # noqa: E402

PRIME = (1 << 31) - 1
NUM_HASHES, NUM_BANDS = 40, 10
ROWS = NUM_HASHES // NUM_BANDS
HASH_SEED = 20261208
MAX_TOP_K = 10
MIN_ALIKE = 30  # 발화요인의 비율을 낼 최소 화재 수


def format_damage(thousand_krw: int) -> str:
    if thousand_krw <= 0:
        return "재산피해 0원"
    if thousand_krw >= 100_000:
        return f"{thousand_krw / 100_000:.1f}억원"
    return f"{thousand_krw / 10:,.0f}만원"


def purpose_item(items: Iterable[str]) -> str | None:
    """건물의 용도 항목 가운데 가장 자세한 것."""
    by_dim = {fire_data.dimension(i): i for i in items}
    return by_dim.get("장소중") or by_dim.get("건물용도") or by_dim.get("장소대")


class SimilarFireLSHIndex:
    def __init__(self) -> None:
        t0 = time.perf_counter()
        data = json.loads(fire_data.resolve_data_file(fire_data.RULES_NAME).read_text(encoding="utf-8"))
        self.threshold: int = data["metadata"]["large_damage_threshold_thousand_krw"]
        self.tokens = list(fire_data.VOCABULARY)
        self.n_items = len(self.tokens)
        self.token_id = {t: i for i, t in enumerate(self.tokens)}
        self.rule_token: dict[tuple[int, int], int] = {}
        for r in data["rules"]:
            a, b = sorted(self.token_id[i] for i in r["items"])
            self.rule_token[(a, b)] = len(self.tokens)
            self.tokens.append("규칙:" + " + ".join(r["items"]))

        rng = random.Random(HASH_SEED)
        coeffs = [(rng.randint(1, PRIME - 1), rng.randint(0, PRIME - 1)) for _ in range(NUM_HASHES)]
        self.token_hashes = [tuple((a * t + b) % PRIME for a, b in coeffs) for t in range(len(self.tokens))]

        self.pattern_sets: list[frozenset[int]] = []
        self.pattern_sigs: list[tuple[int, ...]] = []
        self.pattern_fires: list[list[int]] = []
        self.buckets: list[dict[tuple[int, ...], list[int]]] = [defaultdict(list) for _ in range(NUM_BANDS)]
        self.fires: list[tuple[Any, ...]] = []
        self.by_region: dict[regions.Region, list[int]] = defaultdict(list)
        seen: dict[frozenset[int], int] = {}

        for row in fire_data.iter_rows():
            if not fire_data.is_building_fire(row):
                continue
            tokens = self.encode(fire_data.build_basket(row))
            pid = seen.get(tokens)
            if pid is None:
                pid = seen[tokens] = len(self.pattern_sets)
                sig = self.signature(tokens)
                self.pattern_sets.append(tokens)
                self.pattern_sigs.append(sig)
                self.pattern_fires.append([])
                for band, key in enumerate(self.bands(sig)):
                    self.buckets[band][key].append(pid)
            region = regions.record_region(fire_data.cell(row, "CTPV_NM"), fire_data.cell(row, "SGG_NM"))
            fid = len(self.fires)
            self.fires.append(self._compact(pid, region, row))
            self.pattern_fires[pid].append(fid)
            if region:
                self.by_region[region].append(fid)
        self.build_seconds = round(time.perf_counter() - t0, 2)

    # ───────────── 집합과 서명 ─────────────
    def encode(self, items: Iterable[str]) -> frozenset[int]:
        ids = sorted({self.token_id[i] for i in items if i in self.token_id})
        extra = [self.rule_token[(a, b)] for i, a in enumerate(ids) for b in ids[i + 1 :] if (a, b) in self.rule_token]
        return frozenset(ids + extra)

    def signature(self, tokens: frozenset[int]) -> tuple[int, ...]:
        if not tokens:
            return (PRIME,) * NUM_HASHES
        return tuple(map(min, zip(*(self.token_hashes[t] for t in tokens)))) if len(tokens) > 1 else self.token_hashes[next(iter(tokens))]

    @staticmethod
    def bands(sig: tuple[int, ...]) -> list[tuple[int, ...]]:
        return [sig[b * ROWS : (b + 1) * ROWS] for b in range(NUM_BANDS)]

    @staticmethod
    def jaccard(a: frozenset[int], b: frozenset[int]) -> float:
        inter = len(a & b)
        return inter / (len(a) + len(b) - inter) if a or b else 0.0

    def candidates(self, sig: tuple[int, ...]) -> set[int]:
        out: set[int] = set()
        for band, key in enumerate(self.bands(sig)):
            out.update(self.buckets[band].get(key, ()))
        return out

    # ───────────── 화재 기록 ─────────────
    @staticmethod
    def _compact(pid: int, region: regions.Region | None, row: dict[str, str]) -> tuple[Any, ...]:
        known, number = fire_data.known, fire_data.to_float
        when = fire_data.parse_dt(row.get("RCPT_DT"))
        place = [known(row, k) for k in ("FCLT_PLC_LCLSF_NM", "FCLT_PLC_MCLSF_NM", "FCLT_PLC_SCLSF_NM")]
        structure = " / ".join(x for x in (known(row, "BLDG_STRCTR_NM"), known(row, "BLDG_SRTRF_NM")) if x)
        floors = number(row.get("GRND_NOFL"))
        if floors and floors >= 1:
            structure = f"{structure or '구조 미상'} · 지상 {int(floors)}층"
        cause, detail = known(row, "IGTN_DMNT_LCLSF_NM"), known(row, "IGTN_DMNT_SCLSF_NM")
        return (
            pid,
            when.strftime("%Y-%m-%d %H:%M") if when else "",
            region,
            " · ".join(x for x in (known(row, "FRSTN_NM"), known(row, "CNTR_NM")) if x),
            " > ".join(x for x in place if x),
            structure or "구조 미상",
            cause,
            f"{cause}({detail})" if cause and detail and detail != cause else cause or "원인 미상",
            known(row, "CMBS_EXPOBJ_LCLSF_NM") or "미상",
            int(number(row.get("PRPT_DAM_AMT")) or 0),
            int(number(row.get("DTH_CNT")) or 0),
            int(number(row.get("INJPSN_CNT")) or 0),
        )

    def _is_case(self, fid: int, casualty: bool) -> bool:
        f = self.fires[fid]
        return f[10] + f[11] > 0 if casualty else f[9] >= self.threshold

    def _severity(self, fid: int, casualty: bool) -> tuple[int, ...]:
        f = self.fires[fid]
        return (f[10], f[10] + f[11], f[9]) if casualty else (f[9],)

    def _describe(self, fid: int, similarity: float, base: frozenset[int], same_region: bool) -> dict[str, Any]:
        pid, when, region, center, place, structure, _, cause, spread, damage, dead, hurt = self.fires[fid]
        tokens = self.pattern_sets[pid]
        return {
            "date": when,
            "region": " ".join(x for x in region or () if x) or "지역 미상",
            "center": center,
            "place": place or "용도 미상",
            "structure": structure,
            "cause": cause,
            "spread": spread,
            "property_display": format_damage(damage),
            "casualties": f"사망 {dead}명 · 부상 {hurt}명" if dead or hurt else "인명피해 없음",
            "has_casualty": dead + hurt > 0,
            "jaccard": round(similarity, 3),
            "conditions_matched": len(tokens & base),
            "conditions_total": len(base),
            "is_same_region": same_region,
        }

    # ───────────── 질의 ─────────────
    def query(
        self, static_basket: Iterable[str], env_items: Iterable[str], address: str = "", top_k: int = 3, prefer_casualty: bool = False
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        top_k = max(1, min(MAX_TOP_K, top_k))
        static = [i for i in static_basket if i in self.token_id]
        tokens = self.encode([*static, *env_items])
        base = frozenset(t for t in tokens if t < self.n_items)
        purpose = purpose_item(static)
        purpose_id = self.token_id[purpose] if purpose else None
        label = purpose.split(":", 1)[1] if purpose else None

        def fits(pid: int) -> bool:
            return purpose_id is None or purpose_id in self.pattern_sets[pid]

        # 1) 같은 지역: 시군구 안의 기록을 모두 본다 (수가 적어 LSH가 필요 없다)
        region_label, keys = regions.address_regions(address, set(self.by_region))
        pool = [fid for k in keys for fid in self.by_region[k] if fits(self.fires[fid][0])]
        causes = Counter(self.fires[fid][6] for fid in pool if self.fires[fid][6])
        severe = sum(self._is_case(fid, False) or self._is_case(fid, True) for fid in pool)
        similarity: dict[int, float] = {}

        def sim(pid: int) -> float:
            if pid not in similarity:
                similarity[pid] = self.jaccard(tokens, self.pattern_sets[pid])
            return similarity[pid]

        local = sorted(
            (fid for fid in pool if self._is_case(fid, prefer_casualty)),
            key=lambda fid: (-sim(self.fires[fid][0]), *(-v for v in self._severity(fid, prefer_casualty)), fid),
        )[:2]
        top_cause = f"{causes.most_common(1)[0][0]} ({round(100 * causes.most_common(1)[0][1] / len(pool))}%)" if causes else None

        # 2) 전국: LSH 후보 → 자카드
        t1 = time.perf_counter()
        near = self.candidates(self.signature(tokens))
        cases = self.search(near, sim, fits, top_k, prefer_casualty, set(local), set(keys))
        full_scan = len(cases) < top_k
        if full_scan:
            cases = self.search(range(len(self.pattern_sets)), sim, fits, top_k, prefer_casualty, set(local), set(keys))
        compared = set(range(len(self.pattern_sets))) if full_scan else near
        compared_fires = sum(len(self.pattern_fires[p]) for p in compared)
        t2 = time.perf_counter()
        return {
            "purpose_label": label,
            "prefer_casualty": prefer_casualty,
            "alike": self.causes_of_alike(sim, fits, prefer_casualty, sim(self.fires[cases[-1]][0])) if cases else {"n": 0, "least": 0.0, "causes": []},
            "regional": {
                "region_label": region_label or None,
                "total_fires": len(pool),
                "severe_fires": severe,
                "top_cause": top_cause,
                "cases": [self._describe(f, sim(self.fires[f][0]), base, True) for f in local],
            },
            "similar_cases": [self._describe(f, sim(self.fires[f][0]), base, self.fires[f][2] in keys) for f in cases],
            "lsh_stats": {
                "indexed_fires": len(self.fires),
                "unique_patterns": len(self.pattern_sets),
                "bucket_patterns": len(near),
                "full_scan": full_scan,
                "compared_fires": compared_fires,
                "skipped_pct": round(100 * (1 - compared_fires / len(self.fires)), 2),
                "search_ms": round(1000 * (t2 - t1), 2),
                "total_ms": round(1000 * (t2 - t0), 2),
            },
        }

    def causes_of_alike(self, sim: Callable[[int], float], fits: Callable[[int], bool], casualty: bool, least: float, top: int = 4) -> dict[str, Any]:
        """비슷한 화재 전체의 발화요인. 보여 주는 사례 몇 건은 발화요인을 대표하지 못해 따로 센다.

        유사도가 least(마지막 사례의 유사도) 이상인 화재를 모두 세고, MIN_ALIKE건이 안 되면 그다음으로 비슷한 화재까지 넣는다.
        """
        ranked: dict[float, list[int]] = defaultdict(list)
        for pid in range(len(self.pattern_sets)):
            if fits(pid):
                ranked[sim(pid)].append(pid)
        alike: list[int] = []
        for score in sorted(ranked, reverse=True):
            if score < least and len(alike) >= MIN_ALIKE:
                break
            more = [f for pid in ranked[score] for f in self.pattern_fires[pid] if self._is_case(f, casualty)]
            alike += more
            least = min(least, score) if more else least
        counts = Counter(self.fires[f][6] or "미상·기타" for f in alike)
        return {"n": len(alike), "least": round(least, 3), "causes": [{"cause": c, "count": n, "share": round(n / len(alike), 3)} for c, n in counts.most_common(top)]}

    def search(
        self, pids: Iterable[int], sim: Any, fits: Any, top_k: int, casualty: bool, skip: set[int], home: set[regions.Region]
    ) -> list[int]:
        """유사도가 높은 순, 같으면 같은 시군구 → 피해가 큰 순으로 top_k건."""
        found: list[int] = []
        ranked: dict[float, list[int]] = defaultdict(list)
        for pid in pids:
            if fits(pid):
                ranked[sim(pid)].append(pid)
        for score in sorted(ranked, reverse=True):
            tied = [f for pid in ranked[score] for f in self.pattern_fires[pid] if f not in skip and self._is_case(f, casualty)]
            tied.sort(key=lambda f: (self.fires[f][2] not in home, *(-v for v in self._severity(f, casualty)), f))
            found += tied[: top_k - len(found)]
            if len(found) >= top_k:
                break
        return found


_LOCK = threading.Lock()
_INDEX: SimilarFireLSHIndex | None = None


def get_lsh_index() -> SimilarFireLSHIndex:
    global _INDEX
    with _LOCK:
        if _INDEX is None:
            _INDEX = SimilarFireLSHIndex()
        return _INDEX
