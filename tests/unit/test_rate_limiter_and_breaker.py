"""Unit tests for DomainRateLimiter and DomainCircuitBreaker."""

from __future__ import annotations

import asyncio
import time
import unittest

from recruit_crawler.compliance.rate_limiter import DomainRateLimiter
from recruit_crawler.fetcher.circuit_breaker import BreakerState, DomainCircuitBreaker
from recruit_crawler.fetcher.http_client import parse_retry_after


class RateLimiterAndBreakerTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limiter_enforces_spacing_and_penalty(self) -> None:
        limiter = DomainRateLimiter(default_min_delay_sec=0.05)
        t0 = time.monotonic()
        await limiter.acquire("example.test")
        await limiter.acquire("example.test")
        elapsed = time.monotonic() - t0
        self.assertGreaterEqual(elapsed, 0.04)

        await limiter.penalize("example.test", 0.08)
        t1 = time.monotonic()
        await limiter.acquire("example.test")
        self.assertGreaterEqual(time.monotonic() - t1, 0.06)

    async def test_circuit_breaker_transitions(self) -> None:
        breaker = DomainCircuitBreaker(failure_threshold=2, recovery_timeout_sec=0.05)
        domain = "flaky.test"
        self.assertEqual(breaker.state(domain), BreakerState.CLOSED)
        self.assertTrue(breaker.allow_request(domain))

        breaker.record_failure(domain)
        self.assertEqual(breaker.state(domain), BreakerState.CLOSED)

        breaker.record_failure(domain)
        self.assertEqual(breaker.state(domain), BreakerState.OPEN)
        self.assertFalse(breaker.allow_request(domain))

        await asyncio.sleep(0.06)
        self.assertEqual(breaker.state(domain), BreakerState.HALF_OPEN)
        self.assertTrue(breaker.allow_request(domain))

        breaker.record_success(domain)
        self.assertEqual(breaker.state(domain), BreakerState.CLOSED)

    def test_parse_retry_after_seconds(self) -> None:
        self.assertEqual(parse_retry_after("1.5"), 1.5)
        self.assertEqual(parse_retry_after("-3"), 0.0)
        self.assertIsNone(parse_retry_after(None))
        self.assertIsNone(parse_retry_after("not-a-date"))


if __name__ == "__main__":
    unittest.main()
