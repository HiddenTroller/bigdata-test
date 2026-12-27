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
    page.wait_for_function("document.querySelectorAll('#ic-cases .lsh-case-card').length > 0", timeout=WAIT)


def demo(browser, url, shot, errors):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"시연: {e}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물 35동")
    page.mouse.click(720, 450)
    expect(page.locator("#ic-name")).to_have_text("시연역")
    ready(page)
    expect(page.locator("#ic-cases")).to_contain_text("역사,터미널")
    shot(page, "1_건물")
    before = int(page.inner_text("#ic-score"))
    page.click("#btn-toggle-env")
    page.locator(".preset-btn", has_text="건조·강풍").click()
    assert int(page.inner_text("#ic-score")) > before, "겨울 심야·건조·강풍인데 점수가 오르지 않음"
    expect(page.locator("#weather-text")).to_contain_text("시뮬레이션 중")
    ready(page)
    shot(page, "2_조건 바꾸기")
    page.click("#btn-reset-live")
    expect(page.locator("#weather-text")).to_contain_text("예시 조건")
    assert int(page.inner_text("#ic-score")) == before, "되돌렸는데 점수가 처음과 다름"
    page.click("#btn-toggle-env")

    # 1년 동안: 시간·날씨를 바꿔도 그대로이고, ① × ② = 결과
    page.click("[data-basis=year]")
    expect(page.locator("#ic-grade")).to_contain_text("상위")
    expect(page.locator("#map-legend h2")).to_contain_text("1년 위험")
    shown = page.inner_text("#ic-score")
    steps = [float(b.strip("건%").replace(",", "")) for b in page.locator("#ic-year .year-steps b").all_inner_texts()]
    assert abs(steps[0] * steps[1] / 100 / steps[2] - 1) < 0.1, f"발생률 × 피해율이 맞지 않음: {steps}"
    page.click("#btn-toggle-env")
    page.locator(".preset-btn", has_text="건조·강풍").click()
    assert page.inner_text("#ic-score") == shown, "1년 위험이 지금 날씨에 따라 달라짐"
    shot(page, "3_1년 동안")
    page.click("#btn-reset-live")
    page.click("#btn-toggle-env")
    page.click("[data-basis=now]")

    page.click("#btn-toggle-score-detail")
    assert page.locator("#ic-score-detail .why").count() >= 8
    for mode, name in (("cas", "인명피해"), ("burn", "확산")):
        page.click(f"[data-mode={mode}]")
        expect(page.locator("#ic-grade")).to_contain_text(name)
        expect(page.locator("#map-legend h2")).to_contain_text(name)
        ready(page)
    page.select_option("#scope", "quick")
    ready(page)
    expect(page.locator("#ic-cases .lsh-case-card").first).to_contain_text("인명피해 없음")
    page.check("#exact")
    page.wait_for_function("document.getElementById('ic-cases').textContent.includes('전수:')", timeout=WAIT)
    page.click("#btn-ai")
    expect(page.locator("#ic-ai")).to_contain_text("기본 체크리스트")
    assert page.locator("#ic-ai .ai-check-item").count() >= 1
    page.locator("#btn-ai").scroll_into_view_if_needed()
    shot(page, "4_체크리스트")
    if shot.folder:
        page.pdf(path=str(shot.folder / "건물 보고서.pdf"), format="A4", print_background=True)
    page.keyboard.press("Escape")
    expect(page.locator("#info-card")).to_be_hidden()

    # 모르는 속성 채우기: 다시 계산되고, 되돌리면 처음과 같다
    page.click("[data-mode=prop]")
    page.mouse.click(720, 715)
    expect(page.locator("#ic-fill")).to_contain_text("지붕")
    before = page.inner_text("#ic-score")
    page.click("#ic-fill summary")
    page.click("#btn-fill")
    expect(page.locator("#fill-note")).to_contain_text("하나 이상")
    page.select_option("#ic-fill select", "샌드위치패널")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값")
    assert int(page.inner_text("#ic-score")) > int(before), "샌드위치패널 지붕을 넣었는데 재산피해 점수가 오르지 않음"
    ready(page)
    with page.expect_download() as got:
        page.click("#btn-csv")
    table = Path(got.value.path()).read_text(encoding="utf-8-sig").splitlines()
    assert len(table) == 36 and "재산피해 점수" in table[0] and "1년: 1만 동당 화재" in table[0], table[0]
    rows = list(csv.DictReader(table))
    assert [r["이름"] for r in rows if r["직접 넣은 속성"]] == ["시연 단독주택 4동"]
    for row in rows:
        for name in ("재산피해", "인명피해", "확산"):
            if row[f"{name} 점수"]:
                assert row[f"{name} 등급"] == "EDCBA"[min(4, int(float(row[f"{name} 점수"]) // 20))], f"점수와 등급이 어긋남: {row}"
    page.click("#btn-undo")
    expect(page.locator("#ic-score")).to_have_text(before)
    page.keyboard.press("Escape")
    page.mouse.click(575, 320)  # 대장이 없는 건물
    expect(page.locator("#ic-score")).to_have_text("—")
    expect(page.locator("#ic-summary")).to_contain_text("위험이 낮다는 뜻이 아닙니다")
    page.click("#ic-fill summary")
    page.select_option("#ic-fill select[data-fill=usage]", "공장")
    page.fill("#ic-fill input[data-fill=total_area_m2]", "1500")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값: 용도·연면적")
    assert page.inner_text("#ic-score").isdigit()
    expect(page.locator("#ic-year")).to_contain_text("층수 자료가 없어")
    expect(page.locator("#ic-year .year-parts")).not_to_contain_text("층")
    page.click("#ic-fill summary")  # 나머지를 이어서 넣어도 먼저 넣은 값이 남는다
    page.fill("#ic-fill input[data-fill=floors]", "2")
    page.click("#btn-fill")
    expect(page.locator("#ic-fill")).to_contain_text("직접 넣은 값: 용도·층수·연면적")
    expect(page.locator("#ic-year .year-parts")).to_contain_text("공업용 · 2-4층 · 1000-3000㎡")
    expect(page.locator("#ic-year")).not_to_contain_text("자료가 없어")
    page.keyboard.press("Escape")

    page.check("#shades")
    shot(page, "5_진하기로 구분")
    page.uncheck("#shades")
    page.click("[data-basis=year]")
    for level, name in (("emd", "6_읍면동"), ("sgg", "7_시군구"), ("sido", "8_시도")):
        page.click(f"[data-level={level}]")
        page.wait_for_timeout(500)
        shot(page, name)
    expect(page.locator("#map-legend")).to_contain_text("1만 동")
    page.mouse.click(810, 365)
    expect(page.locator("#region-card")).to_be_visible()
    expect(page.locator("#rg-table")).to_contain_text("95% 구간")
    expect(page.locator("#rg-year")).to_contain_text("인구 10만 명당 화재")
    page.click("[data-basis=now]")
    expect(page.locator("#map-legend")).to_contain_text("건축물 화재 가운데")
    page.click("#rg-zoom")
    page.wait_for_timeout(700)
    assert page.locator("[data-level=sido].active").count() == 0
    page.fill("#search-input", "조치원읍")
    page.press("#search-input", "Enter")
    page.locator(".sr-item").first.click()
    expect(page.locator("#rg-name")).to_have_text("세종특별자치시 조치원읍")
    expect(page.locator("#rg-sub")).to_contain_text("2020–2023년 건축물 화재")
    expect(page.locator("#rg-note")).to_contain_text("시군구 값에 가깝게 당긴 값")
    expect(page.locator("#rg-year")).to_contain_text("시군구")
    shot(page, "8_읍면동 카드")
    page.fill("#search-input", "공장")
    page.click("#btn-search")
    page.locator(".sr-item", has_text="시연 공장").first.click()
    expect(page.locator("#ic-name")).to_contain_text("시연 공장")
    expect(page.locator("#ic-rules .pcy-rule-card").first).to_contain_text("만 맞으면")
    page.select_option("#scope", "major")
    ready(page)
    expect(page.locator("#ic-cases .peers")).to_contain_text("발화요인은")
    page.route("**/api/ai/checklist", lambda r: r.fulfill(json={"summary": "시험", "source": "basic", "reason": "시험", "items": [{"priority": "중요", "title": "점검", "detail": "확인하세요.", "source": x} for x in ("B", "R1", "C1", "S")]}))
    page.click("#btn-ai")
    expect(page.locator("#ic-ai .ai-check-item")).to_have_count(4)
    for link in page.locator("#ic-ai .ai-check-item a").all():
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
    page = browser.new_page(viewport={"width": 390, "height": 844})
    page.on("pageerror", lambda e: errors.append(f"좁은 화면: {e}"))
    page.goto(url)
    expect(page.locator("#status-text")).to_contain_text("가상 건물")
    page.mouse.click(195, 422)
    expect(page.locator("#info-card")).to_be_visible()
    ready(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "가로로 넘침"
    assert page.locator("#info-card").evaluate("e => e.scrollWidth <= e.clientWidth"), "카드가 가로로 넘침"
    shot(page, "11_휴대전화")
    page.click("#info-card [data-close]")
    expect(page.locator("#map-legend")).to_be_hidden()
    page.click("#btn-legend")
    expect(page.locator("#map-legend")).to_be_visible()
    page.click("#btn-legend")
    page.route("**/score_model.json", lambda r: r.fulfill(json={}))
    page.route("**/regions.json", lambda r: r.abort())
    page.reload()
    expect(page.locator("#warning")).to_contain_text("점수 자료를 읽지 못했습니다")
    page.mouse.click(195, 422)
    expect(page.locator("#ic-score")).to_have_text("—")
    expect(page.locator("#ic-summary")).to_contain_text("계산하지 않았습니다")
    page.unroute("**/regions.json")
    page.route("**/regions.json", lambda r: r.fulfill(json={}))  # 비어 있는 통계 파일
    page.reload()
    page.click("[data-level=sido]")
    expect(page.locator("#status-text")).to_contain_text("구역 통계를 읽지 못해")
    expect(page.locator("#btn-csv")).to_be_disabled()
    page.click("[data-level=building]")
    expect(page.locator("#status-text")).to_contain_text("가상 건물")
    page.close()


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
    expect(page.locator("#weather-text")).to_contain_text("심야·겨울")
    page.fill("#search-input", "시험역")
    page.press("#search-input", "Enter")
    page.locator(".sr-item", has_text="시험역").click()
    expect(page.locator("#status-text")).to_contain_text("4동")
    page.wait_for_timeout(600)
    page.mouse.click(640, 420)
    expect(page.locator("#info-card")).to_be_visible()
    ready(page)
    expect(page.locator("#ic-list")).to_contain_text("대장 연결")
    shot(page, "12_키가 있을 때")

    def drag(dx, dy):
        page.mouse.move(500, 600)
        page.mouse.down()
        page.mouse.move(500 + dx, 600 + dy, steps=5)
        page.mouse.up()
        page.wait_for_timeout(700)

    drag(-40, -30)  # 조금 옮겨 그 건물이 화면에 남아 있으면 카드도 그대로다
    expect(page.locator("#info-card")).to_be_visible()
    expect(page.locator("#ic-cases .lsh-case-card").first).to_be_visible()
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
