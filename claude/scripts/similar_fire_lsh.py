"""MinHash + LSH로 지금 건물·조건과 비슷한 과거 건축물 화재를 찾는다 (교재 3장).

1. 화재마다 항목 집합(용도·구조·지붕·층수·연면적·시간대·계절·습도·풍속)을 만들고 MinHash 서명으로 줄인다.
2. 서명을 밴드로 나눠 버킷에 넣는다. 한 밴드라도 같으면 후보가 된다.
3. 질의가 들어오면 후보 가운데 용도가 같은 것만 실제 자카드 유사도로 비교한다.
   - 그 용도의 집합 수가 적으면(EXACT_LIMIT 이하) LSH를 거치지 않고 모두 비교한다. 버킷을 뒤지는 시간보다 짧고 놓치는 것도 없다.
     역사·터미널처럼 기록이 드문 용도가 여기에 든다.
   - LSH 후보에서 사례가 모자라면, 찾은 것에 덧붙이지 않고 처음부터 모두 비교해 순위를 다시 매긴다.

- 유사도는 건물에서 확인된 조건으로만 잰다. 지붕을 모르면 상대 화재의 지붕도 보지 않는다.
  그러지 않으면 지붕이 '기타·미상'으로 적힌 화재가 더 비슷한 것처럼 나온다.
- 같은 용도 = 점수에 쓰는 용도 항목이 같은 화재. 건물 이름으로 용도를 짐작하지 않는다.
- 피해가 큰 화재 = 규칙과 점수에 쓰는 정의와 같다 (fire_data.labels). 화면의 재산피해는 기록된 금액 그대로다.
- 밴드 구성과 EXACT_LIMIT은 scripts/benchmark.py가 고르고, 다른 질의로 scripts/check_lsh.py가 다시 확인한다.
"""

from __future__ import annotations

import random
import sys
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, regions  # noqa: E402
from scripts.mine_pcy_bonferroni_rules import RULES_NAME  # noqa: E402
from scripts.scoring import GROUPS, MIN_MATCH  # noqa: E402

PRIME = (1 << 31) - 1
NUM_BANDS, ROWS = 15, 4
EXACT_LIMIT = 1_000  # LSH와 전수 비교의 시간이 같아지는 집합 수는 재 보면 700~1,500개쯤이다 (benchmark.py)
HASH_SEED = 20261208
MAX_TOP_K = 10
SCOPES = ("major", "all", "small", "quick", "self")
REACH_ORDER = {"발화지점만 연소": 1, "발화층만 연소": 2, "다수층 연소": 3, "발화건물 전체 연소": 4, "인근 건물로 연소": 5}
SMALL_DAMAGE, QUICK_MINUTES = 1_000, 10  # 소규모: 사상자 없음 + 재산피해 100만 원 미만. 조기 진압: 그중 접수부터 완진까지 10분 이하
ENOUGH = 300  # 소방대가 끄기 전에 꺼진 비율은 가장 비슷한 화재부터 이만큼 모아서 낸다 (우연히 흔들리는 폭 ±2.5%p쯤)

COLUMNS = (
    *fire_data.BASKET_COLUMNS, "FCLT_PLC_SCLSF_NM", "PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT", "SO_AREA", "IGTN_DMNT_LCLSF_NM", "IGTN_DMNT_SCLSF_NM",
    "CMBS_EXPOBJ_LCLSF_NM", "CTPV_NM", "SGG_NM", "FRSTN_NM", "CNTR_NM", "PRFECT_POTFR_DT", "WRINV_NO",
)
# 화재 한 건을 담는 튜플의 칸 번호. LARGE는 피해가 컸던 종류들("prop", "cas", "burn"), SELF는 소방대가 끄기 전에 꺼졌는지(모르면 None)
PID, WHEN, REGION, CENTER, PLACE, STRUCTURE, CAUSE, CAUSE_TEXT, SPREAD, PROP, DEAD, HURT, BURN, MINUTES, REACH, LARGE, SELF = range(17)


def format_damage(thousand_krw: int) -> str:
    if thousand_krw <= 0:
        return "재산피해 0원"
    if thousand_krw >= 100_000:
        return f"{thousand_krw / 100_000:.1f}억원"
    if thousand_krw < 10:
        return f"{thousand_krw}천원"
    return f"{thousand_krw / 10:,.0f}만원"


def purpose_item(items: Iterable[str]) -> str | None:
    """건물의 용도 항목 가운데 가장 자세한 것."""
    by_dim = {fire_data.dimension(i): i for i in items}
    return by_dim.get("장소중") or by_dim.get("건물용도") or by_dim.get("장소대")


class SimilarFireLSHIndex:
    def __init__(self, bands: int = NUM_BANDS, rows: int = ROWS, max_hashes: int = 0) -> None:
        t0 = time.perf_counter()
        self.limits: dict[str, Any] = fire_data.load_json(RULES_NAME)["metadata"]["limits"]
        self.tokens = list(fire_data.VOCABULARY)
        self.token_id = {t: i for i, t in enumerate(self.tokens)}
        self.groups = {name: frozenset(i for t, i in self.token_id.items() if fire_data.dimension(t) in dims) for name, dims in GROUPS.items()}
        rng = random.Random(HASH_SEED)
        coeffs = [(rng.randint(1, PRIME - 1), rng.randint(0, PRIME - 1)) for _ in range(max(max_hashes, bands * rows))]
        self.token_hashes = [tuple((a * t + b) % PRIME for a, b in coeffs) for t in range(len(self.tokens))]

        self.sets: list[frozenset[int]] = []  # 서로 다른 집합
        self.signatures: list[tuple[int, ...]] = []
        self.members: list[list[int]] = []  # 집합 번호 → 화재 번호들
        self.by_use: dict[int, set[int]] = defaultdict(set)  # 용도 항목 → 집합 번호들
        self.fires: list[tuple[Any, ...]] = []
        self.by_region: dict[regions.Region, list[int]] = defaultdict(list)
        self._read()
        self.set_bands(bands, rows)
        self.build_seconds = round(time.perf_counter() - t0, 2)

    def _read(self) -> None:
        use_ids = {i for t, i in self.token_id.items() if fire_data.dimension(t) in fire_data.USE_DIMENSIONS}
        seen: dict[frozenset[str], int] = {}
        texts: dict[Any, Any] = {}  # 같은 글자·지역은 한 벌만 둔다
        reach, self_out = fire_data.read_detail("연소확대범위"), fire_data.read_self_out()
        for row in fire_data.iter_rows(COLUMNS):
            if not fire_data.is_building_fire(row):
                continue
            basket = fire_data.build_basket(row)
            pid = seen.get(basket)
            if pid is None:
                pid = seen[basket] = len(self.sets)
                tokens = self.encode(basket)
                self.sets.append(tokens)
                self.signatures.append(self.signature(tokens, self.token_hashes))
                self.members.append([])
                for use in tokens & use_ids:
                    self.by_use[use].add(pid)
            fid = len(self.fires)
            fire = self._compact(pid, row, reach.get(row["WRINV_NO"].strip(), ""), self_out.get(row["WRINV_NO"].strip()))
            self.fires.append(tuple(texts.setdefault(v, v) if isinstance(v, (str, tuple)) else v for v in fire))
            self.members[pid].append(fid)
            if fire[REGION]:
                self.by_region[fire[REGION]].append(fid)

    def set_bands(self, bands: int, rows: int) -> None:
        """밴드 구성만 바꿔 버킷을 다시 만든다. 서명의 앞쪽 bands × rows개를 쓴다."""
        self.bands, self.rows = bands, rows
        self.hashes_in_use = [h[: bands * rows] for h in self.token_hashes]
        self.buckets: dict[tuple[int, tuple[int, ...]], list[int]] = defaultdict(list)
        for pid, sig in enumerate(self.signatures):
            for key in self._band_keys(sig):
                self.buckets[key].append(pid)

    # ───────────── 집합과 서명 ─────────────
    def encode(self, items: Iterable[str]) -> frozenset[int]:
        return frozenset(self.token_id[i] for i in items if i in self.token_id)

    @staticmethod
    def signature(tokens: frozenset[int], hashes: list[tuple[int, ...]]) -> tuple[int, ...]:
        rows = [hashes[t] for t in tokens]
        if not rows:
            return (PRIME,) * len(hashes[0])
        return tuple(map(min, *rows)) if len(rows) > 1 else rows[0]

    def _band_keys(self, sig: tuple[int, ...]) -> list[tuple[int, tuple[int, ...]]]:
        return [(b, sig[b * self.rows : (b + 1) * self.rows]) for b in range(self.bands)]

    def ignored(self, tokens: frozenset[int]) -> frozenset[int]:
        """질의에 값이 없는 조건의 항목들. 상대 화재에 있어도 유사도에서 뺀다. (풍속 항목이 없는 것은 '5m/s 미만'이라는 뜻이라 빼지 않는다)"""
        return frozenset().union(*(g for name, g in self.groups.items() if name != "풍속" and not g & tokens))

    @staticmethod
    def similarity(tokens: frozenset[int], other: frozenset[int], ignored: frozenset[int]) -> float:
        inter = len(tokens & other)
        union = len(tokens) + len(other) - inter - (len(other & ignored) if ignored else 0)
        return inter / union if union else 0.0

    def candidates(self, tokens: frozenset[int]) -> set[int]:
        out: set[int] = set()
        for key in self._band_keys(self.signature(tokens, self.hashes_in_use)):
            out.update(self.buckets.get(key, ()))
        return out

    # ───────────── 화재 기록 ─────────────
    def _compact(self, pid: int, row: dict[str, str], reach: str, self_out: bool | None) -> tuple[Any, ...]:
        known, number = fire_data.known, fire_data.to_float
        when, done = fire_data.parse_dt(row["RCPT_DT"]), fire_data.parse_dt(row["PRFECT_POTFR_DT"])
        structure = " / ".join(x for x in (known(row, "BLDG_STRCTR_NM"), known(row, "BLDG_SRTRF_NM")) if x)
        floors = number(row["GRND_NOFL"])
        if floors and floors >= 1:
            structure = f"{structure or '구조 미상'} · 지상 {int(floors)}층"
        cause, detail = known(row, "IGTN_DMNT_LCLSF_NM"), known(row, "IGTN_DMNT_SCLSF_NM")
        amount, dead, hurt = (number(row[k]) or 0 for k in ("PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT"))
        damage = {"real": fire_data.real_amount(amount, when.year if when else None), "sido": regions.SIDO.get(row["CTPV_NM"].strip(), ""), "cas": dead + hurt, "reach": reach}
        return (
            pid,
            when.strftime("%Y-%m-%d %H:%M") if when else "",
            regions.record_region(row["CTPV_NM"], row["SGG_NM"]),
            " · ".join(x for x in (known(row, "FRSTN_NM"), known(row, "CNTR_NM")) if x),
            " > ".join(x for x in (known(row, k) for k in ("FCLT_PLC_LCLSF_NM", "FCLT_PLC_MCLSF_NM", "FCLT_PLC_SCLSF_NM")) if x),
            structure or "구조 미상",
            cause,
            f"{cause}({detail})" if cause and detail and detail != cause else cause or "원인 미상",
            known(row, "CMBS_EXPOBJ_LCLSF_NM") or "연소 확대물 기록 없음",
            int(amount),
            int(dead),
            int(hurt),
            number(row["SO_AREA"]) or 0.0,
            round((done - when).total_seconds() / 60) if when and done and done >= when else None,
            reach,
            tuple(t for t in fire_data.TARGETS if fire_data.labels([damage], t, self.limits)[0]),
            self_out,
        )

    def in_scope(self, fid: int, target: str, scope: str) -> bool:
        f = self.fires[fid]
        if scope == "all":
            return True
        if scope == "major":
            return target in f[LARGE]
        if scope == "self":
            return f[SELF] is True
        small = f[DEAD] + f[HURT] == 0 and f[PROP] < SMALL_DAMAGE
        return small if scope == "small" else small and f[MINUTES] is not None and 0 < f[MINUTES] <= QUICK_MINUTES

    def _severity(self, fid: int, target: str) -> tuple[float, ...]:
        f = self.fires[fid]
        return (f[DEAD], f[DEAD] + f[HURT], f[PROP]) if target == "cas" else (REACH_ORDER.get(f[REACH], 0), f[BURN], f[PROP]) if target == "burn" else (f[PROP],)

    def _describe(self, fid: int, similarity: float, tokens: frozenset[int], same_region: bool) -> dict[str, Any]:
        f = self.fires[fid]
        return {
            "case_id": fid,
            "date": f[WHEN],
            "region": " ".join(x for x in f[REGION] or () if x) or "지역 미상",
            "center": f[CENTER],
            "place": f[PLACE] or "용도 미상",
            "structure": f[STRUCTURE],
            "cause": f[CAUSE_TEXT],
            "spread": f[SPREAD],
            "property_display": format_damage(f[PROP]),
            "burnt_area": round(f[BURN], 1),
            "reach": f[REACH],
            "casualties": f"사망 {f[DEAD]}명 · 부상 {f[HURT]}명" if f[DEAD] or f[HURT] else "인명피해 없음",
            "has_casualty": f[DEAD] + f[HURT] > 0,
            "minutes": f[MINUTES],
            "self_out": f[SELF],
            "jaccard": round(similarity, 3),
            "conditions_matched": len(self.sets[f[PID]] & tokens),
            "conditions_total": len(tokens),
            "is_same_region": same_region,
        }

    # ───────────── 질의 ─────────────
    def search(
        self, tokens: frozenset[int], use: int | None, target: str = "prop", scope: str = "major", top_k: int = 3, *,
        exact: bool = False, skip: Collection[int] = (), home: Collection[regions.Region] = (), rescue: bool = True, exact_limit: int = EXACT_LIMIT,
    ) -> tuple[list[tuple[int, float]], dict[str, Any]]:
        """([(화재 번호, 유사도)], 찾은 방법). 유사도가 높은 순, 같으면 같은 시군구 → 피해가 큰 순."""
        everything: Collection[int] = self.by_use[use] if use is not None else range(len(self.sets))
        if exact:
            method, pool = "전수", everything
        elif len(everything) <= exact_limit:
            method, pool = "전수 (기록이 적은 용도)", everything
        else:
            near = self.candidates(tokens)
            method, pool = "LSH", near & everything if isinstance(everything, set) else near
        found = self._rank(tokens, pool, target, scope, top_k, skip, home)
        if method == "LSH" and len(found) < top_k and rescue:
            method, pool = "전수 (LSH 후보가 모자람)", everything
            found = self._rank(tokens, pool, target, scope, top_k, skip, home)
        return found, {"method": method, "compared_sets": len(pool), "compared_fires": sum(len(self.members[p]) for p in pool)}

    def _by_similarity(self, tokens: frozenset[int], pool: Iterable[int]) -> dict[float, list[int]]:
        out: dict[float, list[int]] = defaultdict(list)
        ignored, sets, similarity = self.ignored(tokens), self.sets, self.similarity
        for pid in pool:
            out[similarity(tokens, sets[pid], ignored)].append(pid)
        return out

    def _rank(self, tokens: frozenset[int], pool: Iterable[int], target: str, scope: str, top_k: int, skip: Collection[int], home: Collection[regions.Region]) -> list[tuple[int, float]]:
        by_score = self._by_similarity(tokens, pool)
        found: list[tuple[int, float]] = []
        for score in sorted(by_score, reverse=True):
            tied = [f for pid in by_score[score] for f in self.members[pid] if f not in skip and self.in_scope(f, target, scope)]
            tied.sort(key=lambda f: (self.fires[f][REGION] not in home, *(-v for v in self._severity(f, target)), f))
            found += [(f, score) for f in tied[: top_k - len(found)]]
            if len(found) >= top_k:
                break
        return found

    def causes_of_alike(self, by_score: dict[float, list[int]], target: str, scope: str, least: float, top: int = 4) -> dict[str, Any]:
        """비슷한 화재 전체의 발화요인. 보여 주는 사례 몇 건은 발화요인을 대표하지 못해 따로 센다.

        유사도가 least(마지막 사례의 유사도) 이상인 화재를 모두 세고, 비율을 내기에 모자라면(MIN_MATCH건 미만) 그다음으로 비슷한 화재까지 넣는다.
        LSH 후보만 세면 건수가 모자라므로 by_score에는 용도가 같은 집합이 모두 들어 있어야 한다.
        """
        alike: list[int] = []
        for score in sorted(by_score, reverse=True):
            if score < least and len(alike) >= MIN_MATCH:
                break
            more = [f for pid in by_score[score] for f in self.members[pid] if self.in_scope(f, target, scope)]
            alike += more
            least = min(least, score) if more else least
        counts = Counter(self.fires[f][CAUSE] or "미상·기타" for f in alike)
        return {"n": len(alike), "least": round(least, 3), "causes": [{"cause": c, "count": n, "share": round(n / len(alike), 3)} for c, n in counts.most_common(top)]}

    def ended_early(self, by_score: dict[float, list[int]]) -> dict[str, Any]:
        """가장 비슷한 화재부터 ENOUGH건을 모아, 소방대가 끄기 전에 꺼진 비율을 구한다. 피해가 컸는지는 가리지 않는다."""
        known: list[bool] = []
        for score in sorted(by_score, reverse=True):
            known += [v for pid in by_score[score] for f in self.members[pid] if (v := self.fires[f][SELF]) is not None]
            if len(known) >= ENOUGH:
                break
        return {"n": len(known), "share": round(sum(known) / len(known), 3) if known else None}

    def query(
        self, static_basket: Iterable[str], env_items: Iterable[str], address: str = "", top_k: int = 3, target: str = "prop", scope: str = "major", exact: bool = False
    ) -> dict[str, Any]:
        if target not in fire_data.TARGETS or scope not in SCOPES or not 1 <= top_k <= MAX_TOP_K:
            raise ValueError("target, scope, top_k 값이 올바르지 않습니다.")
        t0 = time.perf_counter()
        static = [i for i in static_basket if i in self.token_id]
        tokens = self.encode([*static, *env_items])
        ignored = self.ignored(tokens)
        purpose = purpose_item(static)
        use = self.token_id[purpose] if purpose else None

        # 1) 같은 시군구: 기록이 적으므로 모두 본다
        region_label, keys = regions.address_regions(address, set(self.by_region))
        allowed = self.by_use[use] if use is not None else None
        pool = [fid for k in keys for fid in self.by_region[k] if allowed is None or self.fires[fid][PID] in allowed]
        causes = Counter(self.fires[fid][CAUSE] for fid in pool if self.fires[fid][CAUSE])
        top = causes.most_common(1)
        local = sorted(
            ((fid, self.similarity(tokens, self.sets[self.fires[fid][PID]], ignored)) for fid in pool if self.in_scope(fid, target, scope)),
            key=lambda x: (-x[1], *(-v for v in self._severity(x[0], target)), x[0]),
        )[:2]

        # 2) 전국
        t1 = time.perf_counter()
        found, how = self.search(tokens, use, target, scope, top_k, exact=exact, skip={f for f, _ in local}, home=set(keys))
        t2 = time.perf_counter()

        # 3) 발화요인과 일찍 꺼진 비율: 용도가 같은 집합의 유사도를 한 번만 구해 두 곳에 쓴다
        same_use = self.by_use[use] if use is not None else range(len(self.sets))
        by_score = self._by_similarity(tokens, same_use)
        answer = {
            "purpose_label": purpose.split(":", 1)[1] if purpose else None,
            "target": target,
            "scope": scope,
            "regional": {
                "region_label": region_label or None,
                "total_fires": len(pool),
                "counts": {t: sum(self.in_scope(fid, t, "major") for fid in pool) for t in fire_data.TARGETS},
                "top_cause": f"{top[0][0]} ({round(100 * top[0][1] / len(pool))}%)" if top else None,
                "cases": [self._describe(f, s, tokens, True) for f, s in local],
            },
            "similar_cases": [self._describe(f, s, tokens, self.fires[f][REGION] in keys) for f, s in found],
            "peers": {**(self.causes_of_alike(by_score, target, scope, found[-1][1]) if found else {"n": 0, "least": 0.0, "causes": []}), "self_out": self.ended_early(by_score)},
            "stats": {
                **how,
                "indexed_fires": len(self.fires),
                "distinct_sets": len(self.sets),
                "skipped_pct": round(100 * (1 - how["compared_fires"] / len(self.fires)), 2),  # 사례를 찾을 때 견주지 않은 화재
                "counted_sets": len(same_use),  # 발화요인과 일찍 꺼진 비율을 세려고 견준 집합
                "search_ms": round(1000 * (t2 - t1), 2),
            },
        }
        answer["stats"]["total_ms"] = round(1000 * (time.perf_counter() - t0), 2)  # 발화요인과 자체진화를 세는 시간까지
        return answer


_LOCK = threading.Lock()
_INDEX: SimilarFireLSHIndex | None = None


def get_lsh_index() -> SimilarFireLSHIndex:
    global _INDEX
    with _LOCK:
        if _INDEX is None:
            _INDEX = SimilarFireLSHIndex()
        return _INDEX
