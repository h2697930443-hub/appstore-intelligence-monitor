# Automated App Store Intelligence Monitor & Coverage-Audited Scraper (77/77 Tests)

[English](README.md) | [简体中文](README.zh-CN.md)

## 1. System Overview

A modular, adapter-driven Python scraping and monitoring pipeline designed to track Apple App Store top charts, app metadata diffs, release velocity, and negative-review clustering across multiple countries—running unattended via **macOS `launchd`** daemons and verified by **77/77 automated tests**.

```mermaid
flowchart LR
    S["macOS launchd Scheduler"] --> R["Orchestrator (src/run_collect.py)"]
    R --> A1["Apps Chart Adapter (src/adapters/apps.py)"]
    R --> A2["App Detail Adapter (src/adapters/appdetail.py)"]
    R --> A3["Reviews RSS Adapter (src/adapters/appreviews.py)"]
    A1 & A2 & A3 --> DB[("SQLite JSON Store + Coverage Audit")]
    DB --> DIFF["State Diff & Anomaly Alerts"]
```

---

## 2. How Data Scraping & Quality Auditing Work

### Step 1: Pluggable Adapter Contract (`src/adapters/base.py`)
- Every data source implements a clean `Adapter` interface (`urls(cfg)` + `parse(raw)`), raising structured `ParseError` exceptions on schema drift instead of failing silently.

### Step 2: Rank-Prioritized Crawl Queue (`src/adapters/appreviews.py`)
- Apple's public customer-review RSS feed returns 50 reviews per page (up to 10 pages per app/country).
- Rather than crawling blindly, `AppreviewsAdapter` queries the SQLite `items` table via `json_extract(extra, '$.rank')` and prioritizes top-ranked apps per country first so high-signal negative-review clusters are captured before rate limits kick in.

### Step 3: Honest Coverage Auditing (`legal_empty` vs. `error_empty`)
- Empirically, Apple's public review RSS endpoint returns populated feeds for roughly **~15%** of smaller or newly listed apps.
- A naive scraper treats empty responses as failures (causing infinite retries) or treats HTTP errors as empty reviews (silently losing data). This pipeline strictly separates **`legal_empty`** (valid HTTP 200 with zero RSS entries) from **`error_empty`** (network/429/parse failure requiring retry and alert).

### Step 4: Unattended Production Operations
- Deployed as scheduled macOS `launchd` agents (`com.wg.*`) with atomic file writes, health probes, and **77/77 passing tests**.

---

## 3. Reproduce Tests Locally (Zero External Dependencies)

```bash
git clone https://github.com/h2697930443-hub/appstore-intelligence-monitor.git
cd appstore-intelligence-monitor
PYTHONPATH=src python3 -m unittest discover -s tests
```

Verified on Python 3.15 (`Ran 77 tests in 2.08s — OK`) using offline public HTML/JSON fixtures under `fixtures/`.

---

## 4. Repository Structure

```text
appstore-intelligence-monitor/
├── README.md                      # English documentation
├── README.zh-CN.md                # Chinese documentation
├── config/
│   └── books.json                 # Sample crawl config for books adapter tests
├── fixtures/                      # Offline public HTML/JSON fixtures for CI & buyers
├── tests/                         # 8 unittest suites (77/77 passing)
└── src/
    ├── run_collect.py             # Main collection runner & telemetry
    ├── core/                      # Engine, retry, guard, health, store, reporting
    └── adapters/
        ├── base.py                # Base Adapter contract & ParseError
        ├── apps.py                # Top-chart rankings scraper
        ├── appdetail.py           # App metadata & version-change parser
        ├── appreviews.py          # Rank-prioritized 10-page RSS review crawler
        ├── books.py               # Reference books.toscrape.com adapter
        ├── listing.py             # Generic listing adapter
        └── jsonapi.py             # Generic JSON API adapter
```
