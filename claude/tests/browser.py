"""실제 브라우저로 화면을 눌러 본다. 바깥 서비스에는 접속하지 않고 요금이 드는 API도 부르지 않는다.

준비: pip install playwright  (크롬이나 엣지가 깔려 있으면 그것을 쓴다. 없으면 playwright install chromium)
실행: python tests/browser.py [--shots 폴더]    화면 그림과 보고서 PDF까지 남기려면 --shots
"""

import argparse
import csv
import math
import os
import shutil
import sys
import threading
from pathlib import Path
from unittest import mock

from playwright.sync_api import Error, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
from scripts import config, demo as demo_data, register, scoring, vworld_service  # noqa: E402
from tests import fake_upstream as fake  # noqa: E402

WAIT = 60_000


def launch(pw):
    """깔려 있는 크롬이나 엣지를 쓴다. 없으면 playwright가 내려받은 것을 쓴다."""
    args = ["--disable-gpu", *(["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else [])]
    found = os.environ.get("CHROME_PATH") or next(filter(None, map(shutil.which, ("google-chrome", "chromium", "chrome"))), None)
    choices = [{"executable_path": found}] if found else [{"channel": "chrome"}, {"channel": "msedge"}, {}]
    for choice in choices[:-1]:
        try:
            return pw.chromium.launch(args=args, **choice)
        except Error:
            continue
    return pw.chromium.launch(args=args, **choices[-1])


def ready(page):
    page.wait_for_function("document.querySelectorAll('#ic-cases .case').length > 0", timeout=WAIT)


def click_building(page, n, zoom=18, press=None):
    """시연 건물 n번을 누른다. 건물은 캔버스에 그려져 있어서, 화면 가운데(시연역)에서 떨어진 거리로 자리를 구한다."""
    box, (row, col), k = page.locator("#map").bounding_box(), divmod(n, 7), 256 * 2**zoom / 360
    (press or page.mouse.click)(box["x"] + box["width"] / 2 + (col - 3) * 0.00078 * k, box["y"] + box["height"] / 2 - (row - 2) * 0.00057 * k / math.cos(math.radians(demo_data.CENTER[0])))


def score(page):
    """'93점 / 100점'이나 '상위 7%'에서 숫자만."""
    return int("".join(c for c in page.inner_text("#ic-score").split("점")[0].split("%")[0] if c.isdigit()))


def number(text):
    return float("".join(c for c in text.replace(",", "") if c.isdigit() or c == "."))


def saved_table(page):
    """'표로 저장'을 눌러 받은 표."""
    with page.expect_download() as got:
        page.click("#btn-csv")
    return list(csv.DictReader(Path(got.value.path()).read_text(encoding="utf-8-sig").splitlines()))


def recompute(row):
    """표에 적힌 조건만으로 점수를 다시 낸다. 표에 적힌 점수와 같아야 한다."""
    items = lambda name: [i for i in row[name].split(" | ") if i]  # noqa: E731
    for t, name in (("prop", "재산피해"), ("cas", "인명피해"), ("burn", "확산")):
        r = scoring.evaluate(MODELS[t], COMBOS, items("계산에 쓴 조건"), items("시간과 날씨"))
        assert row[f"{name} 점수"] == (f"{r['score']:.1f}" if r else ""), f"{name} 점수를 표의 조건으로 다시 낼 수 없음: {row}"
    use, size = row["용도"], [float(row[k]) if row[k] else None for k in ("지상층수", "연면적(㎡)")]
    annual = vworld_service.assess(items("계산에 쓴 조건"), row["시도"], register.use_of_building(use), register.use_name(use, register.detail_of(use, None, row["세부 용도"])), row["골조"], *size, int(row["사용승인"]) if row["사용승인"] else None)["annual"]
    assert row["1년: 1만 동당 예상 화재"] == ("" if annual is None else f"{annual['fires']:g}"), f"1년 값을 표의 조건으로 다시 낼 수 없음: {row}"


MODELS, COMBOS = scoring.load_models()


def demo(browser, url, shot, errors):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"시연: {e}"))
    page.on("console", lambda m: m.type == "error" and errors.append(f"시연: {m.text}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물 35동")
    expect(page.locator("#guide-nation")).to_contain_text("건물 1만 동에서 해마다 나는 불")
    shot(page, "0_첫 화면")
    click_building(page, demo_data.STATION)
    expect(page.locator("#ic-name")).to_have_text("시연역")
    ready(page)
    expect(page.locator("#ic-cases")).to_contain_text("역사,터미널")

    # 처음에는 1년 동안을 보여 준다. 영수증을 위에서부터 곱하면 맨 아래 값이 된다
    expect(page.locator("[data-basis=year]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#ic-score")).to_contain_text("상위")
    expect(page.locator("#map-legend .scale-head b")).to_contain_text("1년 재산피해 위험")
    expect(page.locator("#here")).to_have_text("시연역")
    rows = [number(v) for v in page.locator("#ic-year .sum td").all_inner_texts()]
    product = rows[0] * math.prod(rows[1:-3])
    assert abs(product / rows[-3] - 1) < 0.1, f"발생률의 계산이 맞지 않음: {rows}"
    last = number(page.locator("#ic-year .sum .last td").inner_text().split("에")[1])
    assert abs(rows[-3] * rows[-2] / 100 / last - 1) < 0.1, f"발생률 × 피해율이 맞지 않음: {rows}"
    expect(page.locator("#ic-year .sum th").first).to_contain_text("기준값")
    expect(page.locator("#ic-year")).to_contain_text("확률과는 다릅니다")  # 예상되는 건수를 확률처럼 적지 않는다
    assert "가능성이 0" not in page.inner_text("#ic-year"), "예상 건수를 확률로 적음"
    expect(page.locator("#ic-list")).to_contain_text("이 동네 평균")
    expect(page.locator("#ic-list")).to_contain_text("가장 가까운 것까지")
    shot(page, "1_건물")

    # 불이 났을 때: 시간과 날씨를 바꾸면 달라지고, 되돌리면 처음과 같다
    page.click("[data-basis=now]")
    expect(page.locator("#weather-text")).to_contain_text("예시 조건")
    before = score(page)
    page.click("#btn-toggle-env")
    page.locator(".preset-btn", has_text="건조, 강풍").click()
    assert score(page) > before, "겨울 심야·건조·강풍인데 점수가 오르지 않음"
    expect(page.locator("#weather-text")).to_contain_text("바꾼 조건")
    ready(page)
    shot(page, "2_조건 바꾸기")
    page.click("[data-basis=year]")
    shown = page.inner_text("#ic-score")
    page.click("[data-basis=now]")
    page.click("#btn-reset-live")
    expect(page.locator("#weather-text")).to_contain_text("예시 조건")
    assert score(page) == before, "되돌렸는데 점수가 처음과 다름"
    page.click("#btn-toggle-env")
    page.click("[data-basis=year]")
    assert page.inner_text("#ic-score") == shown, "1년 위험이 지금 날씨에 따라 달라짐"
    page.click("[data-basis=now]")

    assert page.locator("#ic-score-detail .why").count() >= 8
    expect(page.locator("#ic-score-detail")).to_contain_text("소방대 도착")
    for mode, name in (("cas", "인명피해"), ("burn", "확산")):
        page.click(f"[data-mode={mode}]")
        expect(page.locator("#ic-score-unit")).to_contain_text(name)
        expect(page.locator("#map-legend .scale-head b")).to_contain_text(name)
        expect(page.locator(f"#ic-bars [data-pick={mode}]")).to_have_attribute("aria-pressed", "true")
        ready(page)
    page.click("#ic-bars [data-pick=cas]")  # 세 줄 가운데 하나를 눌러도 바뀐다
    expect(page.locator("[data-mode=cas]")).to_have_attribute("aria-pressed", "true")
    ready(page)
    page.evaluate("document.querySelectorAll('details.part').forEach(d => {d.open = true;})")
    page.select_option("#scope", "quick")
    ready(page)
    expect(page.locator("#ic-cases .case").first).to_contain_text("인명피해 없음")
    expect(page.locator("#ic-cases")).to_contain_text("소방대가 끄기 전에 꺼졌습니다")
    page.select_option("#scope", "self")
    page.wait_for_function("document.getElementById('ic-cases').textContent.includes('자체진화')", timeout=WAIT)
    page.check("#exact")
    page.wait_for_function("document.getElementById('ic-cases').textContent.includes('전수')", timeout=WAIT)
    page.click("#btn-ai")
    expect(page.locator("#ic-ai")).to_contain_text("정해진 순서로 보여 주는 목록")
    assert page.locator("#ic-ai .check").count() >= 3
    page.locator("#btn-ai").scroll_into_view_if_needed()
    shot(page, "4_점검 목록")
    if shot.folder:
        page.pdf(path=str(shot.folder / "건물 보고서.pdf"), format="A4", print_background=True)
    page.keyboard.press("Escape")
    expect(page.locator("#info-card")).to_be_hidden()
    expect(page.locator("#guide")).to_be_visible()

    # 눈금자의 칸을 누르면 그 등급만 진하게 남고, 다시 누르면 풀린다
    page.click("#map-legend [data-only=A]")
    expect(page.locator("#map-legend [data-only=A]")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#map-legend [data-only=E]")).to_have_class("off")
    shot(page, "5_한 등급만")
    page.click("#map-legend [data-only=A]")
    expect(page.locator("#map-legend .off")).to_have_count(0)

    # 모르는 속성 채우기: 다시 계산되고, 되돌리면 처음과 같다
    page.click("[data-mode=prop]")
    click_building(page, 3)
    expect(page.locator("#ic-fill")).to_contain_text("지붕")
    before = score(page)
    page.click("#ic-fill summary")
    page.click("#btn-fill")
    expect(page.locator("#fill-note")).to_contain_text("하나 이상")
    page.select_option("#ic-fill select", "샌드위치패널")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값")
    assert score(page) > before, "샌드위치패널 지붕을 넣었는데 재산피해 점수가 오르지 않음"
    ready(page)
    rows = saved_table(page)
    assert len(rows) == 35 and {"재산피해 점수", "1년: 1만 동당 예상 화재", "소방대 도착(분)"} <= set(rows[0]), rows[0]
    mine = [r for r in rows if r["직접 넣은 속성"]]
    assert [(r["이름"], r["지붕"], r["지붕 출처"], r["용도 출처"]) for r in mine] == [("시연 단독주택 4동", "샌드위치패널", "직접 입력", "건축물대장")], mine
    for row in rows:
        recompute(row)
        for name in ("재산피해", "인명피해", "확산"):
            if row[f"{name} 점수"]:
                assert row[f"{name} 등급"] == "EDCBA"[min(4, int(float(row[f"{name} 점수"]) // 20))], f"점수와 등급이 어긋남: {row}"
    page.click("#btn-undo")
    assert score(page) == before, "되돌렸는데 점수가 처음과 다름"
    again = next(r for r in saved_table(page) if r["이름"] == "시연 단독주택 4동")
    assert (again["지붕"], again["지붕 출처"], again["직접 넣은 속성"]) == ("", "모름", ""), "되돌렸는데 표에는 넣은 값이 남음"
    page.keyboard.press("Escape")
    click_building(page, 23)  # 대장이 없는 건물
    expect(page.locator("#ic-score")).to_have_text("자료 부족")
    expect(page.locator("#ic-summary")).to_contain_text("위험이 낮다는 뜻이 아닙니다")
    page.click("#ic-fill summary")
    page.select_option("#ic-fill select[data-fill=usage]", "공장")
    page.fill("#ic-fill input[data-fill=total_area_m2]", "1500")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값: 용도 공장, 연면적 1500")
    assert score(page) > 0
    expect(page.locator("#ic-year")).to_contain_text("층수 자료가 없어")
    expect(page.locator("#ic-year .sum th").first).not_to_contain_text("층")
    page.click("#ic-fill summary")  # 나머지를 이어서 넣어도 먼저 넣은 값이 남는다
    page.fill("#ic-fill input[data-fill=floors]", "2")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값: 용도 공장, 층수 2, 연면적 1500")
    expect(page.locator("#ic-year .sum th").first).to_contain_text("공업용, 2-4층, 1000-3000㎡")
    expect(page.locator("#ic-year")).not_to_contain_text("자료가 없어")
    expect(page.locator("#ic-list")).to_contain_text("공장, 직접 입력")
    row = next(r for r in saved_table(page) if r["직접 넣은 속성"])  # 카드, 표, 점검 목록이 같은 값을 쓴다
    assert [row[k] for k in ("용도", "용도 출처", "지상층수", "연면적(㎡)", "직접 넣은 속성")] == ["공장", "직접 입력", "2", "1500", "용도·층수·연면적"], row
    recompute(row)
    ready(page)
    page.evaluate("document.querySelectorAll('details.part').forEach(d => {d.open = true;})")
    with page.expect_request("**/api/ai/checklist") as asked:
        page.click("#btn-ai")
    sent = asked.value.post_data_json["building"]
    assert [sent[k] for k in ("usage", "floors", "total_area_m2", "given")] == ["공장", 2, 1500, ["용도", "층수", "연면적"]], sent
    expect(page.locator("#ic-ai")).to_contain_text("직접 넣은 값으로는 공장입니다")
    page.click("#btn-undo")
    expect(page.locator("#ic-score")).to_have_text("자료 부족")
    expect(page.locator("#ic-year")).to_contain_text("용도, 층수, 연면적을 하나도 확인하지 못했습니다")
    assert not any(r["직접 넣은 속성"] or r["용도"] == "공장" and not r["사용승인"] for r in saved_table(page)), "되돌렸는데 표에는 넣은 값이 남음"
    page.keyboard.press("Escape")

    # 가상 구역을 벗어나면 이 화면에 없는 건물을 세거나 저장하지 않는다
    for _ in range(4):
        page.mouse.move(1_250, 300)
        page.mouse.down()
        page.mouse.move(650, 300, steps=4)
        page.mouse.up()
        page.wait_for_timeout(300)
    expect(page.locator("#status-text")).to_contain_text("이 화면에는 건물이 없습니다")
    expect(page.locator("#btn-csv")).to_be_disabled()
    assert all("이 화면 0동" in v for v in page.locator("#map-legend [data-only] small").all_inner_texts()), "보이지 않는 건물을 셈"

    page.click("[data-basis=year]")
    for level, name in (("emd", "6_읍면동"), ("sgg", "7_시군구"), ("sido", "8_시도")):
        page.click(f"[data-level={level}]")
        page.wait_for_timeout(500)
        shot(page, name)
    expect(page.locator("#map-legend")).to_contain_text("1만 동")
    page.locator("#map").click()
    expect(page.locator("#region-card")).to_be_visible()
    expect(page.locator("#rg-table")).to_contain_text("95% 구간")
    expect(page.locator("#rg-year")).to_contain_text("인구 10만 명당")
    page.click("[data-basis=now]")
    expect(page.locator("#map-legend")).to_contain_text("불이 난 건물 가운데")
    page.click("#rg-zoom")
    page.wait_for_timeout(700)
    assert page.locator("[data-level=sido].active").count() == 0
    page.fill("#search-input", "조치원읍")
    page.press("#search-input", "Enter")
    page.locator(".sr-item").first.click()
    expect(page.locator("#rg-name")).to_have_text("세종특별자치시 조치원읍")
    expect(page.locator("#rg-sub")).to_contain_text("2020–2025년 건축물 화재")
    expect(page.locator("#rg-note")).to_contain_text("시군구 값에 가깝게 당겼고")
    expect(page.locator("#rg-year")).to_contain_text("시군구")
    expect(page.locator("#rg-year")).to_contain_text("소방대 도착")
    shot(page, "8_읍면동 카드")
    find = lambda name: (page.fill("#search-input", name), page.press("#search-input", "Enter"), page.locator(".sr-item").first.click(), expect(page.locator("#rg-name")).to_contain_text(name))  # noqa: E731
    find("임남면")  # 대장에 건물이 한 동도 없는 구역에는 1년 값을 내지 않는다
    page.click("[data-basis=year]")
    expect(page.locator("#rg-main .big")).to_have_text("—")
    expect(page.locator("#rg-main")).to_contain_text("대장에 건물이 없습니다. 참고로 강원특별자치도 철원군 전체는")
    find("겸백면")  # 확률로 나눠 센 화재는 소수로 적는다
    page.click("[data-mode=burn]")
    expect(page.locator("#rg-table")).to_contain_text("여러 층·건물 전체·옆 건물로 번짐추정 0.")
    page.click("[data-mode=prop]")
    page.click("[data-basis=now]")
    page.fill("#search-input", "공장")
    page.click("#btn-search")
    page.locator(".sr-item", has_text="시연 공장").first.click()
    expect(page.locator("#ic-name")).to_contain_text("시연 공장")
    expect(page.locator("#ic-rules .rule").first).to_contain_text("만 맞으면")
    page.select_option("#scope", "major")
    ready(page)
    expect(page.locator("#ic-cases .peers")).to_contain_text("발화요인은")
    page.route("**/api/ai/checklist", lambda r: r.fulfill(json={"summary": "시험", "source": "basic", "reason": "시험", "items": [{"title": "점검", "detail": "확인하세요.", "source": x} for x in ("B", "R1", "C1", "S", "E")]}))
    page.click("#btn-ai")
    expect(page.locator("#ic-ai .check")).to_have_count(5)
    for link in page.locator("#ic-ai .check a").all():
        assert page.locator(link.get_attribute("href")).count() == 1, "근거를 누르면 갈 곳이 없음"
    page.unroute("**/api/ai/checklist")
    page.locator("#ic-rules").scroll_into_view_if_needed()
    shot(page, "9_규칙과 사례")
    page.click("#btn-toggle-stations")
    expect(page.locator(".station-pin")).to_have_count(0)
    page.fill("#search-input", "없는장소")
    page.click("#btn-search")
    expect(page.locator("#search-results")).to_contain_text("찾지 못했습니다")
    page.close()


def report(browser, url, shot, errors):
    page = browser.new_page(viewport={"width": 1200, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"보고서: {e}"))
    page.goto(url + "report_lsh.html")
    page.wait_for_selector("body[data-ready=yes]", timeout=WAIT)
    for word in ("undefined", "NaN", "null"):
        assert word not in page.inner_text("main"), f"보고서에 {word}"
    page.fill("#query", "철골조 심야")
    expect(page.locator("#rules tbody tr")).to_have_count(1)
    page.select_option("#passed", "all")
    with page.expect_download() as got:
        page.click("#save")
    assert "철골조" in Path(got.value.path()).read_text(encoding="utf-8-sig")
    page.fill("#query", "")
    page.select_option("#passed", "each")
    expect(page.locator("#rules tbody tr").first).to_contain_text("함께일 때 더 높음")
    page.select_option("#passed", "yes")
    if shot.folder:
        page.screenshot(path=str(shot.folder / "10_분석 리포트.png"), full_page=True)
        page.pdf(path=str(shot.folder / "분석 리포트.pdf"), format="A4", print_background=True, prefer_css_page_size=True)
    page.close()


def small_screen_and_missing_files(browser, url, shot, errors):
    page = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True).new_page()
    page.on("pageerror", lambda e: errors.append(f"좁은 화면: {e}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물")
    assert page.locator("#map").bounding_box()["height"] > 240, "지도가 너무 작음"
    shot(page, "10_휴대전화 첫 화면")
    for n in (demo_data.STATION, demo_data.STATION - 1):  # 카드를 아래까지 읽다가 다른 건물을 눌러도 맨 위의 값부터 보인다
        click_building(page, n, 17, page.touchscreen.tap)
        expect(page.locator("#info-card")).to_be_visible()
        ready(page)
        box = page.locator("#ic-score").bounding_box()
        assert page.locator(".choose").bounding_box()["y"] < box["y"] < 844 - box["height"], "고른 건물의 값이 화면에 보이지 않음"
        assert page.locator(".leaflet-tooltip").count() == 0, "손가락으로 눌렀는데 말풍선이 뜸"
        page.evaluate("document.getElementById('board').scrollTop = 900")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "가로로 넘침"
    assert page.locator("#info-card").evaluate("e => e.scrollWidth <= e.clientWidth"), "카드가 가로로 넘침"
    assert page.locator("#ruler").evaluate("e => e.scrollWidth <= e.clientWidth"), "눈금자가 가로로 넘침"
    shot(page, "11_휴대전화")
    page.click("#info-card [data-close]")
    expect(page.locator("#map-legend .scale")).to_be_visible()
    page.route("**/score_model.json", lambda r: r.fulfill(json={}))
    page.route("**/regions.json", lambda r: r.abort())
    page.reload()
    expect(page.locator("#warning")).to_contain_text("점수 자료를 읽지 못했습니다")
    click_building(page, demo_data.STATION, 17, page.touchscreen.tap)
    expect(page.locator("#ic-score")).to_have_text("자료 부족")
    expect(page.locator("#ic-summary")).to_contain_text("계산하지 않았습니다")
    page.unroute("**/regions.json")
    page.route("**/regions.json", lambda r: r.fulfill(json={}))  # 비어 있는 통계 파일
    page.reload()
    page.click("[data-level=sido]")
    expect(page.locator("#status-text")).to_contain_text("구역 통계를 읽지 못해")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.click("[data-level=building]")
    expect(page.locator("#status-text")).to_contain_text("가상 건물")
    page.context.close()


def early_clicks(browser, url, shot, errors):
    """자료를 불러오는 동안 누른 단추도 준비가 끝나면 차례로 먹는다."""
    page = browser.new_page(viewport={"width": 1280, "height": 850})
    page.on("pageerror", lambda e: errors.append(f"불러오는 중: {e}"))
    waiting = []
    page.route("**/api/demo", lambda route: waiting.append(route))
    with page.expect_request("**/api/demo"):
        page.goto(url)
    expect(page.locator("#status-text")).to_have_text("불러오는 중입니다.")
    page.click("[data-mode=cas]")
    page.click("[data-level=sido]")
    while not waiting:
        page.wait_for_timeout(50)
    waiting[0].continue_()
    expect(page.locator("#status-text")).to_contain_text("시도를 누르면")
    expect(page.locator("[data-mode=cas]")).to_have_attribute("aria-pressed", "true")
    page.close()


def live(browser, url, shot, errors):
    """키가 있을 때의 화면. 브이월드 응답은 tests/fake_upstream.py가 흉내 낸다."""
    page = browser.new_page(viewport={"width": 1280, "height": 850})
    page.on("pageerror", lambda e: errors.append(f"키 있음: {e}"))
    page.route("**/api/vworld/wmts/**", lambda r: r.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
    page.goto(url)
    expect(page.locator("#weather-text")).to_contain_text("-3.4℃")
    expect(page.locator("#weather-text")).to_contain_text("겨울 심야")
    page.fill("#search-input", "시험역")
    page.press("#search-input", "Enter")
    page.locator(".sr-item", has_text="시험역").click()
    expect(page.locator("#status-text")).to_contain_text("4동")
    page.wait_for_timeout(600)
    page.locator("#map").click(position={k: page.locator("#map").bounding_box()[v] / 2 - d for k, v, d in (("x", "width", 0), ("y", "height", 5))})
    expect(page.locator("#info-card")).to_be_visible()
    ready(page)
    expect(page.locator("#ic-list")).to_contain_text("이어진 대장")
    shot(page, "12_키가 있을 때")

    def drag(dx, dy):
        page.mouse.move(900, 600)
        page.mouse.down()
        page.mouse.move(900 + dx, 600 + dy, steps=5)
        page.mouse.up()
        page.wait_for_timeout(700)

    drag(-40, -30)  # 조금 옮겨 그 건물이 화면에 남아 있으면 카드도 그대로다
    expect(page.locator("#info-card")).to_be_visible()
    expect(page.locator("#ic-cases .case").first).to_be_attached()
    expect(page.locator("#btn-csv")).to_be_enabled()
    page.route("**/api/vworld/buildings?*", lambda r: r.fulfill(status=502, json={"error": "브이월드 오류: 시험"}))
    drag(-160, -200)  # 조회에 실패하면 앞 화면의 카드도 표도 남지 않는다
    expect(page.locator("#status-text")).to_have_text("브이월드 오류: 시험")
    expect(page.locator("#info-card")).to_be_hidden()
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.unroute("**/api/vworld/buildings?*")
    page.route("**/api/vworld/buildings?*", lambda r: r.fulfill(json={"too_many": True, "message": "건물이 너무 많습니다."}))
    drag(60, 40)
    expect(page.locator("#status-text")).to_have_text("건물이 너무 많습니다.")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.unroute("**/api/vworld/buildings?*")
    page.fill("#search-input", "시험역")
    page.press("#search-input", "Enter")
    page.locator(".sr-item", has_text="시험역").click()
    expect(page.locator("#status-text")).to_contain_text("4동")
    expect(page.locator("#btn-csv")).to_be_enabled()

    # 멀리 옮기면 앞 자리의 날씨를 이곳의 것처럼 두지 않는다
    page.click("[data-basis=now]")
    expect(page.locator("#weather-text")).to_contain_text("실시간: -3.4℃")
    waiting = []
    page.route("**/api/weather?*", lambda route: waiting.append(route))
    page.route("**/api/vworld/search?*", lambda r: r.fulfill(json={"items": [{"title": "먼 곳", "address": "부산", "category": "", "lat": 35.1, "lon": 129.03}]}))
    page.fill("#search-input", "먼 곳")
    page.press("#search-input", "Enter")
    page.locator(".sr-item", has_text="먼 곳").click()
    expect(page.locator("#weather-text")).to_contain_text("날씨를 받는 중, 그동안 예시 조건: 봄 주간")
    while not waiting:
        page.wait_for_timeout(50)
    waiting[0].fulfill(status=502, json={"error": "시험"})
    expect(page.locator("#weather-text")).to_contain_text("날씨를 받지 못해 예시 조건")
    page.unroute("**/api/weather?*")
    expect(page.locator("#btn-reset-live")).to_have_text("날씨 다시 받기")
    page.click("#btn-reset-live")
    expect(page.locator("#weather-text")).to_contain_text("실시간: -3.4℃")
    expect(page.locator("#btn-reset-live")).to_be_hidden()
    page.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shots", type=Path)
    args = ap.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)

    def shot(page, name):
        if args.shots:
            page.screenshot(path=str(args.shots / f"{name}.png"))

    shot.folder = args.shots
    web = server.make_server("127.0.0.1", 0)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    url, errors = f"http://127.0.0.1:{web.server_address[1]}/", []
    with sync_playwright() as pw:
        browser = launch(pw)
        with mock.patch.object(config, "api_key", lambda name: ""):
            for part in (demo, report, early_clicks, small_screen_and_missing_files):
                part(browser, url, shot, errors)
                print(f"  {part.__name__} 통과")
        with fake.installed():
            live(browser, url, shot, errors)
            print("  live 통과")
        browser.close()
    web.shutdown()
    if errors:
        sys.exit("화면 오류:\n" + "\n".join(errors))
    print("브라우저 확인 완료")


if __name__ == "__main__":
    main()
