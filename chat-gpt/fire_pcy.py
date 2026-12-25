#!/usr/bin/env python3
"""화재 데이터 복합 위험 패턴 마이닝 파이프라인 — [PCY 단독 버전]

fire_apriori.py 와 전처리·장바구니 생성·후처리·리포트 코드가 100% 동일하며,
오직 빈발 항목집합 마이닝 함수(mine_pcy)만 PCY(교재 §6.3.1, 해시 버킷 + 비트맵 가지치기)로 동작합니다.

실행 예:
  python fire_pcy.py                       # 전체 화재, 재산피해 상위 5% 기준
  python fire_pcy.py --place 음식점         # 장소 지정
  python fire_pcy.py --target casualty     # 인명피해 발생 화재 기준
  python fire_pcy.py --no-llm              # Solar 호출 없이 알고리즘 단계만 실행
결과: out/report_pcy.md, out/stats_pcy.json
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


# ───────────────────────── 유틸 (공통) ─────────────────────────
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


# ───────────────────────── 1. 장바구니 변환 (공통) ─────────────────────────
SKIP_VALUES = {
    "", "미상", "미상(발화원인)", "해당없음",
    "기타", "기타(발화원인)", "기타 조", "기타 즙",
    "기타(건물구조조코드)", "기타(건물구조즙코드)", "N",
}


def build_basket(r):
    """CSV 한 행(화재 1건) -> 아이템 집합."""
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


def generate_candidates_k(prev_frequent_keys, k):
    """L_{k-1} -> C_k 후보 생성 (Self-Join & Downward-Closure Pruning)."""
    cands = set()
    keys = sorted(prev_frequent_keys)
    for x in keys:
        for y in keys:
            if x[:-1] == y[:-1] and x[-1] < y[-1]:
                cand = x + (y[-1],)
                if all(cand[:j] + cand[j + 1:] in prev_frequent_keys for j in range(k)):
                    cands.add(cand)
    return cands


# ───────────────────────── 2. PCY 알고리즘 (§6.3.1) ─────────────────────────
def pair_hash(a, b, n_buckets):
    """두 아이템 번호 (a, b)를 해시 버킷 인덱스로 매핑 (n_buckets와 서로소인 소수 10007 사용)."""
    return (a * 10007 + b) % n_buckets


def mine_pcy(baskets, min_count, max_k=3, n_buckets=32_771):
    """PCY (Park-Chen-Yu) 알고리즘.
    Pass 1에서 단일 아이템(C1) 카운트와 함께 모든 2-조합을 해시 버킷에 카운트한 뒤,
    버킷 합계가 min_count 이상인지 나타내는 비트맵(Bitmap)을 생성해 Pass 2의 C2 후보를 가지치기합니다.
    """
    t0 = time.perf_counter()

    # [Pass 1] 단일 아이템 C1 카운트 + 모든 2-조합을 해시 버킷에 카운트
    c1 = Counter()
    bucket = [0] * n_buckets
    for b in baskets:
        c1.update(b)
        for a, c in combinations(b, 2):
            bucket[pair_hash(a, c, n_buckets)] += 1

    l1 = sorted(i for i, c in c1.items() if c >= min_count)
    frequent = {(i,): c1[i] for i in l1}

    # 해시 버킷을 비트맵(Bitmap)으로 압축 후, (a in L1 and c in L1 and bitmap[h(a,c)] == 1)인 쌍만 C2로 생성
    bitmap = [c >= min_count for c in bucket]
    cand2 = {(a, c) for a, c in combinations(l1, 2) if bitmap[pair_hash(a, c, n_buckets)]}

    # [Pass 2] 비트맵을 통과한 C2 후보만 카운트 -> L2 추출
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
        "n_buckets": n_buckets,
        "bitmap_frequent_buckets": sum(bitmap),
        "c2_candidates": len(cand2),
        "l2_frequent_pairs": len(l2),
    }

    # [Pass k >= 3] L_{k-1} -> C_k -> L_k (A-Priori와 동일)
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
        k += 1

    stats["seconds"] = round(time.perf_counter() - t0, 4)
    return frequent, stats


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


# ───────────────────────── 4. Solar 감사 (공통) ─────────────────────────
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
    except Exception as e:
        return f"[Solar 호출 실패] {e}"


SOLAR_SYSTEM = (
    "당신은 화재 통계 감사관입니다. 사용자가 주는 표는 소방청 화재 기록에서 "
    "빈발 항목집합 마이닝으로 찾은 '피해가 큰 화재에서 유독 자주 나타나는 조건 조합'입니다. "
    "표에 있는 숫자만 근거로 쓰고, 표에 없는 수치나 사실을 지어내지 마세요. 한국어로 답하세요."
)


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
    ap.add_argument("--place", default="", help="장소 필터 (예: 음식점, 공동주택, 공장)")
    ap.add_argument("--target", choices=["property", "casualty"], default="property")
    ap.add_argument("--min-support", type=float, default=0.01, help="전체 데이터 최소 지지도")
    ap.add_argument("--heavy-support", type=float, default=0.03, help="큰 피해 화재 내 최소 지지도")
    ap.add_argument("--max-k", type=int, default=3)
    ap.add_argument("--max-item-support", type=float, default=0.85)
    ap.add_argument("--n-buckets", type=int, default=32_771, help="PCY 해시 버킷 개수")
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

    item_count = Counter(i for b, _, _ in recs for i in b)
    vocab = sorted(i for i, c in item_count.items() if c / n <= args.max_item_support)
    idx = {name: k for k, name in enumerate(vocab)}
    baskets = [tuple(sorted(idx[i] for i in b if i in idx)) for b, _, _ in recs]
    heavy = [b for b, f in zip(baskets, flags) if f]
    avg_len = sum(map(len, baskets)) / n
    print(f"      아이템 {len(vocab)}종, 장바구니당 평균 {avg_len:.1f}개")

    print("[2/4] 전체 장바구니 PCY 마이닝 ...")
    min_count = max(2, math.ceil(n * args.min_support))
    _, s_all = mine_pcy(baskets, min_count, args.max_k, args.n_buckets)
    print(f"      [PCY 전체] L1={s_all['l1_frequent_items']} | 빈발버킷={s_all['bitmap_frequent_buckets']:,} "
          f"| C2 후보={s_all['c2_candidates']:,} -> L2={s_all['l2_frequent_pairs']:,} "
          f"| C3 후보={s_all.get('c3_candidates', 0):,} -> L3={s_all.get('l3_frequent', 0):,} ({s_all['seconds']}초)")

    print("[3/4] 큰 피해 화재 PCY 마이닝 & 나머지 화재와 비교 ...")
    h_min = max(10, math.ceil(n_heavy * args.heavy_support))
    freq_h, s_heavy = mine_pcy(heavy, h_min, args.max_k, args.n_buckets)
    print(f"      [PCY 큰피해] L1={s_heavy['l1_frequent_items']} | 빈발버킷={s_heavy['bitmap_frequent_buckets']:,} "
          f"| C2 후보={s_heavy['c2_candidates']:,} -> L2={s_heavy['l2_frequent_pairs']:,} "
          f"| C3 후보={s_heavy.get('c3_candidates', 0):,} -> L3={s_heavy.get('l3_frequent', 0):,} ({s_heavy['seconds']}초)")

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

    stats_out = {"algorithm": "PCY", "n_baskets": n, "n_heavy": n_heavy,
                 "all_baskets": s_all, "heavy_baskets": s_heavy}
    with open(os.path.join(OUT, "stats_pcy.json"), "w", encoding="utf-8") as f:
        json.dump(stats_out, f, ensure_ascii=False, indent=2)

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

    md = [f"# 화재 복합 위험 패턴 리포트 (PCY 단독)", "",
          f"- 분석 범위: {args.place or '전체'} · {n:,}건 (전체 파일 {n_all:,}건)",
          f"- 큰 피해 기준: {target_label} → {n_heavy:,}건, 나머지 {n_rest:,}건",
          f"- 전체 마이닝(PCY): L1={s_all['l1_frequent_items']}, 빈발버킷={s_all['bitmap_frequent_buckets']:,}, C2 후보={s_all['c2_candidates']:,}, L2={s_all['l2_frequent_pairs']:,}, 시간={s_all['seconds']}초",
          f"- 큰 피해 마이닝(PCY): L1={s_heavy['l1_frequent_items']}, 빈발버킷={s_heavy['bitmap_frequent_buckets']:,}, C2 후보={s_heavy['c2_candidates']:,}, L2={s_heavy['l2_frequent_pairs']:,}, 시간={s_heavy['seconds']}초", "",
          "## 큰 피해에서 유독 자주 나온 조합", "",
          "| # | 조합 | 큰피해 내 비율 | 나머지 내 비율 | 배수 | 큰피해 건수 |", "|---|---|---|---|---|---|"]
    for i, r in enumerate(top, 1):
        md.append(f"| {i} | {' + '.join(r['items'])} | {r['sup_heavy']:.1%} | {r['sup_rest']:.2%} | "
                  f"{r['ratio']:.1f}배 | {r['count_heavy']} |")
    md += ["", "## Solar 감사 결과", "", audit]
    path = os.path.join(OUT, "report_pcy.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print(f"완료 -> {path}")


if __name__ == "__main__":
    main()
