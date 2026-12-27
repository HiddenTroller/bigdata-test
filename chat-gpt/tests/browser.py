"""실제 브라우저로 화면을 눌러 본다. 바깥 서비스에는 접속하지 않고 요금이 드는 API도 부르지 않는다.

준비: pip install playwright  (크롬이나 엣지가 깔려 있으면 그것을 쓴다. 없으면 playwright install chromium)
실행: python tests/browser.py [--shots 폴더]    화면 그림과 보고서 PDF까지 남기려면 --shots
"""

import argparse
import csv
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
from scripts import config  # noqa: E402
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
    page.wait_for_function("document.querySelectorAll('#ic-cases .item').length > 0", timeout=WAIT)


def demo(browser, url, shot, errors):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"시연: {e}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물 35동")
    shot(page, "0_시작")
    page.mouse.click(720, 450)
    expect(page.locator("#ic-name")).to_have_text("시연역")
    ready(page)
    expect(page.locator("#ic-cases")).to_contain_text("역사,터미널")
    for amount in ("5,132.3만 원", "4,863.8만 원"):
        expect(page.locator("#map-legend")).to_contain_text(amount)
    page.mouse.move(730, 800)
    expect(page.locator("#known")).to_contain_text("5/5")
    expect(page.locator("#map-legend")).to_contain_text("시험 4건")
    shot(page, "1_건물")
    before = int(page.inner_text("#ic-score"))
    page.click("#btn-toggle-env")
    page.locator(".preset").last.click()
    assert int(page.inner_text("#ic-score")) > before, "겨울 심야·건조·강풍인데 점수가 오르지 않음"
    expect(page.locator("#weather-text")).to_contain_text("직접 정한 조건")
    ready(page)
    shot(page, "2_조건 바꾸기")
    page.click("#btn-toggle-env")
    for mode, name in (("cas", "인명피해"), ("burn", "대규모 소실")):
        page.click(f"[data-mode={mode}]")
        expect(page.locator("#ic-grade")).to_contain_text(name)
        expect(page.locator("#map-legend h2")).to_contain_text(name)
        ready(page)
    for area in ("70㎡", "73㎡"):
        expect(page.locator("#map-legend")).to_contain_text(area)
    expect(page.locator("#ic-summary")).to_contain_text("인접 건물")
    shot(page, "2_소실")
    page.select_option("#scope", "quick")
    ready(page)
    expect(page.locator("#ic-cases .item").first).to_contain_text("인명피해 없음")
    page.check("#exact")
    page.wait_for_function("document.getElementById('ic-cases').textContent.includes('전수:')", timeout=WAIT)
    page.click("#btn-ai")
    expect(page.locator("#ic-ai")).to_contain_text("기본 점검표")
    assert page.locator("#ic-ai .check").count() >= 1
    page.locator("#btn-ai").scroll_into_view_if_needed()
    shot(page, "3_점검표")
    if shot.folder:
        page.pdf(path=str(shot.folder / "건물 보고서.pdf"), format="A4", print_background=True)
    page.keyboard.press("Escape")
    expect(page.locator("#info-card")).to_be_hidden()

    page.click("[data-mode=prop]")
    with page.expect_download() as got:
        page.click("#btn-csv")
    table = Path(got.value.path()).read_text(encoding="utf-8-sig").splitlines()
    assert len(table) == 36 and "재산피해 점수" in table[0], table[0]
    for row in csv.DictReader(table):
        for name in ("재산피해", "인명피해", "대규모 소실"):
            if row[f"{name} 점수"]:
                assert row[f"{name} 등급"] == "EDCBA"[min(4, int(float(row[f"{name} 점수"]) // 20))], f"점수와 등급이 어긋남: {row}"
    for level, name in (("emd", "3_읍면동"), ("sgg", "4_시군구"), ("sido", "5_시도")):
        page.click(f"[data-level={level}]")
        page.wait_for_timeout(500)
        if level == "emd":
            expect(page.locator("#btn-csv")).to_have_text("시군구 CSV")
            expect(page.locator("#map-legend")).to_contain_text("경계만")
        shot(page, name)
    page.mouse.click(810, 365)
    expect(page.locator("#region-card")).to_be_visible()
    expect(page.locator("#rg-table")).to_contain_text("95% 구간")
    page.click("#rg-zoom")
    page.wait_for_timeout(700)
    assert page.locator("[data-level=sido].on").count() == 0
    page.fill("#search-input", "조치원읍")
    page.press("#search-input", "Enter")
    page.locator(".result").first.click()
    expect(page.locator("#rg-name")).to_have_text("세종특별자치시 조치원읍")
    page.fill("#search-input", "공장")
    page.click("#btn-search")
    page.locator(".result", has_text="시연 공장").first.click()
    expect(page.locator("#ic-name")).to_contain_text("시연 공장")
    expect(page.locator("#ic-rules .item").first).to_contain_text("만 맞으면")
    page.select_option("#scope", "major")
    ready(page)
    expect(page.locator("#ic-cases .peers")).to_contain_text("발화요인은")
    page.route("**/api/ai/checklist", lambda r: r.fulfill(json={"summary": "시험", "source": "basic", "reason": "시험", "items": [{"priority": "중요", "title": "점검", "detail": "확인하세요.", "source": x} for x in ("B", "R1", "C1", "S")]}))
    page.click("#btn-ai")
    expect(page.locator("#ic-ai .check")).to_have_count(4)
    for link in page.locator("#ic-ai .check a").all():
        assert page.locator(link.get_attribute("href")).count() == 1, "근거를 누르면 갈 곳이 없음"
    page.unroute("**/api/ai/checklist")
    page.locator("#ic-rules").scroll_into_view_if_needed()
    shot(page, "3_규칙과 사례")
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
    expect(page.locator("#triples tbody tr")).to_have_count(5)
    expect(page.locator("#lsh-metrics")).to_contain_text("99.61%")
    expect(page.locator("#split")).to_contain_text("4,863.8만 원")
    expect(page.locator("#score-audit")).to_contain_text("0.7876")
    expect(page.locator("#rules-future")).to_contain_text("126")
    for name, selector in [("9_요약","main"), ("9_규칙","#testing"), ("9_검증","#split"), ("9_설정","#yearly")]:
        page.locator(selector).evaluate("e => window.scrollTo(0, window.scrollY + e.getBoundingClientRect().top - 70)")
        shot(page, name)
    with page.expect_download() as triples:
        page.click("#save-triples")
    with Path(triples.value.path()).open(encoding="utf-8-sig") as src:
        patterns = list(csv.DictReader(src))
    assert len(patterns) == 22 and patterns[0]["최초착화물"] == "전기,전자"
    assert int(patterns[0]["세 항목 건수"]) == 14588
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
        page.screenshot(path=str(shot.folder / "6_보고서.png"), full_page=True)
        page.pdf(path=str(shot.folder / "보고서.pdf"), format="A4", print_background=True, prefer_css_page_size=True)
    page.close()


def check_legend(page):
    """범례 내용과 테두리 모두 출처 위에 두고 긴 내용은 내부에서만 스크롤."""
    rects = page.evaluate("""() => ['#legend-panel','#map-legend','.leaflet-control-attribution'].map(s => {
        const e = document.querySelector(s), r = e.getBoundingClientRect();
        return {top:r.top, bottom:r.bottom, scroll:e.scrollHeight, height:e.clientHeight};
    })""")
    panel, content, credit = rects
    assert content["bottom"] <= panel["bottom"] < credit["top"], rects
    assert panel["scroll"] <= panel["height"] + 1, rects


def small_screen_and_missing_files(browser, url, shot, errors):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.on("pageerror", lambda e: errors.append(f"좁은 화면: {e}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물")
    check_legend(page)
    shot(page, "7_범례")
    larger = page.add_style_tag(content="""
        .legend {width:180px; font-size:13px}
        .legend h2,.legend .map-cut,.legend .check-note {font-size:14px}
        .leaflet-control-attribution {max-width:190px!important}
    """)
    page.wait_for_function("""() => document.querySelector('.leaflet-control-attribution').offsetHeight ===
      parseInt(document.documentElement.style.getPropertyValue('--credit-height'))""")
    check_legend(page)
    larger.evaluate("e => e.remove()")
    page.click("#toggle-legend")
    expect(page.locator("#map-legend")).to_be_hidden()
    page.click("#toggle-legend")
    expect(page.locator("#map-legend")).to_be_visible()
    page.mouse.click(195, 422)
    expect(page.locator("#info-card")).to_be_visible()
    ready(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "가로로 넘침"
    assert page.locator("#info-card").evaluate("e => e.scrollWidth <= e.clientWidth"), "카드가 가로로 넘침"
    shot(page, "7_휴대전화")
    page.route("**/score_model.json", lambda r: r.fulfill(json={}))
    page.route("**/regions.json", lambda r: r.abort())
    page.reload()
    expect(page.locator("#warning")).to_contain_text("점수 자료를 읽지 못했습니다")
    page.mouse.click(195, 422)
    expect(page.locator("#ic-score")).to_have_text("—")
    expect(page.locator("#ic-summary")).to_contain_text("계산하지 않았습니다")
    page.keyboard.press("Escape")
    page.click('[data-level="sido"]')
    expect(page.locator("#status-text")).to_contain_text("구역 통계를 읽지 못했습니다")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.close()


def live(browser, url, shot, errors):
    """키가 있을 때의 화면. 브이월드 응답은 tests/fake_upstream.py가 흉내 낸다."""
    page = browser.new_page(viewport={"width": 1280, "height": 850})
    page.on("pageerror", lambda e: errors.append(f"키 있음: {e}"))
    page.route("**/api/vworld/wmts/**", lambda r: r.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
    page.goto(url)
    expect(page.locator("#weather-text")).to_contain_text("-3.4℃")
    expect(page.locator("#weather-text")).to_contain_text("심야 · 겨울")
    pending = []
    page.route("**/api/weather?*", lambda r: pending.append(r))
    page.fill("#search-input", "시험역")
    page.press("#search-input", "Enter")
    page.locator(".result", has_text="시험역").click()
    expect(page.locator("#status-text")).to_contain_text("4동")
    page.wait_for_timeout(600)
    page.mouse.click(640, 420)
    expect(page.locator("#info-card")).to_be_visible()
    expect(page.locator("#weather-text")).to_contain_text("저장 대기")
    expect(page.locator("#ic-score")).to_have_text("—")
    for key in ("csv", "print", "ai"):
        expect(page.locator("#btn-"+key)).to_be_disabled()
    assert pending
    pending[-1].fulfill(status=502, json={"error": "날씨 응답 없음"})
    expect(page.locator("#weather-text")).to_contain_text("예시 조건")
    with page.expect_download() as download:
        page.click("#btn-csv")
    saved = Path(download.value.path()).read_text(encoding="utf-8-sig")
    assert "예시 조건" in saved and "-3.4℃" not in saved
    page.unroute("**/api/weather?*")
    page.click("#btn-reset-live")
    expect(page.locator("#weather-text")).to_contain_text("-3.4℃")
    expect(page.locator("#btn-print")).to_be_enabled()
    with page.expect_download() as download:
        page.click("#btn-csv")
    saved = Path(download.value.path()).read_text(encoding="utf-8-sig")
    assert "-3.4℃" in saved and "예시 조건" not in saved
    ready(page)
    expect(page.locator("#ic-list")).to_contain_text("대장 연결")
    shot(page, "8_키가 있을 때")
    page.route("**/api/vworld/buildings?*", lambda r: r.fulfill(status=502, json={"error": "브이월드 오류: 시험"}))
    expect(page.locator("#btn-csv")).to_be_enabled()
    page.mouse.move(640, 600)
    page.mouse.down()
    page.mouse.move(400, 300, steps=5)
    page.mouse.up()
    expect(page.locator("#status-text")).to_have_text("브이월드 오류: 시험")
    expect(page.locator("#info-card")).to_be_hidden()
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.unroute("**/api/vworld/buildings?*")
    page.route("**/api/vworld/buildings?*", lambda r: r.fulfill(json={"too_many":True,"message":"범위 초과"}))
    page.click(".leaflet-control-zoom-in")
    expect(page.locator("#status-text")).to_have_text("범위 초과")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.unroute("**/api/vworld/buildings?*")
    page.click(".leaflet-control-zoom-in")
    expect(page.locator("#status-text")).to_contain_text("건물 0동")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.fill("#search-input", "시험역")
    page.press("#search-input", "Enter")
    page.locator(".result", has_text="시험역").click()
    expect(page.locator("#status-text")).to_contain_text("4동")
    expect(page.locator("#btn-csv")).to_be_enabled()
    page.close()


def failed_tiles(browser, url, errors):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.on("pageerror", lambda e: errors.append(f"배경 지도: {e}"))
    pattern = "**/api/vworld/wmts/**"
    page.route(pattern, lambda r: r.abort())
    page.goto(url)
    expect(page.locator("#warning")).to_contain_text("배경 지도")
    page.wait_for_timeout(400)
    expect(page.locator("#retry-tiles")).to_be_visible()
    page.route(pattern, lambda r: r.fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
    page.click("#retry-tiles")
    page.wait_for_timeout(400)
    expect(page.locator("#warning")).not_to_contain_text("배경 지도")
    check_legend(page)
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
            for part in (demo, report, small_screen_and_missing_files):
                part(browser, url, shot, errors)
                print(f"  {part.__name__} 통과")
        with fake.installed():
            live(browser, url, shot, errors)
            failed_tiles(browser, url, errors)
            print("  live · 날씨 지연/재시도 · 배경 지도 복구 통과")
        browser.close()
    web.shutdown()
    if errors:
        sys.exit("화면 오류:\n" + "\n".join(errors))
    print("브라우저 확인 완료")


if __name__ == "__main__":
    main()
