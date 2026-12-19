"""存储层：SQLite。upsert 语义，重复采不产生重复行。"""
import json
import sqlite3
from pathlib import Path

DB = Path(__file__).resolve().parent.parent / "data" / "wg.db"

DDL = """
CREATE TABLE IF NOT EXISTS items (
    source     TEXT NOT NULL,
    ext_id     TEXT NOT NULL,
    title      TEXT,
    url        TEXT,
    price      REAL,
    currency   TEXT,
    rating     INTEGER,
    stock      INTEGER,
    category   TEXT,
    extra      TEXT,
    first_seen TEXT DEFAULT (datetime('now')),
    last_seen  TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (source, ext_id)
);
CREATE INDEX IF NOT EXISTS idx_items_source ON items(source);
CREATE INDEX IF NOT EXISTS idx_items_last_seen ON items(last_seen);

CREATE TABLE IF NOT EXISTS snapshots (
    ts        TEXT NOT NULL,
    source    TEXT NOT NULL,
    ext_id    TEXT NOT NULL,
    rank      INTEGER,
    rating    REAL,
    rating_count INTEGER,
    price     REAL,
    version   TEXT
);
CREATE INDEX IF NOT EXISTS idx_snap_key ON snapshots(source, ext_id, ts);
CREATE INDEX IF NOT EXISTS idx_snap_ts  ON snapshots(ts);
"""

COLS = ["source", "ext_id", "title", "url", "price", "currency",
        "rating", "stock", "category", "extra"]


def connect() -> sqlite3.Connection:
    DB.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB)
    con.executescript(DDL)
    return con


def upsert(records: list[dict]) -> int:
    if not records:
        return 0
    con = connect()
    sql = f"""
    INSERT INTO items ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})
    ON CONFLICT(source, ext_id) DO UPDATE SET
        title=excluded.title, url=excluded.url, price=excluded.price,
        currency=excluded.currency, rating=excluded.rating, stock=excluded.stock,
        category=excluded.category, extra=excluded.extra,
        last_seen=datetime('now')
    """
    rows = []
    for r in records:
        row = []
        for c in COLS:
            v = r.get(c)
            if c == "extra" and v is not None:
                v = json.dumps(v, ensure_ascii=False)
            row.append(v)
        rows.append(row)
    with con:
        con.executemany(sql, rows)
    con.close()
    return len(rows)


def snapshot(records: list[dict], ts: str | None = None) -> int:
    """把本次采集的关键指标追加进时间序列表。这是护城河，只增不改。"""
    if not records:
        return 0
    import time as _t
    ts = ts or _t.strftime("%Y-%m-%dT%H:%M:%S")
    con = connect()
    rows = []
    for r in records:
        ex = r.get("extra") or {}
        if isinstance(ex, str):
            try:
                ex = json.loads(ex)
            except json.JSONDecodeError:
                ex = {}
        rows.append((
            ts, r.get("source"), r.get("ext_id"),
            ex.get("rank"), r.get("rating"), ex.get("rating_count"),
            r.get("price"), ex.get("version"),
        ))
    with con:
        con.executemany(
            "INSERT INTO snapshots (ts,source,ext_id,rank,rating,rating_count,price,version) "
            "VALUES (?,?,?,?,?,?,?,?)", rows)
    con.close()
    return len(rows)


def history(source: str, ext_id: str, limit: int = 100) -> list[dict]:
    """某个对象的历史轨迹。"""
    con = connect()
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM snapshots WHERE source=? AND ext_id=? ORDER BY ts DESC LIMIT ?",
        (source, ext_id, limit)).fetchall()]
    con.close()
    return rows


def movers(days: int = 1) -> list[dict]:
    """排名变动最大的对象：昨日 vs 最近一次。"""
    con = connect()
    sql = """
    WITH t AS (
      SELECT source, ext_id, ts, rank,
             ROW_NUMBER() OVER (PARTITION BY source, ext_id ORDER BY ts DESC) rn
      FROM snapshots WHERE rank IS NOT NULL
    )
    SELECT a.source, a.ext_id, a.rank AS now_rank, b.rank AS prev_rank,
           (b.rank - a.rank) AS delta, a.ts AS now_ts, b.ts AS prev_ts
    FROM t a JOIN t b ON a.source=b.source AND a.ext_id=b.ext_id
    WHERE a.rn=1 AND b.rn=2 AND a.source='apps'
    ORDER BY ABS(b.rank - a.rank) DESC LIMIT 20
    """
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(sql).fetchall()]
    con.close()
    return rows


def stats(source: str | None = None) -> dict:
    con = connect()
    if source:
        n = con.execute("SELECT COUNT(*) FROM items WHERE source=?", (source,)).fetchone()[0]
    else:
        n = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    con.close()
    return {"total": n}
