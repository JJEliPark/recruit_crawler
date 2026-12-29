**한국어** | [English](README.en.md)

# recruit_crawler 기술 개요서

| 항목 | 내용 |
| :--- | :--- |
| 프로젝트명 | `recruit_crawler` |
| 버전 | `0.1.0` |
| 실행 환경 | Python 3.10 이상 (`httpx`, `pydantic` v2, `beautifulsoup4`, `defusedxml`, `click`, `rich`, `PyYAML`) |
| 라이선스 | MIT License |
| 문서 목적 | 채용 공고 메타데이터 수집 프레임워크의 설계 기준, 리스크 통제 방식 및 검증 결과 보고 |
| 핵심 원칙 | Compliance-by-Code (준수 사항의 코드 강제화), 메타데이터 최소화, 오프라인 재현성 확보 |

---

## 1. 추진 배경 및 목적

- 기존 민간 채용 플랫폼 대상 스크래핑 방식은 이용약관 위반 소지, 저작권 분쟁 위험, DOM 구조 변경에 따른 잦은 장애, IP 차단으로 인한 실행 재현성 저하 문제를 수반함
- 본 프로젝트는 비공식 수집 대상을 전면 배제하고, 공식 공개 API·피드와 내장 로컬 목업 서버만을 활용하여 법적 리스크 없이 수집 파이프라인 설계 역량을 검증하는 것을 목적으로 함
- 주요 달성 목표:
  - HTTP 클라이언트 계층에서 `robots.txt` 준수 및 요청 빈도 제한을 강제 적용
  - 장애 전파 차단, 증분 상태 판별, 스키마 변경 감지를 포함한 수집 엔진 모듈화
  - API 키 없이 단일 명령어로 전체 시나리오를 재현할 수 있는 검증 환경 제공

---

## 2. 설계 범위 및 제외 기준

| 구분 | 항목 | 상세 내용 |
| :--- | :--- | :--- |
| 포함 (Track A) | 공식·공개 API 및 피드 | 공공데이터포털 채용정보 OpenAPI (`PUBLIC_DATA_API_KEY` 선택 연동), Greenhouse Public Job Board API, Lever Public Postings API, RSS 2.0 / Atom 피드 |
| 포함 (Track B) | 내장 로컬 Sandbox 서버 | 순수 표준 라이브러리(`ThreadingHTTPServer`) 기반 `127.0.0.1` 목업 서버 (`robots.txt` 차단 경로, `429`/`503` 장애, 손상된 HTML, `ETag`/`304`, Mock OpenAPI 포함) |
| 포함 | 데이터 모델 | 제목, 회사명, 근무지, 부서, 고용형태, 게시일·마감일, 태그, 원본 URL 등 메타데이터 한정 정규화 (`JobPosting`) |
| 제외 | 민간 플랫폼 비공식 수집 | 사람인·잡코리아·원티드 등 이용약관상 자동 수집 제한 가능성이 있는 민간 플랫폼 파서 미포함 |
| 제외 | 인증 우회 및 비공개 접근 | 로그인 세션·쿠키 기반 비공개 엔드포인트 호출 기능 배제 |
| 제외 | 보안 메커니즘 우회 | CAPTCHA, WAF, Anti-bot 탐지 우회 로직 미구현 |
| 제외 | 공고 본문 재배포 | 저작권 보호 대상인 채용 공고 본문 전문 저장 및 재배포 미수행 |

---

## 3. 주요 리스크 및 코드 레벨 대응 방안

| 리스크 구분 | 발생 요인 | 시스템 대응 방안 | 검증 수단 |
| :--- | :--- | :--- | :--- |
| 법적·약관 리스크 | 허용되지 않은 경로 수집, 식별 불가 요청 | `RobotsTxtGuard`(RFC 9309, fail-closed) 및 명시적 `User-Agent` 전송을 `PoliteHttpClient` 내부에 강제 적용 | `test_robots_guard.py`, 통합 테스트(`admin_hits=0`) |
| 대상 서버 과부하 | 단시간 집중 요청, 동일 리소스 반복 조회 | `DomainRateLimiter`(`Crawl-Delay`, `Retry-After` 반영) 및 `ETag`/`Last-Modified` 조건부 GET(`304`) 적용 | `test_rate_limiter_and_breaker.py`, Pass 2 캐시 히트 검증 |
| 장애 전파 | 특정 도메인 지연·`5xx` 연속 발생 | `DomainCircuitBreaker`(`CLOSED`/`OPEN`/`HALF_OPEN`), 지수 백오프+Jitter, `asyncio.Semaphore` 동시성 제한 | `test_sandbox_pipeline.py` (`429`→`503`→`200` 복구) |
| 파서 오동작 | 상위 HTML/JSON 스키마 변경 | `DriftDetector`로 실패율 임계치(기본 20%) 초과 감지, 실패 레코드 Dead-Letter 격리, Drift 발생 시 기존 공고 오탐 `CLOSED` 차단 | `test_state_store_and_drift.py`, `sandbox_drifted` 시나리오 |
| XML 보안 취약점 | 외부 RSS/Atom 피드 XXE 공격 | 표준 `xml.etree` 대신 `defusedxml.ElementTree` 사용 | `test_connectors_and_parsers.py` |
| 저작권 및 중복 적재 | 본문 저장 및 반복 실행 시 중복 생성 | 메타데이터 스키마(`JobPosting`) 제한 및 `(source, external_id)` + SHA-256 `content_hash` 기반 상태 관리 | `SqliteStateStore` 단위 테스트 및 Pass 2 `UNCHANGED` 검증 |

---

## 4. 시스템 아키텍처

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

| 계층 | 모듈 경로 | 주요 책임 |
| :--- | :--- | :--- |
| Core | `src/recruit_crawler/core/` | 표준 모델(`JobPosting`), 추상 인터페이스(`SourceConnector`, `Sink`), 예외 계층, 설정 로더 |
| Compliance | `src/recruit_crawler/compliance/` | origin별 `robots.txt` 캐시·판정(`RobotsTxtGuard`), 도메인별 요청 간격 제어(`DomainRateLimiter`) |
| Fetcher | `src/recruit_crawler/fetcher/` | `CircuitBreaker`, `HttpConditionalCache`, 재시도·백오프를 통합한 단일 HTTP 진입점(`PoliteHttpClient`) |
| Connectors | `src/recruit_crawler/connectors/` | OpenAPI, Greenhouse, Lever, RSS/Atom, Sandbox HTML 어댑터 및 YAML 레지스트리 |
| Pipeline | `src/recruit_crawler/pipeline/` | 비동기 실행 오케스트레이션(`CrawlerPipeline`), 증분 상태 저장소(`SqliteStateStore`), Drift 감지(`DriftDetector`) |
| Sinks | `src/recruit_crawler/sinks/` | JSONL/JSON 리포트 출력, SQLite 영속화, ASCII 기반 콘솔 요약 테이블 출력 |
| Observability | `src/recruit_crawler/observability/` | 구조화 JSON 로그 포매터 및 실행 메트릭 집계 |
| Sandbox | `src/recruit_crawler/sandbox/` | 로컬 통합 검증용 목업 채용 서버 (`ThreadingHTTPServer`) |

상세 설계 명세: [docs/architecture.md](docs/architecture.md) / 윤리·준수 정책: [docs/ethical-crawling.md](docs/ethical-crawling.md)

---

## 5. 핵심 기능 명세

| 영역 | 구성 요소 | 상세 사양 |
| :--- | :--- | :--- |
| 준수 강제 | `RobotsTxtGuard` | origin별 `asyncio.Lock` 기반 1회 조회·캐시, `200` 규칙 적용, `4xx`(`429` 제외) 허용, `429`/`5xx`/네트워크 오류 시 fail-closed, 소수점 `Crawl-delay` 직접 파싱 |
| 속도 제어 | `DomainRateLimiter` | 도메인별 독립 락, `max(default_min_delay, crawl_delay)` 간격 유지, `429 Retry-After`(초 또는 HTTP-date) 패널티 반영 |
| 장애 격리 | `DomainCircuitBreaker` | 도메인별 연속 실패 임계치 도달 시 `OPEN` 전환, 복구 대기 시간 경과 후 `HALF_OPEN` 탐침, 성공 시 `CLOSED` 복귀 |
| 트래픽 절감 | `HttpConditionalCache` | 정규화 URL(정렬된 쿼리 포함) 기준 `ETag`/`Last-Modified` 저장, `304 Not Modified` 수신 시 캐시 본문 재사용 |
| 증분 판별 | `SqliteStateStore` | `dedup_key` 및 `content_hash`(SHA-256) 비교를 통한 `NEW`/`UPDATED`/`UNCHANGED`/`CLOSED` 상태 전이 관리 |
| 변경 감지 | `DriftDetector` | `failed_items / raw_items >= threshold`(기본 `0.2`) 조건 충족 시 `drift_detected=True` 설정 및 기존 활성 공고 `CLOSED` 전환 보류 |
| API 키 격리 | `PublicDataOpenApiConnector` | 지정 환경변수(`PUBLIC_DATA_API_KEY`) 미설정 시 `ConnectorConfigError` 발생, 파이프라인에서 해당 소스만 `SKIPPED` 처리 |
| 관측성 | `SourceMetrics`, `RunReport` | 요청 수, `304` 히트 수, `robots.txt` 차단 수, 재시도 수, 신규/변경/동일/마감/실패 건수, Drift 여부, 소요 시간(ms) 집계 |

---

## 6. 설치 및 실행 절차

### 6.1 환경 구성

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

- 의존 패키지가 사전 설치된 환경에서는 패키지 설치 없이 `PYTHONPATH=src python -m recruit_crawler ...` 형태로 즉시 실행 가능

### 6.2 Sandbox 2-Pass 데모 실행 (API 키 불필요)

```powershell
recruit-crawler sandbox-demo --output-dir output/sandbox_demo
```

- 실행 시 내장 목업 서버(`127.0.0.1`)를 기동하여 Pass 1(초기 수집)과 Pass 2(`ETag`/`304` 재수집)를 연속 수행함
- Pass 1 검증 항목: `robots.txt` 차단(`admin_hits=0`), `429`→`503`→`200` 재시도 복구, `sandbox_drifted` 실패율 67% 감지 및 Dead-Letter 격리, OpenAPI 키 미설정 시 `SKIPPED` 처리
- Pass 2 검증 항목: `ETag` 조건부 요청 기반 `304 Not Modified` 8건 히트 및 기존 항목 `UNCHANGED` 판별
- 생성 산출물: `output/sandbox_demo/postings.jsonl`, `dead_letters.jsonl`, `run_report.json`, `state.db`
- 참고: 로컬 Sandbox 실행 시 환경 변수 `HTTP_PROXY` 영향을 배제하기 위해 `PoliteHttpClient(..., trust_env=False)` 설정이 적용됨

### 6.3 공공데이터포털 OpenAPI 연동 (선택)

1. 공공데이터포털(`data.go.kr`)에서 채용정보 OpenAPI 활용 신청 및 인증키 발급
2. `.env.example` 참조하여 환경 변수 등록

```powershell
# Windows PowerShell
$env:PUBLIC_DATA_API_KEY="YOUR_API_KEY"
```

```bash
# macOS / Linux
export PUBLIC_DATA_API_KEY="YOUR_API_KEY"
```

3. 설정 유효성 검증 및 실행

```bash
recruit-crawler validate-config --config configs/sources.example.yaml
recruit-crawler run --config configs/sources.example.yaml --output-dir output/live
```

- `PUBLIC_DATA_API_KEY` 미설정 상태에서도 오류 중단 없이 해당 소스만 건너뛰며 `validate-config` 출력에서 `NOT SET - will skip`으로 표시됨

---

## 7. 테스트 및 검증 결과

### 실행 명령

```powershell
# 단위 및 통합 테스트 (표준 unittest)
$env:PYTHONPATH="src"
python -m unittest discover -s tests -v

# 정적 점검 및 pytest (dev extras 설치 시)
ruff check src tests
pytest -v
```

### 최근 검증 결과 요약

| 검증 항목 | 실행 기준 | 결과 |
| :--- | :--- | :--- |
| 단위·통합 테스트 | `python -m unittest discover -s tests -v` | 14건 전체 통과 (`OK`) |
| 설정 파일 검증 | `validate-config --config configs/sources.example.yaml` | 정상 통과 (4개 소스 파싱 및 `PUBLIC_DATA_API_KEY` 미설정 감지) |
| `robots.txt` 차단 | `SandboxJobBoardServer` `admin_hits` | `0`건 (HTTP 요청 전 차단 확인) |
| 장애 복구 | `sandbox_flaky` (`429`→`503`→`200`) | 재시도 2회 후 정상 수집 완료 |
| 스키마 변경 감지 | `sandbox_drifted` (손상 2건 / 전체 3건) | 실패율 67% `DRIFT DETECTED`, Dead-Letter 2건 격리, 타 소스 정상 완료 |
| 조건부 요청 및 멱등성 | `sandbox-demo` Pass 2 | `304 Not Modified` 8건 히트, 신규 0건, 기존 항목 전량 `UNCHANGED` |

---

## 8. 디렉터리 구성

```text
recruit_crawler/
├── src/recruit_crawler/
│   ├── core/            # JobPosting 모델, 인터페이스, 예외, 설정 로더
│   ├── compliance/      # RobotsTxtGuard, DomainRateLimiter
│   ├── fetcher/         # PoliteHttpClient, DomainCircuitBreaker, HttpConditionalCache
│   ├── connectors/      # OpenAPI, Greenhouse, Lever, RSS, Sandbox HTML, 레지스트리
│   ├── pipeline/        # CrawlerPipeline, SqliteStateStore, DriftDetector
│   ├── sinks/           # JsonlSink, SqliteSink, ConsoleReportSink
│   ├── observability/   # JSON/Pretty 로깅 포매터
│   ├── sandbox/         # 내장 Mock 채용 서버 (ThreadingHTTPServer)
│   └── cli.py           # CLI 진입점 (sandbox-demo, run, validate-config, sandbox-serve)
├── configs/
│   └── sources.example.yaml
├── docs/
│   ├── architecture.md
│   └── ethical-crawling.md
├── tests/
│   ├── fixtures/        # 오프라인 파서 검증용 HTML/XML/JSON 샘플
│   ├── unit/            # 단위 테스트
│   └── integration/     # Sandbox 서버 기반 통합 테스트
├── .github/workflows/ci.yml
├── README.md
└── README.en.md
```

---

## 9. 라이선스 및 유의사항

- 본 저장소는 [MIT License](LICENSE)를 따름
- 포트폴리오 및 학습 목적으로 설계되었으며, 외부 API·피드 연동 시 각 제공처의 이용약관, 호출 제한 및 `robots.txt` 준수 책임은 사용자에게 귀속됨
