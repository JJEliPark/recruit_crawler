# 윤리적·합법적 크롤링 정책 (Ethical & Compliant Crawling Policy)

`recruit_crawler`는 법적 분쟁과 서비스 부하를 예방하기 위해 다음 원칙을 **코드로 강제**합니다.

## 1. 데이터 소스 허용 범위
- **허용**:
  - 공공기관/정부 공식 OpenAPI (예: 공공데이터포털 채용정보 API)
  - 기업·플랫폼이 외부 연동 목적으로 공식 공개한 읽기 전용 API (예: Greenhouse Public Job Board API, Lever Public Postings API)
  - 공개 RSS 2.0 / Atom 피드
  - 본 프로젝트에 내장된 합성 데이터 Sandbox 서버 (`127.0.0.1`)
- **금지 (Non-Goals)**:
  - 로그인/세션 쿠키가 필요한 비공개 API 호출
  - CAPTCHA, WAF, Anti-bot 탐지 우회 로직
  - 이용약관에서 자동 수집을 금지한 민간 플랫폼 대상 무단 스크래핑

## 2. `robots.txt` 준수 (RFC 9309 정렬)
- `RobotsTxtGuard`는 대상 origin마다 `/robots.txt`를 먼저 확인합니다.
- `200 OK`: 규칙 파싱 후 `can_fetch(user_agent, url)`가 `False`이면 HTTP 요청 자체를 보내지 않고 `RobotsDisallowedError`를 발생시킵니다.
- `4xx` (`429` 제외): `robots.txt` 미제공으로 간주해 허용합니다.
- `429` / `5xx` / 네트워크 오류: 기본적으로 **fail-closed(차단)** 정책을 적용해 대상 서버 장애 시 불필요한 추가 요청을 막습니다.

## 3. 정중한 요청 속도 및 식별
- **명시적 User-Agent**: 모든 요청에 봇 이름, 버전, 프로젝트 URL/연락처 형식을 포함한 `User-Agent`를 전송합니다.
- **Rate Limiting**: 도메인별 독립 락으로 최소 딜레이와 `robots.txt`의 `Crawl-Delay` 중 큰 값을 적용합니다.
- **백오프**: `429 Too Many Requests` 응답 시 `Retry-After` 헤더를 우선 존중하고, `5xx` 오류 시 지수 백오프 + Jitter를 적용합니다.
- **조건부 요청**: `ETag` 및 `Last-Modified` 기반 `304 Not Modified` 재검증으로 중복 트래픽을 줄입니다.

## 4. 저작권 및 데이터 최소화
- `JobPosting` 모델은 공고 본문 전문을 저장하지 않습니다.
- 제목, 회사명, 근무지, 직무, 고용형태, 게시일/마감일, 태그 등 **메타데이터**와 **원본 공고 URL 출처**만 유지합니다.

## 5. XML 보안
- RSS/Atom 파싱은 표준 `xml.etree.ElementTree` 대신 `defusedxml.ElementTree`를 사용하여 XXE(XML External Entity) 및 엔티티 확장 공격을 방지합니다.
