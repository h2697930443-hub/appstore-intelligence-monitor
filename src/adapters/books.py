"""第一个 adapter：books.toscrape.com（公开练习站，结构稳定）。

作用不是拿数据，是验证整条链路：
    fetch → parse → validate → upsert → health
跑通之后，第二个 adapter 换成真实目标站，引擎一行不改。
"""
from html.parser import HTMLParser
from urllib.parse import urljoin

from .base import Adapter

RATING = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


class _PodParser(HTMLParser):
    """把每个 <article class="product_pod"> 切块，块内提取字段。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self.cur: dict | None = None
        self.depth_article = 0
        self._capture = None
        self._buf = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "")
        if tag == "article" and "product_pod" in cls:
            self.cur = {}
            self.depth_article = 1
            return
        if self.cur is None:
            return
        if tag == "article":
            self.depth_article += 1
        if tag == "a" and a.get("title") and "title" not in self.cur:
            self.cur["title"] = a["title"]
            self.cur["href"] = a.get("href", "")
        if tag == "p" and "star-rating" in cls:
            for c in cls.split():
                if c in RATING:
                    self.cur["rating"] = RATING[c]
        if tag == "p" and "price_color" in cls:
            self._capture, self._buf = "price", []
        if tag == "p" and "availability" in cls:
            self._capture, self._buf = "stock_text", []

    def handle_data(self, data):
        if self._capture:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "p" and self._capture:
            text = "".join(self._buf).strip()
            if self._capture == "price":
                self.cur["price_text"] = text
            else:
                self.cur["stock_text"] = text
            self._capture, self._buf = None, []
        if tag == "article":
            self.depth_article -= 1
            if self.depth_article <= 0:
                self.items.append(self.cur)
                self.cur = None


class BooksAdapter(Adapter):
    source = "books"

    def parse(self, html: str, base_url: str = "") -> list[dict]:
        p = _PodParser()
        p.feed(html)
        out = []
        for i, it in enumerate(p.items):
            href = it.get("href", "")
            url = urljoin(base_url, href) if base_url else href
            # 站点内唯一 id 从 URL 里取，取不到就用序号
            ext = url.rstrip("/").split("/")[-2] if url.count("/") > 2 else f"idx{i}"
            price = None
            pt = it.get("price_text", "")
            if pt:
                digits = "".join(ch for ch in pt if ch.isdigit() or ch == ".")
                try:
                    price = float(digits)
                except ValueError:
                    price = None
            stock = 1 if "In stock" in it.get("stock_text", "") else 0
            out.append({
                "source": self.source,
                "ext_id": ext,
                "title": it.get("title", ""),
                "url": url,
                "price": price,
                "currency": "GBP" if "£" in pt else None,
                "rating": it.get("rating"),
                "stock": stock,
            })
        return out
