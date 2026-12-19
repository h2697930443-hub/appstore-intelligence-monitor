"""健康记录：每次运行写一行 jsonl。断链、字段缺失、耗时异常都在这里留痕。

me 每次上线第一件事读 health/，5 分钟知道哪里断了。
"""
import json
import time
from pathlib import Path

HEALTH = Path(__file__).resolve().parent.parent / "health"


def record(source: str, **kv) -> dict:
    HEALTH.mkdir(parents=True, exist_ok=True)
    day = time.strftime("%Y-%m-%d")
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "source": source, **kv}
    with open(HEALTH / f"{day}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def recent(n: int = 20) -> list[dict]:
    files = sorted(HEALTH.glob("*.jsonl"))
    rows = []
    for p in files[-3:]:
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    return rows[-n:]


def is_degraded(source: str, threshold: int = 3) -> bool:
    """连续 threshold 次失败 → degraded。"""
    fail_streak = 0
    for r in reversed([x for x in recent(200) if x.get("source") == source]):
        if r.get("ok") is False:
            fail_streak += 1
            if fail_streak >= threshold:
                return True
        else:
            break
    return False
