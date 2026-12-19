"""数据质量守卫：每次采集后检查这批数据能不能用。

为什么需要：
    上午发现过一批脏数据 —— 微信在第 41 名，之后一直稳定在 81 名，而 TOP5 几乎没动。
    中间 40 个不可能全换，说明那批排名错位。这类数据如果拿去卖，第一次就砸招牌。

三道检查：
    1. 完整性   —— 每个目标是否解析出合理条数
    2. 间隔     —— 时间点间隔是否在预期内（缺失说明采集断了）
    3. 一致性   —— 与上次相比名次突变是否超阈值（超了标可疑，不直接删）

输出：health 记录 + 可疑名单，供人工复核。
"""
import json
import time
from pathlib import Path

from . import health, store

ROOT = Path(__file__).resolve().parent.parent
SUSPECT = ROOT / "data" / "suspect.jsonl"


def _last_two_points(source: str) -> list[str]:
    con = store.connect()
    rows = con.execute(
        "SELECT DISTINCT ts FROM snapshots WHERE source=? ORDER BY ts DESC LIMIT 2",
        (source,)).fetchall()
    con.close()
    return [r[0] for r in rows]


def check_completeness(source: str, expect_min: int = 50) -> dict:
    """最新时间点的条数是否合理。

    Codex 审查指出：只检查总数会漏判 —— 200 条里缺了 2/4 个榜单仍会通过。
    改为按 country/feed 分组，逐组校验。
    """
    pts = _last_two_points(source)
    if not pts:
        return {"ok": False, "reason": "no_data"}

    con = store.connect()
    rows = con.execute(
        "SELECT ext_id FROM snapshots WHERE source=? AND ts=?", (source, pts[0])).fetchall()
    con.close()

    groups: dict[str, int] = {}
    for (eid,) in rows:
        parts = eid.split(":")
        key = ":".join(parts[:2]) if len(parts) >= 2 else "unknown"
        groups[key] = groups.get(key, 0) + 1

    # 期望的榜单数（由 ext_id 前缀数量推断，或配置）
    expected_groups = 4
    short = {g: n for g, n in groups.items() if n < expect_min}
    ok = (len(groups) >= expected_groups) and not short

    reason = None
    if len(groups) < expected_groups:
        reason = f"missing_feeds:{len(groups)}/{expected_groups}"
    elif short:
        reason = f"short_feed:{list(short.items())[:2]}"

    return {"ok": ok, "count": len(rows), "groups": groups, "ts": pts[0],
            "reason": reason}


def check_staleness(source: str, max_gap_min: int = 50) -> dict:
    """最新时间点距今多久。

    19:37 那次事故：采集在 17:41 停了 2 小时，而 check_interval 只比较「最近两个点」
    之间的间隔（17:11→17:41 = 30 分钟），完全看不出已经断采。
    必须有这一道：拿「现在」和「最新时间点」比。
    """
    con = store.connect()
    row = con.execute("SELECT MAX(ts) FROM snapshots WHERE source=?", (source,)).fetchone()
    con.close()
    if not row or not row[0]:
        return {"ok": False, "reason": "no_data", "stale_min": None}
    try:
        latest = time.mktime(time.strptime(row[0][:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return {"ok": False, "reason": "bad_ts", "stale_min": None}
    stale = round((time.time() - latest) / 60)
    ok = stale <= max_gap_min
    return {"ok": ok, "stale_min": stale, "latest": row[0],
            "reason": None if ok else f"stale:{stale}min"}


def check_interval(source: str, expect_min: int = 30, tolerance: int = 20) -> dict:
    """最近两个时间点的间隔是否在预期内。"""
    pts = _last_two_points(source)
    if len(pts) < 2:
        return {"ok": True, "reason": "only_one_point", "gap_min": None}
    try:
        t1 = time.mktime(time.strptime(pts[0][:19], "%Y-%m-%dT%H:%M:%S"))
        t0 = time.mktime(time.strptime(pts[1][:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return {"ok": False, "reason": "bad_ts"}
    gap = round((t1 - t0) / 60)
    ok = gap <= expect_min + tolerance
    return {"ok": ok, "gap_min": gap,
            "reason": None if ok else f"gap_too_long:{gap}min"}


def check_consistency(source: str, max_shift: int = 15, max_shift_ratio: float = 0.3) -> dict:
    """与上次相比，名次变动是否异常。

    判据不是「有变动就是坏」，而是「变动过大且集中在少数条目」——
    真实榜单变化通常是连续、分散的；错位会导致大量条目同时跳变。
    """
    pts = _last_two_points(source)
    if len(pts) < 2:
        return {"ok": True, "reason": "only_one_point"}

    con = store.connect()
    rows = con.execute("""
        SELECT f.ext_id, f.rank, l.rank, ABS(f.rank - l.rank) AS d
        FROM snapshots f JOIN snapshots l
          ON f.ext_id = l.ext_id AND f.source = l.source
        WHERE f.ts = ? AND l.ts = ? AND f.source = ?
          AND f.rank IS NOT NULL AND l.rank IS NOT NULL
    """, (pts[1], pts[0], source)).fetchall()
    con.close()

    if not rows:
        # Codex 审查：无交集不能一律放行 —— 整批 ID 解析错误也会表现为「无交集」。
        # 只有当两次的点位本身很少（<10）时才视为正常更替。
        con = store.connect()
        n1 = con.execute("SELECT COUNT(*) FROM snapshots WHERE source=? AND ts=?",
                         (source, pts[0])).fetchone()[0]
        n2 = con.execute("SELECT COUNT(*) FROM snapshots WHERE source=? AND ts=?",
                         (source, pts[1])).fetchone()[0]
        con.close()
        if min(n1, n2) < 10:
            return {"ok": True, "reason": "small_sets", "compared": 0}
        return {"ok": False, "reason": f"zero_overlap:{n1}vs{n2}", "compared": 0}

    big = [r for r in rows if r[3] > max_shift]
    ratio = len(big) / len(rows)
    ok = ratio <= max_shift_ratio
    return {
        "ok": ok,
        "compared": len(rows),
        "big_shift": len(big),
        "ratio": round(ratio, 2),
        "worst": max(rows, key=lambda r: r[3])[3],
        "reason": None if ok else f"mass_shift:{len(big)}/{len(rows)}",
        "samples": [{"ext_id": r[0], "from": r[1], "to": r[2]} for r in
                    sorted(big, key=lambda r: -r[3])[:5]],
    }


def check_rank_integrity(source: str) -> dict:
    """分榜单的唯一性、连续性与范围检查（Codex 建议新增）。

    同一 feed 内不该出现重复名次、断号、超出 1..N 的排名。
    """
    pts = _last_two_points(source)
    if not pts:
        return {"ok": False, "reason": "no_data"}

    con = store.connect()
    rows = con.execute(
        "SELECT ext_id, rank FROM snapshots WHERE source=? AND ts=? AND rank IS NOT NULL",
        (source, pts[0])).fetchall()
    con.close()

    groups: dict[str, list[int]] = {}
    for eid, rank in rows:
        parts = eid.split(":")
        key = ":".join(parts[:2]) if len(parts) >= 2 else "unknown"
        groups.setdefault(key, []).append(int(rank))

    problems = []
    for key, ranks in groups.items():
        if len(ranks) != len(set(ranks)):
            dup = len(ranks) - len(set(ranks))
            problems.append(f"dup:{key}={dup}")
        if ranks and (min(ranks) < 1 or max(ranks) > 200):
            problems.append(f"range:{key}={min(ranks)}-{max(ranks)}")
        # 连续性：名次应覆盖 1..max 且不跳号
        if ranks:
            expect = set(range(1, max(ranks) + 1))
            holes = len(expect - set(ranks))
            if holes > 5:
                problems.append(f"holes:{key}={holes}")

    return {"ok": not problems, "groups": len(groups), "reason": problems or None}


def guard(source: str = "apps", expect_min: int = 50) -> dict:
    """跑全部检查。可疑时不删数据，只标记 + 记账。"""
    c0 = check_staleness(source)
    c1 = check_completeness(source, expect_min)
    c2 = check_interval(source)
    c3 = check_consistency(source)
    c4 = check_rank_integrity(source)

    problems = [c["reason"] for c in (c0, c1, c2, c3, c4) if not c["ok"]]
    result = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source": source,
        "ok": not problems,
        "problems": problems,
        "staleness": c0,
        "completeness": c1,
        "interval": c2,
        "consistency": c3,
        "rank_integrity": c4,
    }

    health.record(source, ok=result["ok"], guard=result["problems"] or None,
                  stale_min=c0.get("stale_min"), gap_min=c2.get("gap_min"),
                  big_shift=c3.get("big_shift"))

    if problems:
        SUSPECT.parent.mkdir(parents=True, exist_ok=True)
        with open(SUSPECT, "a", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False) + "\n")

    return result


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT.parent))
    src = sys.argv[1] if len(sys.argv) > 1 else "apps"
    print(json.dumps(guard(src), ensure_ascii=False, indent=2))
