"""评论 adapter 测试（离线）。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.appreviews import AppreviewsAdapter    # noqa: E402
from adapters.base import ParseError                 # noqa: E402

URL = "https://itunes.apple.com/cn/rss/customerreviews/page=1/id=414478124/sortBy=mostRecent/json"


class TestAppreviews(unittest.TestCase):
    def setUp(self):
        self.raw = (ROOT / "fixtures" / "appreview_sample.html").read_text(encoding="utf-8")
        self.a = AppreviewsAdapter()

    def test_parses_reviews(self):
        recs = self.a.parse(self.raw, URL)
        self.assertGreater(len(recs), 0)

    def test_meta_from_url(self):
        self.assertEqual(AppreviewsAdapter._meta(URL), ("414478124", "cn"))

    def test_rating_in_range(self):
        for r in self.a.parse(self.raw, URL):
            self.assertGreaterEqual(r["rating"], 1.0)
            self.assertLessEqual(r["rating"], 5.0)

    def test_ext_id_unique(self):
        ids = [r["ext_id"] for r in self.a.parse(self.raw, URL)]
        self.assertEqual(len(ids), len(set(ids)), "评论 id 重复会导致 upsert 覆盖")

    def test_skips_entries_without_rating(self):
        """某些页第一条是 app 本身，没有 im:rating，必须跳过而不是崩。"""
        payload = json.dumps({"feed": {"entry": [
            {"id": {"label": "app"}},                                  # 无 rating
            {"id": {"label": "r1"}, "im:rating": {"label": "2"},
             "title": {"label": "t"}, "content": {"label": "c"}},
        ]}})
        recs = self.a.parse(payload, URL)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["rating"], 2.0)

    def test_extra_has_content(self):
        r = self.a.parse(self.raw, URL)[0]
        for k in ("app_id", "review_id", "content", "content_len", "updated"):
            self.assertIn(k, r["extra"])

    def test_single_entry_as_dict(self):
        one = json.loads(self.raw)["feed"]["entry"][1]
        payload = json.dumps({"feed": {"entry": one}})
        self.assertEqual(len(self.a.parse(payload, URL)), 1)

    def test_empty_feed(self):
        # 合法的"没有评论"：feed 在，entry 不存在
        self.assertEqual(self.a.parse('{"feed":{}}', URL), [])
        # 结构异常：必须抛
        for bad in ("not json", "{}", '{"x":1}'):
            with self.assertRaises(ParseError):
                self.a.parse(bad, URL)

    def test_required_fields(self):
        for r in self.a.parse(self.raw, URL):
            for k in ("source", "ext_id", "title", "url"):
                self.assertTrue(r.get(k), f"{k} 为空")


if __name__ == "__main__":
    unittest.main(verbosity=2)
