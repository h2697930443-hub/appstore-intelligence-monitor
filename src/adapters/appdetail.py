"""应用详情 adapter：从已采到的榜单里取 app_id，批量拉 Apple lookup。

这是把「榜单快照」变成「可卖数据」的关键一步：
    评分 / 评分数 / 版本 / 更新日期 / 体积 / 内购提示 —— ASO 与竞品监控真正需要的字段。

输入不是写死的 URL，而是库里已有的 apps 记录 —— 所以目标列表由库决定。
"""
import json

from core import store
from .base import Adapter, ParseError

LOOKUP = "https://itunes.apple.com/lookup?id={ids}&country={country}"
BATCH = 50           # 每批 50，单次 payload ~0.5MB，过快过大会被限流


class AppdetailAdapter(Adapter):
    source = "appdetail"

    # ---- 从库里已有的 app_id 生成目标 ----
    def urls(self, cfg: dict) -> list[str]:
        rows = store.connect().execute(
            """SELECT DISTINCT json_extract(extra,'$.app_id') AS aid,
                              json_extract(extra,'$.country') AS c
               FROM items WHERE source='apps'""").fetchall()
        pairs = [(a, c) for a, c in rows if a and c]
        if not pairs:
            return []

        by_country: dict[str, list[str]] = {}
        for aid, c in pairs:
            by_country.setdefault(c, [])
            if aid not in by_country[c]:
                by_country[c].append(aid)

        countries = cfg.get("countries") or list(by_country)
        urls = []
        for c in countries:
            ids = by_country.get(c)
            if not ids:
                continue
            for i in range(0, len(ids), BATCH):
                urls.append(LOOKUP.format(ids=",".join(ids[i:i + BATCH]), country=c))
        return urls

    # ---- 解析 ----
    def parse(self, html: str, base_url: str = "") -> list[dict]:
        try:
            data = json.loads(html)
        except json.JSONDecodeError as e:
            raise ParseError(f"非法 JSON（可能是 WAF/验证页）: {e}") from e
        if "results" not in data:
            raise ParseError(f"顶层缺少 results（结构变更？）keys={list(data)[:5]}")
        results = data.get("results") or []
        if not isinstance(results, list):
            raise ParseError(f"results 类型异常: {type(results).__name__}")

        country = self._country(base_url)
        app_ids = self._ids_from_url(base_url)
        out = []

        for r in results:
            if not isinstance(r, dict):
                continue
            app_id = str(r.get("trackId") or "")
            if not app_id:
                continue
            c = country

            rating = r.get("averageUserRating")
            rating_count = r.get("userRatingCount")
            out.append({
                "source": self.source,
                "ext_id": f"{c}:{app_id}",
                "title": r.get("trackName") or app_id,
                "url": r.get("trackViewUrl") or "",
                "price": r.get("price"),
                "currency": r.get("currency"),
                "rating": round(float(rating), 2) if isinstance(rating, (int, float)) else None,
                "stock": int(rating_count) if isinstance(rating_count, (int, float)) else None,
                "category": r.get("primaryGenreName"),
                "extra": {
                    "app_id": app_id,
                    "country": c,
                    "seller": r.get("sellerName"),
                    "version": r.get("version"),
                    "updated": r.get("currentVersionReleaseDate"),
                    "rating_count": rating_count,
                    "rating_current_version": r.get("averageUserRatingForCurrentVersion"),
                    "rating_count_current": r.get("userRatingCountForCurrentVersion"),
                    "genres": r.get("genres"),
                    "size_bytes": r.get("fileSizeBytes"),
                    "min_os": r.get("minimumOsVersion"),
                    "age_rating": r.get("contentAdvisoryRating"),
                    "formatted_price": r.get("formattedPrice"),
                    "release_notes": (r.get("releaseNotes") or "")[:500],
                },
            })
        # FATAL #3：请求了 N 个 id 却只回来 M 个，过去直接 pass 掉，
        # 缺失的应用永久静默丢失。这里必须报错，让引擎计失败并告警。
        if app_ids:
            returned = {r["extra"]["app_id"] for r in out}
            missing = app_ids - returned
            if missing:
                raise ParseError(
                    f"批量响应缺项：请求 {len(app_ids)} 个，返回 {len(returned)} 个，"
                    f"缺失 {len(missing)} 个，例：{sorted(missing)[:5]}")
        return out

    @staticmethod
    def _qs(url: str) -> dict:
        from urllib.parse import urlparse, parse_qs
        return parse_qs(urlparse(url).query)

    @classmethod
    def _country(cls, url: str) -> str:
        return (cls._qs(url).get("country") or ["unknown"])[0]

    @classmethod
    def _ids_from_url(cls, url: str) -> set[str]:
        raw = (cls._qs(url).get("id") or [""])[0]
        return {i for i in raw.split(",") if i}
