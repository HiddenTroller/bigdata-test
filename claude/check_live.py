"""실제 API 키로 지도에 필요한 바깥 서비스를 모두 점검한다. 키는 화면에도 파일에도 적지 않는다.

서울·세종·대전·부산·충청·농촌에서 검색 → 건물 조회 → 대장 연결을 해 보고, 주소와 용도가 얼마나 맞게 이어지는지 센다.

실행: python check_live.py              (요청 약 200번. 하루 한도에 비하면 적다)
      python check_live.py --solar 3    (점검 목록을 세 번 만들어 Solar가 약속대로 고르는지, 매번 같은지 본다)
결과: 화면과 out/live_check.txt   → 이 파일을 보여 주면 어디가 문제인지 알 수 있다
키가 없거나 건물이 너무 많아 보지 못한 것은 [점검 못 함]으로, 자료를 일부만 받은 곳은 [일부 실패]로 적는다. 정상이라는 뜻이 아니다.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from scripts import building_codes, config, fire_data, scoring, similar_fire_lsh, solar, vworld_service
from scripts.mine_pcy_bonferroni_rules import RULES_NAME

# (지역, 찾을 곳, 그곳의 위도와 경도, 이 근처에 있어야 할 용도). 건물은 적어 둔 위치에서 조회한다. 이름으로 찾으면 같은 이름의 가게가 먼저 나오기도 한다.
PLACES = (
    ("서울", "광장시장", 37.5701, 126.9996, "판매시설"),
    ("세종", "조치원역", 36.6011, 127.2960, "운수시설"),
    ("대전", "대전역", 36.3323, 127.4346, "운수시설"),
    ("부산", "국제시장", 35.1013, 129.0283, "판매시설"),
    ("충청", "육거리종합시장", 36.6287, 127.4887, "판매시설"),
    ("농촌", "의성읍사무소", 36.3527, 128.6970, "단독주택"),
)
FAR = 3000  # 찾은 곳이 이보다 멀면(m) 다른 곳을 찾은 것이다
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out" / "live_check.txt"
lines: list[str] = []


def say(text: str) -> None:
    text = config.mask_keys(text)
    print(text, flush=True)
    lines.append(text)


def skip(text: str) -> None:
    say(f"[점검 못 함] {text}")


def step(title: str, work: Callable[[], Any]) -> Any:
    started = time.perf_counter()
    try:
        result = work()
    except Exception as exc:  # 점검이 목적이라 어떤 오류든 적고 다음으로 넘어간다
        say(f"[실패] {title}: {exc}")
        return None
    say(f"[정상] {title} ({time.perf_counter() - started:.1f}초)")
    return result


def share(n: int, total: int) -> str:
    return f"{100 * n / total:.0f}%" if total else "-"


def check_place(region: str, name: str, lat: float, lon: float, expected: str) -> list[dict[str, Any]]:
    say(f"── {region}: {name}")
    found = step("검색", lambda: vworld_service.search_vworld_places(name))
    if found is not None:
        near = [i for i, p in enumerate(found, 1) if vworld_service.to_meters(lat, lon, p["lat"], p["lon"]) < FAR]
        say(f"       {len(found)}곳을 찾음. " + (f"이 근처의 것은 {near[0]}번째: {found[near[0] - 1]['title']} / {found[near[0] - 1]['address']}" if near else "이 근처의 것은 없음"))
        if not near:
            say(f"[확인] '{name}'을(를) 이름만으로 찾지 못했습니다. 지도에서는 지역 이름을 함께 넣어 찾으세요.")
    view = (lon - 0.003, lat - 0.0025, lon + 0.003, lat + 0.0025)
    data = step("건물 조회", lambda: vworld_service.get_viewport_dataset(*view))
    if not data or data.get("too_many"):
        if data:
            skip(f"{name}: 건물이 너무 많아 조회하지 못했습니다.")
        return []
    started = time.perf_counter()
    vworld_service.get_viewport_dataset(*view)
    say(f"       같은 화면을 다시 조회 {time.perf_counter() - started:.2f}초 (저장해 둔 결과를 써야 정상)")
    rows = [f["properties"] for f in data["buildings"]["features"]]
    n = len(rows)
    if not n:
        skip(f"{name}: 이 위치에서 건물이 하나도 조회되지 않았습니다.")
        return []
    say(f"       건물 {n}동: " + ", ".join(f"{k} {share(sum(b[v] is not None for b in rows), n)}" for k, v in (("용도", "usage"), ("구조", "structure"), ("지붕", "roof"), ("층수", "floors"), ("연면적", "total_area_m2"), ("사용승인", "built_year"))) + " 확인")
    say(f"       도로명 주소 {share(sum(not b['address'].startswith('위도') for b in rows), n)}, 확인된 속성이 하나도 없는 건물 {sum(not any(scoring.split_groups(b['static_basket'])) for b in rows)}동")
    say(f"       1년 위험까지 계산한 건물 {share(sum(b['annual'] is not None for b in rows), n)}, 동네의 소방대 도착 시간을 찾은 건물 {share(sum(b['arrival_min'] is not None for b in rows), n)}, 주소에서 읽은 시도 {dict(Counter(b['sido'] or '모름' for b in rows))}")
    parcels = data["meta"]["parcels"]
    say(f"       지적도의 필지를 찾은 건물 {parcels['buildings']}동, 그중 건물관리번호의 지번과 같은 것 {share(parcels['same_as_management_number'], parcels['buildings'])} (다르면 행정구역이나 지번이 바뀐 곳)")
    say(f"       건축HUB 대장을 이은 건물 {share(sum(bool(b['ledger']) and not b['ledger'].endswith('쓰지 않음') for b in rows), n)}")
    for why, count in Counter(re.sub(r"\d+건", "여러 건", b["ledger"] or "이을 대장 없음") for b in rows).most_common():
        say(f"         {why}: {count}동")
    conflicts = [b for b in rows if b["usage_conflict"]]
    say(f"       두 자료의 용도가 다른 건물 {len(conflicts)}동" + "".join(f"\n         {b['name']}: 브이월드 {b['usage_conflict']} / 건축HUB {b['usage']}" for b in conflicts[:3]))
    unmapped = Counter(b["usage"] for b in rows if b["usage"] and not building_codes.use_items(b["usage"]))
    if unmapped:
        say(f"       화재 통계에 대응이 없는 용도: {dict(unmapped)}")
    say(f"       용도 {dict(Counter(b['usage'] or '모름' for b in rows).most_common(6))}")
    say(f"       소방서·센터 {len(data['stations'])}곳, 불을 쓰는 업소 {data['meta']['fire_poi_total']}곳")
    for notice in data["meta"]["notices"]:
        say(f"[일부 실패] {name}: {notice}")
    if not any(b["usage"] == expected for b in rows):
        say(f"[확인] 이 근처에 {expected}이(가) 하나도 없습니다. 검색 위치나 용도 코드를 확인하세요.")
    if expected == "운수시설":
        for b in [b for b in rows if "역" in b["name"]][:2]:
            say(f"       {b['name']}: {b['usage']} / {b['structure']} / {b['roof']} / {b['floors']}층 / {b['total_area_m2']}㎡")
    return rows


def check_solar(times: int, building: dict[str, Any]) -> None:
    models, combos = scoring.load_models()
    env = [fire_data.TIME_NIGHT, fire_data.SEASONS[3], fire_data.HUM_DRY]
    result = scoring.evaluate(models["prop"], combos, building["static_basket"], env)
    have = {*building["static_basket"], *env}
    rules = [r for r in fire_data.load_json(RULES_NAME)["pairs"] if r["pass_prop"] and set(r["items"]) <= have]
    rules.sort(key=lambda r: -r["lift_prop"])
    cases = similar_fire_lsh.get_lsh_index().query(building["static_basket"], env)["similar_cases"]
    payload = {
        "target": "prop", "building": building, "result": result, "environment": env, "cases": cases,
        "rules": [{"items": r["items"], "total_fires": r["total_fires"], "count": r["count_prop"], "rate": r["rate_prop"], "lift": r["lift_prop"], "top_cause": r["top_cause"]} for r in rules[:3]],
    }
    answers = []
    for k in range(times):
        solar._CACHE.clear()
        reply = step(f"Solar 점검 목록 {k + 1}번째", lambda: solar.generate_checklist(payload))
        if reply:
            answers.append(reply)
            say(f"       {reply['source']} / {reply['model']} / 시도 {reply.get('attempts', '-')}번" + (f" / 이유: {reply['reason']}" if reply["source"] == "basic" else ""))
            say(f"       {reply['summary']}")
            for i in reply["items"]:
                say(f"         [{i['source']}] {i['title']}: {i['detail']}")
    good = [a for a in answers if a["source"] == "solar"]
    say(f"       약속대로 고른 답 {len(good)}/{times}, 고른 순서까지 같은 답끼리 묶으면 {len({tuple(i['title'] for i in a['items']) for a in good})}가지")
    if len(good) < times:
        say("[실패] 약속대로 고르지 못한 답이 있습니다. 위의 이유를 보세요.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solar", type=int, nargs="?", const=1, default=0, metavar="횟수", help="Solar로 점검 목록도 만들어 본다")
    args = ap.parse_args()
    say(f"Python {sys.version.split()[0]} / {sys.platform}")
    for name, names in config.KEY_NAMES.items():
        say(f"{names[0]}: {'있음' if config.api_key(name) else '없음'}")
    weather = step("실시간 기상 (키 필요 없음)", lambda: vworld_service.fetch_live_weather(36.6, 127.29))
    if weather:
        say(f"       {weather}")
    rows = [b for place in PLACES for b in check_place(*place)] if config.api_key("vworld") else []
    if not config.api_key("vworld"):
        skip("VWORLD_API_KEY가 없어 지도와 건물 조회를 보지 못했습니다.")
    if not config.api_key("building_hub"):
        skip("BLDG_HUB_API_KEY가 없어 건축물대장 연결을 보지 못했습니다.")
    elif rows and not any(b["ledger"] and not b["ledger"].endswith("쓰지 않음") for b in rows):
        say("[실패] 건축HUB 키가 있는데 대장을 하나도 잇지 못했습니다.")
    if not args.solar:
        skip("Solar는 --solar를 붙였을 때만 봅니다.")
    elif not config.api_key("solar"):
        skip("UPSTAGE_API_KEY가 없어 Solar 체크리스트를 보지 못했습니다.")
    else:
        known = [b for b in rows if all(scoring.split_groups(b["static_basket"]))]
        building = known[0] if known else {"usage": "공장", "structure": "일반철골구조", "roof": "샌드위치패널", "floors": 1, "total_area_m2": 800, "built_year": 2001, "static_basket": ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "구조(지붕):샌드위치패널", "건물규모:저층(1~2)", "연면적:500-1000㎡"]}
        check_solar(args.solar, building)
    failed, partly, skipped = (sum(line.startswith(mark) for line in lines) for mark in ("[실패]", "[일부 실패]", "[점검 못 함]"))
    parts = [f"{failed}곳에서 문제가 있습니다. [실패] 줄을 보세요."] if failed else []
    parts += [f"자료의 일부를 받지 못한 곳이 {partly}군데 있습니다. [일부 실패] 줄을 보세요. 잠시 뒤 다시 돌리면 대개 풀립니다."] if partly else []
    parts += [f"점검하지 못한 것이 {skipped}가지 있습니다. [점검 못 함] 줄을 보세요."] if skipped else []
    say("결과: " + " ".join(parts if failed or partly else ["점검한 것은 모두 정상입니다.", *parts]))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
