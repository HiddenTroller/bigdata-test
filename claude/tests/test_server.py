import http.client
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import check_live
import server
from scripts import config, dataset
from tests import fake_upstream as fake


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web = server.make_server("127.0.0.1", 0)
        cls.port = cls.web.server_address[1]
        threading.Thread(target=cls.web.serve_forever, daemon=True).start()
        cls.quiet = mock.patch.object(server.FireRiskRequestHandler, "log_message", lambda *a: None)
        cls.quiet.start()

    @classmethod
    def tearDownClass(cls):
        cls.quiet.stop()
        cls.web.shutdown()
        cls.web.server_close()

    def ask(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        raw = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        c.request(method, path, raw, headers or ({"Content-Type": "application/json"} if raw else {}))
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def test_every_public_file_exists(self):
        """공개하는 파일이 모두 열린다"""
        for path in ("/", *server.PUBLIC_FILES):
            self.assertEqual(self.ask("GET", path)[0].status, 200, path)

    def test_pages_only_ask_for_public_files(self):
        """화면이 부르는 파일이 모두 공개 목록에 있다"""
        root = server.ROOT_DIR
        for page in ("index_lsh.html", "report_lsh.html"):
            for path in re.findall(r'(?:src|href)="(static/[^"]+)"', (root / page).read_text(encoding="utf-8")):
                self.assertIn("/" + path, server.PUBLIC_FILES)
        names = re.search(r"const files = \[(.+?)\]", (root / "static" / "report.js").read_text(encoding="utf-8")).group(1)
        for name in re.findall(r'"(\w+)"', names):
            self.assertIn(f"/data/{name}.json", server.PUBLIC_FILES)

    def test_private_files_are_hidden(self):
        """.env, 소스, 원자료, 캐시는 열리지 않는다"""
        for path in ("/.env", "/.env.example", "/server.py", "/scripts/config.py", "/data/", f"/data/{dataset.NAME}", f"/data/{dataset.DETAIL}", "/static/../server.py", "/%2e%2e/server.py", "/static/", "/data/bldg_hub_cache/x.json"):
            self.assertEqual(self.ask("GET", urllib.parse.quote(path, safe="/%."))[0].status, 404, path)

    def test_other_sites_cannot_use_it(self):
        """다른 사이트에서 이 서버를 쓸 수 없다"""
        self.assertEqual(self.ask("GET", "/", headers={"Host": "evil.example"})[0].status, 403)
        self.assertEqual(self.ask("POST", "/api/ai/checklist", b"{}", {"Content-Type": "text/plain"})[0].status, 415)
        r, _ = self.ask("GET", "/")
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        for method in ("OPTIONS", "HEAD"):
            self.assertEqual(self.ask(method, "/")[0].status, 405)

    def test_missing_key_is_not_an_empty_result(self):
        """키가 없을 때 빈 결과가 아니라 오류로 답한다"""
        with mock.patch.object(config, "api_key", lambda name: ""):
            for path in ("/api/vworld/search?q=a", "/api/vworld/buildings?bbox=127,37,127.01,37.01"):
                r, data = self.ask("GET", path)
                self.assertEqual((r.status, json.loads(data)["code"]), (503, "missing_key"), path)
            self.assertEqual(json.loads(self.ask("GET", "/api/status")[1])["keys"], {"vworld": False, "building_hub": False, "solar": False})
            self.assertEqual(len(json.loads(self.ask("GET", "/api/demo")[1])["buildings"]["features"]), 35)

    def test_bad_requests(self):
        """범위를 벗어난 값과 깨진 요청에 400으로 답한다"""
        for path in ("/api/weather", "/api/weather?lat=nan&lon=1", "/api/weather?lat=91&lon=1", "/api/vworld/buildings?bbox=1,2,3", "/api/vworld/buildings?bbox=2,2,1,1", "/api/vworld/search?q="):
            self.assertEqual(self.ask("GET", path)[0].status, 400, path)
        ok = {"static_basket": ["장소대:주거"], "env_items": []}
        for change in ({"top_k": 0}, {"top_k": 100000}, {"top_k": "3"}, {"top_k": True}, {"static_basket": []}, {"static_basket": "주거"}, {"env_items": [1]}, {"target": "x"}, {"scope": "x"}):
            self.assertEqual(self.ask("POST", "/api/fires/similar", {**ok, **change})[0].status, 400, change)
        for body in (b"[]", b"{", b"\xff"):
            self.assertEqual(self.ask("POST", "/api/fires/similar", body, {"Content-Type": "application/json"})[0].status, 400)
        self.assertEqual(self.ask("POST", "/api/ai/checklist", {"target": "prop"})[0].status, 400)
        for score in (b"1e999", b"NaN"):
            body = b'{"target": "prop", "building": {"static_basket": ["x"]}, "result": {"score": %s}}' % score
            self.assertEqual(self.ask("POST", "/api/ai/checklist", body, {"Content-Type": "application/json"})[0].status, 400)
        self.assertEqual(self.ask("GET", "/api/vworld/wmts/Base/1/2/..%2f3")[0].status, 404)

    def test_live_answers_have_what_the_page_reads(self):
        """화면이 읽는 칸이 서버의 답에 모두 있다"""
        page = (server.ROOT_DIR / "static" / "app_lsh.js").read_text(encoding="utf-8")
        with fake.installed():
            weather = json.loads(self.ask("GET", "/api/weather?lat=37&lon=127")[1])
            view = json.loads(self.ask("GET", f"/api/vworld/buildings?bbox={fake.LON - .002},{fake.LAT - .002},{fake.LON + .002},{fake.LAT + .002}")[1])
        for name in ("temperature_c", "humidity", "wind_ms", "time_item", "season_item", "observed_at"):
            self.assertIn(name, weather)
            self.assertIn(f".{name}", page)
        building = view["buildings"]["features"][0]["properties"]
        for name in set(re.findall(r"\bp\.([a-z_0-9]+)\b", page)) - {"level", "sgg", "short", "label", "box", "index", "demo", "edited", "before", "given"}:
            self.assertIn(name, building)

    def test_filled_in_attributes(self):
        """직접 넣은 값으로 다시 계산한다. 목록에 없는 값이나 범위를 벗어난 값은 400이다"""
        with fake.installed():
            view = json.loads(self.ask("GET", f"/api/vworld/buildings?bbox={fake.LON - .002},{fake.LAT - .002},{fake.LON + .002},{fake.LAT + .002}")[1])
        p = next(f["properties"] for f in view["buildings"]["features"] if f["properties"]["name"] == "시험역")
        known = {k: p[k] for k in ("static_basket", "use_class", "use_name", "sido", "floors", "total_area_m2", "built_year")}
        choices = json.loads(self.ask("GET", "/api/status")[1])["choices"]
        for roof in choices["roof"]:
            r, data = self.ask("POST", "/api/attributes", {**known, "given": {"roof": roof}})
            self.assertEqual((r.status, json.loads(data)["filled"]), (200, ["지붕"]))
            self.assertIn(f"구조(지붕):{roof}", json.loads(data)["static_basket"])
        for bad in ({"roof": "초가지붕"}, {"usage": "x"}, {"floors": 0}, {"floors": "3"}, {"floors": True}, {"total_area_m2": -1}, {"total_area_m2": 1e12}, []):
            self.assertEqual(self.ask("POST", "/api/attributes", {**known, "given": bad})[0].status, 400, bad)
        for change in ({"use_class": 7}, {"use_class": True}, {"use_name": 3}, {"sido": 3}, {"static_basket": "x"}, {"floors": -1}):
            self.assertEqual(self.ask("POST", "/api/attributes", {**known, "given": {"roof": choices["roof"][0]}, **change})[0].status, 400, change)

    def test_missing_keys_are_not_called_fine(self):
        """키가 없어 보지 못한 서비스를 정상이라고 적지 않는다"""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check_live, "OUT", Path(tmp) / "live_check.txt"), mock.patch.object(config, "api_key", lambda name: ""), \
                mock.patch.object(check_live.vworld_service, "fetch_live_weather", return_value={"temperature_c": 1.0}), mock.patch.object(check_live, "lines", []), mock.patch.object(sys, "argv", ["check_live.py", "--solar", "3"]), mock.patch("builtins.print"):
            check_live.main()
            saved = check_live.OUT.read_text(encoding="utf-8")
        self.assertEqual(saved.count("[점검 못 함]"), 4)  # 브이월드, 건축HUB, Solar와 마지막 안내
        self.assertIn("점검하지 못한 것이 3가지", saved)

    def test_partly_missing_data_is_not_called_fine(self):
        """대장을 받지 못한 동이 있으면 키 점검을 '모두 정상'으로 끝내지 않는다"""
        place = ("시험", "시험역", fake.LAT, fake.LON, "운수시설")
        with tempfile.TemporaryDirectory() as tmp, fake.installed(), mock.patch.object(check_live, "OUT", Path(tmp) / "live_check.txt"), mock.patch.object(check_live, "PLACES", (place,)), \
                mock.patch.object(check_live.vworld_service.bldg_hub_service, "get_dong", side_effect=RuntimeError("연결 실패")), mock.patch.object(check_live, "lines", []), mock.patch.object(sys, "argv", ["check_live.py"]), mock.patch("builtins.print"):
            check_live.main()
            saved = check_live.OUT.read_text(encoding="utf-8")
        self.assertRegex(saved, r"\[일부 실패\] 시험역: 건축물대장을 1개 동 가운데 1개 동에서 받지 못했습니다")
        self.assertIn("받지 못한 곳이 1군데", saved)
        self.assertNotIn("모두 정상", saved)

    def test_page_ids_exist(self):
        """화면 코드가 찾는 요소가 HTML에 모두 있다"""
        html = (server.ROOT_DIR / "index_lsh.html").read_text(encoding="utf-8")
        page = (server.ROOT_DIR / "static" / "app_lsh.js").read_text(encoding="utf-8")
        for name in re.findall(r'(?:\$|text|show)\("([\w-]+)"', page):
            self.assertIn(f'id="{name}"', html + page)  # 화면 코드가 직접 만드는 요소도 있다

    def test_busy_port_moves_to_the_next_one(self):
        """포트를 다른 프로그램이 쓰고 있으면 다음 포트로 연다"""
        other = server.make_server("127.0.0.1", self.port)
        self.addCleanup(other.server_close)
        self.assertNotEqual(other.server_address[1], self.port)
        with mock.patch.object(server, "FireRiskServer", side_effect=OSError):
            with self.assertRaisesRegex(OSError, "다른 프로그램"):
                server.make_server("127.0.0.1", self.port)


if __name__ == "__main__":
    unittest.main()
