"""Optional end-to-end regression. Uses an isolated local server, never calls paid APIs."""
from pathlib import Path
from functools import partial
import sys
import os
import threading
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import server
from scripts.demo import demo_data

shots = os.environ.get("SHOT_DIR")


def shot(page, name):
    if shots:
        page.screenshot(path=str(Path(shots) / (name + ".png")))


def run(url):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_PATH"), args=["--disable-gpu"])
        errors = []
        page = browser.new_page(viewport={"width":1440,"height":900})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        expect(page.locator("#status-text")).to_contain_text("가상 건물")
        page.mouse.click(720,450)
        expect(page.locator("#ic-name")).to_have_text("시연 역사")
        expect(page.locator("#ic-lsh-box")).to_contain_text("전국 유사 사례",timeout=60000)
        before = page.inner_text("#ic-score")
        shot(page, "base")
        page.click("#btn-toggle-env")
        page.locator(".preset-btn").last.click()
        expect(page.locator("#ic-lsh-box")).to_contain_text("전국 유사 사례")
        after = page.inner_text("#ic-score")
        assert int(after)>int(before)
        print("가상 역사 평시",before,"건조·강풍",after)
        expect(page.locator("#ic-summary")).to_contain_text("5.00배")
        page.click("#btn-toggle-score-detail")
        shot(page, "simulation")
        page.click("#btn-toggle-risk-mode")
        expect(page.locator("#ic-casualty-section")).to_be_visible()
        expect(page.locator("#ic-lsh-box")).to_contain_text("전국 유사 사례")
        shot(page, "casualty")
        page.click("#compare-station")
        expect(page.locator("#exact")).to_be_checked()
        expect(page.locator("#ic-lsh-box")).to_contain_text("전국 유사 사례 · 전수")
        expect(page.locator("#compare-station")).to_have_count(0)
        page.uncheck("#exact")
        page.click("#btn-toggle-env")
        page.fill("#search-input","공동주택")
        page.press("#search-input","Enter")
        page.locator("button.sr-item").first.click()
        expect(page.locator("#ic-name")).to_contain_text("공동주택")
        page.select_option("#scope","quick")
        page.check("#exact")
        expect(page.locator("#ic-lsh-box")).to_contain_text("전국 유사 사례 · 전수")
        expect(page.locator(".lsh-case-card").first).to_contain_text("인명피해 없음")
        page.locator("#ic-lsh-box").evaluate("el=>el.scrollIntoView({block:'center'})")
        shot(page, "quick")
        if shots:
            page.pdf(path=str(Path(shots)/"card.pdf"),format="A4",print_background=True)
        page.click("#btn-close-info")
        expect(page.locator("#info-card")).to_be_hidden()
        with page.expect_popup() as opened:
            page.click("#btn-open-pcy-modal")
        report=opened.value
        report.on("pageerror",lambda e: errors.append(str(e)))
        expect(report.locator("#count")).to_contain_text("125개")
        shot(report,"report")
        report.select_option("#target","cas")
        report.fill("#query","심야 공동주택")
        expect(report.locator("#count")).to_contain_text("1개")
        expect(report.locator("#rules")).to_contain_text("2.08")
        report.select_option("#target","prop")
        report.select_option("#passed","no")
        expect(report.locator("#rules")).to_contain_text("0.58")
        with report.expect_download() as out:
            report.click("#save")
        assert "0.58" in Path(out.value.path()).read_text(encoding="utf-8-sig")
        report.close()
        page.set_viewport_size({"width":390,"height":844})
        page.reload()
        expect(page.locator("#status-text")).to_contain_text("가상 건물")
        page.mouse.click(195,422)
        expect(page.locator("#ic-name")).to_have_text("시연 역사")
        expect(page.locator("#info-card")).to_be_visible()
        assert page.locator("#info-card").evaluate("e=>e.scrollWidth<=e.clientWidth")
        shot(page,"mobile")
        page.set_viewport_size({"width":1440,"height":900})
        page.route("**/casualty_tree.json",lambda r:r.fulfill(json={}))
        page.route("**/jochiwon_pcy_bonferroni_rules.json",lambda r:r.fulfill(json={}))
        page.reload()
        expect(page.locator("#warning")).to_contain_text("트리 사용 불가")
        page.mouse.click(720,450)
        expect(page.locator("#ic-score")).to_have_text("—")
        page.click("#btn-toggle-risk-mode")
        expect(page.locator("#ic-score")).to_have_text("—")
        page.close()
        # Browser-side test of live shape/units. No authentic key or real upstream requests.
        page=browser.new_page(viewport={"width":1280,"height":850})
        page.on("pageerror",lambda e:errors.append(str(e)))
        page.route("**/api/vworld/status",lambda r:r.fulfill(json=dict(configured=True,hub=False,solar=False)))
        page.route("**/api/vworld/wmts/**",lambda r:r.fulfill(content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg"/>'))
        page.route("**/api/weather?*",lambda r:r.fulfill(json=dict(temperature_c=-2.3,wind_ms=7.2,humidity=36,
            observed_at="2026-12-25T10:00",time_item="시간대:주간(06-18)",season_item="계절:겨울")))
        page.route("**/api/vworld/search?*",lambda r:r.fulfill(json={"items":[dict(title="새 지역",address="다른 주소",lat=36.6,lon=127.3)]}))
        view=demo_data()
        view["meta"]={"ledger_matched":0}
        page.route("**/api/vworld/buildings?*",lambda r:r.fulfill(json=view))
        page.goto(url)
        expect(page.locator("#weather-text")).to_contain_text("-2.3°C")
        expect(page.locator("#weather-text")).to_contain_text("7.2 m/s")
        page.fill("#search-input","다른 주소")
        page.click("#btn-search")
        page.locator(".sr-item").first.click()
        expect(page.locator("#status-text")).to_contain_text("35동")
        page.wait_for_timeout(550)
        page.mouse.click(640,425)
        expect(page.locator("#info-card")).to_be_visible()
        page.route("**/api/vworld/buildings?*",lambda r:r.fulfill(status=502,json={"error":"불러오기 실패"}))
        page.route("**/api/vworld/search?*",lambda r:r.fulfill(json={"items":[dict(title="조회 실패 시험",lat=35.1,lon=129)]}))
        page.fill("#search-input","오류")
        page.click("#btn-search")
        page.locator(".sr-item").first.click()
        expect(page.locator("#info-card")).to_be_hidden()
        expect(page.locator("#status-text")).to_have_text("불러오기 실패")
        assert not errors,errors
        print("Desktop, mobile, print controls, model loss, CSV, weather and failed navigation passed.")
        browser.close()


if __name__=="__main__":
    handler=partial(server.JochiwonRequestHandler,directory=str(ROOT))
    with patch.object(server.vworld_service,"read_external_env",return_value=({},None)), patch.dict(os.environ,{"VWORLD_API_KEY":"","UPSTAGE_API_KEY":"","BLDG_HUB_API_KEY":""}), server.ThreadingHTTPServer(("127.0.0.1",0),handler) as http:
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            run(f"http://127.0.0.1:{http.server_port}/")
        finally:
            http.shutdown()
