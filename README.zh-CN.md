# App Store 商业情报监控与覆盖率审计采集引擎（77/77 测试通过）

[English](README.md) | [简体中文](README.zh-CN.md)

## 1. 系统总览

一套基于适配器架构（Adapter Pattern）的 Python 自动化数据采集与变化监控系统，用于持续追踪多国家 Apple App Store 榜单、应用详情版本变更与差评聚类分析，由 **macOS `launchd`** 无人值守定时调度，并配有 **77 项全部通过的自动化测试**。

```mermaid
flowchart LR
    S["macOS launchd 后台定时调度"] --> R["主调度器 (src/run_collect.py)"]
    R --> A1["榜单采集适配器 (src/adapters/apps.py)"]
    R --> A2["应用详情适配器 (src/adapters/appdetail.py)"]
    R --> A3["评论 RSS 适配器 (src/adapters/appreviews.py)"]
    A1 & A2 & A3 --> DB[("SQLite JSON 状态库 + 覆盖率审计")]
    DB --> DIFF["版本变更 Diff 与异常告警"]
```

---

## 2. 数据抓取逻辑与工程亮点拆解

### 步骤一：标准化适配器接口（`src/adapters/base.py`）
- 所有采集源均继承统一 `Adapter` 契约（`urls(cfg)` 生成目标队列 + `parse(raw)` 结构化解析），遇到上游字段变更时主动抛出 `ParseError`，杜绝静默脏数据落库。

### 步骤二：按榜单排名优先调度的评论采集（`src/adapters/appreviews.py`）
- Apple 官方评论 RSS 接口单页返回 50 条、最多 10 页。
- 为最大化有限请求配额的信息价值，`AppreviewsAdapter` 直接通过 SQLite 的 `json_extract(extra, '$.rank')` 按各国家排名升序排列抓取队列，优先采集头部高流量应用的最新差评。

### 步骤三：严格区分「合法空」与「异常空」
- 实测 Apple 公开评论 RSS 在全量库中的实际覆盖率约 **15%**。
- 普通爬虫容易把「无评论」误判为抓取失败导致死循环重试，或把 `429/超时` 误判为「无评论」导致静默丢数。本引擎显式区分 **`legal_empty`（HTTP 200 且接口合法无评论）** 与 **`error_empty`（限流/解析异常，触发重试与健康告警）**。

### 步骤四：无人值守运维
- 通过 macOS `launchd` 服务组（`com.wg.*`）定时运行，配合原子写盘、健康检查与 **77/77 自动化回归测试** 保障长期稳定。

---

## 3. 仓库目录结构

```text
appstore-intelligence-monitor/
├── README.md                      # 英文文档
├── README.zh-CN.md                # 中文文档
└── src/
    ├── run_collect.py             # 采集主入口与运行监控
    └── adapters/
        ├── base.py                # 适配器基类与 ParseError 定义
        ├── apps.py                # 多国家榜单抓取适配器
        ├── appdetail.py           # 应用元数据与版本更新解析器
        └── appreviews.py          # 排名优先的 10 页评论 RSS 采集器
```
