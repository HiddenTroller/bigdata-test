"""실제 API 키로 지도에 필요한 바깥 서비스를 모두 점검한다. 키는 출력하지 않는다.

실행: python check_live.py            (건물이 있는 곳 세 군데를 조회한다)
      python check_live.py --solar    (Solar도 한 번 불러 본다. 사용량이 조금 든다)
결과: 화면과 out/live_check.txt
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from scripts import building_codes, config, solar, vworld_service

PLACES = ("조치원역", "광장시장", "부산 국제시장")
OUT = Path(__file__).resolve().parent / "out" / "live_check.txt"
lines: list[str] = []


def say(text: str) -> None:
    text = config.mask_keys(text)
    print(text)
    lines.append(text)


def step(title: str, work: Callable[[], Any]) -> Any:
    t = time.perf_counter()
    try:
        result = work()
    except Exception as exc:  # 점검이 목적이라 어떤 오류든 적고 다음으로 넘어간다
        say(f"[실패] {title}: {type(exc).__name__}: {exc}")
        return None
    say(f"[정상] {title} ({time.perf_counter() - t:.1f}초)")
    return result


def check_place(name: str) -> dict[str, Any] | None:
    found = step(f"검색 '{name}'", lambda: vworld_service.search_vworld_places(name))
    if not found:
        return None
    lat, lon = found[0]["lat"], found[0]["lon"]
    say(f"       → {found[0]['title']} / {found[0]['address']}")
    data = step(f"건물 조회 '{name}'", lambda: vworld_service.get_viewport_dataset(lon - 0.004, lat - 0.003, lon + 0.004, lat + 0.003))
    if not data or data.get("too_many"):
        say(f"       → {data}" if data else "")
        return None
    buildings = [f["properties"] for f in data["buildings"]["features"]]
    n = len(buildings) or 1
    known = Counter(k for b in buildings for k, ok in b["known"].items() if ok)
    say(f"       건물 {len(buildings)}동, 확인된 속성: " + ", ".join(f"{k} {100 * known[k] / n:.0f}%" for k in ("용도", "구조", "지붕", "층수")))
    say(f"       소방서·센터 {len(data['stations'])}곳, 업소 {data['meta']['fire_poi_total']}곳, 건축HUB: {data['meta']['building_hub']}")
    for notice in data["meta"]["notices"]:
        say(f"       알림: {notice}")
    unmapped = Counter(b["usage"] for b in buildings if b["usage"] and not building_codes.use_items(b["usage"]))
    say(f"       용도: {dict(Counter(b['usage'] or '미확인' for b in buildings).most_common(8))}")
    if unmapped:
        say(f"       화재 통계에 대응이 없는 용도: {dict(unmapped)}")
    say(f"       구조: {dict(Counter(b['structure'] or '미확인' for b in buildings).most_common(8))}")
    same = [b for b in buildings if name.replace(" ", "") in b["name"].replace(" ", "")]
    for b in same[:2]:
        say(f"       {b['name']}: 용도 {b['usage']} / 구조 {b['structure']} / 지붕 {b['roof']} / {b['floors']}층 / 항목 {b['static_basket']}")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--solar", action="store_true", help="Solar도 불러 본다")
    args = ap.parse_args()
    say(f"Python {sys.version.split()[0]} / {sys.platform}")
    for name, names in config.KEY_NAMES.items():
        say(f"{names[0]}: {'있음' if config.api_key(name) else '없음'}")
    weather = step("실시간 기상", lambda: vworld_service.fetch_live_weather(36.6, 127.29))
    if weather:
        say(f"       {weather}")
    results = [check_place(p) for p in PLACES]
    if args.solar:
        reply = step("Solar 체크리스트", lambda: solar.generate_checklist({"building": {"name": "점검용 건물", "usage": "공장"}, "evaluation": {"mode": "property", "score": 88.6, "grade": "위험(A)"}}))
        if reply:
            say(f"       모델 {reply['model']}, 항목 {len(reply['items'])}개: {reply['summary'][:120]}")
    failed = any(line.startswith("[실패]") for line in lines) or not all(results)
    say("결과: " + ("고칠 것이 있습니다. 위의 [실패] 줄을 보세요." if failed else "모두 정상입니다."))
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
