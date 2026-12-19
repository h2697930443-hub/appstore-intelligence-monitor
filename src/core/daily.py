"""每日简报：把一天的采集结果压成一条能看完的消息。

1 概览 / 2 榜单变动 / 3 新进榜 / 4 品类趋势 / 5 评分异动 / 6 热度 / 7 可信度

关键实现约束：不能用全表最早/最晚时间做比较 —— 某个对象中途断更或新进时会算不出来。
每个对象必须各自取窗口内的最早与最晚两个时间点。
"""
import sqlite3
import time
from pathlib import Path

from . import health, store

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MIN_DELTA = 1          # 真实变化往往只有 1-2 位，门槛设 3 会全部看不见


def _window(days: int) -> str:
    return f"-{int(days)} days"


def _conn():
    con = store.connect()
    con.row_factory = sqlite3.Row
    return con


def rank_changes(days: int = 1, min_delta: int | None = None, limit: int = 15,
                 source: str = "apps") -> list[dict]:
    """delta > 0 表示名次上升（数字变小）。"""
    min_delta = DEFAULT_MIN_DELTA if min_delta is None else min_delta
    con = _conn()
    rows = con.execute("""
        WITH b AS (
          SELECT ext_id, MIN(ts) AS t0, MAX(ts) AS t1
          FROM snapshots
          WHERE source=?1 AND rank IS NOT NULL AND ts >= datetime('now', ?2)
          GROUP BY ext_id HAVING t0 <> t1
        )
        SELECT b.ext_id, f.rank AS prev_rank, l.rank AS now_rank,
               (f.rank - l.rank) AS delta
        FROM b
        JOIN snapshots f ON f.ext_id=b.ext_id AND f.ts=b.t0 AND f.source=?1
        JOIN snapshots l ON l.ext_id=b.ext_id AND l.ts=b.t1 AND l.source=?1
        WHERE ABS(f.rank - l.rank) >= ?3
        ORDER BY ABS(f.rank - l.rank) DESC LIMIT ?4
    """, (source, _window(days), min_delta, limit)).fetchall()
    con.close()
    return [{"ext_id": r["ext_id"], "prev_rank": r["prev_rank"],
             "now_rank": r["now_rank"], "delta": r["delta"],
             "name": _app_name(r["ext_id"])} for r in rows]


def new_entries(days: int = 1, limit: int = 10, source: str = "apps") -> list[dict]:
    con = _conn()
    rows = con.execute("""
        WITH b AS (
          SELECT ext_id, MIN(ts) AS t0, MAX(ts) AS t1
          FROM snapshots
          WHERE source=?1 AND rank IS NOT NULL AND ts >= datetime('now', ?2)
          GROUP BY ext_id
        )
        SELECT b.ext_id, s.rank
        FROM b JOIN snapshots s ON s.ext_id=b.ext_id AND s.ts=b.t1 AND s.source=?1
        WHERE b.t0 = b.t1
        ORDER BY s.rank LIMIT ?3
    """, (source, _window(days), limit)).fetchall()
    con.close()
    return [{"ext_id": r["ext_id"], "rank": r["rank"], "name": _app_name(r["ext_id"])}
            for r in rows]


def rating_moves(days: int = 1, min_delta: float = 0.05, limit: int = 8,
                 source: str = "appdetail") -> list[dict]:
    con = _conn()
    rows = con.execute("""
        WITH b AS (
          SELECT ext_id, MIN(ts) AS t0, MAX(ts) AS t1
          FROM snapshots
          WHERE source=?1 AND rating IS NOT NULL AND ts >= datetime('now', ?2)
          GROUP BY ext_id HAVING t0 <> t1
        )
        SELECT f.ext_id, f.rating AS prev, l.rating AS now,
               (l.rating - f.rating) AS delta, l.rating_count
        FROM b
        JOIN snapshots f ON f.ext_id=b.ext_id AND f.ts=b.t0 AND f.source=?1
        JOIN snapshots l ON l.ext_id=b.ext_id AND l.ts=b.t1 AND l.source=?1
        WHERE ABS(l.rating - f.rating) >= ?3
        ORDER BY ABS(l.rating - f.rating) DESC LIMIT ?4
    """, (source, _window(days), min_delta, limit)).fetchall()
    con.close()
    return [{"ext_id": r["ext_id"], "name": _app_name(r["ext_id"]),
             "prev": r["prev"], "now": r["now"],
             "delta": round(r["delta"], 2), "count": r["rating_count"]} for r in rows]


def heat_moves(days: int = 1, limit: int = 8, source: str = "appdetail") -> list[dict]:
    con = _conn()
    rows = con.execute("""
        WITH b AS (
          SELECT ext_id, MIN(ts) AS t0, MAX(ts) AS t1
          FROM snapshots
          WHERE source=?1 AND rating_count IS NOT NULL AND ts >= datetime('now', ?2)
          GROUP BY ext_id HAVING t0 <> t1
        )
        SELECT f.ext_id, f.rating_count AS prev, l.rating_count AS now,
               (l.rating_count - f.rating_count) AS delta
        FROM b
        JOIN snapshots f ON f.ext_id=b.ext_id AND f.ts=b.t0 AND f.source=?1
        JOIN snapshots l ON l.ext_id=b.ext_id AND l.ts=b.t1 AND l.source=?1
        WHERE l.rating_count > f.rating_count
        ORDER BY (l.rating_count - f.rating_count) DESC LIMIT ?3
    """, (source, _window(days), limit)).fetchall()
    con.close()
    return [{"ext_id": r["ext_id"], "name": _app_name(r["ext_id"]),
             "prev": r["prev"], "now": r["now"], "delta": r["delta"]} for r in rows]


def category_trend(days: int = 1, limit: int = 10, source: str = "apps") -> list[dict]:
    con = _conn()
    rows = con.execute("""
        WITH b AS (
          SELECT ext_id, MIN(ts) AS t0, MAX(ts) AS t1
          FROM snapshots
          WHERE source=?1 AND rank IS NOT NULL AND ts >= datetime('now', ?2)
          GROUP BY ext_id HAVING t0 <> t1
        ), chg AS (
          SELECT b.ext_id, (f.rank - l.rank) AS delta
          FROM b
          JOIN snapshots f ON f.ext_id=b.ext_id AND f.ts=b.t0 AND f.source=?1
          JOIN snapshots l ON l.ext_id=b.ext_id AND l.ts=b.t1 AND l.source=?1
        )
        SELECT i.category, COUNT(*) AS n, AVG(chg.delta) AS avg_delta,
               SUM(CASE WHEN chg.delta > 0 THEN 1 ELSE 0 END) AS up,
               SUM(CASE WHEN chg.delta < 0 THEN 1 ELSE 0 END) AS down
        FROM chg JOIN items i ON i.ext_id=chg.ext_id AND i.source=?1
        WHERE i.category IS NOT NULL
        GROUP BY i.category
        ORDER BY avg_delta DESC LIMIT ?3
    """, (source, _window(days), limit)).fetchall()
    con.close()
    return [{"category": r["category"], "n": r["n"],
             "avg_delta": round(r["avg_delta"] or 0, 1),
             "up": r["up"], "down": r["down"]} for r in rows]


def _app_name(ext_id: str) -> str:
    con = store.connect()
    row = con.execute(
        "SELECT title FROM items WHERE ext_id=? LIMIT 1", (ext_id,)).fetchone()
    con.close()
    return row[0] if row else ext_id.split(":")[-1]


def review_coverage() -> dict:
    """评论覆盖率 = 有评论的应用 / 榜单应用总数。衡量数据源能力边界，不是采集质量。"""
    con = store.connect()
    with_data = con.execute(
        "SELECT COUNT(DISTINCT json_extract(extra,'$.app_id')) FROM items "
        "WHERE source='appreview' AND json_extract(extra,'$.app_id') IS NOT NULL").fetchone()[0]
    universe = con.execute(
        "SELECT COUNT(DISTINCT json_extract(extra,'$.app_id')) FROM items "
        "WHERE source='apps' AND json_extract(extra,'$.country')='cn'").fetchone()[0]
    con.close()
    return {"probed": universe or 0, "with_data": with_data or 0}


def build(days: int = 1) -> str:
    con = store.connect()
    counts = dict(con.execute(
        "SELECT source, COUNT(*) FROM items GROUP BY source").fetchall())
    snap_n = con.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    snap_points = con.execute("SELECT COUNT(DISTINCT ts) FROM snapshots").fetchone()[0]
    con.close()

    last = health.recent(1)
    last_ok = "OK" if (last and last[0].get("ok")) else ("FAIL" if last else "无记录")
    degraded = [r.get("source") for r in last if r.get("degraded")]

    L = [f"# 每日简报 · {time.strftime('%Y-%m-%d %H:%M')}", ""]

    L += ["## 概览", "",
          f"- 库存：榜单 {counts.get('apps',0)} · 详情 {counts.get('appdetail',0)} · "
          f"评论 {counts.get('appreview',0)}",
          f"- 历史：{snap_n} 条快照 / {snap_points} 个时间点",
          f"- 最近采集：{last_ok}" + (f"（降级：{degraded}）" if degraded else ""),
          "", f"_统计窗口：最近 {days} 天_", ""]

    L += ["## 榜单变动", ""]
    changes = rank_changes(days)
    if changes:
        L += ["| 应用 | 原名次 | 现名次 | 变化 |", "|---|---|---|---|"]
        for c in changes:
            arrow = f"↑{c['delta']}" if c["delta"] > 0 else f"↓{abs(c['delta'])}"
            L.append(f"| {c['name'][:24]} | {c['prev_rank']} | {c['now_rank']} | {arrow} |")
    else:
        L.append("_窗口内无明显名次变动（历史不够深或榜单稳定）_")

    L += ["", "## 新进榜", ""]
    new = new_entries(days)
    L += [f"- {a['name'][:30]}（第 {a['rank']} 名）" for a in new] or ["_无_"]

    L += ["", "## 品类趋势", ""]
    cats = category_trend(days)
    if cats:
        L += ["| 品类 | 样本 | 平均名次变化 | 上升 | 下降 |", "|---|---|---|---|---|"]
        for c in cats:
            L.append(f"| {c['category'][:16]} | {c['n']} | {c['avg_delta']:+.1f} "
                     f"| {c['up']} | {c['down']} |")
    else:
        L.append("_数据不足_")

    L += ["", "## 评分异动", ""]
    moves = rating_moves(days)
    if moves:
        for m in moves:
            L.append(f"- {m['name'][:24]}：{m['prev']} → {m['now']}（{m['delta']:+.2f}，"
                     f"{m['count'] or 0:,} 人评分）")
    else:
        L.append("_无_")

    L += ["", "## 热度（评分数增长）", ""]
    heat = heat_moves(days)
    if heat:
        for h in heat:
            L.append(f"- {h['name'][:24]}：+{h['delta']:,} 人评分（{h['prev']:,} → {h['now']:,}）")
    else:
        L.append("_无_")

    L += ["", "## 数据可信度", ""]
    cov = review_coverage()
    if cov["probed"]:
        pct = cov["with_data"] / cov["probed"] * 100
        L.append(f"- 评论覆盖率：{cov['with_data']}/{cov['probed']}（{pct:.0f}%）"
                 f" —— Apple 只对部分应用开放评论接口")
    rej = ROOT / "data" / "rejects.jsonl"
    if rej.exists():
        n = sum(1 for _ in rej.open())
        L.append(f"- 累计拒收：{n} 条（见 data/rejects.jsonl）")
    L.append("")

    return "\n".join(L)


def write(days: int = 1, path=None) -> Path:
    path = Path(path) if path else ROOT / "data" / "daily.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(days), encoding="utf-8")
    return path


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    print(write())
