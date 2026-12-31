"""Pure-stdlib mock job board HTTP server simulating real-world crawling scenarios."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


def _etag(body: bytes) -> str:
    return f'"{hashlib.md5(body).hexdigest()}"'


_ROBOTS_TXT = (
    "User-agent: *\n"
    "Disallow: /admin/\n"
    "Allow: /jobs\n"
    "Allow: /feed.xml\n"
    "Allow: /api/\n"
    "Crawl-delay: 0.02\n"
)

_JOBS_PAGE_1 = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Sandbox Jobs - Page 1</title></head>
<body>
  <article class="job-card" data-job-id="sb-101">
    <h2 class="job-title">Backend Platform Engineer</h2>
    <span class="job-company">Sandbox Corp</span>
    <span class="job-location">Seoul</span>
    <span class="job-department">Platform</span>
    <span class="job-type">정규직</span>
    <time class="job-posted">2026-12-20</time>
    <span class="job-tag">python</span>
    <span class="job-tag">distributed-systems</span>
    <a class="job-link" href="/jobs/sb-101">View Posting</a>
  </article>
  <article class="job-card" data-job-id="sb-102">
    <h2 class="job-title">Data Pipeline Engineer</h2>
    <span class="job-company">Sandbox Corp</span>
    <span class="job-location">Pangyo</span>
    <span class="job-department">Data</span>
    <span class="job-type">Full-time</span>
    <time class="job-posted">2026-12-21</time>
    <span class="job-tag">etl</span>
    <span class="job-tag">sqlite</span>
    <a class="job-link" href="/jobs/sb-102">View Posting</a>
  </article>
  <nav><a rel="next" href="/jobs?page=2">Next Page</a></nav>
</body>
</html>
"""

_JOBS_PAGE_2 = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Sandbox Jobs - Page 2</title></head>
<body>
  <article class="job-card" data-job-id="sb-103">
    <h2 class="job-title">Site Reliability Intern</h2>
    <span class="job-company">Sandbox Labs</span>
    <span class="job-location">Seoul</span>
    <span class="job-department">Infra</span>
    <span class="job-type">인턴</span>
    <time class="job-posted">2026-12-22</time>
    <span class="job-tag">observability</span>
    <a class="job-link" href="/jobs/sb-103">View Posting</a>
  </article>
</body>
</html>
"""

_JOBS_FLAKY_OK = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Flaky Endpoint Recovered</title></head>
<body>
  <article class="job-card" data-job-id="flaky-201">
    <h2 class="job-title">Resilience Engineer</h2>
    <span class="job-company">Resilient Systems</span>
    <span class="job-location">Remote</span>
    <span class="job-department">Reliability</span>
    <span class="job-type">Full-time</span>
    <time class="job-posted">2026-12-24</time>
    <span class="job-tag">retry</span>
    <span class="job-tag">backoff</span>
    <a class="job-link" href="/jobs/flaky-201">View Posting</a>
  </article>
</body>
</html>
"""

_JOBS_DRIFTED = """<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Drifted Layout</title></head>
<body>
  <article class="job-card" data-job-id="drift-301">
    <div class="renamed-title-selector">Broken Card Missing Title And Link</div>
    <span class="job-company">Drift Co</span>
  </article>
  <article class="job-card" data-job-id="drift-302">
    <h2 class="job-title">Valid Surviving Role</h2>
    <span class="job-company">Drift Co</span>
    <span class="job-location">Busan</span>
    <span class="job-type">계약직</span>
    <a class="job-link" href="/jobs/drift-302">View</a>
  </article>
  <article class="job-card" data-job-id="drift-303">
    <h2 class="job-title">Card Missing Link</h2>
    <span class="job-company">Drift Co</span>
  </article>
</body>
</html>
"""

_RSS_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Sandbox Public Jobs Feed</title>
    <link>http://127.0.0.1/feed.xml</link>
    <description>Synthetic RSS job feed for safe local demos</description>
    <item>
      <guid>rss-401</guid>
      <title>API Integration Engineer</title>
      <link>http://example.invalid/jobs/rss-401</link>
      <author>OpenFeed Studio</author>
      <pubDate>Tue, 22 Dec 2026 09:00:00 GMT</pubDate>
      <category>python</category>
      <category>openapi</category>
    </item>
    <item>
      <guid>rss-402</guid>
      <title>Developer Relations Specialist</title>
      <link>http://example.invalid/jobs/rss-402</link>
      <author>OpenFeed Studio</author>
      <pubDate>Wed, 23 Dec 2026 09:00:00 GMT</pubDate>
      <category>docs</category>
    </item>
  </channel>
</rss>
"""


def _public_data_payload(base_url: str) -> dict[str, object]:
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {
                "totalCount": 2,
                "numOfRows": 20,
                "pageNo": 1,
                "items": {
                    "item": [
                        {
                            "recrutPblntSn": "PUB-2026-001",
                            "recrutPbancTtl": "공공데이터 플랫폼 백엔드 개발자",
                            "instNm": "한국모의정보화원",
                            "workRgnNmLst": "서울특별시",
                            "ncsCdNmLst": "정보통신",
                            "hireTypeNmLst": "정규직",
                            "pbancBgngYmd": "20261201",
                            "pbancEndYmd": "20261231",
                            "recrutSeNm": "신입+경력",
                            "srcUrl": f"{base_url}/jobs/pub-001",
                        },
                        {
                            "recrutPblntSn": "PUB-2026-002",
                            "recrutPbancTtl": "클라우드 보안 운영 담당자",
                            "instNm": "디지털모의진흥원",
                            "workRgnNmLst": "세종특별자치시",
                            "ncsCdNmLst": "보안",
                            "hireTypeNmLst": "계약직",
                            "pbancBgngYmd": "20261210",
                            "pbancEndYmd": "20270110",
                            "recrutSeNm": "경력",
                            "srcUrl": f"{base_url}/jobs/pub-002",
                        },
                    ]
                },
            },
        }
    }


def _greenhouse_payload(base_url: str) -> dict[str, object]:
    return {
        "jobs": [
            {
                "id": 9001,
                "title": "Senior Python Engineer",
                "absolute_url": f"{base_url}/jobs/gh-9001",
                "location": {"name": "Seoul / Hybrid"},
                "departments": [{"name": "Core Engineering"}],
                "updated_at": "2026-12-26T00:00:00Z",
            }
        ]
    }


def _lever_payload(base_url: str) -> list[dict[str, object]]:
    return [
        {
            "id": "lv-8001",
            "text": "Analytics Engineer",
            "hostedUrl": f"{base_url}/jobs/lv-8001",
            "categories": {
                "location": "Remote",
                "department": "Data Platform",
                "commitment": "Full-time",
            },
            "createdAt": 1766534400000,
        }
    ]


class SandboxJobBoardServer:
    """Thread-backed local HTTP server simulating a multi-endpoint job ecosystem."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.host = host
        self.requested_port = port
        self._lock = threading.Lock()
        self._stats: dict[str, int] = {
            "robots_hits": 0,
            "jobs_hits": 0,
            "admin_hits": 0,
            "flaky_hits": 0,
            "drifted_hits": 0,
            "rss_hits": 0,
            "public_data_hits": 0,
            "greenhouse_hits": 0,
            "lever_hits": 0,
            "not_modified_hits": 0,
        }
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._httpd is None:
            raise RuntimeError("Sandbox server is not started")
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def stats_snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._stats)

    def _inc(self, key: str) -> int:
        with self._lock:
            self._stats[key] = self._stats.get(key, 0) + 1
            return self._stats[key]

    def _build_handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def _send_bytes(
                self,
                status: int,
                body: bytes,
                content_type: str,
                *,
                extra_headers: dict[str, str] | None = None,
                use_etag: bool = False,
            ) -> None:
                etag = _etag(body) if use_etag else None
                if etag and self.headers.get("If-None-Match") == etag:
                    outer._inc("not_modified_hits")
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.end_headers()
                    return

                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                if etag:
                    self.send_header("ETag", etag)
                if extra_headers:
                    for key, value in extra_headers.items():
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlsplit(self.path)
                path = parsed.path
                query = parse_qs(parsed.query)
                base = outer.base_url

                if path == "/robots.txt":
                    outer._inc("robots_hits")
                    self._send_bytes(200, _ROBOTS_TXT.encode("utf-8"), "text/plain; charset=utf-8")
                    return

                if path.startswith("/admin/"):
                    outer._inc("admin_hits")
                    self._send_bytes(200, b"sensitive-mock-content", "text/plain; charset=utf-8")
                    return

                if path == "/jobs":
                    outer._inc("jobs_hits")
                    page = query.get("page", ["1"])[0]
                    html = _JOBS_PAGE_2 if page == "2" else _JOBS_PAGE_1
                    self._send_bytes(
                        200,
                        html.encode("utf-8"),
                        "text/html; charset=utf-8",
                        use_etag=True,
                    )
                    return

                if path == "/jobs-flaky":
                    hit = outer._inc("flaky_hits")
                    if hit == 1:
                        self._send_bytes(
                            429,
                            b"Too Many Requests",
                            "text/plain; charset=utf-8",
                            extra_headers={"Retry-After": "0.05"},
                        )
                        return
                    if hit == 2:
                        self._send_bytes(503, b"Service Unavailable", "text/plain; charset=utf-8")
                        return
                    self._send_bytes(
                        200,
                        _JOBS_FLAKY_OK.encode("utf-8"),
                        "text/html; charset=utf-8",
                        use_etag=True,
                    )
                    return

                if path == "/jobs-drifted":
                    outer._inc("drifted_hits")
                    self._send_bytes(
                        200,
                        _JOBS_DRIFTED.encode("utf-8"),
                        "text/html; charset=utf-8",
                        use_etag=True,
                    )
                    return

                if path == "/feed.xml":
                    outer._inc("rss_hits")
                    self._send_bytes(
                        200,
                        _RSS_FEED.encode("utf-8"),
                        "application/rss+xml; charset=utf-8",
                        use_etag=True,
                    )
                    return

                if path == "/api/public-data/recruitment":
                    outer._inc("public_data_hits")
                    service_key = query.get("serviceKey", [""])[0].strip()
                    if not service_key:
                        self._send_bytes(
                            401,
                            json.dumps({"error": "serviceKey required"}).encode("utf-8"),
                            "application/json; charset=utf-8",
                        )
                        return
                    payload = json.dumps(
                        _public_data_payload(base),
                        ensure_ascii=False,
                    ).encode("utf-8")
                    self._send_bytes(200, payload, "application/json; charset=utf-8", use_etag=True)
                    return

                if path.startswith("/api/greenhouse/v1/boards/") and path.endswith("/jobs"):
                    outer._inc("greenhouse_hits")
                    payload = json.dumps(
                        _greenhouse_payload(base),
                        ensure_ascii=False,
                    ).encode("utf-8")
                    self._send_bytes(200, payload, "application/json; charset=utf-8", use_etag=True)
                    return

                if path.startswith("/api/lever/v0/postings/"):
                    outer._inc("lever_hits")
                    payload = json.dumps(_lever_payload(base), ensure_ascii=False).encode("utf-8")
                    self._send_bytes(200, payload, "application/json; charset=utf-8", use_etag=True)
                    return

                self._send_bytes(404, b"Not Found", "text/plain; charset=utf-8")

        return _Handler

    def start(self) -> SandboxJobBoardServer:
        if self._httpd is not None:
            return self
        self._httpd = ThreadingHTTPServer((self.host, self.requested_port), self._build_handler())
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def serve_forever_blocking(self) -> None:
        self.start()
        print(f"Sandbox job board server running at {self.base_url} (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def __enter__(self) -> SandboxJobBoardServer:
        return self.start()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.stop()
