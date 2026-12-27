import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import check_live
from scripts import benchmark, fire_data, place_patterns


class Followup(unittest.TestCase):
    def test_ties(self):
        """유사도가 같은 다른 사건은 동점 허용 값에만 포함한다"""
        gold = [(1, 1.), (2, .7), (3, .7)]
        found = [(1, 1.), (2, .7), (4, .7)]
        self.assertAlmostEqual(benchmark.recall(found, gold), 2/3)
        self.assertEqual(benchmark.tie_recall(found, gold), 1.)
        self.assertIsNone(benchmark.recall(found, []))
        self.assertEqual(benchmark.recall([], gold), 0.)
        self.assertEqual(benchmark.recall([(1, 1.)]*3, gold), 1/3)

    def test_search_totals(self):
        """전수 검색, 동점, 정답이 없는 질의를 구분한다"""
        check = fire_data.load_json("lsh_check.json")
        overall = check["new_queries"]["overall"]
        self.assertEqual(overall["n"]+overall["no_match"], overall["generated"])
        for group in ("new_queries", "previous_queries"):
            r = check[group]["overall"]
            self.assertEqual(r["n"], sum(r["methods"].values()))
            self.assertEqual(r["exact_searches"], r["n"]-r["methods"].get("LSH",0))
            self.assertLessEqual(r["automatic"],r["tie_automatic"])
            self.assertLessEqual(r["lsh_only"],r["tie_lsh_only"])
            self.assertLessEqual(r["identical"],r["same_ids"])

    def test_three_items(self):
        """세 항목의 빈도와 지지도·신뢰도·향상도를 원자료로 재현한다"""
        raw = fire_data.iter_rows(("FIRE_TYPE_NM", *place_patterns.COLUMNS))
        actual = place_patterns.analyze(raw)
        self.assertEqual(actual, fire_data.load_json("place_patterns.json"))
        self.assertEqual(actual["used"]+actual["excluded"], actual["buildings"])
        for row in actual["patterns"]:
            self.assertGreaterEqual(row["support"], .01)
            self.assertAlmostEqual(row["confidence"],row["count"]/row["pair_count"])
            self.assertAlmostEqual(row["lift"],row["confidence"]/row["base"])
        self.assertFalse(set(place_patterns.COLUMNS[1:]) & set(fire_data.BASKET_COLUMNS))

    def test_no_keys(self):
        """날씨만 성공해도 인증키가 없는 서비스를 정상으로 표시하지 않는다"""
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(check_live,"OUT",Path(tmp)/"result.txt"), \
                mock.patch.object(check_live.config,"api_key",return_value=""), \
                mock.patch.object(check_live.vworld_service,"fetch_live_weather",return_value={}), \
                mock.patch.object(check_live,"check_solar") as solar, \
                mock.patch("sys.argv",["check_live.py","--solar"]):
            self.assertEqual(check_live.main(),2)
            self.assertIn("미검증 3건",check_live.OUT.read_text(encoding="utf-8"))
            solar.assert_not_called()

    def test_partial_hub_is_not_success(self):
        """건물이 보여도 일부 법정동의 대장이 누락됐다면 점검 종료 코드는 3"""
        from tests import fake_upstream as fake
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), fake.installed(), \
                mock.patch.object(check_live, "OUT", Path(tmp) / "log"), \
                mock.patch.object(check_live, "PLACES", [("세종", "시험역", "운수시설")]), \
                mock.patch("sys.argv", ["check_live.py"]):
            service = check_live.vworld_service
            original = service.get_viewport_dataset
            def partial(*args):
                data = original(*args)
                return dict(data, meta=dict(data["meta"], building_hub="partial"))
            with mock.patch.object(service, "get_viewport_dataset", partial):
                self.assertEqual(check_live.main(), 3, check_live.lines)
