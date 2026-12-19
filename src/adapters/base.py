"""Adapter 基类。约定:
    parse(html, base_url) -> list[dict]   纯函数，不联网，可离线测。
    selftest()                            用 fixtures/ 验证解析逻辑没坏。
"""
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


class ParseError(Exception):
    """响应拿到了，但不是我们要的结构（WAF 页、验证页、接口变更、非法 JSON）。

    抛出它 = 让引擎把本轮计为失败，而不是当成"今天没数据"。
    红队报告 FATAL #2：解析失败曾全部返回 []，健康系统反而报成功。
    """


class Adapter:
    source = "base"

    def parse(self, html: str, base_url: str = "") -> list[dict]:
        raise NotImplementedError

    # ---- 离线自检 ----
    def fixture_path(self) -> Path:
        return FIXTURES / f"{self.source}_sample.html"

    def selftest(self) -> tuple[bool, str]:
        p = self.fixture_path()
        if not p.exists():
            return False, f"缺少 fixture: {p}"
        recs = self.parse(p.read_text(encoding="utf-8"))
        if not recs:
            return False, "解析结果为空"
        missing = [k for k in ("source", "ext_id", "title", "url") if not recs[0].get(k)]
        if missing:
            return False, f"关键字段缺失: {missing}"
        return True, f"OK {len(recs)} 条"
