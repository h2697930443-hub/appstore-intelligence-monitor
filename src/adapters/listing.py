"""通用列表页采集器：配置驱动，不写代码就能接一个新站。

适用：电商列表、招聘列表、招标列表、黄页、论坛列表——凡是「重复卡片 + 卡片内若干字段」。

配置长这样（纯数据，可放 JSON）：

    CONFIG = {
        "source": "shopdemo",
        "base_url": "https://example.com/list?page=",
        "block": {"tag": "div", "class": "product"},          # 卡片重复单元
        "fields": {
            "title": {"tag": "h3"},                            # 取文本
            "url":   {"tag": "a", "attr": "href"},             # 取属性
            "price": {"tag": "span", "class": "price", "transform": "price"},
            "id":    {"tag": "div", "class": "sku", "attr": "data-sku"},
        },
        "required": ["title", "url"],
    }

设计上跟 books.py 一致：parse 是纯函数（不联网、不 sleep），结构不对就抛 ParseError，
绝不返回空列表冒充「今天没数据」。
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

from .base import Adapter, ParseError

PRICE_RE = re.compile(r"(\d+(?:[.,]\d+)?)")
VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "source", "area", "base", "col", "embed", "wbr"}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _transform(value: str, kind: str | None) -> object:
    if kind == "price":
        m = PRICE_RE.search(value.replace(",", ""))
        return float(m.group(1)) if m else None
    if kind == "int":
        m = re.search(r"-?\d+", value.replace(",", ""))
        return int(m.group(0)) if m else None
    if kind == "text":
        return _norm(value)
    return value


class _BlockParser(HTMLParser):
    """把页面按 block 配置切块，块内按 fields 配置抽字段。"""

    def __init__(self, config: dict):
        super().__init__(convert_charrefs=True)
        self.cfg = config
        self.blocks: list[dict] = []
        self.cur: dict | None = None
        self.depth = 0
        self._stack: list[tuple[str, str, dict]] = []  # (tag, class, field_spec)
        self._capture_into: list[tuple[str, dict, str]] = []  # (tag, field_spec, buffer key)
        self._buf: list[str] = []

    def _matches(self, tag: str, cls: str, spec: dict) -> bool:
        if spec.get("tag") and spec["tag"] != tag:
            return False
        want = spec.get("class")
        if want and want not in cls.split():
            return False
        return True

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class") or ""
        block = self.cfg["block"]
        if tag == block["tag"] and (not block.get("class") or block["class"] in cls.split()):
            self.cur = {}
            self.depth = 1
            return
        if self.cur is None:
            return
        # 同名标签（如块内又有 div）只加深度，但**不跳过字段抽取**——
        # 否则 <div class="sku"> 这类字段永远抓不到。
        if tag == block["tag"]:
            self.depth += 1
        for name, spec in self.cfg["fields"].items():
            if name in self.cur:
                continue
            if not self._matches(tag, cls, spec):
                continue
            if spec.get("attr"):
                val = a.get(spec["attr"], "")
                self.cur[name] = _transform(val, spec.get("transform"))
            else:
                self._capture_into.append((tag, spec, name))
                self._buf = [""]
                self._stack.append((tag, cls, spec))
            break

    def handle_data(self, data):
        if self.cur is None:
            return
        if self._capture_into:
            self._buf[-1] += data

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        block = self.cfg["block"]
        if tag == block["tag"]:
            self.depth -= 1
            if self.depth <= 0:
                self.blocks.append(self.cur)
                self.cur = None
            return
        if self._capture_into and self._capture_into[-1][0] == tag:
            _, spec, name = self._capture_into.pop()
            raw = _norm("".join(self._buf))
            self.cur.setdefault(name, _transform(raw, spec.get("transform")))
            if self._buf:
                self._buf.pop()
            if self._stack:
                self._stack.pop()


class ListingAdapter(Adapter):
    """配置驱动的列表页 adapter。子类只需要给出 CONFIG。"""

    source = "listing"
    CONFIG: dict = {}

    def parse(self, html: str, base_url: str = "") -> list[dict]:
        cfg = self.CONFIG
        if not cfg or "block" not in cfg:
            raise ParseError("ListingAdapter 缺少 CONFIG.block")
        if not html or len(html) < 200:
            raise ParseError(f"响应过短（{len(html)} 字符），可能被拦或空页")
        low = html[:4000].lower()
        if any(k in low for k in ("captcha", "verify", "访问验证", "拖动滑块", "access denied")):
            raise ParseError("命中验证页，本轮记为失败")

        p = _BlockParser(cfg)
        p.feed(html)
        rows = p.blocks
        if not rows:
            raise ParseError("block 选择器一个都没匹配到，页面结构可能变了")

        required = cfg.get("required", ["title", "url"])
        out = []
        for i, row in enumerate(rows):
            missing = [k for k in required if not row.get(k)]
            if missing:
                raise ParseError(f"第 {i+1} 块缺必填字段 {missing}（宁可报错，不交残缺数据）")
            url = row.get("url") or ""
            if url.startswith("/") and base_url:
                from urllib.parse import urljoin
                url = urljoin(base_url, url)
            out.append(
                {
                    "source": cfg.get("source", self.source),
                    "ext_id": str(row.get("id") or url or i),
                    "title": row.get("title"),
                    "url": url,
                    "price": row.get("price"),
                    "raw": {k: v for k, v in row.items() if k not in ("title", "url")},
                }
            )
        return out
