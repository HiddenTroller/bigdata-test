import json
import os
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch, MagicMock
import server
from scripts import vworld_service as vw, bldg_hub_service as hub
from scripts.demo import demo_data
from scripts.dataset import dataset, DATA, NAME
from scripts.mine_pcy_bonferroni_rules import fisher_one_sided_greater
from scripts.validate_scores import pcy_points, top_share_hit_rate
from scripts.similar_fire_lsh import get_lsh_index

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((DATA/name).read_text(encoding="utf8"))


class ModelTests(unittest.TestCase):
    def test_dataset(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(FileNotFoundError):
                dataset(root)
            (root/NAME).write_bytes(dataset().read_bytes())
            self.assertEqual(dataset(root).read_bytes(), dataset().read_bytes())
            (root/NAME).write_bytes(b"broken")
            with self.assertRaises(ValueError):
                dataset(root)

    def test_target_separation(self):
        doc = read("jochiwon_pcy_bonferroni_rules.json")
        basket = {"시간대:심야(00-06)", "장소중:공동주택"}
        self.assertEqual(pcy_points(basket,doc["rules"],"lift_prop",23),0)
        self.assertEqual(pcy_points(basket,doc["rules"],"lift_cas",23),24)
        self.assertEqual(doc["metadata"]["bonferroni_alpha"],.05/(2*441))
        self.assertAlmostEqual(fisher_one_sided_greater(2,2,2,4),1/6)

    def test_holdout(self):
        rep = read("validation_report.json")
        doc = read("jochiwon_pcy_bonferroni_rules.json")
        meta = doc["metadata"]
        hold = read("holdout.json")
        self.assertLess(max(rep["train_years"]), min(rep["test_years"]))
        self.assertEqual((rep["n_train"],rep["n_test"]),(99472,48865))
        self.assertEqual(meta["n_building"],rep["n_train"]+rep["n_test"])
        self.assertEqual(meta["n_building"],read("casualty_tree.json")["tree"]["n"])
        self.assertNotIn("출동도착", str(hold))
        self.assertNotIn("출동도착", str(doc) + str(read("casualty_tree.json")))
        self.assertEqual(len(hold["train_candidates"]),rep["candidate_count"])
        self.assertEqual(len(read("candidates.json")),meta["m_candidates"])
        self.assertAlmostEqual(top_share_hit_rate([10,10,1],[True,False,True]),.5)
        self.assertLess(rep["targets"]["property"]["methods"]["pcy_plus_weather"]["auc"],
                        rep["targets"]["property"]["methods"]["pcy_target_only"]["auc"])

    def test_no_fake_station_or_address(self):
        with patch.object(vw,"_fetch_json",return_value={"response":{"status":"NOT_FOUND"}}):
            self.assertEqual(vw.fetch_nearby_fire_stations(127.29,36.6,127.31,36.61,"test"),[])
        f=demo_data()["buildings"]["features"][0]
        f["properties"]={"buld_nm":"조치원역","buld_no":123}
        rows, _ = vw.fuse_and_score_vworld_features([f],[],[])
        p=rows[0]["properties"]
        self.assertEqual(p["usage"],"역사·터미널")
        self.assertFalse(p["address_exact"])
        self.assertEqual(p["static_basket"],[])
        for key in ("risk_score","built_year","dist_fire_station_m","nearest_fire_station","score_poi","score_age","score_structure"):
            self.assertIsNone(p[key])
        self.assertEqual(p["spatial_bounds"],[2,32])

    def test_building_join(self):
        f=demo_data()["buildings"]["features"][0]
        f["properties"]={"rd_nm":"시연로","buld_no":1,"buld_nm":"시연건물"}
        g=dict(f,properties=dict(strct_cd=31,grnd_flr=2,usability="17",useapr_day=19900101,totalarea=1300))
        rows,_=vw.fuse_and_score_vworld_features([f],[g],[],fire_pois=[])
        p=rows[0]["properties"]
        self.assertEqual(p["address"],"시연로 1")
        self.assertTrue(p["address_exact"])
        self.assertIn("장소중:공장시설",p["static_basket"])
        self.assertEqual(p["score_structure"],5)
        self.assertEqual(p["total_area_m2"],1300)
        self.assertEqual(p["observed_parts"],4)

    def test_no_guessing_between_duplicate_buildings(self):
        r=hub._simplify_item(dict(sigunguCd="11111",bjdongCd="22222",bun=1,ji=2,bldNm="공동",totArea=10))
        index=hub._build_dong_lookup([r,dict(r,tot_area=500)])
        match=hub.match_building_hub_record({("11111","22222"):index},"1111122222100010002","","","공동","")
        self.assertIsNone(match)

    def test_weather(self):
        vw._WEATHER_CACHE.clear()
        with patch.object(vw,"_fetch_json",return_value={"current":{"temperature_2m":-3,"wind_speed_10m":12,
                          "relative_humidity_2m":20,"time":"2026-12-25T03:15"}}):
            w=vw.fetch_live_weather(36.6,127.3)
            self.assertEqual((w["temperature_c"],w["wind_ms"],w["time_label"],w["season_label"]),(-3,12,"심야","겨울"))
        with patch.object(vw,"_fetch_json",return_value={}):
            with self.assertRaises(KeyError):
                vw.fetch_live_weather(35,129)

    def test_keys(self):
        with patch.dict(os.environ,{},clear=True), patch.object(vw,"read_external_env",return_value=({"DATA_GO_KR_API_KEY":"test"},None)):
            self.assertEqual(hub.load_bldg_hub_key(),"test")
        self.assertFalse(vw.configured_key("your_vworld_api_key_here"))

    def test_search_fault(self):
        with patch.object(vw,"load_vworld_config",return_value=("test","")), patch.object(vw,"_fetch_json",return_value={"response":{"status":"ERROR"}}):
            with self.assertRaises(RuntimeError):
                vw.search_vworld_places("도시")
            self.assertIsNone(vw.fetch_fire_prone_pois(127,36,127.01,36.01,"test"))

    def test_cases(self):
        idx=get_lsh_index()
        empty=idx.query([],[])
        self.assertTrue(empty["lsh_stats"]["used_fallback"])
        self.assertEqual(empty["lsh_stats"]["candidate_reduction_pct"],0)
        data=idx.query(["장소중:공동주택"],["계절:겨울"],usage="공동주택",scope="quick",exact=True)
        self.assertEqual(data["lsh_stats"]["total_indexed_fires"],148337)
        self.assertEqual(len(data["lsh_similar_cases"]),3)
        for item in data["lsh_similar_cases"]:
            self.assertLess(item["property_krw_thousand"],1000)
            self.assertFalse(item["has_casualty"])
            self.assertTrue(0<item["minutes"]<=10)
        for q in read("lsh_benchmark.json")["queries"]:
            if q["fallback"]:
                self.assertEqual(q["reduction"],0)

    def test_lsh_replay(self):
        idx = get_lsh_index()
        bench = read("lsh_benchmark.json")
        recalls = []
        for i, row in enumerate(bench["queries"], 1):
            with self.subTest(query=i):
                for exact, key in [(False, "approx"), (True, "exact")]:
                    result = idx.query(**row["query"], exact=exact)
                    ids = sorted(c["case_id"] for c in result["lsh_similar_cases"])
                    self.assertEqual(ids, row[key])
                    if not exact:
                        self.assertEqual(result["lsh_stats"]["used_fallback"], row["fallback"])
                gold = set(row["exact"])
                if gold:
                    recalls.append(len(gold.intersection(row["approx"])) / len(gold))
        self.assertAlmostEqual(sum(recalls) / len(recalls), bench["recall"], places=4)

    def test_solar_evidence(self):
        rule=next(r for r in read("candidates.json") if set(r["items"])=={"시간대:심야(00-06)","장소중:공동주택"})
        payload=dict(target="prop",score=50,building=dict(usage="역사·터미널",address="가상주소",name="가상건물"),matched_rules=[rule])
        ctx=server.checklist_context(payload)
        self.assertNotIn("가상주소",str(ctx))
        self.assertNotIn("R1",ctx["evidence"])
        fake=MagicMock()
        with patch.object(server,"load_upstage_config",return_value=("test","")),patch.object(server.urllib.request,"urlopen",return_value=fake):
            for usage in ("역사·터미널","교육연구시설"):
                content=json.dumps(dict(summary=usage+" 재산피해",items=[dict(title="검토",detail="확인",source="B")]*4))
                fake.__enter__.return_value.read.return_value=json.dumps(dict(choices=[dict(message=dict(content=content))])).encode()
                if usage=="역사·터미널":
                    self.assertEqual(len(server.generate_solar_checklist(payload)["items"]),4)
                else:
                    with self.assertRaises(RuntimeError):
                        server.generate_solar_checklist(payload)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=server.ThreadingHTTPServer(("127.0.0.1",0),partial(server.JochiwonRequestHandler,directory=str(ROOT)))
        Thread(target=cls.server.serve_forever,daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self,method,path,expected,body=None,headers=None):
        conn=HTTPConnection("127.0.0.1",self.server.server_port,timeout=10)
        try:
            conn.request(method,path,body=body,headers=headers or {})
            res=conn.getresponse()
            self.assertEqual(res.status,expected,path)
            self.assertIsNone(res.getheader("Access-Control-Allow-Origin"))
            self.assertEqual(res.getheader("X-Content-Type-Options"),"nosniff")
            return res.read()
        finally:
            conn.close()

    def test_maps(self):
        for path in ("/","/report_lsh.html","/static/app_lsh.js","/static/leaflet/leaflet.min.js"):
            self.call("GET",path,200)
        self.assertEqual(len(json.loads(self.call("GET","/api/demo",200))["buildings"]["features"]),35)
        with patch.object(vw,"load_vworld_config",return_value=("","")),patch.object(server,"load_upstage_config",return_value=("","")):
            self.call("GET","/api/vworld/search?q=x",503)
            self.call("GET","/api/vworld/buildings?bbox=127,36,127.01,36.01",503)
            self.call("POST","/api/ai/checklist",503,"{}",{"Content-Type":"application/json"})
        self.call("POST","/api/fires/similar",400,'{"scope":"bad"}',{"Content-Type":"application/json"})

    def test_static_boundary(self):
        for path in ("/.env","/server.py","/data/validation-secret.csv.gz","/data/","/scripts/dataset.py"):
            self.call("GET",path,404)
        self.call("GET","/",403,headers={"Host":"wrong.invalid"})
        self.call("POST","/api/ai/checklist",415,"{}",{"Content-Type":"text/plain"})
        self.call("HEAD","/",405)
        self.call("OPTIONS","/",405)
