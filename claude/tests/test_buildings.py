"""건축물대장에서 센 건물 수와, 화재를 건물·읍면동에 이은 결과를 확인한다."""

import contextlib
import csv
import gzip
import io
import json
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from scripts import building_codes, find_unit, fire_data, get_emd_fires, get_register, link_buildings, register


def read_csv(name):
    path = register.STOCK_DIR / name
    with gzip.open(path, "rt", encoding="utf-8", newline="") if name.endswith(".gz") else open(path, encoding="utf-8", newline="") as f:
        return list(csv.reader(f))


class Stock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.links = fire_data.load_json(register.LINKS_NAME)
        cls.fires = {f["id"]: f for f in fire_data.load_building_fires()[1]}

    def test_every_building_is_counted_once(self):
        """조건별 건물 수와 읍면동별 건물 수가 대장의 건물 수와 같다"""
        want = self.links["register"]["total"] - self.links["register"]["no_place"]
        self.assertEqual(sum(sum(r.n) for r in register.load_rows()), want)
        head, *units = read_csv(register.UNITS_NAME)
        self.assertEqual(sum(int(r[2]) for r in units), want)
        for r in units:
            self.assertEqual(sum(map(int, r[5:11])), int(r[2]))  # 다섯 용도와 '용도 모름'
            self.assertLessEqual(int(r[4]), int(r[3]))
        self.assertLess(self.links["register"]["no_place"], 2_000)
        self.assertEqual(head[2], "건물")

    def test_no_address_is_kept(self):
        """저장소의 건물 자료에 주소·지번·건물 이름이 없다"""
        self.assertEqual(read_csv(register.BUILDINGS_NAME)[0], ["시도", "용도", "세부", "골조", "벽", "지붕", "층수", "연면적", "도착", *register.COLUMNS])
        self.assertEqual(read_csv(register.FIRES_NAME)[0], ["조사서번호", "구역", "후보", "건물"])
        self.assertEqual({len(r) for r in read_csv(register.FIRES_NAME)}, {4})
        self.assertFalse(set(get_register.HEADER) & {"주소", "지번", "건물명", "도로명"})

    def test_linked_buildings_have_the_recorded_size(self):
        """화재에 이어진 건물의 시도·층수·연면적 구간이 화재 기록과 같고, 불이 나기 전에 지은 건물이다"""
        rows, found = register.load_rows(), register.load_fire_links()
        self.assertTrue(set(found) <= set(self.fires))
        edge = 0
        for name, places in list(found.items())[::7]:
            f = self.fires[name]
            for i, col, n in places:
                self.assertGreaterEqual(rows[i].n[col], 1)
                self.assertGreater(n, 0)
                self.assertEqual(rows[i].cell[1], register.floor_class(f["floors"]))
                edge += rows[i].cell[2] != register.area_class(f["area"])  # 99.6㎡가 100㎡로 적힌 것처럼 경계에 걸린 건물
                if col > 7:  # 2020년부터는 해마다 적혀 있다
                    self.assertLessEqual(int(register.COLUMNS[col]), f["year"])
        self.assertLess(edge / sum(map(len, list(found.values())[::7])), 0.02)

    def test_links_are_not_chance(self):
        """진짜 동네에서 같은 건물을 찾은 비율이 엉뚱한 동네보다 훨씬 높고, 다른 방법으로 이은 결과와도 맞는다"""
        found = self.links["found"]
        self.assertGreater(found["here"], 1.5 * found["elsewhere"])
        self.assertGreater(found["exact"], 5 * found["exact_elsewhere"])

    def test_towns_of_recent_fires(self):
        """읍면동이 공개되지 않은 화재의 구역을 구한 확률이, 답을 아는 해에서 실제로 맞은 비율과 같고 구역마다의 건수도 맞는다"""
        inferred = self.links["inferred"]
        self.assertFalse(set(inferred["learned_on"]) & set(inferred["tried_on"]))
        self.assertGreater(inferred["right"], 0.8)
        self.assertLess(inferred["center_only"], inferred["no_homes"])
        self.assertLess(inferred["no_homes"], inferred["right"])
        for row in inferred["by_confidence"]:
            self.assertAlmostEqual(row["sure"], row["right"], delta=0.06, msg=row["label"])
        self.assertGreater(inferred["counts"]["correlation"], 0.98)
        units = {int(r[0]) for r in read_csv(register.UNITS_NAME)[1:]}
        for f in list(self.fires.values())[::97]:
            whole = sum(n for _, n in f["units"])
            self.assertTrue({u for u, _ in f["units"]} <= units)
            self.assertIn(whole, (0, 1, 20))  # 구역을 하나로 아는 것이거나, 확률을 스무 조각으로 나눈 것이다
            self.assertTrue(whole != 1 or len(f["units"]) == 1)
        known = [f for f in self.fires.values() if f["year"] <= 2023]
        self.assertGreater(sum(len(f["units"]) == 1 for f in known) / len(known), 0.98)

    def test_arrival_classes(self):
        """동네의 소방대 도착 시간이 빠른 순서로 다섯 구간이고, 2020-2023년 화재가 구간마다 비슷하게 든다"""
        edges = self.links["arrival"]["edges"]
        self.assertEqual(edges, sorted(edges))
        for minutes, k in fire_data.read_arrivals().values():
            self.assertTrue(all(minutes >= e - 0.01 for e in edges[:k]) and all(minutes <= e + 0.01 for e in edges[k:]), (minutes, k))
        n = Counter(next((i for i in f["basket"] if i in fire_data.ARRIVAL_ITEMS), None) for f in self.fires.values() if f["year"] <= 2023)
        for item in fire_data.ARRIVAL_ITEMS:
            self.assertAlmostEqual(n[item] / sum(n.values()), 0.2, delta=0.02)

    def test_share_of_registered_buildings(self):
        """컨테이너·비닐하우스 화재는 대부분 대장 밖으로, 넓거나 3층 이상인 건물의 화재는 모두 대장의 것으로 본다"""
        links = register.load_links()
        base = {"wall": "철근콘크리트조", "place": ("주거", "공동주택", "아파트"), "floors": 5}
        self.assertEqual(links.registered_share({**base, "area": 900}), 1.0)
        self.assertEqual(links.registered_share({**base, "area": None}), 1.0)
        self.assertEqual(links.registered_share({**base, "area": 60}), 1.0)  # 5층 건물의 60㎡는 불이 난 세대의 면적이다
        for wall, area in (("컨테이너조", 18), ("비닐하우스 파이프조", 90), ("비닐하우스 파이프조", 2_000)):
            self.assertLess(links.registered_share({**base, "wall": wall, "area": area}), 0.3)
        shed = {"wall": "철골조", "place": ("산업시설", "창고시설", "창고"), "floors": 1}
        self.assertLess(links.registered_share({**shed, "area": 20}), links.registered_share({**shed, "area": 150}))
        self.assertEqual(links.registered_share({**shed, "area": 300}), 1.0)

    def test_recorded_area_can_be_the_whole_site(self):
        """공장·축사 단지의 화재는 적힌 연면적보다 작은 건물에 나눠 넣고, 점포의 화재는 거의 그대로 둔다"""
        links = register.load_links()
        base = {"wall": "철골조", "floors": 1, "area": 5_000}
        share = {name: dict(links.sizes({**base, "place": place})) for name, place in (("축사", ("산업시설", "동식물시설", "축사")), ("공장", ("산업시설", "공장시설", "금속기계및기구공업")), ("점포", ("판매,업무시설", "판매시설", "상점")))}
        for name, sizes in share.items():
            self.assertAlmostEqual(sum(sizes.values()), 1)
            self.assertEqual(max(sizes), 6, name)  # 적힌 연면적(3000-10000㎡)보다 큰 건물에는 넣지 않는다
        self.assertLess(share["축사"][6], 0.3)
        self.assertTrue(0.3 < share["공장"][6] < 0.8)
        self.assertGreater(share["점포"][6], 0.9)
        self.assertEqual(links.sizes({**base, "place": ("산업시설", "동식물시설", "축사"), "area": 90}), [(0, 1.0)])
        flat = {"wall": "철근콘크리트조", "place": ("주거", "공동주택", "아파트"), "floors": 15, "area": 84}  # 15층 건물의 84㎡는 불이 난 세대의 면적이다
        sizes = dict(links.sizes(flat))
        self.assertAlmostEqual(sum(sizes.values()), 1)
        self.assertLess(sizes.get(0, 0.0), 0.1)
        self.assertGreater(sizes[6] + sizes[7], 0.8)

    def test_place_of_a_fire_is_not_the_use_of_its_building(self):
        """화재를 대장의 용도에 나눠 넣는다. 큰 공장과 아파트는 거의 그대로이고, 작은 공장과 '기타 건축물'은 여러 용도로 나뉜다"""
        links = register.load_links()
        plant, flat = {"wall": "철골조", "place": ("산업시설", "공장시설", "금속기계및기구공업"), "floors": 1}, {"wall": "철근콘크리트조", "place": ("주거", "공동주택", "아파트"), "floors": 15}
        large, small = (dict(links.uses({**plant, "area": area})) for area in (20_000, 400))
        self.assertGreater(large[2], 0.9)
        self.assertLess(small[2], 0.85)
        self.assertEqual(links.uses({**plant, "area": 20_000}, 3), links.uses({**plant, "area": 400}))  # 단지 안의 작은 건물이면 그 크기의 비율을 쓴다
        self.assertGreater(dict(links.uses({**flat, "area": 9_000}))[0], 0.9)
        others = links.uses({"wall": "", "place": ("기타", "기타건축물", "기타건축물"), "floors": 2, "area": 250})
        self.assertGreater(len(others), 2)
        for got in (large.items(), small.items(), others, links.uses({"wall": "", "place": ("기타", "없는 장소", ""), "floors": None, "area": None})):
            self.assertAlmostEqual(sum(p for _, p in got), 1)

    def test_alike_buildings_are_told_apart(self):
        """값이 같은 건물이 여럿이면 화재 기록과 용도·구조가 맞고 있을 법한 읍면동에 있는 건물에 무게가 더 놓인다"""
        even, kind, both = (self.links["several"][k] for k in ("even", "kind", "kind_and_unit"))
        for name in ("use", "wall"):
            self.assertGreater(kind[name], even[name] + 0.05)
            self.assertGreater(both[name], kind[name] + 0.05)  # 읍면동의 확률까지 쓰면 더 맞는다
        self.assertGreater(both["home"], 2 * even["home"])

    def test_weights_stand_in_for_the_unlinked(self):
        """이어진 화재의 무게를 더하면 대장의 건물에서 난 화재 수가 되고, 용도마다도 맞는다"""
        links = register.load_links()
        fires = [f for f in self.fires.values() if f["year"] == 2024]
        weights = register.stand_in(fires)
        self.assertAlmostEqual(sum(weights), sum(map(links.registered_share, fires)), places=6)
        by_use, want = Counter(), Counter()
        for f, w in zip(fires, weights):
            use = register.use_of_fire(f["place"])
            by_use[use] += w
            want[use] += links.registered_share(f)
        for use, n in want.items():
            self.assertAlmostEqual(by_use[use] / n, 1, delta=0.1)

    def test_growth_only_fills_what_was_torn_down(self):
        """공식 연말 동수는 지금 대장에 남은 건물보다 조금 많거나 비슷하다"""
        nation = Counter()
        for (sido, use), scale in register.growth().items():
            for k, year in enumerate(range(register.YEARS[0] - 1, register.YEARS[-1] + 1)):
                n = self.links["main_buildings"]["sido"][sido][register.USES[use]][k]
                nation[("공식", year)] += n * scale[k]
                nation[("대장", year)] += n
        ratios = [nation[("공식", y)] / nation[("대장", y)] for y in range(2019, 2026)]
        self.assertTrue(all(0.99 < r < 1.08 for r in ratios), ratios)
        self.assertEqual(ratios, sorted(ratios, reverse=True))  # 옛날일수록 그 뒤에 헐린 건물이 많다

    def test_codes_match_the_register(self):
        """대장의 용도 코드를 바른 이름으로 읽는다"""
        for code, name in (("28000", "가설건축물"), ("29000", "장례시설"), ("30000", "자원순환관련시설"), ("31000", "야영장시설"), ("08000", "운수시설"), ("17000", "공장")):
            self.assertEqual(building_codes.use_from_code(code), name)
        self.assertEqual(building_codes.wall_item("철골철근콘크리트구조", ""), "구조(기둥벽):철근콘크리트조")  # 화재 기록에는 대부분 이렇게 적힌다


def building(code="1111010100", up="2", area="150.4", foot="80.2", year="1999", use="03000", wall="21", roof="10", annex="0"):
    return [code, "2", annex, use, "", wall, "", roof, "", up, "0", area, foot, year, "", "", "", ""]


class Linking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.codes = link_buildings.Codes()
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / "건물요약.csv.gz"
        with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([get_register.HEADER, building(), building(area="151.2"), building(year="2023"), building(code="1111012000"), building(code="9999910100")])
        cls.homes, cls.kinds, cls.facts = link_buildings.read_register(path, cls.codes)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_register_rows_become_conditions(self):
        """대장의 한 줄이 지도와 같은 조건으로 바뀌고, 읍면동을 모르는 건물은 따로 센다"""
        self.assertEqual((self.facts["total"], self.facts["no_place"]), (5, 1))
        use, detail, wall, roof, frame, floors, area = self.kinds[self.homes["11110101"].kind[0]]
        self.assertEqual((use, detail, wall, roof, frame), ("제1종근린생활시설", "", "철근콘크리트조", "슬라브가", "철근콘크리트구조"))
        self.assertEqual((register.FLOOR_FROM[floors], register.AREA_FROM[area]), (2, 100))

    def test_a_fire_finds_its_building(self):
        """층수와 연면적이 1㎡ 안에서 같고 이미 지어진 건물만 찾는다"""
        homes = self.homes["11110101"]
        index = homes.by_floor_area()
        case = lambda **k: link_buildings.Case({"area": k.get("area", 150), "floors": k.get("floors", 2), "year": k.get("year", 2021)}, k.get("foot", 80), ["11110101"], 0)  # noqa: E731
        self.assertEqual(link_buildings.same_size(case(), homes, index), [0])  # 2023년에 지은 같은 크기의 건물은 아니다
        self.assertEqual(link_buildings.same_size(case(year=2024), homes, index), [0, 2])
        self.assertEqual(link_buildings.same_size(case(area=151), homes, index), [1])  # 150.4는 151로 적힐 수 없고 151.2는 151로 적힌다
        self.assertEqual(link_buildings.same_size(case(floors=3), homes, index), [])
        self.assertEqual(link_buildings.same_foot(case(foot=81), homes, [0]), [])
        self.assertEqual(link_buildings.same_foot(case(), homes, [0]), [0])

    def test_records_choose_among_alike_buildings(self):
        """확실한 짝에서 본 대로 용도와 구조가 맞는 건물에 무게를 더 두고, 본 적 없는 값에는 치우치지 않는다"""
        kinds = [(use, "", wall, "", "", 0, 1) for use, wall in (("창고시설", "철골조"), ("단독주택", "벽돌조"), ("발전시설", ""))]
        fire = lambda middle, wall: {"place": ("", middle, ""), "wall": wall, "area": 150}  # noqa: E731
        pairs = [(fire("창고시설", "철골조"), 0)] * 40 + [(fire("단독주택", "벽돌조"), 1)] * 60 + [(fire("창고시설", "철골조"), 1)] * 4
        like = link_buildings.Likeness(kinds, pairs, [(fire("창고시설", "철골조"), 1)] * 8, 0.5)  # 우연한 짝을 빼면 단독주택으로 적힌 창고는 없다
        shed = [like.weight(fire("창고시설", "철골조"), k) for k in range(3)]
        self.assertGreater(shed[0], 20 * shed[1])
        self.assertTrue(shed[0] > shed[2] > shed[1])
        self.assertAlmostEqual(like.weight(fire("처음 보는 곳", "처음 보는 벽"), 0), 1)
        self.assertEqual(link_buildings.draw({"가": 0.3}), {"가": 1})
        self.assertEqual(link_buildings.draw({"가": 6.0, "나": 2.0, "다": 0.0}, 20), {"가": 15, "나": 5})

    def test_unknown_sizes_follow_the_known_ones(self):
        """더 작다는 것만 아는 화재를 나눠 넣어도 전체 수가 같고, 아는 화재의 비율을 따른다"""
        for own, pooled, want in (([10, 20, 30], [0, 0, 60], [20, 40, 60]), ([10, 0, 30], [0, 10, 0], [20, 0, 30])):
            got = link_buildings.spread(list(map(float, own)), list(map(float, pooled)))
            for a, b in zip(got, want):
                self.assertAlmostEqual(a, b, places=3)

    def test_two_fire_records_are_joined(self):
        """시각·피해액·사상자·시군구가 같은 기록만 잇고, 둘 이상이 맞으면 잇지 않는다"""
        ours = [{"WRINV_NO": no, "RCPT_DT": when, "CTPV_NM": "경기도", "SGG_NM": "화성시", "FRSTN_NM": "화성소방서", "PRPT_DAM_AMT": money, "DTH_CNT": "0", "INJPSN_CNT": "1"} for no, when, money in (("1", "20210305101200", "5000"), ("2", "20210305101200", "7000"), ("3", "20210601000000", "0"), ("4", "20240101000000", "5000"))]
        api = [{"lawAddrName": f"경기도 화성시 {emd}", "ocrnYmdhh": when, "gutFsttOgidNm": "화성 소방서", "prptDmgSbttAmt": money, "deadPercnt": 0, "injrdprPercnt": 1} for emd, when, money in (("봉담읍", "2021-03-05 10:12", 5000), ("향남읍", "2021-03-05 10:17", 7000), ("남양읍", "2021-06-01 00:00", 0), ("우정읍", "2021-06-01 00:00", 0))]
        with mock.patch.object(fire_data, "iter_rows", lambda columns: iter(ours)):
            found, facts = link_buildings.join_emd(api)
        self.assertEqual(found, {"1": ("경기도화성시", "봉담읍"), "2": ("경기도화성시", "향남읍")})
        self.assertEqual(facts, {"api": 4, "fires": 3, "joined": 2})


class Towns(unittest.TestCase):
    def test_a_center_and_its_distance_point_to_a_town(self):
        """센터가 늘 가는 동네, 거리가 맞는 동네, 같은 건물이 있는 동네에 확률이 더 놓인다"""
        near, far = find_unit.Call("시군구", "가센터", 1.0, 3.0), find_unit.Call("시군구", "가센터", 8.0, 9.0)
        calls = [(near, 1)] * 60 + [(far, 2)] * 40 + [(find_unit.Call("시군구", "나센터", 2.0, 2.0), 3)] * 50
        atlas = find_unit.Atlas(calls, {1: 1_000.0, 2: 1_000.0, 3: 1_000.0})
        trust = find_unit.Trust(0.8, 1.0, 0.9)
        best = lambda clue: max(find_unit.chances(clue, trust).items(), key=lambda kv: kv[1])[0]  # noqa: E731
        self.assertEqual([best(atlas.clue(c, {}, {}, 0.0)) for c in (near, far)], [1, 2])
        unsure = atlas.clue(near._replace(from_center=None, from_station=None), {}, {}, 0.0)
        self.assertEqual(best(unsure), 1)
        found = atlas.clue(near._replace(from_center=None, from_station=None), {2: 1.0}, {2: 1.0}, 0.9)
        self.assertEqual(best(found), 2)  # 건축면적까지 같은 건물이 그 동네에만 있다
        for clue in (unsure, found):
            self.assertAlmostEqual(sum(find_unit.chances(clue, trust).values()), 1)
        self.assertIsNone(atlas.clue(near._replace(region="모르는 곳"), {}, {}, 0.0))


class Downloads(unittest.TestCase):
    def test_register_file_is_reduced_without_addresses(self):
        """표제부 전체 파일에서 쓰는 칸만 옮기고 주소와 이름은 버린다"""
        line = ["비밀"] * get_register.N_COLUMNS
        for k, v in {get_register.LEDGER_NAME: "일반", get_register.KIND: "2", get_register.SGG: "11110", get_register.BJD: "10100", get_register.SUB: "0", get_register.USE: "04000", get_register.USE_TEXT: "일반 음식점", get_register.WALL: "99", get_register.WALL_TEXT: "조립식 판넬", get_register.ROOF: "90", get_register.ROOF_TEXT: "칼라강판", get_register.UP: "1", get_register.DOWN: "0", get_register.AREA: "123.45", get_register.FOOTPRINT: "0", get_register.APPROVED: "19980312", get_register.HOMES: "0", get_register.FAMILIES: "1", get_register.LIFT: "1", get_register.LIFT2: "", get_register.SEISMIC: "1"}.items():
            line[k] = v
        with tempfile.TemporaryDirectory() as folder:
            source, out = Path(folder) / "받은파일.zip", Path(folder) / "건물요약.csv.gz"
            with zipfile.ZipFile(source, "w") as z:
                z.writestr("설명.txt", "읽을 것 없음")
                z.writestr("표제부.txt", ("|".join(line) + "\n").encode("cp949") * 3)
            self.assertEqual(get_register.convert(source, out), (3, 0))
            text = gzip.decompress(out.read_bytes()).decode("utf-8")
        self.assertNotIn("비밀", text)
        self.assertEqual(text.splitlines()[1], "1111010100,2,0,04000,음식점,99,패널,90,강판,1,0,123.5,0,1998,0,1,1,1")

    def test_fire_api_pages(self):
        """읍면동 API를 여러 쪽으로 나눠 받고, 건수가 모자라거나 키가 거절되면 멈춘다. 키는 오류에 나오지 않는다"""
        rows, asked = [{"n": i} for i in range(1_100)], []

        class Fake(BaseHTTPRequestHandler):
            def do_GET(self):
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                asked.append((q["sidoNm"], int(q["pageNo"])))
                start = (int(q["pageNo"]) - 1) * int(q["numOfRows"])
                body = {"header": {"resultCode": "00"}, "body": {"items": {"item": rows[start : start + int(q["numOfRows"])]}, "totalCount": len(rows) + (q["sidoNm"] == "모자란곳")}}
                text = "SERVICE_KEY_IS_NOT_REGISTERED_ERROR secret/key" if q["sidoNm"] == "거절" else json.dumps(body)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, *a):
                pass

        web = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{web.server_address[1]}/"
        try:
            self.assertEqual(get_emd_fires.fetch("secret/key", "경기도", 2021, url, 0), rows)
            self.assertEqual(asked, [("경기도", 1), ("경기도", 2), ("경기도", 3)])
            for sido in ("모자란곳", "거절"):
                with self.assertRaises(SystemExit) as stopped, contextlib.redirect_stdout(io.StringIO()):
                    get_emd_fires.fetch("secret/key", sido, 2021, url, 0)
                self.assertNotIn("secret", str(stopped.exception))
        finally:
            web.shutdown()
            web.server_close()


if __name__ == "__main__":
    unittest.main()
