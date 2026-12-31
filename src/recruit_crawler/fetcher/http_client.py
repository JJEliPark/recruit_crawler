"""Compliance-enforced async HTTP client with retries, backoff, and conditional GET."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Mapping
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, Field

from recruit_crawler.compliance.rate_limiter import DomainRateLimiter
from recruit_crawler.compliance.robots import RobotsTxtGuard
from recruit_crawler.core.exceptions import (
    CircuitOpenError,
    RateLimitExceededError,
    RobotsDisallowedError,
)
from recruit_crawler.core.models import SourceMetrics
from recruit_crawler.fetcher.cache import HttpConditionalCache, canonical_cache_key
from recruit_crawler.fetcher.circuit_breaker import DomainCircuitBreaker

logger = logging.getLogger(__name__)


class FetchResult(BaseModel):
    """Normalized HTTP fetch response."""

    url: str
    status_code: int
    text: str
    headers: dict[str, str] = Field(default_factory=dict)
    from_cache: bool = False


def parse_retry_after(value: str | None) -> float | None:
    """Parse an HTTP Retry-After header (delta-seconds or HTTP-date)."""
    if not value:
        return None
    stripped = value.strip()
    try:
        return max(0.0, float(stripped))
    except ValueError:
        pass
    try:
        from datetime import datetime, timezone

        dt = parsedate_to_datetime(stripped)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError):
        return None


class PoliteHttpClient:
    """Async HTTP client that enforces robots.txt, rate limits, backoff, and circuit breaking."""

    def __init__(
        self,
        *,
        user_agent: str,
        respect_robots_txt: bool = True,
        default_min_delay_sec: float = 0.25,
        max_retries: int = 3,
        base_backoff_sec: float = 0.1,
        request_timeout_sec: float = 10.0,
        circuit_failure_threshold: int = 5,
        circuit_recovery_timeout_sec: float = 30.0,
        robots_guard: RobotsTxtGuard | None = None,
        rate_limiter: DomainRateLimiter | None = None,
        circuit_breaker: DomainCircuitBreaker | None = None,
        conditional_cache: HttpConditionalCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        trust_env: bool = True,
    ) -> None:
        self.user_agent = user_agent
        self.respect_robots_txt = respect_robots_txt
        self.max_retries = max(0, max_retries)
        self.base_backoff_sec = max(0.0, base_backoff_sec)
        self.request_timeout_sec = request_timeout_sec
        self.robots_guard = robots_guard or RobotsTxtGuard(fail_closed=True)
        self.rate_limiter = rate_limiter or DomainRateLimiter(default_min_delay_sec)
        self.circuit_breaker = circuit_breaker or DomainCircuitBreaker(
            failure_threshold=circuit_failure_threshold,
            recovery_timeout_sec=circuit_recovery_timeout_sec,
        )
        self.cache = conditional_cache or HttpConditionalCache()
        self._transport = transport
        self._trust_env = trust_env
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> PoliteHttpClient:
        self._client = httpx.AsyncClient(
            headers={"User-Agent": self.user_agent},
            timeout=self.request_timeout_sec,
            follow_redirects=True,
            transport=self._transport,
            trust_env=self._trust_env,
        )
        return self

    async def __aexit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _require_client(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("PoliteHttpClient must be used within an 'async with' block")
        return self._client

    async def _fetch_robots_raw(self, robots_url: str) -> tuple[int, str]:
        client = self._require_client()
        response = await client.get(robots_url)
        return response.status_code, response.text

    def _backoff_delay(self, attempt: int) -> float:
        base = self.base_backoff_sec * (2**attempt)
        jitter = random.uniform(0.0, self.base_backoff_sec * 0.25)
        return base + jitter

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
        metrics: SourceMetrics | None = None,
        bypass_robots: bool = False,
    ) -> FetchResult:
        """Perform a compliant, resilient HTTP GET request."""
        client = self._require_client()
        domain = urlsplit(url).netloc

        if not self.circuit_breaker.allow_request(domain):
            if metrics is not None:
                metrics.circuit_open_skips += 1
            raise CircuitOpenError(domain)

        crawl_delay: float | None = None
        if self.respect_robots_txt and not bypass_robots:
            allowed, crawl_delay = await self.robots_guard.check(
                url,
                self.user_agent,
                self._fetch_robots_raw,
            )
            if not allowed:
                if metrics is not None:
                    metrics.blocked_by_robots += 1
                logger.info("Blocked by robots.txt policy: %s", url)
                raise RobotsDisallowedError(url)

        cache_key = canonical_cache_key(url, params)
        req_headers = dict(headers) if headers else {}
        req_headers.update(self.cache.conditional_headers(cache_key))

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            await self.rate_limiter.acquire(domain, crawl_delay=crawl_delay)
            if metrics is not None:
                metrics.requests_made += 1

            try:
                response = await client.get(url, params=params, headers=req_headers)
            except httpx.RequestError as exc:
                last_error = exc
                self.circuit_breaker.record_failure(domain)
                if attempt < self.max_retries:
                    if metrics is not None:
                        metrics.retries += 1
                    delay = self._backoff_delay(attempt)
                    logger.warning(
                        "Transport error for %s (%s); retrying in %.2fs",
                        url,
                        exc,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise

            if response.status_code == 304:
                cached = self.cache.get(cache_key)
                if cached is not None:
                    self.circuit_breaker.record_success(domain)
                    if metrics is not None:
                        metrics.cache_hits_304 += 1
                    return FetchResult(
                        url=str(response.url),
                        status_code=304,
                        text=cached.text,
                        headers=cached.headers,
                        from_cache=True,
                    )

            if response.status_code == 429:
                retry_after = parse_retry_after(response.headers.get("Retry-After"))
                wait_sec = retry_after if retry_after is not None else self._backoff_delay(attempt)
                await self.rate_limiter.penalize(domain, wait_sec)
                last_error = RateLimitExceededError(url, retry_after=retry_after)
                if attempt < self.max_retries:
                    if metrics is not None:
                        metrics.retries += 1
                    logger.warning("HTTP 429 for %s; backing off %.2fs", url, wait_sec)
                    await asyncio.sleep(wait_sec)
                    continue
                self.circuit_breaker.record_failure(domain)
                raise last_error

            if 500 <= response.status_code < 600:
                self.circuit_breaker.record_failure(domain)
                last_error = httpx.HTTPStatusError(
                    f"Server error {response.status_code} for {url}",
                    request=response.request,
                    response=response,
                )
                if attempt < self.max_retries:
                    if metrics is not None:
                        metrics.retries += 1
                    delay = self._backoff_delay(attempt)
                    logger.warning(
                        "HTTP %s for %s; retrying in %.2fs",
                        response.status_code,
                        url,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise last_error

            response.raise_for_status()
            self.circuit_breaker.record_success(domain)
            resp_headers = {k.lower(): v for k, v in response.headers.items()}
            self.cache.store(cache_key, response.status_code, response.text, resp_headers)
            return FetchResult(
                url=str(response.url),
                status_code=response.status_code,
                text=response.text,
                headers=resp_headers,
                from_cache=False,
            )

        assert last_error is not None
        raise last_error
