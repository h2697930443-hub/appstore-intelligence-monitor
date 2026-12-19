"""第二个 adapter（第一个真实业务源）：App Store 榜单。

数据来源：Apple 官方公开接口，无需登录、无需 key。
    https://itunes.apple.com/{country}/rss/topfreeapplications/limit=100/json

产出字段：排名、应用ID、名称、开发者、分类、价格、币种、图标、商店链接。
价值：App 数据 / ASO / 竞品监控 —— 一个真的有人按月付费的市场。

注意：feed.entry 在只有一条时会退化成 dict 而不是 list，必须兼容。
"""
import json

from .base import Adapter, ParseError

FEEDS = {
    "topfreeapplications": "免费榜",
    "toppaidapplications": "付费榜",
    "topgrossingapplications": "畅销榜",
    "newfreeapplications": "新上架",
}

TEMPLATE = "https://itunes.apple.com/{country}/rss/{feed}/limit={limit}/json"


class AppsAdapter(Adapter):
    source = "apps"

    # ---- 生成目标地址 ----
    def urls(self, cfg: dict) -> list[str]:
        countries = cfg.get("countries", ["cn"])
        feeds = cfg.get("feeds", ["topfreeapplications"])
        limit = cfg.get("limit", 100)
        return [TEMPLATE.format(country=c, feed=f, limit=limit)
                for c in countries for f in feeds]

    # ---- 从 URL 反解出 country / feed，用于打标 ----
    @staticmethod
    def _meta(url: str) -> tuple[str, str]:
        """从 /{country}/rss/{feed}/limit=N/json 里取 country 与 feed。"""
        from urllib.parse import urlparse
        path = [p for p in urlparse(url).path.split("/") if p]
        # path = ['cn', 'rss', 'topfreeapplications', 'limit=100', 'json']
        if len(path) >= 3 and path[1] == "rss":
            return path[0], path[2]
        return "unknown", "unknown"

    @staticmethod
    def _pick_link(e: dict) -> str:
        """link 可能是 dict，也可能是 list（多语言时）。取第一个带 href 的。"""
        raw = e.get("link")
        candidates = raw if isinstance(raw, list) else [raw]
        for c in candidates:
            if isinstance(c, dict):
                href = (c.get("attributes") or {}).get("href")
                if href:
                    return href
        return ""

    def parse(self, html: str, base_url: str = "") -> list[dict]:
        try:
            data = json.loads(html)
        except json.JSONDecodeError as e:
            raise ParseError(f"非法 JSON（可能是 WAF/验证页）: {e}") from e

        if not isinstance(data, dict) or "feed" not in data:
            raise ParseError(f"顶层缺少 feed（结构变更？）keys={list(data)[:5] if isinstance(data, dict) else type(data).__name__}")

        feed = data.get("feed") or {}
        entries = feed.get("entry")
        if entries is None:
            raise ParseError("feed.entry 缺失（榜单为空与结构变更是两回事）")
        if isinstance(entries, dict):          # 只有一条时是 dict
            entries = [entries]
        if not isinstance(entries, list):
            raise ParseError(f"feed.entry 类型异常: {type(entries).__name__}")

        country, feed_name = self._meta(base_url)
        out = []
        for rank, e in enumerate(entries, start=1):
            if not isinstance(e, dict):
                continue
            app_id = ((e.get("id") or {}).get("attributes") or {}).get("im:id") \
                or (e.get("id") or {}).get("label", "")
            if not app_id:
                continue

            name = (e.get("im:name") or {}).get("label", "")
            artist = (e.get("im:artist") or {}).get("label", "")
            cat = ((e.get("category") or {}).get("attributes") or {}).get("label", "")

            price_obj = e.get("im:price") or {}
            price_attr = price_obj.get("attributes") or {}
            try:
                price = float(price_attr.get("amount"))
            except (TypeError, ValueError):
                price = None

            images = e.get("im:image") or []
            icon = ""
            if isinstance(images, list) and images:
                icon = (images[-1] or {}).get("label", "")

            link = self._pick_link(e) or ((e.get("id") or {}).get("label", ""))

            out.append({
                "source": self.source,
                "ext_id": f"{country}:{feed_name}:{app_id}",
                "title": name or app_id,
                "url": link,
                "price": price,
                "currency": price_attr.get("currency"),
                "category": cat or None,
                "extra": {
                    "app_id": app_id,
                    "country": country,
                    "feed": feed_name,
                    "feed_cn": FEEDS.get(feed_name, feed_name),
                    "rank": rank,
                    "artist": artist,
                    "icon": icon,
                },
            })
        return out
