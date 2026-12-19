"""评论 adapter：差评聚类是 ASO 工具里最值钱的功能。

Apple 评论 RSS 一页 50 条，最多 10 页。目标 URL 由库里已有的 app 决定。
"""
import json

from core import store
from .base import Adapter, ParseError

REVIEW = ("https://itunes.apple.com/{country}/rss/customerreviews/"
          "page={page}/id={app_id}/sortBy=mostRecent/json")


class AppreviewsAdapter(Adapter):
    source = "appreview"

    def urls(self, cfg: dict) -> list[str]:
        rows = store.connect().execute(
            """SELECT DISTINCT json_extract(extra,'$.app_id') AS aid,
                              json_extract(extra,'$.country') AS c
               FROM items WHERE source='apps'""").fetchall()

        pairs = [(a, c) for a, c in rows if a and c]
        # 按国家内排名优先，先采最重要的 app
        ranked = store.connect().execute(
            """SELECT json_extract(extra,'$.app_id') AS aid,
                      json_extract(extra,'$.country') AS c,
                      MIN(json_extract(extra,'$.rank')) AS best
               FROM items WHERE source='apps'
               GROUP BY aid, c ORDER BY c, best""").fetchall()

        scored = {(a, c): (b or 999) for a, c, b in ranked if a and c}
        pairs = sorted(set(pairs), key=lambda p: scored.get(p, 999))

        max_apps = cfg.get("max_apps", 20)
        pages = cfg.get("pages", [1])
        countries = cfg.get("countries")
        if countries:
            want = set(countries)
            pairs = [p for p in pairs if p[1] in want]

        urls = []
        for aid, c in pairs[:max_apps]:
            for pg in pages:
                urls.append(REVIEW.format(country=c, page=pg, app_id=aid))
        return urls

    def parse(self, html: str, base_url: str = "") -> list[dict]:
        try:
            data = json.loads(html)
        except json.JSONDecodeError as e:
            raise ParseError(f"非法 JSON（可能是 WAF/验证页）: {e}") from e
        if not isinstance(data, dict) or "feed" not in data:
            raise ParseError(f"顶层缺少 feed keys={list(data)[:5] if isinstance(data, dict) else type(data).__name__}")
        feed = data.get("feed") or {}
        entries = feed.get("entry")
        if entries is None:
            # 合法情况：该应用确实没有评论（Apple 返回 feed 但无 entry）
            return []
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            return []

        app_id, country = self._meta(base_url)

        out = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            # 某些页第一项是 app 本身（无 im:rating），跳过
            rating = (e.get("im:rating") or {}).get("label")
            rid = (e.get("id") or {}).get("label")
            if not rating or not rid:
                continue
            try:
                rv = float(rating)
            except ValueError:
                continue

            title = (e.get("title") or {}).get("label", "")
            content = (e.get("content") or {}).get("label", "")
            author = ((e.get("author") or {}).get("name") or {}).get("label", "")
            updated = (e.get("updated") or {}).get("label", "")
            version = (e.get("im:version") or {}).get("label", "")

            out.append({
                "source": self.source,
                "ext_id": f"{country}:{rid}",
                "title": (title or content[:40] or rid),
                "url": f"https://itunes.apple.com/{country}/review?id={app_id}&type=Apps",
                "rating": rv,
                "extra": {
                    "app_id": app_id,
                    "country": country,
                    "review_id": rid,
                    "author": author,
                    "updated": updated,
                    "app_version": version,
                    "content": content,
                    "content_len": len(content),
                    "vote_sum": (e.get("im:voteSum") or {}).get("label"),
                },
            })
        return out

    @staticmethod
    def _meta(url: str) -> tuple[str, str]:
        """URL 形如 /{country}/rss/customerreviews/page=1/id={app_id}/sortBy=.../json"""
        from urllib.parse import urlparse
        path = [p for p in urlparse(url).path.split("/") if p]
        country = path[0] if path else "unknown"
        app_id = "unknown"
        for seg in path:
            if seg.startswith("id="):
                app_id = seg.split("=", 1)[1]
        return app_id, country
