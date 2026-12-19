"""App Store adapter 测试（离线，不需要网络）。"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.apps import AppsAdapter          # noqa: E402
from adapters.base import ParseError           # noqa: E402


class TestAppsParse(unittest.TestCase):
    def setUp(self):
        self.raw = (ROOT / "fixtures" / "apps_sample.html").read_text(encoding="utf-8")
        self.url = "https://itunes.apple.com/cn/rss/topfreeapplications/limit=100/json"
        self.a = AppsAdapter()

    def test_parses_100_entries(self):
        self.assertEqual(len(self.a.parse(self.raw, self.url)), 100)

    def test_meta_from_url(self):
        self.assertEqual(AppsAdapter._meta(self.url), ("cn", "topfreeapplications"))
        self.assertEqual(
            AppsAdapter._meta("https://itunes.apple.com/us/rss/topgrossingapplications/limit=50/json"),
            ("us", "topgrossingapplications"))

    def test_rank_is_sequential(self):
        recs = self.a.parse(self.raw, self.url)
        self.assertEqual([r["extra"]["rank"] for r in recs], list(range(1, 101)))

    def test_ext_id_unique(self):
        ids = [r["ext_id"] for r in self.a.parse(self.raw, self.url)]
        self.assertEqual(len(ids), len(set(ids)), "ext_id 重复会导致 upsert 互相覆盖")

    def test_ext_id_contains_country_and_feed(self):
        r = self.a.parse(self.raw, self.url)[0]
        self.assertTrue(r["ext_id"].startswith("cn:topfreeapplications:"))
        self.assertEqual(r["extra"]["country"], "cn")

    def test_same_app_two_feeds_not_collapsed(self):
        """同国家同 app 在两个榜单里必须能共存。"""
        one = self.a.parse(self.raw, self.url)[0]
        other = self.a.parse(
            self.raw,
            "https://itunes.apple.com/cn/rss/topgrossingapplications/limit=100/json")[0]
        self.assertEqual(one["extra"]["app_id"], other["extra"]["app_id"])
        self.assertNotEqual(one["ext_id"], other["ext_id"])

    def test_required_fields(self):
        for r in self.a.parse(self.raw, self.url):
            for k in ("source", "ext_id", "title", "url"):
                self.assertTrue(r.get(k), f"{k} 为空")

    def test_single_entry_as_dict(self):
        """RSS 只有一条时 entry 是 dict 而不是 list，必须兼容。"""
        one = json.loads(self.raw)["feed"]["entry"][0]
        payload = json.dumps({"feed": {"entry": one}})
        self.assertEqual(len(self.a.parse(payload, self.url)), 1)

    def test_empty_json_no_crash(self):
        """FATAL #2：结构异常必须抛错，不能返回空列表冒充成功。"""
        for bad in ("{}", '{"feed":{}}', "not json", '{"feed":{"entry":"x"}}'):
            with self.assertRaises(ParseError):
                self.a.parse(bad, self.url)

    def test_link_as_list(self):
        """真实数据里 link 常是 list（多语言），不能崩。"""
        recs = self.a.parse(self.raw, self.url)
        self.assertTrue(all(isinstance(r["url"], str) for r in recs))

    def test_urls_generation(self):
        cfg = {"countries": ["cn", "us"], "feeds": ["topfreeapplications"], "limit": 100}
        urls = self.a.urls(cfg)
        self.assertEqual(len(urls), 2)
        self.assertIn("cn", urls[0])
        self.assertIn("limit=100", urls[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
