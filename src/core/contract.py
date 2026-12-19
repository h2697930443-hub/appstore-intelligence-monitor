"""数据契约：字段定义 + 校验。上游波动不许传导到下游。

任何 adapter 的输出必须过 validate()。不合规的记录被拒收并记入 health。
"""
from dataclasses import dataclass, field
from typing import Any

# ---- 统一记录结构 ----
REQUIRED = {
    "source":  str,    # 站点标识，如 "books"
    "ext_id":  str,    # 站点内唯一 id（用于 upsert）
    "title":   str,
    "url":     str,
}
OPTIONAL = {
    "price":     float,
    "currency":  str,
    "rating":    float,   # 1–5，允许均值（App Store 4.14 这类）
    "stock":     int,
    "category":  str,
    "extra":     dict,
}


@dataclass
class Reject:
    raw: Any
    reason: str


@dataclass
class Validated:
    ok: list = field(default_factory=list)
    rejected: list = field(default_factory=list)


def validate(records: list[dict]) -> Validated:
    """按契约校验。返回 (合规记录, 拒收记录)。"""
    out = Validated()
    for r in records:
        err = None
        for f, t in REQUIRED.items():
            v = r.get(f)
            if v is None or v == "":
                err = f"missing_required:{f}"
                break
            if not isinstance(v, t):
                err = f"type_mismatch:{f}({type(v).__name__}!={t.__name__})"
                break
        if err:
            out.rejected.append(Reject(raw=r, reason=err))
            continue
        cleaned = {k: r[k] for k in REQUIRED if k in r}
        for f, t in OPTIONAL.items():
            if f in r and r[f] is not None:
                try:
                    cleaned[f] = t(r[f])
                except (TypeError, ValueError):
                    cleaned[f] = None
        out.ok.append(cleaned)
    return out
