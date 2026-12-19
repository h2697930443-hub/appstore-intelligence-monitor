"""通用 JSON 接口采集器：配置驱动，接 REST/公开 API 类需求。

适用：行情接口、开放平台 API、后台 JSON 接口、链上 RPC 聚合——凡是「返回 JSON 数组」的源。
对 Hyperliquid 那种可以直接用；对需要分页的接口用 page 配置循环。

配置：

    CONFIG = {
        "source": "demoapi",
        "items_path": "data.list",              # 点号路径，取值到数组
        "fields": {
            "title": "name",                     # 字符串 = 源字段名（可点号）
            "price": {"path": "price.value", "type": "price"},
            "id":    {"path": "sku", "type": "text"},
            "url":   {"template": "https://example.com/p/{id}", "type": "text"},
        },
        "required": ["title", "id"],
    }

跟 listing.py 同样的契约：纯函数、不联网、结构不对抛 ParseError。
"""
from __future__ import annotations

import json
import re

from .base import Adapter, ParseError

PRICE_RE = re.compile(r"(\d+(?:\.\d+)?)")


def dig(obj, path: str):
    """按 'a.b.c' 取值，取不到返回 None。支持列表下标，如 'data.0.items'。"""
    if not path:
        return obj
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


class JsonApiAdapter(Adapter):
    source = "jsonapi"
    CONFIG: dict = {}

    def parse(self, text: str, base_url: str = "") -> list[dict]:
        cfg = self.CONFIG
        if not cfg or "fields" not in cfg:
            raise ParseError("JsonApiAdapter 缺少 CONFIG.fields")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            head = (text or "")[:120].replace("\n", " ")
            raise ParseError(f"不是合法 JSON（{exc}）: {head}") from exc

        items = dig(payload, cfg.get("items_path", ""))
        if items is None:
            raise ParseError(f"items_path={cfg.get('items_path')!r} 取不到值，接口结构可能变了")
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list):
            raise ParseError(f"items 不是数组，是 {type(items).__name__}")

        required = cfg.get("required", ["title", "id"])
        out = []
        for i, item in enumerate(items):
            row: dict = {}
            for name, spec in cfg["fields"].items():
                if isinstance(spec, str):
                    row[name] = dig(item, spec)
                    continue
                if "template" in spec:
                    try:
                        row[name] = spec["template"].format(**{k: dig(item, s) for k, s in (spec.get("vars") or {}).items()})
                    except Exception:  # noqa: BLE001
                        row[name] = None
                    continue
                val = dig(item, spec.get("path", ""))
                kind = spec.get("type")
                if kind == "price":
                    m = PRICE_RE.search(str(val)) if val is not None else None
                    row[name] = float(m.group(1)) if m else None
                elif kind == "int":
                    try:
                        row[name] = int(float(val))
                    except (TypeError, ValueError):
                        row[name] = None
                elif kind == "text":
                    row[name] = re.sub(r"\s+", " ", str(val)).strip() if val is not None else None
                else:
                    row[name] = val

            missing = [k for k in required if row.get(k) in (None, "", [])]
            if missing:
                raise ParseError(f"第 {i+1} 条缺必填字段 {missing}")

            out.append(
                {
                    "source": cfg.get("source", self.source),
                    "ext_id": str(row.get("id") or i),
                    "title": row.get("title"),
                    "url": row.get("url") or "",
                    "price": row.get("price"),
                    "raw": {k: v for k, v in row.items() if k not in ("title", "url", "id", "price")},
                }
            )
        if not out:
            raise ParseError("接口返回空数组：可能是真的没数据，也可能是参数不对，需要人看一眼")
        return out
