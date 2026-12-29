[한국어](README.md) | **English**

# recruit_crawler

| Field | Value |
| :--- | :--- |
| Project | `recruit_crawler` |
| Version | `0.1.0` |
| Runtime | Python >= 3.10 (`httpx`, `pydantic` v2, `beautifulsoup4`, `defusedxml`, `click`, `rich`, `PyYAML`) |
| License | MIT License |
| Purpose | Compliance-first recruitment metadata crawler framework for official open APIs and reproducible local demos |
| Core Principles | Compliance-by-code, metadata-only normalization, offline reproducibility |

---

## 1. Background and Objectives

Scraping private commercial job boards introduces terms-of-service risks, copyright exposure, frequent DOM breakage, and non-reproducible behavior caused by IP blocks or rate limits.

`recruit_crawler` excludes unofficial private job-board scrapers and focuses on verifiable pipeline engineering using official public APIs/feeds and a built-in local mock target server:

- Enforce `robots.txt` (RFC 9309 semantics) and per-domain rate limits inside the HTTP client layer rather than relying on documentation alone.
- Isolate upstream failures, detect schema drift, and track incremental posting state idempotently across runs.
- Provide a single-command offline demonstration requiring no external API keys.

---

## 2. Scope and Exclusions

| Category | Item | Details |
| :--- | :--- | :--- |
| In-Scope (Track A) | Official APIs and feeds | Korean Public Data Portal recruitment OpenAPI (optional `PUBLIC_DATA_API_KEY`), Greenhouse Public Job Board API, Lever Public Postings API, RSS 2.0 / Atom feeds |
| In-Scope (Track B) | Built-in local sandbox | Pure-stdlib `ThreadingHTTPServer` on `127.0.0.1` simulating `robots.txt` disallows, `429`/`503` flakiness, broken HTML layouts, `ETag`/`304`, and mock OpenAPI/ATS endpoints |
| In-Scope | Normalized schema | Metadata-only `JobPosting` model (title, company, location, department, employment type, posted/expiry dates, tags, source URL) |
| Out-of-Scope | Private job-board scraping | No unofficial scrapers for commercial platforms that restrict automated collection |
| Out-of-Scope | Authenticated scraping | No login flows, session cookies, or private API access |
| Out-of-Scope | Protection bypasses | No CAPTCHA, WAF, or anti-bot evasion logic |
| Out-of-Scope | Full-text mirroring | No storage or redistribution of copyrighted full job description bodies |

---

## 3. Risks and Code-Level Mitigations

| Risk Area | Root Cause | Mitigation in Code | Verification |
| :--- | :--- | :--- | :--- |
| Legal / ToS | Fetching disallowed paths, anonymous bots | `RobotsTxtGuard` (RFC 9309, fail-closed) and explicit `User-Agent` enforced inside `PoliteHttpClient` | `test_robots_guard.py`, integration test (`admin_hits=0`) |
| Server Load | Burst traffic, redundant full downloads | `DomainRateLimiter` (`Crawl-Delay`, `Retry-After`) and `ETag`/`Last-Modified` conditional GET (`304`) | `test_rate_limiter_and_breaker.py`, Pass 2 cache hits |
| Cascading Failure | Upstream latency spikes, repeated `5xx` | `DomainCircuitBreaker` (`CLOSED`/`OPEN`/`HALF_OPEN`), exponential backoff with jitter, `asyncio.Semaphore` | `test_sandbox_pipeline.py` (`429` -> `503` -> `200`) |
| Parser Breakage | Upstream HTML/JSON layout drift | `DriftDetector` flags parse failure rate >= threshold (default 20%), dead-letter isolation, suppresses false `CLOSED` transitions on drift | `test_state_store_and_drift.py`, `sandbox_drifted` |
| XML Attacks | Malicious entities in external feeds | `defusedxml.ElementTree` replaces stdlib XML parser | `test_connectors_and_parsers.py` |
| Duplication / Copyright | Body mirroring, duplicate rows | Metadata-only `JobPosting` schema and `(source, external_id)` + SHA-256 `content_hash` state reconciliation | `SqliteStateStore` unit tests, Pass 2 `UNCHANGED` |

---

## 4. Architecture

```mermaid
flowchart TD
    CLI["CLI / YAML Config"] --> Runner["CrawlerPipeline (asyncio.Semaphore)"]
    Runner --> Fetcher["PoliteHttpClient"]

    subgraph Compliance["Compliance & Resilience Layer"]
        CB["DomainCircuitBreaker"]
        Robots["RobotsTxtGuard (RFC 9309)"]
        RL["DomainRateLimiter (Crawl-Delay / Retry-After)"]
        Cache["HttpConditionalCache (ETag / 304)"]
    end

    Fetcher --> CB --> Robots --> RL --> Cache

    subgraph Connectors["Source Connectors"]
        OA["PublicDataOpenApiConnector"]
        GH["GreenhousePublicConnector"]
        LV["LeverPublicConnector"]
        RSS["RssJobConnector (defusedxml)"]
        SB["SandboxHtmlConnector"]
    end

    Fetcher --> Connectors
    Connectors --> Parse["Normalizer (JobPosting Pydantic v2)"]
    Parse --> Drift["DriftDetector"]
    Parse --> DLQ["DeadLetterRecord"]
    Drift --> State["SqliteStateStore (NEW/UPDATED/UNCHANGED/CLOSED)"]
    State --> Sinks["Sinks (Console / JSONL / SQLite)"]
    DLQ --> Sinks
```

| Layer | Path | Responsibility |
| :--- | :--- | :--- |
| Core | `src/recruit_crawler/core/` | `JobPosting` model, `SourceConnector`/`Sink` interfaces, exceptions, settings loader |
| Compliance | `src/recruit_crawler/compliance/` | Per-origin cached `robots.txt` enforcement and per-domain request spacing |
| Fetcher | `src/recruit_crawler/fetcher/` | `DomainCircuitBreaker`, `HttpConditionalCache`, and `PoliteHttpClient` |
| Connectors | `src/recruit_crawler/connectors/` | Public Data OpenAPI, Greenhouse, Lever, RSS/Atom, Sandbox HTML adapters, registry |
| Pipeline | `src/recruit_crawler/pipeline/` | `CrawlerPipeline`, `SqliteStateStore`, `DriftDetector` |
| Sinks | `src/recruit_crawler/sinks/` | JSONL/JSON report writer, SQLite sink, ASCII-safe Rich console summary |
| Observability | `src/recruit_crawler/observability/` | Structured JSON / pretty logging and run metrics |
| Sandbox | `src/recruit_crawler/sandbox/` | Built-in local mock job board server (`ThreadingHTTPServer`) |

Additional design notes (Korean): [docs/architecture.md](docs/architecture.md), [docs/ethical-crawling.md](docs/ethical-crawling.md).

---

## 5. Key Specifications

| Area | Component | Specification |
| :--- | :--- | :--- |
| Compliance | `RobotsTxtGuard` | Per-origin `asyncio.Lock` cache; `200` enforces rules, `4xx` (except `429`) allows, `429`/`5xx`/errors fail closed; custom float `Crawl-delay` parser |
| Rate Control | `DomainRateLimiter` | Per-domain async lock enforcing `max(default_min_delay, crawl_delay)` plus `429 Retry-After` penalties (seconds or HTTP-date) |
| Fault Isolation | `DomainCircuitBreaker` | Transitions `CLOSED` -> `OPEN` at failure threshold -> `HALF_OPEN` after recovery timeout -> `CLOSED` on success |
| Bandwidth Saving | `HttpConditionalCache` | Canonical URL key (sorted query params) storing `ETag`/`Last-Modified` for `304 Not Modified` revalidation |
| Incremental Diff | `SqliteStateStore` | Classifies `NEW`, `UPDATED`, `UNCHANGED`, and `CLOSED` via `dedup_key()` and SHA-256 `content_hash()` |
| Drift Detection | `DriftDetector` | Flags `drift_detected=True` when `failed_items / raw_items >= threshold` (default `0.2`) and blocks `CLOSED` transitions |
| Optional API Key | `PublicDataOpenApiConnector` | Raises `ConnectorConfigError` when `PUBLIC_DATA_API_KEY` is unset; pipeline skips that source cleanly |
| Observability | `SourceMetrics`, `RunReport` | Tracks requests, `304` hits, robots blocks, retries, diff counts, failures, drift flag, and latency (`duration_ms`) |

---

## 6. Installation and Usage

### 6.1 Setup

```powershell
# Windows PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

```bash
# macOS / Linux
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

If dependencies are already installed globally, run directly with `PYTHONPATH=src python -m recruit_crawler ...`.

### 6.2 Two-Pass Sandbox Demo (No API Key Required)

```bash
recruit-crawler sandbox-demo --output-dir output/sandbox_demo
```

This command starts the local `127.0.0.1` mock server and executes two consecutive passes:

- **Pass 1 (Initial Crawl)**: blocks `/admin/private-jobs` via `robots.txt` (`admin_hits=0`), recovers from `429` -> `503` -> `200`, flags `DRIFT DETECTED` (67% failure rate) with dead-letter isolation on `sandbox_drifted`, normalizes RSS/Greenhouse/Lever/mock OpenAPI, and skips `public_data_no_key` cleanly.
- **Pass 2 (Revalidation)**: hits `ETag` `304 Not Modified` cache (8 hits) and classifies existing records as `UNCHANGED`.
- Writes `postings.jsonl`, `dead_letters.jsonl`, `run_report.json`, and `state.db` under `output/sandbox_demo/`.
- Note: `PoliteHttpClient(..., trust_env=False)` is used for local sandbox runs so corporate/CI `HTTP_PROXY` settings do not intercept loopback requests.

### 6.3 Korean Public Data Portal OpenAPI (Optional)

1. Request an API key from `data.go.kr` for the official recruitment OpenAPI.
2. Export the environment variable (see `.env.example`):

```powershell
# Windows PowerShell
$env:PUBLIC_DATA_API_KEY="YOUR_API_KEY"
```

```bash
# macOS / Linux
export PUBLIC_DATA_API_KEY="YOUR_API_KEY"
```

3. Validate configuration and execute:

```bash
recruit-crawler validate-config --config configs/sources.example.yaml
recruit-crawler run --config configs/sources.example.yaml --output-dir output/live
```

When `PUBLIC_DATA_API_KEY` is unset, `validate-config` reports `NOT SET - will skip` and `run` skips only that source without failing the pipeline.

---

## 7. Testing and Verification

```powershell
# Standard library unittest (no dev extras required)
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v

# Linting and pytest (with dev extras)
ruff check src tests
pytest -v
```

| Check | Command / Target | Observed Result |
| :--- | :--- | :--- |
| Unit & integration tests | `python -m unittest discover -s tests -v` | 14/14 tests passed (`OK`) |
| Config validation | `validate-config --config configs/sources.example.yaml` | Valid schema; reports optional key status |
| `robots.txt` enforcement | `SandboxJobBoardServer` `admin_hits` | `0` (blocked before HTTP request) |
| Retry recovery | `sandbox_flaky` (`429` -> `503` -> `200`) | Recovered after 2 retries |
| Schema drift detection | `sandbox_drifted` (2 failed / 3 raw) | `DRIFT DETECTED` (67%), 2 dead letters, siblings unaffected |
| Conditional GET & idempotency | `sandbox-demo` Pass 2 | 8 `304 Not Modified` hits, 0 new, all existing `UNCHANGED` |

---

## 8. Directory Structure

```text
recruit_crawler/
├── src/recruit_crawler/
│   ├── core/            # JobPosting model, interfaces, exceptions, config loader
│   ├── compliance/      # RobotsTxtGuard, DomainRateLimiter
│   ├── fetcher/         # PoliteHttpClient, DomainCircuitBreaker, HttpConditionalCache
│   ├── connectors/      # OpenAPI, Greenhouse, Lever, RSS, Sandbox HTML, registry
│   ├── pipeline/        # CrawlerPipeline, SqliteStateStore, DriftDetector
│   ├── sinks/           # JsonlSink, SqliteSink, ConsoleReportSink
│   ├── observability/   # JSON / pretty logging formatters
│   ├── sandbox/         # Built-in mock job board server (ThreadingHTTPServer)
│   └── cli.py           # CLI (sandbox-demo, run, validate-config, sandbox-serve)
├── configs/
│   └── sources.example.yaml
├── docs/
│   ├── architecture.md
│   └── ethical-crawling.md
├── tests/
│   ├── fixtures/        # Offline HTML/XML/JSON parser samples
│   ├── unit/            # Unit tests
│   └── integration/     # End-to-end sandbox server tests
├── .github/workflows/ci.yml
├── README.md
└── README.en.md
```

---

## 9. License and Notice

Released under the [MIT License](LICENSE). Intended for portfolio and educational use. When connecting to external APIs or feeds, users are responsible for complying with each provider's terms of service, rate limits, and `robots.txt` policies.
