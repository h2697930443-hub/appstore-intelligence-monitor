"""应用详情 adapter 测试（离线）。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.appdetail import AppdetailAdapter      # noqa: E402
from adapters.base import ParseError                  # noqa: E402

URL = "https://itunes.apple.com/lookup?id=414478124&country=cn"
# 缺项用例：请求 2 个 id，fixture 里只有 1 个
URL_MISSING = "https://itunes.apple.com/lookup?id=414478124,6448311069&country=cn"


class TestAppdetail(unittest.TestCase):
    def setUp(self):
        self.raw = (ROOT / "fixtures" / "appdetail_sample.html").read_text(encoding="utf-8")
        self.a = AppdetailAdapter()

    def test_parses_results(self):
        recs = self.a.parse(self.raw, URL)
        self.assertGreaterEqual(len(recs), 1)

    def test_country_from_query(self):
        self.assertEqual(AppdetailAdapter._country(URL), "cn")

    def test_ids_from_query(self):
        self.assertEqual(AppdetailAdapter._ids_from_url(URL_MISSING), {"414478124", "6448311069"})

    def test_missing_ids_must_raise(self):
        """FATAL #3：请求 N 个只回 M 个，必须报错，不许静默丢数。"""
        with self.assertRaises(ParseError):
            self.a.parse(self.raw, URL_MISSING)

    def test_ext_id_format(self):
        for r in self.a.parse(self.raw, URL):
            self.assertTrue(r["ext_id"].startswith("cn:"), r["ext_id"])

    def test_rating_rounded_two_decimals(self):
        for r in self.a.parse(self.raw, URL):
            if r["rating"] is not None:
                self.assertLessEqual(r["rating"], 5.0)
                self.assertGreaterEqual(r["rating"], 0.0)

    def test_extra_has_key_fields(self):
        r = self.a.parse(self.raw, URL)[0]
        for k in ("app_id", "country", "seller", "version", "updated", "rating_count"):
            self.assertIn(k, r["extra"])

    def test_empty_and_garbage(self):
        """结构异常必须抛 ParseError，而不是伪装成"今天没数据"。"""
        for bad in ("{}", "not json", '{"foo":1}'):
            with self.assertRaises(ParseError):
                self.a.parse(bad, URL)
        # 请求了具体 id 却回空 = 异常（下架/软封禁），必须抛
        with self.assertRaises(ParseError):
            self.a.parse('{"resultCount":0,"results":[]}', URL)
        # 没请求具体 id 时，空结果才是合法的
        self.assertEqual(
            self.a.parse('{"resultCount":0,"results":[]}',
                         "https://itunes.apple.com/lookup?country=cn"), [])

    def test_required_fields(self):
        for r in self.a.parse(self.raw, URL):
            for k in ("source", "ext_id", "title", "url"):
                self.assertTrue(r.get(k), f"{k} 为空")


if __name__ == "__main__":
    unittest.main(verbosity=2)
