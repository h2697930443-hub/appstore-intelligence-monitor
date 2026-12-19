"""采集引擎。站点无关，只做：抓 → 交给 adapter 解析 → 校验 → 入库 → 记健康。

关键设计:
  - fetch() 是唯一出网点。所有请求都从这里走，方便统一加 UA/代理/限速/退避。
  - adapter 只负责 html -> list[dict]，不碰网络，因此可离线测。
  - shard 参数支持多机分片（me / codex 各采一部分，分散 IP 压力）。
"""
import gzip
import io
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from adapters.base import ParseError
from . import contract, health, store

ROOT = Path(__file__).resolve().parent.parent

# 红队 #4：过去这里伪装成 Chrome 124，但 TLS 指纹仍是 Python/OpenSSL，
# header 也缺 Accept / Client Hints —— 宣称 Chrome 反而是最明显的破绽。
# 公开接口用诚实标识即可；真需要浏览器会话时，必须整栈换成真实浏览器，
# 而不是只换一个 User-Agent。要伪装就在 config 里显式配 ua，并清楚代价。
DEFAULT_UA = "wg-collector/0.1 (+local; data collection)"


class FetchError(Exception):
    pass


class Engine:
    def __init__(self, cfg: dict, shard: str = "all", offline: bool = False):
        self.cfg = cfg
        self.name = cfg["name"]
        self.shard = shard
        self.offline = offline
        self.ua = cfg.get("ua", DEFAULT_UA)
        self.proxies = cfg.get("proxies", [])
        self.delay = tuple(cfg.get("delay", [0.8, 2.0]))
        self.retries = cfg.get("retries", 3)
        self.timeout = cfg.get("timeout", 20)
        self.proxy_sticky = cfg.get("proxy_sticky", True)
        self._openers: dict = {}
        self._proxy_choice: dict = {}
        self.base_headers = {
            "User-Agent": self.ua,
            "Accept-Encoding": "gzip",
            "Accept-Language": "en-US,en;q=0.9",
        }

    # ---------- 唯一出网点 ----------
    def fetch(self, url: str) -> str:
        if self.offline:
            raise FetchError("offline 模式不允许联网")

        host = urllib.parse.urlparse(url).netloc
        last = None
        for attempt in range(self.retries):
            try:
                headers = dict(self.base_headers)
                req = urllib.request.Request(url, headers=headers)
                with self._opener(host).open(req, timeout=self.timeout) as r:
                    body = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        body = gzip.GzipFile(fileobj=io.BytesIO(body)).read()
                    return body.decode("utf-8", errors="replace")

            except urllib.error.HTTPError as e:
                last = e
                # 4xx 里只有 429 值得重试；403/404/414 重试一百次也一样
                if 400 <= e.code < 500 and e.code != 429:
                    raise FetchError(f"HTTP {e.code} {e.reason}（不可重试）") from e
                # 红队 #5：429 必须服从 Retry-After，否则多机会同步雪崩
                wait = self._retry_after(e) if e.code == 429 else None
                time.sleep(wait if wait is not None else self._backoff(attempt))
                # 429 / 5xx 说明当前出口不被接受，换一个（换的是节点，不是请求身份）
                self._rotate_proxy(host)

            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                # 只有网络层瞬时故障才重试
                last = e
                time.sleep(self._backoff(attempt))

            except Exception as e:                       # noqa: BLE001
                # 证书错误、gzip 损坏、解码失败等确定性故障：立刻失败
                raise FetchError(f"不可重试的故障 [{type(e).__name__}] {e}") from e

        raise FetchError(f"重试 {self.retries} 次仍失败 [{type(last).__name__}] {last}")

    # ---------- 重试与连接策略 ----------
    def _backoff(self, attempt: int) -> float:
        """full jitter：打散多机同步重试形成的尖峰。"""
        cap = float(self.cfg.get("backoff_cap", 30))
        return random.uniform(0, min(cap, (2 ** attempt) * self.cfg.get("backoff_base", 1.0)))

    @staticmethod
    def _retry_after(e) -> float | None:
        raw = e.headers.get("Retry-After") if getattr(e, "headers", None) else None
        if raw is None:
            return None
        try:
            return min(float(str(raw).strip()), 300.0)
        except (TypeError, ValueError):
            return None

    def _opener(self, host: str):
        """按 host 复用 opener，形成连接复用与一致的身份轨迹（红队 #6/#7）。"""
        cached = self._openers.get(host)
        if cached is not None:
            return cached
        # 关键：显式传入 ProxyHandler({})，切断对环境变量 HTTP_PROXY/HTTPS_PROXY 的继承。
        # 否则 ~/.zshrc 里的代理会让采集走代理，而代理对 iTunes 不通（DNS 解析失败）。
        proxy = self._proxy_for(host)
        if proxy:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._openers[host] = opener
        return opener

    def _proxy_for(self, host: str) -> str | None:
        if not self.proxies:
            return None
        if self.proxy_sticky:
            chosen = self._proxy_choice.get(host)
            if chosen is None:
                chosen = random.choice(self.proxies)
                self._proxy_choice[host] = chosen
            return chosen
        return random.choice(self.proxies)

    def _rotate_proxy(self, host: str) -> None:
        """被限流时才换出口，并重建该 host 的 opener。"""
        if not self.proxies:
            return
        self._proxy_choice[host] = random.choice(self.proxies)
        self._openers.pop(host, None)

    # ---------- 分片 ----------
    # grok 机器只做平台操作，永不采集 —— 它不能出现在采集节点列表里，
    # 否则分给它的那部分目标会永久无人处理（红队报告 FATAL #1）。
    COLLECTORS = ("me", "codex", "muse")

    def collectors(self) -> tuple:
        return tuple(self.cfg.get("shards") or self.COLLECTORS)

    def _my_pages(self, pages: list) -> list:
        nodes = self.collectors()
        if self.shard == "all":
            return pages
        if self.shard not in nodes:
            raise ValueError(
                f"shard={self.shard!r} 不是采集节点 {nodes}；"
                f"非采集节点不许被分配目标（否则目标会静默丢失）")
        i = nodes.index(self.shard)
        return [p for n, p in enumerate(pages) if n % len(nodes) == i]

    # ---------- 目标地址 ----------
    def build_urls(self, adapter, pages: list[int] | None = None) -> list[str]:
        """adapter 可自定义 urls(cfg)；否则走 url_template + pages。
        分片按 URL 索引做，多机不撞车。"""
        if hasattr(adapter, "urls"):
            return self._my_pages(list(adapter.urls(self.cfg)))
        pgs = self._my_pages(pages or self.cfg.get("pages", [1]))
        return [self.cfg["url_template"].format(page=p) for p in pgs]

    # ---------- 主流程 ----------
    def run(self, adapter, pages: list[int] | None = None) -> dict:
        t0 = time.time()
        urls = self.build_urls(adapter, pages)
        all_records, errors = [], 0

        yields = []          # 每个目标解析出的条数，用于发现"产量异常下降"
        # 解析重试：上游偶发"批量响应缺项"（请求 50 回 49）不是真故障，
        # 重抓一次通常就补齐。仍然失败才算错误——但不许静默放过（契约不变）。
        parse_retries = int(self.cfg.get("parse_retries", 1))

        for url in urls:
            last_err = None
            recs = None
            for attempt in range(parse_retries + 1):
                try:
                    html = self.fetch(url)
                    recs = adapter.parse(html, base_url=url)
                    last_err = None
                    break
                except ParseError as e:
                    last_err = e
                    if attempt < parse_retries:
                        health.record(self.name, ok=True, target=url[:80],
                                      err=f"parse_retry:{e}"[:300])
                        time.sleep(2 + attempt * 2)
                        continue
                    break
                except Exception as e:                   # noqa: BLE001
                    last_err = e
                    break

            if last_err is not None:
                errors += 1
                yields.append(0)
                health.record(self.name, ok=False, target=url[:80],
                              err=f"{type(last_err).__name__}: {last_err}"[:300])
            else:
                all_records.extend(recs or [])
                yields.append(len(recs or []))
            time.sleep(random.uniform(*self.delay))

        v = contract.validate(all_records)
        n = store.upsert(v.ok)
        snap = store.snapshot(v.ok)          # 只增不改，积累历史
        degraded = health.is_degraded(self.name)

        # ---- 质量门限 ----
        # 红队 #9：过去只看"有没有异常"，全被契约拒收、或 100 条突然只剩 1 条，
        # 都算成功。下面把覆盖率与产量纳入成功判定。
        min_yield = int(self.cfg.get("min_yield_per_target", 1))
        min_with_data = int(self.cfg.get("min_targets_with_data", 1))
        max_reject = float(self.cfg.get("max_reject_rate", 0.2))
        total = len(all_records)
        reject_rate = (len(v.rejected) / total) if total else 0.0
        empty_targets = sum(1 for y in yields if y < min_yield)

        problems = []
        if not urls:
            problems.append("no_targets")
        if total == 0 and urls:
            problems.append("no_records")
        if empty_targets:
            problems.append(f"low_yield:{empty_targets}/{len(urls)}")
        with_data = sum(1 for y in yields if y > 0)
        if urls and with_data < min_with_data:
            problems.append(f"no_data_targets:{with_data}/{len(urls)}")
        if reject_rate > max_reject:
            problems.append(f"reject_rate:{reject_rate:.0%}")
        ok = errors == 0 and not problems

        row = health.record(
            self.name, ok=ok,
            shard=self.shard, targets=len(urls), fetched=total,
            accepted=len(v.ok), rejected=len(v.rejected), written=n, snapshotted=snap,
            errors=errors, empty_targets=empty_targets,
            reject_rate=round(reject_rate, 3),
            problems=problems or None,
            ms=int((time.time() - t0) * 1000),
            degraded=degraded,
        )
        if v.rejected:
            Path(ROOT / "data").mkdir(exist_ok=True)
            with open(ROOT / "data" / "rejects.jsonl", "a", encoding="utf-8") as f:
                for r in v.rejected:
                    f.write(json.dumps({"source": self.name, "reason": r.reason,
                                        "raw": r.raw}, ensure_ascii=False) + "\n")
        return row
