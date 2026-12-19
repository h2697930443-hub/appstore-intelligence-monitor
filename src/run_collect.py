#!/usr/bin/env python3
"""一键采集。用法:
    python3 run_collect.py books            # 联网采
    python3 run_collect.py books --offline  # 离线自检
    SHARD=me python3 run_collect.py books   # 分片
"""
import importlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from core.engine import Engine           # noqa: E402


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "books"
    offline = "--offline" in sys.argv
    shard = os.environ.get("SHARD", "all")

    cfg = json.loads((ROOT / "config" / f"{name}.json").read_text())
    mod = importlib.import_module(f"adapters.{name}")
    adapter = getattr(mod, f"{name.capitalize()}Adapter")()

    if offline:
        ok, msg = adapter.selftest()
        print(f"[selftest] {name}: {msg}")
        sys.exit(0 if ok else 1)

    eng = Engine(cfg, shard=shard)
    row = eng.run(adapter)
    print(json.dumps(row, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
