"""通用采集器离线测试：不打网络，只用内联样本。"""
import json, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from adapters.base import ParseError
from adapters.listing import ListingAdapter
from adapters.jsonapi import JsonApiAdapter, dig


SHOP_HTML = """<html><body>
<div class="product">
  <h3>不锈钢保温杯 500ml</h3>
  <a href="/p/1001">查看</a>
  <span class="price">￥129.00</span>
  <div class="sku" data-sku="SKU-1001">x</div>
</div>
<div class="product">
  <h3>硅胶折叠水壶</h3>
  <a href="/p/1002">查看</a>
  <span class="price">￥89.5</span>
  <div class="sku" data-sku="SKU-1002">x</div>
</div>
</body></html>"""


class ShopListing(ListingAdapter):
    source = "shopdemo"
    CONFIG = {
        "source": "shopdemo",
        "block": {"tag": "div", "class": "product"},
        "fields": {
            "title": {"tag": "h3"},
            "url": {"tag": "a", "attr": "href"},
            "price": {"tag": "span", "class": "price", "transform": "price"},
            "id": {"tag": "div", "class": "sku", "attr": "data-sku"},
        },
        "required": ["title", "url", "id"],
    }


HL_JSON = json.dumps(
    {
        "universe": [
            {"name": "BTC", "szDecimals": 5, "maxLeverage": 40},
            {"name": "ETH", "szDecimals": 4, "maxLeverage": 25},
        ]
    }
)


class HLAssets(JsonApiAdapter):
    source = "hl"
    CONFIG = {
        "source": "hl",
        "items_path": "universe",
        "fields": {
            "title": "name",
            "id": "name",
            "price": {"path": "maxLeverage", "type": "int"},
        },
        "required": ["title", "id"],
    }


class TestListing(unittest.TestCase):
    def test_parse_two_blocks(self):
        rows = ShopListing().parse(SHOP_HTML, "https://example.com/list")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "不锈钢保温杯 500ml")
        self.assertEqual(rows[0]["price"], 129.0)
        self.assertEqual(rows[0]["ext_id"], "SKU-1001")
        self.assertEqual(rows[0]["url"], "https://example.com/p/1001")

    def test_price_without_decimal(self):
        rows = ShopListing().parse(SHOP_HTML, "")
        self.assertEqual(rows[1]["price"], 89.5)
        self.assertEqual(rows[1]["url"], "/p/1002")

    def test_short_body_raises(self):
        with self.assertRaises(ParseError):
            ShopListing().parse("<html>blocked</html>")

    def test_captcha_raises(self):
        big = "<html>" + "x" * 300 + "拖动滑块继续访问 verify.zbj.com</html>"
        with self.assertRaises(ParseError):
            ShopListing().parse(big)

    def test_no_block_match_raises(self):
        html = "<html><body>" + "<p>无结果</p>" * 80 + "</body></html>"
        with self.assertRaises(ParseError):
            ShopListing().parse(html)

    def test_missing_required_raises(self):
        html = """<html><body><div class="product"><h3>只有标题</h3></div>""" + "y" * 300 + "</body></html>"
        with self.assertRaises(ParseError):
            ShopListing().parse(html)


class TestJsonApi(unittest.TestCase):
    def test_dig(self):
        self.assertEqual(dig({"a": {"b": [10, {"c": 3}]}}, "a.b.1.c"), 3)
        self.assertIsNone(dig({"a": 1}, "a.b.c"))
        self.assertIsNone(dig({"a": "s"}, "a.b"))

    def test_parse_items(self):
        rows = HLAssets().parse(HL_JSON)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["title"], "BTC")
        self.assertEqual(rows[0]["price"], 40)

    def test_bad_json_raises(self):
        with self.assertRaises(ParseError):
            HLAssets().parse("<html>not json</html>")

    def test_changed_path_raises(self):
        with self.assertRaises(ParseError):
            HLAssets().parse(json.dumps({"assets": []}))

    def test_empty_array_raises(self):
        with self.assertRaises(ParseError):
            HLAssets().parse(json.dumps({"universe": []}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
