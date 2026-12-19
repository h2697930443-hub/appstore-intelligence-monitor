"""数据质量报告：一次采集到底好不好，看这个文件就够。

输出 markdown，给非技术的人看。
"""
import time
from pathlib import Path

from . import health, store

ROOT = Path(__file__).resolve().parent.parent


def _pct(n: int, total: int) -> str:
    return f"{n / total * 100:.0f}%" if total else "-"


def build() -> str:
    con = store.connect()
    sources = [r[0] for r in con.execute(
        "SELECT DISTINCT source FROM items ORDER BY source").fetchall()]

    lines = [f"# 数据质量报告", "",
             f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}", ""]

    if not sources:
        lines.append("_库中暂无数据。_")
        return "\n".join(lines)

    lines += ["## 总览", "",
              "| 来源 | 条数 | 有价格 | 有评分 | 有分类 | 最近采集 | 状态 |",
              "|---|---|---|---|---|---|---|"]

    for s in sources:
        total = con.execute("SELECT COUNT(*) FROM items WHERE source=?", (s,)).fetchone()[0]
        price = con.execute("SELECT COUNT(*) FROM items WHERE source=? AND price IS NOT NULL", (s,)).fetchone()[0]
        rating = con.execute("SELECT COUNT(*) FROM items WHERE source=? AND rating IS NOT NULL", (s,)).fetchone()[0]
        cat = con.execute("SELECT COUNT(*) FROM items WHERE source=? AND category IS NOT NULL", (s,)).fetchone()[0]
        last = con.execute("SELECT MAX(last_seen) FROM items WHERE source=?", (s,)).fetchone()[0]
        state = "degraded" if health.is_degraded(s) else "ok"
        lines.append(f"| {s} | {total} | {_pct(price, total)} | {_pct(rating, total)} "
                     f"| {_pct(cat, total)} | {last or '-'} | {state} |")

    lines += ["", "## 字段完整度（全部来源合计）", ""]
    all_total = sum(con.execute("SELECT COUNT(*) FROM items WHERE source=?", (s,)).fetchone()[0]
                    for s in sources)
    for col, name in [("price", "价格"), ("currency", "币种"), ("rating", "评分"),
                      ("stock", "库存"), ("category", "分类")]:
        n = con.execute(f"SELECT COUNT(*) FROM items WHERE {col} IS NOT NULL").fetchone()[0]
        lines.append(f"- {name}：{n}/{all_total}（{_pct(n, all_total)}）")

    lines += ["", "## 价格分布", "",
              "| 来源 | 最低 | 中位 | 最高 |", "|---|---|---|---|"]
    for s in sources:
        row = con.execute(
            "SELECT MIN(price), MAX(price) FROM items WHERE source=? AND price IS NOT NULL",
            (s,)).fetchone()
        med = con.execute(
            "SELECT price FROM items WHERE source=? AND price IS NOT NULL "
            "ORDER BY price LIMIT 1 OFFSET (SELECT COUNT(*)/2 FROM items "
            "WHERE source=? AND price IS NOT NULL)", (s, s)).fetchone()
        if row and row[0] is not None:
            lines.append(f"| {s} | {row[0]} | {med[0] if med else '-'} | {row[1]} |")

    lines += ["", "## 最近运行", "", "| 时间 | 来源 | 结果 | 抓取 | 入库 | 耗时 |",
              "|---|---|---|---|---|---|"]
    for r in health.recent(10):
        ok = "OK" if r.get("ok") else "FAIL"
        lines.append(f"| {r.get('ts','')} | {r.get('source','')} | {ok} "
                     f"| {r.get('fetched','-')} | {r.get('written','-')} "
                     f"| {r.get('ms','-')}ms |")

    rejects = ROOT / "data" / "rejects.jsonl"
    if rejects.exists():
        n = sum(1 for _ in rejects.open())
        lines += ["", f"## 拒收记录", f"累计 {n} 条，见 `data/rejects.jsonl`"]

    con.close()
    return "\n".join(lines)


def write(path: str | Path | None = None) -> Path:
    path = Path(path) if path else ROOT / "data" / "report.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(), encoding="utf-8")
    return path


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    print(write())
