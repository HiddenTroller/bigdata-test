"""화재 기록을 건축물대장의 건물과 읍면동에 잇는다. 건물 한 동씩 센 수와, 이은 결과를 확인한 값을 남긴다.

화재 기록에는 번지가 없다. 그래서 어느 건물에 불이 났는지 바로는 알 수 없지만, 층수·연면적·건축면적이 적혀 있어
같은 동네에서 그 값이 똑같은 건물을 대장에서 찾을 수 있다. 읍면동은 소방청의 다른 API에 있어서 먼저 그 둘을 잇는다.

1. 화재 → 읍면동 (2020-2023년)
   '지역별 화재피해 현황' API의 기록과 접수 시각(분)·재산피해액·사망·부상·시군구가 같은 것끼리 잇는다.
2. 화재 → 건물
   같은 읍면동에서 지상층수가 같고 연면적이 같은(1㎡ 안) 건물을 찾는다. 건축면적까지 같으면 거의 확실한 짝이다.
3. 우연히 같은 건물이 있었을 뿐인지 확인
   같은 시도에서 비슷한 크기의 건물 수가 비슷한 엉뚱한 읍면동을 골라 똑같은 방법으로 찾아 본다. 거기서도 찾아지는 만큼은 우연이다.
   작은 건물일수록 진짜 동네에서도 덜 찾아진다. 장소와 층수가 같은 200-1,000㎡ 건물에 견준 비율을 '대장에 있는 건물에서 난 몫'으로
   본다 (registered_share). 이때는 화재 기록의 장소·구조와 맞는 건물만 찾은 것으로 친다. 작은 건물은 크기만 같은 건물이 너무 흔하다.
   3층이 넘는 건물에 200㎡ 미만이 적힌 화재는 거의 찾아지지 않는다. 불이 난 세대나 점포의 면적을 적었기 때문이라 더 큰 건물에 넣는다.
4. 건물 수
   대장 전체를 시도 × 용도 × 구조 × 지붕 × 층수 × 연면적 × 사용승인 연도로 직접 센다. 읍면동마다의 건물 수도 센다.
5. 적힌 연면적이 건물 하나의 것인지
   대장에 틀림없이 있을 큰 공장과 축사인데도 면적이 같은 건물이 없는 화재가 많다. 단지 전체의 연면적을 적었기 때문이다.
   용도와 연면적마다 그 비율을 구하고, 그런 화재가 실제로는 얼마나 큰 건물에서 났을지를 나머지 화재의 비율로 나눈다 (own_size).
6. 값이 같은 건물이 여럿일 때 어느 것인지, 불이 난 건물이 대장에는 어떤 용도로 적혀 있는지
   거의 확실한 짝에서 '대장에 이렇게 적힌 건물의 불이 화재 기록에는 어떤 장소와 구조로 적히나'를 센다 (Likeness).
   값이 같은 건물이 여럿이면 기록된 장소·구조와 맞는 건물에 그만큼 무게를 더 둔다. 얼마나 자주 불이 나는 건물인지는 쓰지 않는다.
   그 무게로 장소·층수·연면적마다 대장의 용도 비율을 구한다 (building_use). 엉뚱한 동네에서 찾은 만큼은 여기서도 뺀다.
7. 사용승인 연대·세부 용도·구조·지붕에 따라 불이 더 자주 나는지
   같은 동네에서 층수·연면적·건축면적이 겹치지 않아 불이 나면 반드시 하나로 가려지는 건물만 놓고 견준다.
   어느 것을 발생률에 넣을지는 2020-2023년에서 한 해씩 빼 보고 정하고, 2024-2025년 화재로 다시 확인한다.
   세부 용도의 배수는 층수와 연면적에 따라 조금씩 다르게 두고, 화재가 적은 것의 배수는 1 쪽으로 당긴다 (register.balance).

입력 (저장소에 넣지 않았다. 크고, 공공데이터포털에서 다시 받을 수 있다. 받는 법은 data/stock/README.md)
  --register 건물요약.csv.gz   scripts/get_register.py가 표제부 전체 파일에서 필요한 칸만 뽑은 것 (주소·지번·이름 없음)
  --emd 폴더                   scripts/get_emd_fires.py가 받은 읍면동_시도_연도.json
결과
  data/stock/buildings.csv.gz       조건이 같은 건물이 몇 동인지 (사용승인 연도별)
  data/stock/emd_units.csv          지도의 읍면동 구역마다의 건물 수
  data/stock/fire_buildings.csv.gz  화재마다의 구역 번호와, 값이 같은 건물의 조건 (buildings.csv.gz의 줄 번호)
  data/building_links.json          이은 비율과 확인한 값
실행: python scripts/link_buildings.py --register 건물요약.csv.gz --emd 폴더   (약 8분, 메모리 2GB)
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import random
import sys
from array import array
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime
from itertools import accumulate
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts import fire_data, regions, register  # noqa: E402
from scripts.fire_data import to_float  # noqa: E402
from scripts.register import AREA_FROM, FLOOR_FROM, LINKS_NAME, OLD_YEAR, STOCK_DIR, TEST_YEARS, YEARS  # noqa: E402

EMD_YEARS = (2020, 2021, 2022, 2023)  # API가 주는 마지막 해가 2023년이다
SEED = 20261226
# 화재 기록의 면적은 정수다. 대부분 버린 값이고 일부는 반올림한 값이라, 0.1㎡ 단위로 -0.5~+0.9 차이까지 같은 값으로 본다.
LOW, HIGH = -5, 9
PRIOR = 10.0  # 어떤 연면적 구간의 짝이 이만큼 모이기 전에는 모든 크기의 값에 가깝게 둔다
DRAWS = 20  # 값이 같은 건물이 여럿인 화재의 무게를 이 수로 나눠 적는다
TRIES = 60  # 엉뚱한 동네를 고를 때 견줘 보는 읍면동의 수
LOOK_PRIORS = (10.0, 3.0, 30.0)  # 연대·용도 배수를 1 쪽으로 당기는 세기의 후보. 앞의 것으로 무엇을 넣을지 고른 뒤 셋을 견준다
MIN_GAIN = 2.0  # 로그 가능도의 차이가 이보다 작으면 우연과 구별하지 않는다
MIN_SIZE = 100  # 연면적이 건물 하나의 것인 비율을 따로 구할 최소 화재 수
SURE_AREA = 100  # 이보다 작은 건물은 같은 값이 너무 흔해서 '확실한 짝'에 넣지 않는다
KNOWN_AREA = (200, 1000)  # 대장에 있는 몫을 정할 때 견줄 건물의 연면적
FOOT = (1 << 30) - 1  # Homes.size에서 건축면적이 든 아래쪽 30비트
Place = tuple[str, str]  # (시군구, 읍면동)


# ───────────── 1. 화재 → 읍면동 ─────────────
def read_emd_fires(folder: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted(folder.glob("읍면동_*.json")):
        if int(path.stem[-4:]) in EMD_YEARS:
            out += json.loads(path.read_text(encoding="utf-8"))
    return out


def region_name(sido: str, sgg: str) -> str:
    region = regions.record_region(sido, sgg)
    return " ".join(region).strip().replace(" ", "") if region else ""


def split_address(address: str) -> Place:
    """'경기도 화성시 봉담읍' → ('경기도화성시', '봉담읍'). 시군구 안의 빈칸은 두 자료가 달라서 뺀다."""
    first, *rest = address.split()
    if not rest:
        return "", ""
    name = region_name(first, " ".join(rest[:-1]))
    return ("세종특별자치시" if name.startswith("세종") else name), rest[-1]


def join_emd(api: list[dict[str, Any]]) -> tuple[dict[str, Place], dict[str, int]]:
    """조사서번호 → (시군구, 읍면동). 시각이 조금 다르게 적힌 것은 금액과 소방서까지 같을 때만 잇는다."""
    theirs, ours = defaultdict(list), defaultdict(list)
    used = [False] * len(api)
    for i, x in enumerate(api):
        sgg, emd = split_address(x["lawAddrName"])
        if sgg:
            key = (sgg, int(x["prptDmgSbttAmt"]), int(x["deadPercnt"]), int(x["injrdprPercnt"]))
            theirs[key].append((i, datetime.strptime(x["ocrnYmdhh"], "%Y-%m-%d %H:%M"), x["gutFsttOgidNm"].replace(" ", ""), emd))
    n = 0
    for r in fire_data.iter_rows(("WRINV_NO", "RCPT_DT", "CTPV_NM", "SGG_NM", "FRSTN_NM", "PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT")):
        when = datetime.strptime(r["RCPT_DT"][:12], "%Y%m%d%H%M")
        if when.year in EMD_YEARS:
            n += 1
            sgg = region_name(r["CTPV_NM"], r["SGG_NM"])
            key = ("세종특별자치시" if sgg.startswith("세종") else sgg, *(int(to_float(r[c]) or 0) for c in ("PRPT_DAM_AMT", "DTH_CNT", "INJPSN_CNT")))
            ours[key].append((r["WRINV_NO"].strip(), when, r["FRSTN_NM"].replace(" ", "")))
    found: dict[str, Place] = {}
    for minutes, station in ((0, True), (0, False), (10, True), (10, False), (60, True), (60, False), (180, True)):
        for key, rows in ours.items():
            if key not in theirs or (minutes > 10 and key[1] < 100):  # 금액이 0에 가까운 화재는 하루에도 여럿이다
                continue
            for fire, when, name in rows:
                if fire in found:
                    continue
                same = [x for x in theirs[key] if not used[x[0]] and abs((x[1] - when).total_seconds()) <= minutes * 60 and (not station or x[2] == name)]
                if same and len({x[3] for x in same}) == 1:
                    found[fire] = (key[0], same[0][3])
                    used[same[0][0]] = True
    return found, {"api": len(api), "fires": n, "joined": len(found)}


# ───────────── 2. 건축물대장 읽기 ─────────────
class Codes:
    """법정동 코드·이름 → 지도의 시군구와 읍면동 구역 (data/stock/bdong.csv)."""

    def __init__(self) -> None:
        self.unit: dict[str, int] = {}
        self.sgg: dict[str, str] = {}
        self.codes: dict[Place, list[str]] = defaultdict(list)
        self.place_unit: dict[Place, int] = {}
        with open(STOCK_DIR / "bdong.csv", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                place = (row["시군구"].replace(" ", ""), row["읍면동"])
                self.place_unit[place] = int(row["구역"])
                if row["코드"]:
                    self.codes[place].append(row["코드"])
                    self.unit.setdefault(row["코드"], int(row["구역"]))
                    self.sgg.setdefault(row["코드"], row["시군구"])


class Homes:
    """한 읍면동의 건물들. 메모리를 아끼려고 숫자 배열로 둔다."""

    __slots__ = ("size", "floors", "year", "kind")

    def __init__(self) -> None:
        self.size = array("Q")  # 연면적(0.1㎡) << 30 | 건축면적(0.1㎡)
        self.floors, self.year, self.kind = array("B"), array("H"), array("I")

    def by_floor_area(self) -> dict[tuple[int, int], list[int]]:
        index: dict[tuple[int, int], list[int]] = {}
        for i, (size, floors) in enumerate(zip(self.size, self.floors)):
            if floors and size >> 30:
                index.setdefault((floors, (size >> 30) // 10), []).append(i)
        return index


Kind = tuple[str, str, str, str, str, int, int]  # (용도, 세부, 벽, 지붕, 대장의 구조, 층수 구간, 연면적 구간)


def read_register(path: Path, codes: Codes) -> tuple[dict[str, Homes], list[Kind], dict[str, Any]]:
    """대장 전체를 읽어 읍면동 코드마다 건물을 담는다. 조건이 같은 건물은 한 종류로 번호를 매긴다."""
    homes: dict[str, Homes] = defaultdict(Homes)
    number: dict[Kind, int] = {}
    looks: dict[tuple[str, ...], tuple[str, str, str, str, str]] = {}
    main: Counter[tuple[str, int, int]] = Counter()  # 주건축물만: (시도, 다섯 용도, 사용승인 연도)
    sizes: dict[str, Counter[tuple[str, int]]] = {"floors": Counter(), "area": Counter()}  # 2025년까지 승인된 주건축물: (시도, 구간)
    total = annex = lost = 0
    with gzip.open(path, "rt", encoding="utf-8", newline="") as f:
        rows = csv.reader(f)
        header = next(rows)
        where = [header.index(name) for name in ("법정동", "부속", "용도", "용도글", "구조", "구조글", "지붕", "지붕글", "지상층", "연면적", "건축면적", "승인년")]
        for row in rows:
            total += 1
            code, sub, use, use_text, wall, wall_text, roof, roof_text, up, area, foot, year = (row[k] for k in where)
            code = code[:8]
            if code not in codes.unit:
                lost += 1
                continue
            annex += sub == "1"
            raw = (use, use_text, wall, wall_text, roof, roof_text)
            if raw not in looks:
                looks[raw] = register.describe(*raw)
            floors, tenth = min(int(up or 0), 255), min(round(float(area or 0) * 10), FOOT)
            kind = (*looks[raw], bisect_right(FLOOR_FROM, floors) - 1, bisect_right(AREA_FROM, tenth / 10) - 1 if tenth else -1)
            if kind not in number:
                number[kind] = len(number)
            built = int(year or 0)
            built = built if 1800 <= built <= YEARS[-1] + 1 else 0
            h = homes[code]
            h.size.append(tenth << 30 | min(round(float(foot or 0) * 10), FOOT))
            h.floors.append(floors)
            h.year.append(built)
            h.kind.append(number[kind])
            if sub != "1":
                sido = codes.sgg[code].split()[0]
                main[(sido, register.five_use(kind[0], kind[1]), built)] += 1
                if built <= YEARS[-1]:
                    sizes["floors"][(sido, register.OFFICIAL_FLOOR[kind[5]] if kind[5] >= 0 else -1)] += 1
                    sizes["area"][(sido, kind[6])] += 1
    return homes, list(number), {"total": total, "annex": annex, "no_place": lost, "main": main, "sizes": sizes}


# ───────────── 3. 화재 → 건물 ─────────────
def near(value: int, tenth: int) -> bool:
    """화재 기록의 정수 면적과 대장의 0.1㎡ 단위 면적이 같은 값인가."""
    return LOW <= tenth - value * 10 <= HIGH


class Case:
    """건물을 찾을 수 있는 화재 (층수와 연면적이 적힌 것)."""

    __slots__ = ("fire", "area", "floors", "foot", "codes", "unit")

    def __init__(self, fire: dict[str, Any], foot: int, codes: list[str], unit: int | None) -> None:
        self.fire, self.area, self.floors, self.foot, self.codes, self.unit = fire, int(fire["area"]), min(int(fire["floors"]), 255), foot, codes, unit


def same_size(case: Case, homes: Homes, index: dict[tuple[int, int], list[int]]) -> list[int]:
    """층수와 연면적이 같고, 불이 나기 전에 사용승인을 받은 건물."""
    out = []
    for whole in (case.area - 1, case.area):
        for i in index.get((case.floors, whole), ()):
            if near(case.area, homes.size[i] >> 30) and homes.year[i] <= case.fire["year"]:
                out.append(i)
    return out


def same_foot(case: Case, homes: Homes, found: list[int]) -> list[int]:
    return [i for i in found if case.foot and near(case.foot, homes.size[i] & FOOT)]


def decoys(cases: list[Case], homes: dict[str, Homes], codes: Codes) -> dict[int, str]:
    """화재마다 엉뚱한 읍면동 하나. 우연히 같은 건물이 있을 가능성이 진짜 동네와 비슷해야 한다.

    같은 시도의 읍면은 읍면끼리, 동은 동끼리 TRIES곳을 뽑아(불이 많이 나는 큰 동네가 자주 뽑히게 건물 수에 비례해서), 층수가 같고 연면적이 15%(작은 건물은 5㎡) 안에서 비슷한 건물의 수가 진짜 동네와 가장
    가까운 곳을 고른다. 값이 똑같은 건물은 이 수에 넣지 않는다. 건물이 적은 동네에서 찾으면 우연을 실제보다 적게 보게 된다.
    """
    rng = random.Random(SEED)
    rural = lambda code: code[5:8] >= "250"  # noqa: E731
    pools: dict[tuple[str, bool], list[str]] = defaultdict(list)
    areas: dict[str, dict[int, list[int]]] = {}
    for code in sorted(homes):
        pools[(codes.sgg[code].split()[0], rural(code))].append(code)
        by_floor: dict[int, list[int]] = defaultdict(list)
        for size, floors in zip(homes[code].size, homes[code].floors):
            if floors and size >> 30:
                by_floor[floors].append(size >> 30)
        areas[code] = {floors: sorted(v) for floors, v in by_floor.items()}
    drawn = {key: list(accumulate(len(homes[code].floors) for code in pool)) for key, pool in pools.items()}

    def alike(code: str, case: Case) -> int:
        v, a = areas[code].get(case.floors, []), case.area * 10
        width = max(0.15 * a, 50)
        return bisect_right(v, a + width) - bisect_right(v, a + HIGH) + bisect_left(v, a + LOW) - bisect_left(v, a - width)

    out = {}
    for k, case in enumerate(cases):
        mine = [c for c in case.codes if c in homes]
        if not mine:
            continue
        own = sum(alike(c, case) for c in mine)
        key = (codes.sgg[mine[0]].split()[0], rural(mine[0]))
        others = [c for c in rng.choices(pools[key], cum_weights=drawn[key], k=TRIES) if codes.unit[c] != case.unit]
        if others:
            out[k] = min(others, key=lambda c: abs(math.log((alike(c, case) + 0.5) / (own + 0.5))))
    return out


# ───────────── 4. 정리 ─────────────
def shares(rows: Iterable[tuple[Any, bool, bool]]) -> dict[Any, dict[str, Any]]:
    """묶음마다 (화재 수, 진짜 동네에서 찾은 비율, 엉뚱한 동네에서 찾은 비율, 우연을 뺀 비율)."""
    n, real, chance = Counter(), Counter(), Counter()
    for key, a, b in rows:
        n[key] += 1
        real[key] += a
        chance[key] += b
    return {k: {"n": v, "here": round(real[k] / v, 4), "elsewhere": round(chance[k] / v, 4), "beyond_chance": round((real[k] - chance[k]) / (v - chance[k]), 4) if v > chance[k] else 0.0} for k, v in n.items()}


def spread(own: list[float], pooled: list[float]) -> list[float]:
    """연면적 구간마다의 화재 수. own은 건물의 연면적을 아는 화재, pooled[k]는 k 구간이거나 그보다 작다는 것만 아는 화재다.

    모르는 화재를 지금까지 구한 비율대로 나눠 넣고 비율을 다시 구하기를 되풀이한다 (자기일관 추정).
    """
    total = [a + b for a, b in zip(own, pooled)]
    for _ in range(2_000):
        below, new = list(accumulate(total)), list(own)
        for k, n in enumerate(pooled):
            if n and below[k]:
                for j in range(k + 1):
                    new[j] += n * total[j] / below[k]
        moved = max(abs(a - b) for a, b in zip(new, total))
        total = new
        if moved < 1e-6:
            break
    return total


def sizes_of(checked: Iterable[tuple[str, int, bool, bool]]) -> dict[str, list[float | None]]:
    """묶음마다, 연면적 구간마다 우연을 뺀 '같은 건물을 찾은 비율'. checked는 (묶음, 구간, 진짜 동네에서 찾음, 엉뚱한 동네에서 찾음).

    작은 건물(200㎡ 미만)은 찾지 못한 까닭이 대장에 없어서일 수 있어 정하지 않는다(None). 화재가 적은 구간은 그 묶음의 큰 구간들을 합쳐 쓴다.
    """
    rows = [r for r in checked if r[1] >= register.SURE_CLASS]
    each, whole = shares(((g, a), x, y) for g, a, x, y in rows), shares((g, x, y) for g, _, x, y in rows)
    out: dict[str, list[float | None]] = {}
    for g in whole:
        out[g] = [None] * register.SURE_CLASS
        for a in range(register.SURE_CLASS, len(register.AREAS)):
            row = each.get((g, a), {"n": 0})
            out[g].append((row if row["n"] >= MIN_SIZE else whole[g])["beyond_chance"])
    return out


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


# ───────────── 5. 값이 같은 건물이 여럿일 때 ─────────────
class Likeness:
    """대장에 이렇게 적힌 건물의 불이 화재 기록에는 어떤 장소와 구조로 적히나.

    pairs는 거의 확실한 짝, chance는 엉뚱한 동네에서 찾은 짝이다. 확실한 짝에도 우연히 같은 건물이 섞여 있어서, 정말 같은 건물이 없는
    화재의 비율(left)만큼 chance를 뺀다. 값은 '아무 화재에나 그렇게 적힐 때의 몇 배인가'이고, 짝이 적은 용도와 구조는 1에 가깝게 둔다.
    작은 공장은 근린생활시설로 적힌 것이 많은 것처럼 크기마다 달라서, 연면적 구간마다 따로 세고 짝이 적으면 전체의 값을 따른다.
    """

    def __init__(self, kinds: list[Kind], pairs: Iterable[tuple[dict[str, Any], int]], chance: Iterable[tuple[dict[str, Any], int]], left: float) -> None:
        self.kinds = kinds
        self.count: dict[tuple[str, int | None, str | None, str | None], float] = defaultdict(float)
        self._memo: dict[tuple[int, int, str, str], float] = {}
        for rows, sign in ((pairs, 1.0), (chance, -left)):
            for fire, kind in rows:
                for name, ours, theirs in self.values(fire, kind):
                    for size in (None, self.size(fire)):
                        for key in ((ours, theirs), (ours, None), (None, theirs), (None, None)):
                            self.count[(name, size, *key)] += sign

    @staticmethod
    def size(fire: dict[str, Any]) -> int:
        """연면적 구간. 확실한 짝은 SURE_AREA부터라서 그보다 작은 건물은 가장 작은 구간의 값을 쓴다."""
        return max(register.area_class(SURE_AREA) or 0, register.area_class(fire["area"]) or 0)

    def values(self, fire: dict[str, Any], kind: int) -> tuple[tuple[str, str, str], ...]:
        use, detail, wall = self.kinds[kind][:3]
        return ("장소", register.use_name(use, detail) or "모름", fire["place"][1] or "모름"), ("구조", wall or "모름", register.wall_of(fire) or "모름")

    def times(self, name: str, size: int | None, ours: str, theirs: str, prior: float, usual: float) -> float:
        """(본 짝 + prior × usual) ÷ (우연이라면 나올 짝 + prior)"""
        seen, mine, others, every = (max(0.0, self.count.get((name, size, a, b), 0.0)) for a, b in ((ours, theirs), (ours, None), (None, theirs), (None, None)))
        return (seen + prior * usual) / ((mine * others / every if every else 0.0) + prior)

    def weight(self, fire: dict[str, Any], kind: int) -> float:
        size = self.size(fire)
        key = (kind, size, fire["place"][1], register.wall_of(fire))
        if key not in self._memo:
            self._memo[key] = math.prod(self.times(name, size, a, b, PRIOR, self.times(name, None, a, b, 1.0, 1.0)) for name, a, b in self.values(fire, kind))
        return self._memo[key]


def draw(weights: dict[Any, float], n: int = DRAWS) -> Counter:
    """무게의 비율에 맞춰 고르게 n번 뽑은 횟수. 하나뿐이면 1이다."""
    keys = sorted(weights)
    if len(keys) == 1:
        return Counter(keys)
    edges = list(accumulate(weights[k] for k in keys))
    return Counter(keys[bisect_right(edges, (2 * j + 1) / (2 * n) * edges[-1])] for j in range(n))


# ───────────── 6. 무엇이 다르면 불이 더 자주 나나 ─────────────
Cell = tuple[str, int | None, int, int]  # (시도, 다섯 용도, 층수 구간, 연면적 구간)
Look = tuple[str, str, str, str]  # (사용승인 연대, 세부 용도, 구조, 지붕)
LOOKS = ("era", "use", "frame", "roof")
LOOK_NAMES = {"era": "사용승인 연대", "use": "세부 용도", "frame": "구조", "roof": "지붕"}
CHOICES = ((), ("era",), ("use",), ("frame",), ("roof",), ("era", "use"), ("era", "use", "frame"), ("era", "use", "roof"))


class Lone:
    """한 묶음(읍면동이나 시군구)에서 층수·연면적·건축면적이 하나뿐인 건물의 건물·년과, 거기서 난 화재 수.

    공장·축사 단지의 화재는 단지 전체의 연면적이 적혀서 이 방법으로 찾아지지 않는다. 그만큼 건물·년을 줄여 세야 용도끼리 견줄 수 있다.
    """

    def __init__(self) -> None:
        self.buildings: Counter[int] = Counter()  # 해마다의 건물 수 (줄이지 않은 것)
        self.homes: dict[int, Counter[tuple[Cell, Look]]] = defaultdict(Counter)
        self.fires: dict[int, Counter[tuple[Cell, Look]]] = defaultdict(Counter)

    def total(self) -> tuple[Counter, Counter]:
        return sum(self.homes.values(), Counter()), sum(self.fires.values(), Counter())


def find_lone(groups: Iterable[tuple[list[str], list[Case]]], homes: dict[str, Homes], kinds: list[Kind], codes: Codes, years: tuple[int, ...], single: dict[tuple[str, int, int], float]) -> Lone:
    """single은 (연면적 묶음, 층수, 연면적) → 그런 건물의 화재 가운데 건물 하나의 연면적이 적힌 비율."""
    out = Lone()
    looks: dict[tuple[str, int, int], tuple[Cell, Look]] = {}

    def seen(code: str, i: int) -> float:
        use, detail, *_, f, a = kinds[homes[code].kind[i]]
        return single.get((register.size_group_of_building(use, detail), register.OFFICIAL_FLOOR[f], a), 1.0)

    def look(code: str, i: int) -> tuple[Cell, Look]:
        h = homes[code]
        key = (codes.sgg[code].split()[0], h.kind[i], h.year[i])
        if key not in looks:
            use, detail, _, roof, frame, f, a = kinds[h.kind[i]]
            looks[key] = ((key[0], register.five_use(use, detail), f, a), (register.era(h.year[i]), register.use_name(use, detail), register.frame_group(frame), roof or "모름"))
        return looks[key]

    for members, cases in groups:
        index: dict[tuple[int, int, int], list[tuple[str, int]]] = defaultdict(list)
        for code in members:
            h = homes[code]
            for i, (size, floors) in enumerate(zip(h.size, h.floors)):
                if floors and size >> 30 >= SURE_AREA * 10 and size & FOOT:
                    index[(floors, (size >> 30) // 10, (size & FOOT) // 10)].append((code, i))
        for spot in index.values():
            if len(spot) == 1:
                (code, i), built, part = spot[0], homes[spot[0][0]].year[spot[0][1]], seen(*spot[0])
                for y in years:
                    if built <= y:
                        whole = 1.0 if built < y else 0.5
                        out.buildings[y] += whole  # type: ignore[assignment]
                        out.homes[y][look(code, i)] += whole * part  # type: ignore[assignment]
        for case in cases:
            found = [(code, i) for a in (case.area - 1, case.area) for b in (case.foot - 1, case.foot) for code, i in index.get((case.floors, a, b), ())
                     if near(case.area, homes[code].size[i] >> 30) and near(case.foot, homes[code].size[i] & FOOT) and homes[code].year[i] <= case.fire["year"]]
            if len(found) == 1:
                (code, i) = found[0]
                size = homes[code].size[i]
                if len(index[(case.floors, (size >> 30) // 10, (size & FOOT) // 10)]) == 1:
                    out.fires[case.fire["year"]][look(code, i)] += 1
    return out


def compare_groups(lone: Lone, k: int) -> list[dict[str, Any]]:
    """간접 표준화. 시도·용도·층수·연면적이 같은 건물끼리는 발생률이 같다고 볼 때의 화재 수와 실제 화재 수를 견준다."""
    homes, fires = lone.total()
    fires_in, homes_in = Counter(), Counter()
    for (cell, _), n in fires.items():
        fires_in[cell] += n
    for (cell, _), n in homes.items():
        homes_in[cell] += n
    actual, expected = Counter(), Counter()
    for (_, look), n in fires.items():
        actual[look[k]] += n
    for (cell, look), n in homes.items():
        expected[look[k]] += fires_in[cell] * n / homes_in[cell]
    rows = []
    for key in expected:
        if expected[key] >= 1:
            low, high = register.poisson_interval(actual[key])
            rows.append({"label": key, "fires": actual[key], "expected": round(expected[key], 1), "ratio": round(actual[key] / expected[key], 3), "ci95": [round(low / expected[key], 3), round(high / expected[key], 3)]})
    order = {name: i for i, name in enumerate(register.ERAS)}
    return sorted(rows, key=lambda r: order.get(r["label"], -r["fires"]))


def columns_of(extra: tuple[str, ...]) -> list[str]:
    """names_of의 여덟째부터의 이름. 세부 용도의 배수는 층수와 연면적에 따라 조금씩 다르게 둔다."""
    return [column for name in extra for column in ((name, "use_floors", "use_area") if name == "use" else (name,))]


def names_of(cell: Cell, look: Look, extra: tuple[str, ...]) -> list[tuple]:
    """발생률을 이루는 배수마다, 이 건물이 속한 묶음의 이름. 앞의 일곱은 occurrence.estimate와 같고, 뒤는 extra에 든 것이다."""
    sido, use, f, a = cell
    f = register.OFFICIAL_FLOOR[f]
    out: list[tuple] = [(sido, use), (sido, f), (sido, a), (use, a), (use, f), (f, a), (use, f, a)]
    for name in extra:
        value: str | None = look[LOOKS.index(name)]
        value = None if value in ("모름", "") or value in register.ONLY_USES else value
        out.append((use if name == "use" else "", value))
        if name == "use":
            out += [(value, f if value else None), (value, a if value else None)]
    return out


Table = dict[tuple, float]


def fold(table: Counter[tuple[Cell, Look]], extra: tuple[str, ...]) -> Table:
    """extra에 없는 것은 구별하지 않고 합친다."""
    out: Counter[tuple] = Counter()
    for (cell, look), n in table.items():
        out[tuple(names_of(cell, look, extra))] += n
    return out


def fit(homes: Table, fires: Table, extra: tuple[str, ...], prior: float) -> list[dict[Any, float]]:
    """배수마다의 표. 연대·세부 용도·구조·지붕의 배수는 평균이 1이 되게 하고, 모르는 것은 1로 둔다.

    그래야 지도에서 그 값을 모르는 건물에 배수를 곱하지 않은 것과 뜻이 같다.
    """
    keys, centered = list(homes), [7 + d for d, column in enumerate(columns_of(extra)) if column in LOOKS]
    return register.balance([homes[k] for k in keys], [fires.get(k, 0.0) for k in keys], list(zip(*keys)), centered, prior, tol=1e-4, rounds=80)[1]


def likelihood(homes: Table, fires: Table, factors: list[dict[Any, float]]) -> float:
    """새 화재가 난 바로 그 건물들을 이 발생률이 얼마나 잘 짚었나 (건물 한 동마다의 로그 가능도의 합). 해마다 화재 수가 다른 것은 빼고 본다."""
    rate = {key: math.prod(table.get(name, 1.0) for table, name in zip(factors, key)) for key in homes}
    whole = math.fsum(rate[key] * n for key, n in homes.items())
    return math.fsum(y * math.log(rate[key] / whole) for key, y in fires.items() if key in rate)


def choose_looks(near_lone: Lone, far_lone: Lone) -> dict[str, Any]:
    """연대·세부 용도·구조·지붕 가운데 무엇을 발생률에 넣을지, 배수를 1 쪽으로 얼마나 당길지.

    2020-2023년에서 한 해씩 빼고 잰 값이 가장 큰 것을 고르되, 하나를 더 넣어도 2024-2025년의 로그 가능도가 MIN_GAIN만큼 나아지지 않는 것은 후보에서 뺀다.
    """

    def together(tables: dict[int, Table], years: Iterable[int]) -> Table:
        return sum((Counter(tables[y]) for y in years), Counter())

    def test(extra: tuple[str, ...], prior: float) -> tuple[list[dict[Any, float]], float, float]:
        homes, fires = {y: fold(t, extra) for y, t in near_lone.homes.items()}, {y: fold(near_lone.fires[y], extra) for y in near_lone.homes}
        within = 0.0
        for out in homes:
            rest = [y for y in homes if y != out]
            within += likelihood(homes[out], fires[out], fit(together(homes, rest), together(fires, rest), extra, prior))
        fitted = fit(together(homes, homes), together(fires, homes), extra, prior)
        return fitted, within, likelihood(*(fold(t, extra) for t in far_lone.total()), fitted)

    results = {(extra, LOOK_PRIORS[0]): test(extra, LOOK_PRIORS[0]) for extra in CHOICES}
    _, first, second = results[CHOICES[0], LOOK_PRIORS[0]]
    gain = lambda key: {"chosen_on": round(results[key][1] - first, 1), "confirmed_on": round(results[key][2] - second, 1)}  # noqa: E731
    rows = [{"looks": list(extra), **gain((extra, LOOK_PRIORS[0]))} for extra in CHOICES]
    held = [r for r in rows if all(r["confirmed_on"] > q["confirmed_on"] + MIN_GAIN for q in rows if set(q["looks"]) < set(r["looks"]))]
    best = tuple(max(held, key=lambda r: r["chosen_on"])["looks"])
    for prior in LOOK_PRIORS[1:]:
        results[best, prior] = test(best, prior)
    priors = [{"prior": prior, **gain((best, prior))} for prior in sorted(LOOK_PRIORS)]
    prior = max(priors, key=lambda r: r["chosen_on"])["prior"]
    print("      " + "\n      ".join([(" + ".join(LOOK_NAMES[x] for x in r["looks"]) or "용도·층수·연면적만") + f": 한 해씩 빼고 {r['chosen_on']:+.1f}, 2024-2025년 {r['confirmed_on']:+.1f}" for r in rows]))
    print("      1 쪽으로 당기는 세기: " + ", ".join(f"{r['prior']:g}건 {r['chosen_on']:+.1f} / {r['confirmed_on']:+.1f}" for r in priors))
    multipliers: dict[str, dict[str, Any]] = {}
    for column, table in zip(columns_of(best), results[best, prior][0][7:]):
        if column in LOOKS:
            multipliers[column] = {name: round(v, 3) for (_, name), v in table.items() if name is not None}
        else:
            size = len(register.FLOORS if column == "use_floors" else register.AREAS)
            multipliers[column] = {name: [round(table.get((name, k), 1.0), 3) for k in range(size)] for name, _ in table if name is not None}
    return {"rows": rows, "chosen": list(best), "priors": priors, "prior": prior, "multipliers": multipliers}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--register", type=Path, required=True, help="건물요약.csv.gz")
    ap.add_argument("--emd", type=Path, required=True, help="읍면동_시도_연도.json이 든 폴더")
    args = ap.parse_args()

    codes = Codes()
    _, fires = fire_data.load_building_fires()
    foot = {r["WRINV_NO"].strip(): int(to_float(r["BTTM_AREA"]) or 0) for r in fire_data.iter_rows(("WRINV_NO", "BTTM_AREA"))}
    places, joined = join_emd(read_emd_fires(args.emd))
    in_range = [f for f in fires if f["year"] in EMD_YEARS]
    joined["building_fires"], joined["building_joined"] = len(in_range), sum(f["id"] in places for f in in_range)
    print(f"[1/5] 읍면동: 2020-2023년 화재 {joined['fires']:,}건 가운데 {joined['joined']:,}건을 이음 ({joined['joined'] / joined['fires']:.1%}). 건축물 화재는 {joined['building_joined']:,}/{joined['building_fires']:,}건")

    homes, kinds, facts = read_register(args.register, codes)
    print(f"[2/5] 건축물대장 {facts['total']:,}동 (부속 {facts['annex']:,}동). 읍면동을 알 수 없는 건물 {facts['no_place']:,}동. 조건 {len(kinds):,}가지")

    unit_of = {f["id"]: u for f in fires if f["id"] in places and (u := codes.place_unit.get(places[f["id"]])) is not None}
    cases = [Case(f, foot[f["id"]], codes.codes.get(places.get(f["id"], ("", "")), []), unit_of.get(f["id"])) for f in fires if f["area"] and f["area"] >= 1 and f["floors"] and f["floors"] >= 1]

    # 읍면동까지 아는 화재: 진짜 동네와 엉뚱한 동네에서 같은 건물 찾기
    wrong = decoys(cases, homes, codes)
    jobs: dict[str, list[tuple[int, bool]]] = defaultdict(list)
    for k, case in enumerate(cases):
        if k in wrong:
            for code in case.codes:
                if code in homes:
                    jobs[code].append((k, True))
            jobs[wrong[k]].append((k, False))
    here: dict[int, list[tuple[str, int]]] = defaultdict(list)  # 건축면적까지 같은 건물
    there: dict[int, list[tuple[str, int]]] = defaultdict(list)  # 엉뚱한 동네에서 찾은 것
    counts: dict[tuple[int, bool], list[int]] = defaultdict(lambda: [0, 0])
    for code, members in jobs.items():
        h = homes[code]
        index = h.by_floor_area()
        for k, real in members:
            found = same_size(cases[k], h, index)
            exact = same_foot(cases[k], h, found)
            counts[(k, real)][0] += len(found)
            counts[(k, real)][1] += len(exact)
            if exact:
                (here if real else there)[k] += [(code, i) for i in exact]
    group_of = {k: register.fire_group(cases[k].fire) for k in wrong}
    checked = [(k, counts[(k, True)], counts[(k, False)]) for k in wrong]
    by = lambda key: shares((key(k), a[0] > 0, b[0] > 0) for k, a, b in checked)  # noqa: E731
    solid = shares((True, a[0] > 0, b[0] > 0) for k, a, b in checked if register.wall_of(cases[k].fire) in register.SOLID_WALLS and 100 <= cases[k].area < 1000)[True]
    whole = by(lambda k: 0)[0]
    exact_here, exact_there = sum(a[1] == 1 for _, a, _ in checked) / len(checked), sum(b[1] == 1 for _, _, b in checked) / len(checked)
    print(f"[3/5] 같은 층수·연면적의 건물이 있는 화재 {whole['here']:.1%}, 엉뚱한 읍면동에서는 {whole['elsewhere']:.1%}. 건축면적까지 같은 건물이 딱 하나인 화재 {exact_here:.1%} (엉뚱한 읍면동 {exact_there:.1%})")

    # 확실한 짝: 대장과 화재 기록에 무엇이라고 적혔나
    kind_of = lambda home: homes[home[0]].kind[home[1]]  # noqa: E731
    alone = lambda lists: {k: found[0] for k, found in lists.items() if len(found) == 1 and cases[k].area >= SURE_AREA and group_of[k] != "가설"}  # noqa: E731
    pairs, chance = alone(here), alone(there)
    use_pairs, wall_pairs, roof_pairs = (defaultdict(Counter) for _ in range(3))
    for k, home in pairs.items():
        fire = cases[k].fire
        use, _, _, roof, frame, _, _ = kinds[kind_of(home)]
        use_pairs[use][fire["place"][1]] += 1
        wall_pairs[frame][register.wall_of(fire) or "기타·미상"] += 1
        roof_pairs[roof or "모름"][register.roof_of(fire) or "기타·미상"] += 1
    tried = sum(cases[k].area >= SURE_AREA and group_of[k] != "가설" for k in wrong)
    left = (tried - len(pairs)) / (tried - len(chance))  # 정말 같은 건물이 하나로 가려지지 않은 화재의 비율
    like = Likeness(kinds, ((cases[k].fire, kind_of(h)) for k, h in pairs.items()), ((cases[k].fire, kind_of(h)) for k, h in chance.items()), left)

    # 대장에 있는 건물에서 난 몫. 크기가 같고 기록된 장소·구조와도 맞는 건물이 있는지를 본다
    fits = {k: tuple(any(like.weight(cases[k].fire, kind_of(home)) >= 1 for home in lists.get(k, ())) for lists in (here, there)) for k in wrong}
    size_of = lambda k: bisect_right(register.SHARE_EDGES, cases[k].area)  # noqa: E731
    by_floors = lambda k: min(cases[k].floors, 4)  # 1, 2, 3, 4층 이상  # noqa: E731
    known_area = lambda k: KNOWN_AREA[0] <= cases[k].area < KNOWN_AREA[1]  # noqa: E731
    nothing = {"n": 0, "here": 0.0, "elsewhere": 0.0, "beyond_chance": 0.0}

    def row_of(label: dict[str, str], parts: list[dict[str, Any]], known: dict[str, Any]) -> dict[str, Any]:
        """구간마다의 비율을 known에 견준 것. error는 그 표준오차다."""
        top = known["beyond_chance"]
        spread_of = lambda r: math.sqrt((r["here"] * (1 - r["here"]) + r["elsewhere"] * (1 - r["elsewhere"])) / r["n"]) / (1 - r["elsewhere"]) if r["n"] and r["elsewhere"] < 1 else 1.0  # noqa: E731
        return {**label, "sizes": parts, "known": known, "share": [round(min(1.0, max(0.0, r["beyond_chance"]) / top), 4) for r in parts], "error": [round(min(1.0, spread_of(r) / top), 4) for r in parts]}

    small = shares(((group_of[k], by_floors(k), size_of(k)), *fits[k]) for k in wrong)
    known = shares(((group_of[k], by_floors(k)), *fits[k]) for k in wrong if known_area(k))
    makeshift = shares((size_of(k), *fits[k]) for k in wrong if group_of[k] == "가설")
    every_floor = shares(((by_floors(k), bisect_right(fire_data.AREA_EDGES, cases[k].area)), *fits[k]) for k in wrong if group_of[k] != "가설")
    every_known = shares((by_floors(k), *fits[k]) for k in wrong if group_of[k] != "가설" and known_area(k))
    registered: dict[str, Any] = {"edges": list(register.SHARE_EDGES), "known_area": list(KNOWN_AREA), "rows": [], "units": []}
    for g in register.GROUPS[1:]:
        for floors, name in enumerate(register.SHARE_FLOORS, 1):
            registered["rows"].append(row_of({"group": g, "floors": name}, [small.get((g, floors, i), nothing) for i in range(len(register.SHARE_EDGES))], known[(g, floors)]))
            registered["rows"][-1]["share"].append(1.0)
    registered["rows"].append(row_of({"group": "가설", "floors": ""}, [makeshift.get(i, nothing) for i in range(len(register.SHARE_EDGES) + 1)], every_known[1]))
    for floors, name in enumerate(register.UNIT_FLOORS, 3):
        registered["units"].append(row_of({"floors": name}, [every_floor.get((floors, a), nothing) for a in range(register.SURE_CLASS)], every_known[floors]))
    print("      대장에 있는 건물에서 난 몫 (50㎡ 미만/50-100/100-200/200㎡ 이상): " + "  ".join(f"{r['group']} {r['floors']} " + "/".join(f"{v:.0%}" for v in r["share"]) for r in registered["rows"]))
    print("      200㎡ 미만으로 적힌 것이 건물 전체의 면적인 비율 (100㎡ 미만/100-200): " + "  ".join(f"{r['floors']} " + "/".join(f"{v:.0%}" for v in r["share"]) for r in registered["units"]))

    # 장소·층수·연면적마다, 불이 난 건물이 대장에는 어떤 용도로 적혀 있나
    def five_uses(fire: dict[str, Any], found: list[tuple[str, int]]) -> list[float]:
        out, whole = [0.0] * len(register.USES), 0.0
        for home in found:
            five, weight = register.five_use(*kinds[kind_of(home)][:2]), like.weight(fire, kind_of(home))
            whole += weight
            if five is not None:
                out[five] += weight
        return [v / whole for v in out]

    tried_in, seen_in = Counter(), Counter()
    uses_in: dict[tuple, list[float]] = defaultdict(lambda: [0.0] * len(register.USES))
    for k in wrong:
        fire = cases[k].fire
        if group_of[k] == "가설":
            continue
        group, floors, a = register.place_group(fire), register.floor_class(fire["floors"]), register.area_class(fire["area"])
        tried_in[(group, a)] += 1
        for real, lists in ((True, here), (False, there)):
            if k in lists:
                seen_in[(real, group, a)] += 1
                for u, v in enumerate(five_uses(fire, lists[k])):
                    uses_in[(real, group, floors, a)][u] += v
    building_use = {}
    for group in sorted({g for g, _ in tried_in}, key=lambda g: -sum(n for (name, _), n in tried_in.items() if name == g)):
        building_use[group] = []
        for floors in range(len(register.FLOORS)):
            row = []
            for a in range(len(register.AREAS)):
                n, chance_n = tried_in[(group, a)], seen_in[(False, group, a)]
                part = (n - seen_in[(True, group, a)]) / (n - chance_n) if n > chance_n else 1.0
                row.append([round(x - min(1.0, part) * y, 1) for x, y in zip(uses_in[(True, group, floors, a)], uses_in[(False, group, floors, a)])])
            building_use[group].append(row)
    in_sgg: dict[str, list[str]] = defaultdict(list)
    for code in homes:
        in_sgg[codes.sgg[code].replace(" ", "")].append(code)

    # 적힌 연면적이 건물 하나의 것인가. 그렇지 않은 화재는 더 작은 건물에 나눠 넣는다
    own_size: dict[str, Any] = {"reference": solid, "beyond_chance": sizes_of((register.size_group(cases[k].fire), register.area_class(cases[k].area), a[0] > 0, b[0] > 0) for k, a, b in checked if group_of[k] != "가설"), "fires": {}}
    links = register.Links({"registered": registered, "building_use": building_use, "looks": {"multipliers": {}}, "own_size": own_size})
    sizes: dict[tuple[str, int], tuple[list[float], list[float]]] = defaultdict(lambda: ([0.0] * len(register.AREAS), [0.0] * len(register.AREAS)))
    for case in cases:
        if case.fire["year"] in EMD_YEARS and register.fire_group(case.fire) != "가설":
            g, a = register.size_group(case.fire), register.area_class(case.area)
            n, p = links.registered_share(case.fire), links.own_size[g][a]
            if case.floors > len(register.SHARE_FLOORS) and a < register.SURE_CLASS:  # 세대나 점포의 면적이 적힌 몫은 얼마나 큰 건물인지 알 수 없어 세지 않는다
                n *= links.unit_share[register.UNIT_FLOORS[case.floors > 3]][a]
            sizes[(g, register.floor_class(case.floors))][0][a] += n * p
            sizes[(g, register.floor_class(case.floors))][1][a] += n * (1 - p)
    single: dict[tuple[str, int, int], float] = {}
    for g in own_size["beyond_chance"]:
        own_size["fires"][g] = []
        for floors in range(len(register.FLOORS)):
            own, pooled = sizes[(g, floors)]
            total = spread(own, pooled)
            own_size["fires"][g].append([round(v, 1) for v in total])
            single.update({(g, floors, a): own[a] / total[a] for a in range(len(register.AREAS)) if total[a] > 0})
    print("      적힌 연면적이 건물 하나의 것인 비율 (200㎡부터 구간마다): " + "  ".join(f"{g} " + "/".join(f"{v:.0%}" for v in links.own_size[g][register.SURE_CLASS :]) for g in own_size["beyond_chance"]))

    # 하나로 가려지는 건물끼리 견주기. 2020-2023년은 읍면동 안에서, 읍면동을 모르는 2024-2025년은 시군구 안에서 찾는다
    solid_cases = [(k, c) for k, c in enumerate(cases) if c.foot and c.area >= SURE_AREA and register.fire_group(c.fire) != "가설"]
    by_code: dict[str, list[Case]] = defaultdict(list)
    by_sgg: dict[str, list[Case]] = defaultdict(list)
    for _, case in solid_cases:
        if case.fire["year"] in EMD_YEARS:
            for code in case.codes:
                by_code[code].append(case)
        else:
            by_sgg[region_name(case.fire["sido"], case.fire["sgg"])].append(case)
    near_lone = find_lone((([code], by_code[code]) for code in homes), homes, kinds, codes, EMD_YEARS, single)
    far_lone = find_lone(((members, by_sgg[sgg]) for sgg, members in in_sgg.items()), homes, kinds, codes, TEST_YEARS, single)
    effects = {}
    for name, lone in (("near", near_lone), ("far", far_lone)):
        effects[name] = {"years": [min(lone.homes), max(lone.homes)], "homes": round(sum(lone.buildings.values()) / len(lone.homes)), "fires": sum(lone.total()[1].values()), **{look: compare_groups(lone, k) for k, look in enumerate(LOOKS)}}
        print(f"[4/5] {effects[name]['years'][0]}-{effects[name]['years'][1]}년: 하나로 가려지는 건물 {effects[name]['homes']:,}동에서 난 화재 {effects[name]['fires']:,}건" if name == "near" else f"      {effects[name]['years'][0]}-{effects[name]['years'][1]}년: {effects[name]['homes']:,}동, {effects[name]['fires']:,}건")
        for look in LOOKS:
            print(f"      {LOOK_NAMES[look]}: " + "  ".join(f"{r['label']} {r['ratio']:.2f}배" for r in effects[name][look] if r["fires"] >= 50))
    looks = choose_looks(near_lone, far_lone)
    print("      고른 것: " + " + ".join(LOOK_NAMES[x] for x in looks["chosen"]) + "  " + ", ".join(f"{name} {v}" for x in looks["chosen"] for name, v in looks["multipliers"][x].items()))

    # 건물 수: 시도 × 조건마다, 사용승인 연도별로
    stock: Counter[tuple[str, int, int]] = Counter()  # (시도, 조건, 사용승인 구간)
    unit_rows: dict[tuple[int, str], Counter] = defaultdict(Counter)
    for code, h in homes.items():
        sido, unit = codes.sgg[code].split()[0], unit_rows[(codes.unit[code], codes.sgg[code])]
        for kind, year in zip(h.kind, h.year):
            stock[(sido, kind, register.column(year))] += 1
            unit[register.five_use(*kinds[kind][:2])] += 1
            unit["건물"] += 1
            unit["연도"] += year > 0
            unit["노후"] += 0 < year <= OLD_YEAR
    lines: dict[tuple, Counter] = defaultdict(Counter)
    for (sido, kind, col), n in stock.items():
        use, detail, wall, roof, _, f, a = kinds[kind]
        lines[(sido, use, detail, wall, roof, f, a)][col] += n
    order = {key: i for i, key in enumerate(sorted(lines))}
    with fire_data.open_gzip(STOCK_DIR / register.BUILDINGS_NAME) as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["시도", "용도", "세부", "벽", "지붕", "층수", "연면적", *register.COLUMNS])
        for key in order:
            sido, use, detail, wall, roof, fl, ar = key
            w.writerow([sido, use, detail, wall, roof, FLOOR_FROM[fl] if fl >= 0 else "", AREA_FROM[ar] if ar >= 0 else "", *(lines[key][c] or "" for c in range(len(register.COLUMNS)))])

    # 시군구까지만 알아도: 층수·연면적·건축면적이 모두 같은 건물 (2024-2025년 화재에는 읍면동이 없다)
    waiting: dict[str, list[int]] = defaultdict(list)
    for k, case in enumerate(cases):
        if case.foot:
            waiting[region_name(case.fire["sido"], case.fire["sgg"])].append(k)
    buildings: dict[str, Counter[tuple[int, int]]] = {}
    right = one = 0
    several: Counter[str] = Counter()  # 어느 건물인지 아는데 시군구에는 값이 같은 건물이 더 있는 화재에서, 무게가 바로 놓이는지
    three = [Counter() for _ in range(3)]  # 그런 화재의 다섯 용도: 실제, 똑같이 나눌 때, 무게를 둘 때
    for sgg, members in waiting.items():
        nearby: dict[tuple[int, int, int], list[tuple[str, int]]] = defaultdict(list)
        for code in in_sgg.get(sgg, ()):
            h = homes[code]
            for i, (size, floors) in enumerate(zip(h.size, h.floors)):
                if floors and size >> 30 and size & FOOT:
                    nearby[(floors, (size >> 30) // 10, (size & FOOT) // 10)].append((code, i))
        for k in members:
            case, found = cases[k], []
            for a in (case.area - 1, case.area):
                for b in (case.foot - 1, case.foot):
                    for code, i in nearby.get((case.floors, a, b), ()):
                        h = homes[code]
                        if near(case.area, h.size[i] >> 30) and near(case.foot, h.size[i] & FOOT) and h.year[i] <= case.fire["year"]:
                            found.append((code, i))
            if not found:
                continue
            if len(found) == 1 and case.codes:  # 읍면동을 아는 화재로 이 방법이 맞는지 본다
                one += 1
                right += found[0][0] in case.codes
            sido, weights = codes.sgg[found[0][0]].split()[0], [like.weight(case.fire, kind_of(home)) for home in found]
            tally: dict[tuple[int, int], float] = defaultdict(float)
            for (code, i), weight in zip(found, weights):
                use, detail, wall, roof, _, f, a = kinds[homes[code].kind[i]]
                tally[(order[(sido, use, detail, wall, roof, f, a)], register.column(homes[code].year[i]))] += weight
            buildings[case.fire["id"]] = draw(tally)
            if k in pairs and len(found) > 1:  # 답은 제 읍면동에서 하나뿐인 건물이라, 견줄 건물도 그런 것만 남긴다
                in_code = Counter(code for code, _ in found)
                rivals = [(home, weight) for home, weight in zip(found, weights) if in_code[home[0]] == 1]
                if len(rivals) > 1 and any(home == pairs[k] for home, _ in rivals):
                    several["n"] += 1
                    truth, summed = kinds[kind_of(pairs[k])], sum(weight for _, weight in rivals)
                    three[0][register.five_use(*truth[:2])] += 1
                    for home, weight in rivals:
                        kind = kinds[kind_of(home)]
                        three[1][register.five_use(*kind[:2])] += 1 / len(rivals)
                        three[2][register.five_use(*kind[:2])] += weight / summed
                        for name, same in (("use", kind[0] == truth[0]), ("wall", kind[2] == truth[2])):
                            several[name + "_even"] += same / len(rivals)
                            several[name] += same * weight / summed
    with fire_data.open_gzip(STOCK_DIR / register.FIRES_NAME) as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["조사서번호", "구역", "건물"])
        for fire in fires:
            unit, places_of = unit_of.get(fire["id"], ""), buildings.get(fire["id"], {})
            if unit != "" or places_of:
                w.writerow([fire["id"], unit, " ".join(f"{i}:{col}:{n}" for (i, col), n in sorted(places_of.items()))])
    recent = [c for c in cases if c.fire["year"] > EMD_YEARS[-1]]
    print(f"[5/5] 시군구만으로 이은 화재 {len(buildings):,}건 (2024-2025년 {sum(c.fire['id'] in buildings for c in recent):,}/{len(recent):,}건). 하나로 이어진 {one:,}건 가운데 읍면동도 맞은 것 {right / one:.1%}")
    rate = {name: round(several[name] / several["n"], 4) for name in ("use", "use_even", "wall", "wall_even")}
    print(f"      값이 같은 건물이 여럿인 {several['n']:,}건: 진짜 건물과 용도가 같은 건물에 놓인 무게 {rate['use_even']:.1%} → {rate['use']:.1%}, 구조가 같은 건물 {rate['wall_even']:.1%} → {rate['wall']:.1%}")

    with open(STOCK_DIR / register.UNITS_NAME, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["구역", "시군구", "건물", "사용승인 연도 있음", f"{OLD_YEAR}년 이전", *register.USES, "용도 모름"])
        for (unit, sgg), c in sorted(unit_rows.items()):
            w.writerow([unit, sgg, c["건물"], c["연도"], c["노후"], *(c[k] for k in range(len(register.USES))), c[None]])

    ends: dict[str, dict[str, list[int]]] = {}
    for sido in sorted({s for s, _, _ in facts["main"]}):
        ends[sido] = {use: [sum(n for (s, u, built), n in facts["main"].items() if s == sido and u == k and built <= y) for y in range(YEARS[0] - 1, YEARS[-1] + 1)] for k, use in enumerate(register.USES)}
    fire_data.save_json(
        LINKS_NAME,
        {
            "source": {"register": "국토교통부 건축물대장 표제부 2026년 11월", "register_sha256": sha256(args.register), "emd": "소방청 지역별 화재피해 현황 (공공데이터포털 15142972) 2020-2023년"},
            "register": {k: facts[k] for k in ("total", "annex", "no_place")},
            "emd": {**joined, "units": len({u for u, _ in unit_rows}), "with_unit": sum(f["id"] in unit_of for f in in_range)},
            "found": {**whole, "exact": round(exact_here, 4), "exact_elsewhere": round(exact_there, 4)},
            "by_wall": [{"label": k or "기타·미상", **v} for k, v in sorted(by(lambda k: register.wall_of(cases[k].fire)).items(), key=lambda x: -x[1]["n"])],
            "by_area": [{"label": register.AREAS[k], **v} for k, v in sorted(by(lambda k: bisect_right(fire_data.AREA_EDGES, cases[k].area)).items())],
            "registered": registered,
            "own_size": own_size,
            "pairs": {"n": len(pairs), **{name: {key or "모름": dict(c.most_common(6)) | {"합": sum(c.values())} for key, c in sorted(t.items(), key=lambda x: -sum(x[1].values()))} for name, t in (("use", use_pairs), ("wall", wall_pairs), ("roof", roof_pairs))}},
            "effects": effects,
            "looks": looks,
            "several": {"n": several["n"], **rate, "by_use": [{"label": label, **{name: round(c[u]) for name, c in zip(("actual", "even", "weighted"), three)}} for u, label in enumerate(register.USES)]},
            "by_sgg": {"linked": len(buildings), "recent": sum(c.fire["id"] in buildings for c in recent), "recent_cases": len(recent), "one": one, "right_emd": round(right / one, 4)},
            "main_buildings": {
                "years": list(range(YEARS[0] - 1, YEARS[-1] + 1)),
                "sido": ends,
                "sizes": {name: {sido: [table[(sido, k)] for k in range(n)] for sido in ends} for (name, table), n in zip(facts["sizes"].items(), (len(register.FLOORS), len(register.AREAS)))},
            },
        },
        {"building_use": building_use},
    )
    print(f"저장: data/stock/{register.BUILDINGS_NAME} ({len(order):,}줄), {register.FIRES_NAME}, {register.UNITS_NAME}, data/{LINKS_NAME}")


if __name__ == "__main__":
    main()
