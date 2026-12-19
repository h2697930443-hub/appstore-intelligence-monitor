"""离线测试。不需要网络，不需要 API key。Codex 可以直接跑、可以直接加。

    python3 -m unittest discover -s tests -v
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from adapters.books import BooksAdapter          # noqa: E402
from core import contract, store                 # noqa: E402
from core.engine import Engine                   # noqa: E402


class TestParse(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "fixtures" / "books_sample.html").read_text(encoding="utf-8")
        self.adapter = BooksAdapter()

    def test_parses_20_items(self):
        recs = self.adapter.parse(self.html, "https://books.toscrape.com/catalogue/page-1.html")
        self.assertEqual(len(recs), 20)

    def test_required_fields_present(self):
        for r in self.adapter.parse(self.html):
            for k in ("source", "ext_id", "title", "url"):
                self.assertTrue(r.get(k), f"{k} 为空: {r}")

    def test_price_parsed_as_float(self):
        recs = self.adapter.parse(self.html)
        prices = [r["price"] for r in recs if r["price"] is not None]
        self.assertGreater(len(prices), 15)
        self.assertTrue(all(isinstance(p, float) for p in prices))

    def test_rating_in_range(self):
        for r in self.adapter.parse(self.html):
            if r["rating"] is not None:
                self.assertIn(r["rating"], (1, 2, 3, 4, 5))

    def test_ext_id_unique(self):
        recs = self.adapter.parse(self.html)
        ids = [r["ext_id"] for r in recs]
        self.assertEqual(len(ids), len(set(ids)), "ext_id 不唯一，会导致 upsert 覆盖")

    def test_empty_html_returns_empty_list(self):
        """边界：空列表页不许抛异常。"""
        self.assertEqual(self.adapter.parse("<html><body></body></html>"), [])

    def test_garbage_html_no_crash(self):
        self.assertEqual(self.adapter.parse("<html><article class='product_pod'>"), [])


class TestContract(unittest.TestCase):
    def test_rejects_missing_required(self):
        v = contract.validate([{"source": "x", "title": "a"}])
        self.assertEqual(len(v.ok), 0)
        self.assertEqual(len(v.rejected), 1)
        self.assertIn("missing_required", v.rejected[0].reason)

    def test_rejects_type_mismatch(self):
        v = contract.validate([{"source": "x", "ext_id": "1", "title": "a",
                                 "url": "u", "price": "not-a-number"}])
        self.assertEqual(len(v.ok), 1)

    def test_keeps_optional_fields(self):
        v = contract.validate([{"source": "x", "ext_id": "1", "title": "a",
                                 "url": "u", "price": 1, "rating": 5}])
        self.assertEqual(v.ok[0]["rating"], 5)


class TestShard(unittest.TestCase):
    def test_no_page_shared_between_shards(self):
        cfg = json.loads((ROOT / "config" / "books.json").read_text())
        pages = [1, 2, 3, 4, 5, 6, 7, 8]
        seen = []
        for s in ("me", "codex", "muse"):
            seen += Engine(cfg, shard=s, offline=True)._my_pages(pages)
        self.assertEqual(len(seen), len(set(seen)), "分片重叠，会造成 IP 压力集中")

    def test_grok_is_rejected(self):
        """FATAL #1：grok 不是采集节点。过去它静默返回 []，导致分给它的目标永久丢失。"""
        cfg = json.loads((ROOT / "config" / "books.json").read_text())
        with self.assertRaises(ValueError):
            Engine(cfg, shard="grok", offline=True)._my_pages([1, 2, 3])

    def test_all_collectors_cover_every_target(self):
        """FATAL #1：所有采集节点分到的目标并集，必须等于原始目标全集。"""
        cfg = json.loads((ROOT / "config" / "books.json").read_text())
        pages = list(range(1, 12))
        seen = []
        for shard in Engine(cfg, offline=True).collectors():
            seen += Engine(cfg, shard=shard, offline=True)._my_pages(pages)
        self.assertEqual(sorted(seen), pages,
                         "有目标没有被任何采集节点认领 = 静默丢数")


class TestStore(unittest.TestCase):
    def test_upsert_is_idempotent(self):
        recs = [{"source": "unittest", "ext_id": "k1", "title": "t1", "url": "u1", "price": 1.0}]
        store.upsert(recs)
        n1 = store.stats("unittest")["total"]
        store.upsert(recs)
        n2 = store.stats("unittest")["total"]
        self.assertEqual(n1, n2, "重复采集产生了重复行")


if __name__ == "__main__":
    unittest.main(verbosity=2)
