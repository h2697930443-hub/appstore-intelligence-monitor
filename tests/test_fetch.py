"""请求层测试：重试策略、退避、连接复用、出口粘滞。全部离线。"""
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.engine import Engine, FetchError, DEFAULT_UA   # noqa: E402

CFG = {"name": "t", "url_template": "http://example.com/{page}", "pages": [1]}


def mk(**kw):
    cfg = dict(CFG); cfg.update(kw)
    e = Engine(cfg)
    e.offline = False
    return e


class TestBackoff(unittest.TestCase):
    def test_full_jitter_within_bounds(self):
        e = mk(backoff_cap=10, backoff_base=1)
        for attempt in range(6):
            for _ in range(20):
                v = e._backoff(attempt)
                self.assertGreaterEqual(v, 0.0)
                self.assertLessEqual(v, 10.0)

    def test_backoff_does_not_exceed_cap(self):
        e = mk(backoff_cap=3)
        self.assertLessEqual(max(e._backoff(10) for _ in range(50)), 3.0)


class TestRetryAfter(unittest.TestCase):
    def _err(self, value):
        e = urllib.error.HTTPError("http://x", 429, "slow down", {"Retry-After": value}, None)
        return e

    def test_parses_seconds(self):
        self.assertEqual(Engine._retry_after(self._err("7")), 7.0)

    def test_clamps_absurd_value(self):
        self.assertEqual(Engine._retry_after(self._err("99999")), 300.0)

    def test_missing_header_returns_none(self):
        e = urllib.error.HTTPError("http://x", 429, "slow", {}, None)
        self.assertIsNone(Engine._retry_after(e))

    def test_non_numeric_returns_none(self):
        self.assertIsNone(Engine._retry_after(self._err("Wed, 21 Oct 2026 07:28:00 GMT")))


class TestConnectionReuse(unittest.TestCase):
    def test_same_host_reuses_opener(self):
        e = mk()
        self.assertIs(e._opener("a.com"), e._opener("a.com"))

    def test_different_hosts_get_different_openers(self):
        e = mk()
        self.assertIsNot(e._opener("a.com"), e._opener("b.com"))

    def test_proxy_sticky_per_host(self):
        e = mk(proxies=["p1:1", "p2:2", "p3:3"])
        first = e._proxy_for("a.com")
        for _ in range(20):
            self.assertEqual(e._proxy_for("a.com"), first,
                             "同一 host 反复换出口 = 同查询跨 IP 重放，必被识别")

    def test_rotate_changes_proxy(self):
        e = mk(proxies=["p1:1", "p2:2", "p3:3", "p4:4"])
        before = e._proxy_for("a.com")
        seen = set()
        for _ in range(30):
            e._rotate_proxy("a.com")
            seen.add(e._proxy_for("a.com"))
        self.assertTrue(seen - {before}, "被限流后应能切换出口")


class TestNonRetryable(unittest.TestCase):
    def test_403_raises_immediately(self):
        e = mk(retries=5)
        def boom(req, timeout=None):
            raise urllib.error.HTTPError("http://x", 403, "Forbidden", {}, None)
        e._opener = lambda host: MagicMock(open=boom)  # type: ignore
        with self.assertRaises(FetchError):
            e.fetch("http://x/a")

    def test_414_raises_immediately(self):
        e = mk(retries=5)
        def boom(req, timeout=None):
            raise urllib.error.HTTPError("http://x", 414, "URI Too Long", {}, None)
        e._opener = lambda host: MagicMock(open=boom)  # type: ignore
        with self.assertRaises(FetchError):
            e.fetch("http://x/a")


class TestUA(unittest.TestCase):
    def test_default_ua_is_honest(self):
        """红队 #4：不许伪装成具体浏览器版本。"""
        self.assertNotIn("Chrome/", DEFAULT_UA)
        self.assertNotIn("AppleWebKit", DEFAULT_UA)


if __name__ == "__main__":
    unittest.main(verbosity=2)
