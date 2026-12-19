"""日报与变动计算测试。

历史数据只能靠时间积累，但"算得对不对"不需要等——
这里直接往快照表塞两组人造时间点，验证排名变动、品类趋势、热度三套 SQL。
测试结束后清理，不污染真实库。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import daily, store      # noqa: E402

T1 = "2000-01-01T00:00:00"        # 用远古时间，避免和真实数据混淆
T2 = "2000-01-02T00:00:00"
SRC_APPS = "testapps"
SRC_DETAIL = "testdetail"
SRC_ITEM = "testapps"   # 让 items 与 snapshots 的 source 对齐，便于联表


def _seed():
    con = store.connect()
    with con:
        # 应用元数据（品类、名称）
        for eid, name, cat in [
            ("t:a", "应用A", "效率"),
            ("t:b", "应用B", "效率"),
            ("t:c", "应用C", "游戏"),
            ("t:d", "应用D", "游戏"),
        ]:
            con.execute(
                "INSERT INTO items (source, ext_id, title, url, category, extra) "
                "VALUES (?,?,?,?,?,?)",
                (SRC_ITEM, eid, name, "u", cat, '{"app_id":"%s","country":"cn"}' % eid))
        # 两个时间点：A 升 5 位，B 降 3 位，C 升 1 位，D 持平
        snap = [(T1, SRC_APPS, "t:a", 10), (T2, SRC_APPS, "t:a", 5),
                (T1, SRC_APPS, "t:b", 7),  (T2, SRC_APPS, "t:b", 10),
                (T1, SRC_APPS, "t:c", 20), (T2, SRC_APPS, "t:c", 19),
                (T1, SRC_APPS, "t:d", 30), (T2, SRC_APPS, "t:d", 30)]
        for ts, src, eid, rank in snap:
            con.execute("INSERT INTO snapshots (ts,source,ext_id,rank) VALUES (?,?,?,?)",
                        (ts, src, eid, rank))
        # 详情：a 评分上升、评分数增加
        con.execute("INSERT INTO snapshots (ts,source,ext_id,rating,rating_count) VALUES (?,?,?,?,?)",
                    (T1, SRC_DETAIL, "t:a", 4.0, 1000))
        con.execute("INSERT INTO snapshots (ts,source,ext_id,rating,rating_count) VALUES (?,?,?,?,?)",
                    (T2, SRC_DETAIL, "t:a", 4.3, 1500))
    con.close()


def _cleanup():
    con = store.connect()
    with con:
        con.execute("DELETE FROM snapshots WHERE ext_id LIKE 't:%'")
        con.execute("DELETE FROM items WHERE source=?", (SRC_ITEM,))
    con.close()


class TestDaily(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _cleanup()
        _seed()

    @classmethod
    def tearDownClass(cls):
        _cleanup()

    def test_rank_changes_direction(self):
        """delta > 0 表示名次上升（数字变小）。"""
        rows = daily.rank_changes(days=36500, min_delta=1, limit=50, source=SRC_APPS)
        by_id = {r["ext_id"]: r for r in rows}
        self.assertIn("t:a", by_id, "升 5 位必须被检出")
        self.assertEqual(by_id["t:a"]["delta"], 5)
        self.assertEqual(by_id["t:a"]["prev_rank"], 10)
        self.assertEqual(by_id["t:a"]["now_rank"], 5)
        self.assertIn("t:b", by_id)
        self.assertEqual(by_id["t:b"]["delta"], -3, "下降应为负数")
        self.assertNotIn("t:d", by_id, "持平不该出现")

    def test_min_delta_filters(self):
        rows = daily.rank_changes(days=36500, min_delta=4, limit=50, source=SRC_APPS)
        ids = [r["ext_id"] for r in rows]
        self.assertIn("t:a", ids)          # 变化 5，过线
        self.assertNotIn("t:c", ids)       # 变化 1，被过滤

    def test_name_lookup(self):
        rows = daily.rank_changes(days=36500, min_delta=1, limit=50, source=SRC_APPS)
        row = next(r for r in rows if r["ext_id"] == "t:a")
        self.assertEqual(row["name"], "应用A")

    def test_category_trend(self):
        rows = daily.category_trend(days=36500, limit=20, source=SRC_APPS)
        by_cat = {r["category"]: r for r in rows}
        self.assertIn("效率", by_cat)
        # 效率：a +5, b -3 → 平均 +1.0
        self.assertEqual(by_cat["效率"]["avg_delta"], 1.0)
        self.assertEqual(by_cat["效率"]["up"], 1)
        self.assertEqual(by_cat["效率"]["down"], 1)

    def test_heat_moves(self):
        rows = daily.heat_moves(days=36500, limit=20, source=SRC_DETAIL)
        row = next((r for r in rows if r["ext_id"] == "t:a"), None)
        self.assertIsNotNone(row)
        self.assertEqual(row["delta"], 500)

    def test_rating_moves(self):
        rows = daily.rating_moves(days=36500, min_delta=0.05, limit=20, source=SRC_DETAIL)
        row = next((r for r in rows if r["ext_id"] == "t:a"), None)
        self.assertIsNotNone(row)
        self.assertAlmostEqual(row["delta"], 0.3, places=2)

    def test_report_renders_all_sections(self):
        md = daily.build(days=36500)
        for section in ("## 概览", "## 榜单变动", "## 品类趋势",
                        "## 热度（评分数增长）", "## 数据可信度"):
            self.assertIn(section, md)

    def test_empty_window_is_graceful(self):
        """没有历史数据时必须优雅降级，不能崩。"""
        md = daily.build(days=0)
        self.assertIn("## 概览", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
