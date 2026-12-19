"""解析重试：偶发"批量响应缺项"应自动补抓一次，不静默、也不直接判失败。"""
import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from adapters.base import ParseError
from core import engine


class FlakyEngine(engine.Engine):
    """第一次 parse 抛缺项，第二次成功。"""
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.calls = 0

    def fetch(self, url):                     # 不联网
        return "<html>fake</html>"


class FlakyAdapter:
    source = "flaky"
    def __init__(self):
        self.attempts = 0
    def urls(self, cfg):
        return ["http://example.invalid/1"]
    def parse(self, html, base_url=""):
        self.attempts += 1
        if self.attempts == 1:
            raise ParseError("批量响应缺项：请求 50 个，返回 49 个，缺失 1 个")
        return [{"source": "flaky", "ext_id": "x1", "title": "t", "url": "u", "price": 1.0}]


class TestParseRetry(unittest.TestCase):
    def test_retry_recovers(self):
        eng = FlakyEngine(cfg={"name": "t1", "parse_retries": 1, "delay": [0, 0]}, shard="all")
        ad = FlakyAdapter()
        out = eng.run(ad)
        self.assertEqual(ad.attempts, 2, "应该重试一次")
        self.assertEqual(out.get("errors", 0), 0, "重试成功后不应计错误")

    def test_no_retry_when_disabled(self):
        eng = FlakyEngine(cfg={"name": "t2", "parse_retries": 0, "delay": [0, 0]}, shard="all")
        ad = FlakyAdapter()
        out = eng.run(ad)
        self.assertEqual(ad.attempts, 1, "关闭重试时只跑一次")
        self.assertEqual(out.get("errors", 0), 1, "应计一次错误，不能静默")


if __name__ == "__main__":
    unittest.main(verbosity=2)
