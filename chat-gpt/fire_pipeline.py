#!/usr/bin/env python3
"""화재 데이터 복합 위험 패턴 마이닝 파이프라인 (A-Priori / PCY + Upstage Solar 감사)

표준 라이브러리만 사용합니다. 설치할 패키지 없음.

단계
  1. 소방청 화재현황 CSV -> 장바구니(basket) 변환 (건물구조·연소확대물·시간대·기상 등 포함)
  2. A-Priori vs PCY 벤치마크 (후보 쌍 C2 수, 시간, 결과 동일 여부)
  3. '피해 큰 화재' vs '나머지 화재' 비교: 큰 피해에서만 유독 자주 나오는 조합 추출
  4. Upstage Solar 에이전트가 자명한 조합을 걸러내고 해석 + 점검 항목 작성

실행 예
  python fire_pipeline.py                       # 전체 화재, 재산피해 상위 5% 기준
  python fire_pipeline.py --place 음식점         # 장소 지정
  python fire_pipeline.py --target casualty     # 인명피해 발생 화재 기준
  python fire_pipeline.py --no-llm              # Solar 호출 없이 코드 단계만
결과: out/report.md, out/benchmark.json
"""
import argparse
import math
import csv
import glob
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from itertools import combinations

HERE = os.path.dirname(os.path.abspath(__file__))


def resolve_default_data():
    candidates = [
        os.path.join(HERE, "data", "소방청_화재현황_2020_2025.csv.gz"),
        os.path.join(HERE, "data", "fire_2020_2025"),
        os.path.join(HERE, "data", "소방청_화재현황_20231231.csv.gz"),
        os.path.join(HERE, "data", "소방청_화재현황_20231231.csv"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return candidates[0]


DEFAULT_DATA = resolve_default_data()
OUT = os.path.join(HERE, "out")
SOLAR_URL = "https://api.upstage.ai/v1/chat/completions"


# ───────────────────────── 유틸 ─────────────────────────
def load_env(path=os.path.join(HERE, ".env")):
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env.update({k: os.environ[k] for k in ("UPSTAGE_API_KEY","UPSTAGE_MODEL") if k in os.environ})
    return env


def to_float(s):
    try:
        return float((s or "").replace(",", "").strip())
    except ValueError:
        return None


def parse_dt(s):
    v = (s or "").strip()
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


def col(r, new_key, old_key):
    v = r.get(new_key)
    if v is None:
        v = r.get(old_key)
    return (v or "").strip()


def iter_csv_rows(data_path):
    files = sorted(glob.glob(os.path.join(data_path, "*.csv"))) if os.path.isdir(data_path) else [data_path]
    for fp in files:
        enc = "cp949" if "20231231" in os.path.basename(fp) else "utf-8-sig"
        opener = gzip.open(fp, "rt", encoding=enc, errors="replace", newline="") if fp.endswith(".gz") else open(fp, encoding=enc, errors="replace", newline="")
        with opener as f:
            reader = csv.DictReader(f)
            if reader.fieldnames:
                reader.fieldnames = [h.strip().upper() for h in reader.fieldnames]
            for r in reader:
                yield r


# ───────────────────────── 1. 장바구니 변환 ─────────────────────────
SKIP_VALUES = {
    "", "미상", "미상(발화원인)", "해당없음",
    "기타", "기타(발화원인)", "기타 조", "기타 즙",
    "기타(건물구조조코드)", "기타(건물구조즙코드)", "N",
}


def build_basket(r):
    """CSV 한 행(화재 1건) -> 아이템 집합. 연속 수치는 구간으로 양자화(= 세부 수치를 버림)."""
    items = set()

    def add(prefix, val):
        v = (val or "").strip()
        if v not in SKIP_VALUES:
            items.add(f"{prefix}:{v}")

    add("장소대", col(r, "FCLT_PLC_LCLSF_NM", "장소대분류"))
    add("장소중", col(r, "FCLT_PLC_MCLSF_NM", "장소중분류"))
    add("발화요인", col(r, "IGTN_DMNT_LCLSF_NM", "발화요인대분류"))
    add("발화열원", col(r, "IGTN_HTSRC_NM", "발화열원"))
    add("최초착화물", col(r, "FRST_IGOBJ_LCLSF_NM", "최초착화물대분류"))
    add("연소확대물", col(r, "CMBS_EXPOBJ_LCLSF_NM", "연소확대물대분류"))
    add("구조(기둥벽)", col(r, "BLDG_STRCTR_NM", "건물구조조"))
    add("구조(지붕)", col(r, "BLDG_SRTRF_NM", "건물구조즙"))
    add("건물상태", col(r, "BLDG_STTS_NM", "건물상태"))

    floor = to_float(col(r, "IGTN_FLR_NM", "발화층"))
    if floor is not None:
        if floor < 0:
            items.add("발화층:지하")
        elif floor <= 1:
            items.add("발화층:1층")
        elif floor <= 3:
            items.add("발화층:2~3층")
        else:
            items.add("발화층:4층이상")

    height = to_float(col(r, "GRND_NOFL", "건물층수(지상)"))
    if height is not None and height >= 1:
        items.add("건물규모:" + ("저층(1~2)" if height <= 2 else "중층(3~5)" if height <= 5 else "고층(6+)"))

    dt = parse_dt(col(r, "RCPT_DT", "접수일시"))
    if dt:
        items.add("시간대:" + ("심야(00-06)" if dt.hour < 6 else "주간(06-18)" if dt.hour < 18 else "야간(18-24)"))
        items.add("계절:" + ("겨울" if dt.month in (12, 1, 2) else "봄" if dt.month <= 5 else "여름" if dt.month <= 8 else "가을"))
        arr = parse_dt(col(r, "GRNDS_ARVL_DT", "도착일시"))
        if arr and arr >= dt:
            mins = (arr - dt).total_seconds() / 60
            items.add("출동도착:" + ("7분이상" if mins >= 7 else "7분미만"))

    hum = to_float(col(r, "HR_UNIT_HUM", "습도"))
    if hum is not None and hum > 0:
        items.add("습도:" + ("건조(<30)" if hum < 30 else "보통(30-60)" if hum < 60 else "습함(60+)"))

    dist = to_float(col(r, "FRSTN_GRNDS_DSTNC", "소방서거리(km)"))
    if dist is not None and dist > 0:
        items.add("소방서거리:" + ("5km이상" if dist >= 5 else "5km미만"))
    return items


def load_records(path, place):
    """(basket, 재산피해, 인명피해) 리스트와 재산피해 95% 분위수를 반환."""
    rows = list(iter_csv_rows(path))
    props = sorted(p for p in (to_float(col(r, "PRPT_DAM_AMT", "재산피해소계(천원)")) for r in rows) if p is not None)
    p95 = props[int(len(props) * 0.95)] if props else 0
    recs = []
    for r in rows:
        if place and not any(
            place in col(r, nk, ok)
            for nk, ok in (("FCLT_PLC_LCLSF_NM", "장소대분류"), ("FCLT_PLC_MCLSF_NM", "장소중분류"), ("FCLT_PLC_SCLSF_NM", "장소소분류"))
        ):
            continue
        basket = build_basket(r)
        if basket:
            recs.append((
                basket,
                to_float(col(r, "PRPT_DAM_AMT", "재산피해소계(천원)")) or 0,
                to_float(col(r, "HNL_DAM_CNT", "인명피해(명)소계")) or 0,
            ))
    return recs, p95, len(rows)


# ───────────────────────── 2. A-Priori / PCY 알고리즘 ─────────────────────────
def pair_hash(a, b, n_buckets):
    return (a * 10007 + b) % n_buckets


def generate_candidates_k(prev_frequent_keys, k):
    """A-Priori 후보 생성 (L_{k-1} -> C_k):
    1) Self-Join: 앞의 (k-2)개 아이템이 동일한 두 (k-1)-항목집합을 결합
    2) Downward-Closure Pruning (단조성 가지치기):
       생성된 k-후보의 모든 (k-1)-부분집합이 L_{k-1}에 속하지 않으면 즉시 탈락
    """
    cands = set()
    keys = sorted(prev_frequent_keys)
    for x in keys:
        for y in keys:
            if x[:-1] == y[:-1] and x[-1] < y[-1]:
                cand = x + (y[-1],)
                if all(cand[:j] + cand[j + 1:] in prev_frequent_keys for j in range(k)):
                    cands.add(cand)
    return cands


def apriori(baskets, min_count, max_k=3):
    """표준 A-Priori 알고리즘 (교재 §6.2) 직접 구현.
    baskets: 정렬된 int 튜플 리스트. 반환: ({itemset(tuple): count}, stats)
    """
    t0 = time.perf_counter()

    # [Pass 1] C1 카운트 -> 최소 지지도(min_count) 이상인 빈발 단일 아이템 L1 추출
    c1 = Counter()
    for b in baskets:
        c1.update(b)
    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    frequent = {(i,): c1[i] for i in l1}

    # [Pass 2] 단조성 원리(Monotonicity): L1에 속한 아이템들의 쌍으로만 후보 C2 구성
    cand2 = set(combinations(l1, 2))
    l1set = set(l1)
    c2 = Counter()
    for b in baskets:
        fb = [i for i in b if i in l1set]  # 비빈발 단일 아이템은 장바구니에서 제외
        for p in combinations(fb, 2):
            if p in cand2:
                c2[p] += 1
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    frequent.update(l2)

    stats = {
        "algorithm": "A-Priori",
        "c1_items": len(c1),
        "l1_frequent_items": len(l1),
        "c2_candidates": len(cand2),
        "l2_frequent_pairs": len(l2),
        # 하위 호환 키
        "frequent_items": len(l1),
        "frequent_pairs": len(l2),
    }

    # [Pass k >= 3] L_{k-1} -> C_k (Self-Join + Pruning) -> L_k
    prev = l2
    k = 3
    while prev and k <= max_k:
        cands = generate_candidates_k(set(prev), k)
        stats[f"c{k}_candidates"] = len(cands)
        if not cands:
            break
        union = {i for c in cands for i in c}
        ck = Counter()
        for b in baskets:
            fb = [i for i in b if i in union]
            if len(fb) < k:
                continue
            for c in combinations(fb, k):
                if c in cands:
                    ck[c] += 1
        prev = {c: n for c, n in ck.items() if n >= min_count}
        frequent.update(prev)
        stats[f"l{k}_frequent"] = len(prev)
        stats[f"frequent_k{k}"] = len(prev)
        k += 1

    stats["seconds"] = round(time.perf_counter() - t0, 3)
    return frequent, stats


def pcy(baskets, min_count, max_k=3, n_buckets=32_771):
    """PCY (Park-Chen-Yu) 알고리즘 (교재 §6.3.1) 직접 구현.
    Pass 1에서 쌍들을 해시 버킷에 카운트하고 비트맵(Bitmap)으로 압축하여 C2 후보를 추가 가지치기.
    """
    t0 = time.perf_counter()

    # [Pass 1] 단일 아이템 C1 카운트 + 모든 2-조합을 해시 버킷에 누적
    c1 = Counter()
    bucket = [0] * n_buckets
    for b in baskets:
        c1.update(b)
        for a, c in combinations(b, 2):
            bucket[pair_hash(a, c, n_buckets)] += 1

    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    frequent = {(i,): c1[i] for i in l1}

    # 해시 버킷을 비트맵(1 bit/bucket)으로 변환 후, (a in L1 and c in L1 and bitmap[h(a,c)] == 1)인 쌍만 C2로 채택
    bitmap = [c >= min_count for c in bucket]
    cand2 = {(a, c) for a, c in combinations(l1, 2) if bitmap[pair_hash(a, c, n_buckets)]}

    # [Pass 2] 축소된 C2 후보만 카운트하여 L2 확정
    l1set = set(l1)
    c2 = Counter()
    for b in baskets:
        fb = [i for i in b if i in l1set]
        for p in combinations(fb, 2):
            if p in cand2:
                c2[p] += 1
    l2 = {p: c for p, c in c2.items() if c >= min_count}
    frequent.update(l2)

    stats = {
        "algorithm": "PCY",
        "c1_items": len(c1),
        "l1_frequent_items": len(l1),
        "bitmap_frequent_buckets": sum(bitmap),
        "c2_candidates": len(cand2),
        "l2_frequent_pairs": len(l2),
        "frequent_items": len(l1),
        "frequent_pairs": len(l2),
    }

    # [Pass k >= 3] A-Priori와 동일하게 L_{k-1} -> C_k -> L_k 수행
    prev = l2
    k = 3
    while prev and k <= max_k:
        cands = generate_candidates_k(set(prev), k)
        stats[f"c{k}_candidates"] = len(cands)
        if not cands:
            break
        union = {i for c in cands for i in c}
        ck = Counter()
        for b in baskets:
            fb = [i for i in b if i in union]
            if len(fb) < k:
                continue
            for c in combinations(fb, k):
                if c in cands:
                    ck[c] += 1
        prev = {c: n for c, n in ck.items() if n >= min_count}
        frequent.update(prev)
        stats[f"l{k}_frequent"] = len(prev)
        stats[f"frequent_k{k}"] = len(prev)
        k += 1

    stats["seconds"] = round(time.perf_counter() - t0, 3)
    return frequent, stats


def mine(baskets, min_count, max_k=3, use_pcy=False, n_buckets=32_771):
    """A-Priori 또는 PCY 실행 래퍼."""
    if use_pcy:
        return pcy(baskets, min_count, max_k=max_k, n_buckets=n_buckets)
    return apriori(baskets, min_count, max_k=max_k)


def count_itemsets(baskets, itemsets):
    """주어진 itemset 들이 baskets 에서 몇 번 나오는지 센다."""
    by_size = {}
    for s in itemsets:
        by_size.setdefault(len(s), set()).add(s)
    relevant = {i for s in itemsets for i in s}
    counts = Counter()
    for b in baskets:
        fb = [i for i in b if i in relevant]
        for k, group in by_size.items():
            if len(fb) < k:
                continue
            for c in combinations(fb, k):
                if c in group:
                    counts[c] += 1
    return counts


# ───────────────────────── 4. Solar 감사 ─────────────────────────
def call_solar(api_key, model, system, user, timeout=180):
    body = json.dumps({
        "model": model,
        "temperature": 0.2,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode("utf-8")
    req = urllib.request.Request(
        SOLAR_URL, data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        return f"[Solar 호출 실패 {e.code}] {e.read().decode('utf-8', 'replace')[:300]}"
    except Exception as e:  # 네트워크 등
        return f"[Solar 호출 실패] {e}"


SOLAR_SYSTEM = (
    "당신은 화재 통계 감사관입니다. 사용자가 주는 표는 소방청 화재 기록에서 "
    "Apriori/PCY로 찾은 '피해가 큰 화재에서 유독 자주 나타나는 조건 조합'입니다. "
    "표에 있는 숫자만 근거로 쓰고, 표에 없는 수치나 사실을 지어내지 마세요. 한국어로 답하세요.")


def solar_prompt(rows, target_label, place):
    lines = ["| # | 조합 | 큰피해 내 비율 | 나머지 내 비율 | 배수 | 큰피해 건수 |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(rows, 1):
        lines.append(f"| {i} | {' + '.join(r['items'])} | {r['sup_heavy']:.1%} | {r['sup_rest']:.2%} | "
                     f"{r['ratio']:.1f}배 | {r['count_heavy']} |")
    scope = f"장소 필터: {place}" if place else "장소 필터 없음(전체)"
    return (f"[기준] {target_label} / {scope}\n\n" + "\n".join(lines) + "\n\n"
            "요청:\n"
            "1) 각 조합을 '자명(원인과 결과를 말만 바꾼 동어반복·상식)', '우연 의심(건수가 적거나 근거 약함)', "
            "'실질(예방 행동으로 이어질 수 있음)' 중 하나로 분류하고 한 줄 이유를 쓰세요(표 형태).\n"
            "2) '실질' 조합 중 상위 3~5개를 골라 왜 위험해 보이는지 해석하고, 현장에서 확인할 점검 항목 2~3개씩 제안하세요.\n"
            "3) 이 분석이 버린 정보(연속 수치는 구간으로 뭉갰고, 사건 순서·인과는 보지 않음)가 "
            "해석에 어떤 한계를 주는지 3줄 이내로 쓰세요.")


# ───────────────────────── main ─────────────────────────
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", default=DEFAULT_DATA, help="CSV 또는 CSV.GZ 파일 경로")
    ap.add_argument("--place", default="", help="장소 필터 (예: 음식점, 공동주택, 공장). 대/중/소분류에 포함되면 선택")
    ap.add_argument("--target", choices=["property", "casualty"], default="property",
                    help="property: 재산피해 상위 5%%, casualty: 인명피해 발생")
    ap.add_argument("--min-support", type=float, default=0.01, help="벤치마크용 전체 최소 지지도")
    ap.add_argument("--heavy-support", type=float, default=0.03, help="큰 피해 화재 내 최소 지지도")
    ap.add_argument("--max-k", type=int, default=3)
    ap.add_argument("--max-item-support", type=float, default=0.85, help="이 이상 흔한 아이템은 제외")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--model", default="")
    args = ap.parse_args()
    if not all(0 < value <= 1 for value in (args.min_support, args.heavy_support, args.max_item_support)):
        ap.error("지지도는 0 초과 1 이하로 지정하세요.")
    if not 2 <= args.max_k <= 3 or args.top < 1 or getattr(args, "n_buckets", 1) < 1:
        ap.error("max-k는 2 또는 3, top과 버킷 수는 양수로 지정하세요.")

    env = load_env()
    os.makedirs(OUT, exist_ok=True)

    print("[1/4] CSV 읽기 & 장바구니 변환 ...")
    recs, p95, n_all = load_records(args.csv, args.place)
    if args.target == "property":
        flags = [prop >= p95 and p95 > 0 for _, prop, _ in recs]
        target_label = f"재산피해 상위 5% (>= {p95:,.0f}천원)"
    else:
        flags = [cas > 0 for _, _, cas in recs]
        target_label = "인명피해 발생 화재"
    n = len(recs)
    n_heavy = sum(flags)
    print(f"      전체 {n_all:,}건 중 분석 대상 {n:,}건, 큰 피해 {n_heavy:,}건 ({target_label})")
    if n and n_heavy == n:
        sys.exit("비교할 나머지 화재가 없습니다.")
    if n_heavy < 20:
        sys.exit("큰 피해 화재가 너무 적어 비교할 수 없습니다. --place 를 바꾸거나 넓혀 주세요.")

    # 너무 흔한 아이템 제외 후 정수 인코딩
    item_count = Counter(i for b, _, _ in recs for i in b)
    vocab = sorted(i for i, c in item_count.items() if c / n <= args.max_item_support)
    idx = {name: k for k, name in enumerate(vocab)}
    baskets = [tuple(sorted(idx[i] for i in b if i in idx)) for b, _, _ in recs]
    heavy = [b for b, f in zip(baskets, flags) if f]
    avg_len = sum(map(len, baskets)) / n
    print(f"      아이템 {len(vocab)}종, 장바구니당 평균 {avg_len:.1f}개")

    print("[2/4] A-Priori vs PCY 벤치마크 ...")
    min_count = max(2, math.ceil(n * args.min_support))
    f_a, s_a = apriori(baskets, min_count, args.max_k)
    f_p, s_p = pcy(baskets, min_count, args.max_k)
    same = f_a == f_p
    saved = 1 - s_p["c2_candidates"] / s_a["c2_candidates"] if s_a["c2_candidates"] else 0
    print(f"      C2 후보: A-Priori {s_a['c2_candidates']:,} / PCY {s_p['c2_candidates']:,} "
          f"(절감 {saved:.1%}), 결과 동일: {same}")
    bench = {"n_baskets": n, "min_count": min_count, "apriori": s_a, "pcy": s_p,
             "c2_reduction": round(saved, 4), "results_identical": same}
    with open(os.path.join(OUT, "benchmark.json"), "w", encoding="utf-8") as f:
        json.dump(bench, f, ensure_ascii=False, indent=2)

    print("[3/4] 큰 피해 화재 vs 나머지 비교 (PCY 마이닝) ...")
    h_min = max(10, math.ceil(n_heavy * args.heavy_support))
    freq_h, _ = pcy(heavy, h_min, args.max_k)
    cand = {s: c for s, c in freq_h.items() if len(s) >= 2}
    total = count_itemsets(baskets, cand)
    n_rest = n - n_heavy
    rows = []
    for s, ch in cand.items():
        c_rest = total[s] - ch
        sup_h, sup_r = ch / n_heavy, (c_rest + 0.5) / n_rest
        rows.append({"items": [vocab[i] for i in s], "count_heavy": ch, "count_rest": c_rest,
                     "sup_heavy": sup_h, "sup_rest": sup_r, "ratio": sup_h / sup_r})
    rows.sort(key=lambda r: (-r["ratio"], -r["count_heavy"]))
    top = rows[:args.top]
    print(f"      후보 조합 {len(rows):,}개 중 상위 {len(top)}개 선택")

    audit = "(--no-llm 으로 건너뜀)"
    if not args.no_llm:
        print("[4/4] Upstage Solar 감사 ...")
        key = env.get("UPSTAGE_API_KEY", "")
        if not key or key.startswith(("여기에", "your_")):
            audit = "(.env 에 UPSTAGE_API_KEY 가 없어 건너뜀)"
        else:
            audit = call_solar(key, args.model or env.get("UPSTAGE_MODEL", "solar-pro4"),
                               SOLAR_SYSTEM, solar_prompt(top, target_label, args.place))
    else:
        print("[4/4] Solar 감사 건너뜀 (--no-llm)")

    md = [f"# 화재 복합 위험 패턴 리포트", "", "과거 사건 비교용입니다. 사후 관측 항목을 포함하며 표의 배수는 피해군과 나머지의 조건 출현율 비입니다. 비피해군 일치 건수에 0.5를 더했습니다.", "",
          f"- 분석 범위: {args.place or '전체'} · {n:,}건 (전체 파일 {n_all:,}건)",
          f"- 큰 피해 기준: {target_label} → {n_heavy:,}건, 나머지 {n_rest:,}건",
          f"- 아이템 {len(vocab)}종, 장바구니당 평균 {avg_len:.1f}개 (너무 흔한 아이템 제외 기준 {args.max_item_support:.0%})", "",
          "## 1. A-Priori vs PCY", "",
          "| 알고리즘 | C2 후보 쌍 | 빈발 쌍 | 시간(초) |", "|---|---|---|---|",
          f"| A-Priori | {s_a['c2_candidates']:,} | {s_a['frequent_pairs']:,} | {s_a['seconds']} |",
          f"| PCY | {s_p['c2_candidates']:,} | {s_p['frequent_pairs']:,} | {s_p['seconds']} |", "",
          f"C2 후보 절감률 {saved:.1%}, 두 알고리즘 결과 동일: {same} (최소 지지도 {args.min_support:.1%} = {min_count}건)", "",
          "## 2. 큰 피해에서 유독 자주 나온 조합", "",
          "| # | 조합 | 큰피해 내 비율 | 나머지 내 비율 | 배수 | 큰피해 건수 |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(top, 1):
        md.append(f"| {i} | {' + '.join(r['items'])} | {r['sup_heavy']:.1%} | {r['sup_rest']:.2%} | "
                  f"{r['ratio']:.1f}배 | {r['count_heavy']} |")
    md += ["", "## 3. Solar 감사 결과", "", audit, "",
           "## 4. 이 분석이 버린 정보", "",
           "- 연속 수치(습도·층수·거리·도착시간)는 구간으로 뭉갰고, 정확한 값은 보지 않음",
           "- 사건 순서·인과는 보지 않음 (같이 나타났다는 사실만 셈)",
           f"- 큰 피해 내 지지도 {args.heavy_support:.0%} 미만의 드문 조합은 탐색에서 제외"]
    path = os.path.join(OUT, "report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"완료 -> {path}")


if __name__ == "__main__":
    main()
