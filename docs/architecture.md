# 아키텍처 가이드

## 1. 계층 구조

`recruit_crawler`는 외부 사이트 연동, 컴플라이언스 검증, 데이터 정규화, 상태 저장, 출력 포맷을 명확히 분리한 **단방향 파이프라인 아키텍처**를 따릅니다.

1. **Core (`core/`)**
   - `JobPosting`: 메타데이터 전용 표준 스키마 (Pydantic v2). `dedup_key()`와 `content_hash()`(SHA-256)를 제공해 멱등성을 보장합니다.
   - `SourceConnector`, `Sink`: 추상 베이스 클래스. 새 소스나 저장소를 추가할 때 기존 엔진 코드를 수정하지 않고 확장할 수 있습니다.
2. **Compliance (`compliance/`)**
   - `RobotsTxtGuard`: origin(`scheme://netloc`)별 `/robots.txt`를 비동기 락으로 1회 조회·캐시하며, RFC 9309 상태코드 규칙을 적용합니다.
   - `DomainRateLimiter`: 도메인별 독립 락으로 최소 요청 간격(`max(default_min_delay, crawl_delay)`)과 `429 Retry-After` 패널티를 강제합니다.
3. **Fetcher (`fetcher/`)**
   - `DomainCircuitBreaker`: 연속 실패 임계치 도달 시 `CLOSED → OPEN → HALF_OPEN` 전이로 장애 도메인을 격리합니다.
   - `HttpConditionalCache`: `ETag` / `Last-Modified` 헤더를 저장하고 `304 Not Modified` 응답 시 캐시된 본문을 반환합니다.
   - `PoliteHttpClient`: 위 컴포넌트를 조합하는 단일 HTTP 진입점입니다.
4. **Pipeline (`pipeline/`)**
   - `CrawlerPipeline`: `asyncio.Semaphore`로 동시성을 제한하며, 커넥터 단위/레코드 단위 예외를 격리합니다.
   - `DriftDetector`: `failed_items / raw_items` 비율이 임계치(기본 20%) 이상이면 `drift_detected=True`를 표시하고, 기존 정상 공고가 잘못 `CLOSED`로 전이되지 않도록 보호합니다.
   - `SqliteStateStore`: `(source, external_id)` 및 `content_hash`를 비교해 `NEW`, `UPDATED`, `UNCHANGED`, `CLOSED` 상태를 계산합니다.

## 2. 실행 시퀀스 (단일 소스)

```mermaid
sequenceDiagram
    participant Runner as CrawlerPipeline
    participant Conn as SourceConnector
    participant Client as PoliteHttpClient
    participant Robots as RobotsTxtGuard
    participant RL as DomainRateLimiter
    participant Store as SqliteStateStore
    participant Sink as Sinks

    Runner->>Conn: fetch_raw(client, metrics)
    Conn->>Client: get(url, metrics)
    Client->>Robots: check(url, user_agent)
    alt disallowed or fail-closed
        Robots-->>Client: (False, None)
        Client-->>Conn: raise RobotsDisallowedError
    else allowed
        Robots-->>Client: (True, crawl_delay)
        Client->>RL: acquire(domain, crawl_delay)
        Client-->>Conn: FetchResult (200 or 304 cache hit)
    end
    Conn-->>Runner: list[RawRecord]
    loop Each RawRecord
        Runner->>Conn: parse(raw)
        alt ParseError
            Runner->>Runner: append DeadLetterRecord
        end
    end
    Runner->>Runner: DriftDetector.evaluate(raw, failed)
    Runner->>Store: reconcile(source, postings, allow_close=not drift)
    Runner->>Sink: write(postings, dead_letters, report)
```

## 3. 상태 전이 규칙 (`SqliteStateStore`)

| 이전 상태 | 현재 수집 여부 | 해시 변경 | 다음 상태 |
| :--- | :--- | :--- | :--- |
| 없음 | 포함 | - | `NEW` |
| 활성 | 포함 | 동일 | `UNCHANGED` |
| 활성 | 포함 | 변경 | `UPDATED` |
| `CLOSED` | 재등장 | 무관 | `UPDATED` |
| 활성 | 미포함 (`allow_close=True`) | - | `CLOSED` |
| 활성 | 미포함 (`drift_detected=True`) | - | 기존 상태 유지 |

## 4. 새 커넥터 추가 방법

1. `src/recruit_crawler/connectors/`에 `SourceConnector`를 상속하는 클래스를 작성합니다.
2. `fetch_raw()`에서는 반드시 전달받은 `PoliteHttpClient`를 사용합니다.
3. `parse()`에서는 `RawRecord`를 `JobPosting`으로 정규화하고, 필수 필드 누락 시 `ParseError`를 발생시킵니다.
4. `src/recruit_crawler/connectors/registry.py`의 `build_connector()`에 타입 분기를 등록합니다.
