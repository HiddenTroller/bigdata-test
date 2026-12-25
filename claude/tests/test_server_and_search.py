import http.client
import json
import threading
import unittest
import urllib.parse
from unittest import mock

import server
from scripts import config, fire_data, similar_fire_lsh, solar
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
        for path in server.PUBLIC_FILES:
            self.assertEqual(self.ask("GET", path)[0].status, 200, path)
        self.assertEqual(self.ask("GET", "/")[0].status, 200)

    def test_private_files_are_hidden(self):
        for path in ("/.env", "/.env.example", "/server.py", "/scripts/config.py", "/data/", f"/data/{fire_data.FIRE_CSV_NAME}", "/static/../server.py", "/%2e%2e/server.py", "/static/"):
            self.assertEqual(self.ask("GET", urllib.parse.quote(path, safe="/%."))[0].status, 404, path)

    def test_other_sites_cannot_use_it(self):
        self.assertEqual(self.ask("GET", "/", headers={"Host": "evil.example"})[0].status, 403)
        self.assertEqual(self.ask("POST", "/api/ai/checklist", b"{}", {"Content-Type": "text/plain"})[0].status, 415)
        r, _ = self.ask("GET", "/")
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        for method in ("OPTIONS", "HEAD"):
            self.assertEqual(self.ask(method, "/")[0].status, 405)

    def test_missing_key_is_not_an_empty_result(self):
        with mock.patch.object(config, "api_key", lambda name: ""):
            for path in ("/api/vworld/search?q=a", "/api/vworld/buildings?bbox=127,37,127.01,37.01"):
                r, data = self.ask("GET", path)
                self.assertEqual((r.status, json.loads(data)["code"]), (503, "missing_key"), path)
            r, data = self.ask("POST", "/api/ai/checklist", {})
            self.assertEqual((r.status, json.loads(data)["code"]), (503, "missing_key"))

    def test_bad_requests(self):
        for path in ("/api/weather", "/api/weather?lat=nan&lon=1", "/api/weather?lat=91&lon=1", "/api/vworld/buildings?bbox=1,2,3", "/api/vworld/buildings?bbox=2,2,1,1", "/api/vworld/search?q="):
            self.assertEqual(self.ask("GET", path)[0].status, 400, path)
        ok = {"static_basket": ["장소대:주거"], "env_items": []}
        for change in ({"top_k": 0}, {"top_k": 100000}, {"top_k": "3"}, {"top_k": True}, {"static_basket": []}, {"static_basket": "주거"}, {"env_items": [1]}):
            self.assertEqual(self.ask("POST", "/api/fires/similar", {**ok, **change})[0].status, 400, change)
        for body in (b"[]", b"{", b"\xff"):
            self.assertEqual(self.ask("POST", "/api/fires/similar", body, {"Content-Type": "application/json"})[0].status, 400)
        self.assertEqual(self.ask("GET", "/api/vworld/wmts/Base/1/2/..%2f3")[0].status, 404)

    def test_live_weather_names_match_the_page(self):
        with fake.installed():
            data = json.loads(self.ask("GET", "/api/weather?lat=37&lon=127")[1])
        page = (server.ROOT_DIR / "static" / "app_lsh.js").read_text(encoding="utf-8")
        for name in ("temperature_c", "humidity", "wind_ms", "time_item", "season_item"):
            self.assertIn(name, data)
            self.assertIn(f".{name}", page)

    def test_page_ids_exist(self):
        import re

        html = (server.ROOT_DIR / "index_lsh.html").read_text(encoding="utf-8")
        page = (server.ROOT_DIR / "static" / "app_lsh.js").read_text(encoding="utf-8")
        for name in re.findall(r'\$\("([\w-]+)"\)', page):
            self.assertIn(f'id="{name}"', html)


class Checklist(unittest.TestCase):
    def test_unknown_values_are_marked(self):
        text = solar.checklist_prompt({"building": {"name": "시험", "roof": None}, "matched_rules": "잘못된 값"})
        self.assertIn("지붕: 미확인", text)
        self.assertNotIn("None", text)
        causes = [{"cause": "전기적 요인", "share": 0.44}]
        self.assertIn("화재 1,086건 전체의 발화요인: 전기적 요인 44%", solar.checklist_prompt({"alike": {"n": 1086, "causes": causes}}))
        self.assertNotIn("전체의 발화요인", solar.checklist_prompt({"alike": {"n": 6, "causes": causes}}))  # 몇 건으로 비율을 말하지 않는다

    def test_reply_is_cleaned(self):
        reply = '```json\n{"summary": "요약", "items": [{"priority": "최우선", "title": "점검", "detail": "하기"}, "x"]}\n```'
        with mock.patch.object(solar, "chat", lambda *a, **k: (reply, "solar-test")):
            data = solar.generate_checklist({})
        self.assertEqual(data["items"], [{"priority": "중요", "title": "점검", "detail": "하기"}])
        with mock.patch.object(solar, "chat", lambda *a, **k: ("형식 없음", "solar-test")):
            self.assertRaises(solar.SolarError, solar.generate_checklist, {})


class Similar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = similar_fire_lsh.get_lsh_index()

    def query(self, **kw):
        base = {"static_basket": ["장소대:운수자동차시설", "장소중:운수시설", "구조(기둥벽):철골조"], "env_items": ["시간대:심야(00-06)"], "address": "세종특별자치시 조치원읍 으뜸길 2"}
        return self.index.query(**{**base, **kw})

    def test_same_use_only(self):
        for casualty in (False, True):
            r = self.query(prefer_casualty=casualty)
            self.assertEqual(r["purpose_label"], "운수시설")
            for c in r["similar_cases"] + r["regional"]["cases"]:
                self.assertRegex(c["place"], "역사,터미널|항공시설|항만시설")

    def test_cases_match_the_target(self):
        place = ["장소대:주거", "장소중:단독주택"]
        for c in self.query(static_basket=place, prefer_casualty=True)["similar_cases"]:
            self.assertTrue(c["has_casualty"])
        wanted = self.query(static_basket=place, top_k=10)
        self.assertEqual(len(wanted["similar_cases"]), 10)
        self.assertEqual([c["jaccard"] for c in wanted["similar_cases"]], sorted((c["jaccard"] for c in wanted["similar_cases"]), reverse=True))

    def test_causes_come_from_every_similar_fire(self):
        factory = ["장소대:산업시설", "장소중:공장시설", "구조(기둥벽):철골조", "건물규모:저층(1~2)"]
        a = self.query(static_basket=factory)["alike"]
        self.assertGreaterEqual(a["n"], similar_fire_lsh.MIN_ALIKE)
        self.assertLessEqual(sum(c["count"] for c in a["causes"]), a["n"])
        self.assertAlmostEqual(a["causes"][0]["share"], a["causes"][0]["count"] / a["n"], places=3)
        self.assertEqual([c["count"] for c in a["causes"]], sorted((c["count"] for c in a["causes"]), reverse=True))

    def test_full_scan_is_reported(self):
        s = self.query()["lsh_stats"]
        self.assertEqual(s["skipped_pct"] == 0, s["full_scan"])

    def test_no_case_is_shown_twice(self):
        r = self.query(static_basket=["장소대:주거", "장소중:공동주택"], address="세종특별자치시 조치원읍")
        shown = [(c["date"], c["center"], c["structure"]) for c in r["regional"]["cases"] + r["similar_cases"]]
        self.assertEqual(len(shown), len(set(shown)))


if __name__ == "__main__":
    unittest.main()
