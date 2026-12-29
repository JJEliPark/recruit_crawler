"""Per-domain async rate limiter respecting Crawl-Delay and Retry-After."""

from __future__ import annotations

import asyncio
import time


class DomainRateLimiter:
    """Enforces polite request spacing independently per domain."""

    def __init__(self, default_min_delay_sec: float = 0.25) -> None:
        self._default_min_delay = max(0.0, default_min_delay_sec)
        self._locks: dict[str, asyncio.Lock] = {}
        self._next_allowed: dict[str, float] = {}

    def _get_lock(self, domain: str) -> asyncio.Lock:
        lock = self._locks.get(domain)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[domain] = lock
        return lock

    async def acquire(self, domain: str, crawl_delay: float | None = None) -> None:
        """Wait until the domain is permitted to receive the next request."""
        spacing = max(self._default_min_delay, crawl_delay or 0.0)
        async with self._get_lock(domain):
            now = time.monotonic()
            allowed_at = self._next_allowed.get(domain, 0.0)
            wait_sec = allowed_at - now
            if wait_sec > 0:
                await asyncio.sleep(wait_sec)
                now = time.monotonic()
            self._next_allowed[domain] = now + spacing

    async def penalize(self, domain: str, retry_after_sec: float) -> None:
        """Push the domain's next permitted timestamp forward after HTTP 429."""
        if retry_after_sec <= 0:
            return
        async with self._get_lock(domain):
            now = time.monotonic()
            candidate = now + retry_after_sec
            current = self._next_allowed.get(domain, 0.0)
            if candidate > current:
                self._next_allowed[domain] = candidate
