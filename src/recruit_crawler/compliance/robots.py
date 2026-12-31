"""RFC 9309-inspired robots.txt guard enforced inside the HTTP fetcher."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

logger = logging.getLogger(__name__)

RobotsFetcher = Callable[[str], Awaitable[tuple[int, str]]]


def _extract_crawl_delay(body: str, user_agent: str) -> float | None:
    """Parse float-compatible Crawl-delay directives (stdlib RobotFileParser only accepts ints)."""
    ua_lower = user_agent.strip().lower()
    ua_token = ua_lower.split("/", 1)[0]
    current_agents: list[str] = []
    saw_rule_in_group = False
    exact_delay: float | None = None
    wildcard_delay: float | None = None

    for raw_line in body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        key = field.strip().lower()
        val = value.strip()
        if key == "user-agent":
            if saw_rule_in_group:
                current_agents = []
                saw_rule_in_group = False
            current_agents.append(val.lower())
        elif key == "crawl-delay":
            saw_rule_in_group = True
            try:
                parsed_delay = max(0.0, float(val))
            except ValueError:
                parsed_delay = None
            if parsed_delay is not None and current_agents:
                if any(a == ua_lower or (a and a in ua_token) for a in current_agents):
                    exact_delay = parsed_delay
                elif "*" in current_agents:
                    wildcard_delay = parsed_delay
        elif key in ("allow", "disallow"):
            saw_rule_in_group = True
        else:
            current_agents = []
            saw_rule_in_group = False

    return exact_delay if exact_delay is not None else wildcard_delay


@dataclass
class _CachedPolicy:
    parser: RobotFileParser | None
    allow_all: bool
    crawl_delay: float | None


class RobotsTxtGuard:
    """Fetches, caches, and enforces robots.txt rules per origin.

    Status code semantics (RFC 9309 aligned):
    - 200 OK: parse and enforce rules
    - 4xx (except 429): allow all (robots.txt absent/unavailable)
    - 429 / 5xx / network error: fail-closed (disallow) by default
    """

    def __init__(self, *, fail_closed: bool = True) -> None:
        self._fail_closed = fail_closed
        self._policies: dict[str, _CachedPolicy] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}"

    def _get_lock(self, origin: str) -> asyncio.Lock:
        lock = self._locks.get(origin)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[origin] = lock
        return lock

    async def _load_policy(
        self,
        origin: str,
        user_agent: str,
        fetcher: RobotsFetcher,
    ) -> _CachedPolicy:
        robots_url = f"{origin}/robots.txt"
        try:
            status_code, body = await fetcher(robots_url)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "robots.txt fetch failed for %s (%s); fail_closed=%s",
                origin,
                exc,
                self._fail_closed,
            )
            return _CachedPolicy(parser=None, allow_all=not self._fail_closed, crawl_delay=None)

        if 200 <= status_code < 300:
            parser = RobotFileParser()
            parser.set_url(robots_url)
            parser.parse(body.splitlines())
            crawl_delay = _extract_crawl_delay(body, user_agent)
            return _CachedPolicy(parser=parser, allow_all=False, crawl_delay=crawl_delay)

        if 400 <= status_code < 500 and status_code != 429:
            return _CachedPolicy(parser=None, allow_all=True, crawl_delay=None)

        logger.warning(
            "robots.txt returned status %s for %s; fail_closed=%s",
            status_code,
            origin,
            self._fail_closed,
        )
        return _CachedPolicy(parser=None, allow_all=not self._fail_closed, crawl_delay=None)

    async def check(
        self,
        url: str,
        user_agent: str,
        fetcher: RobotsFetcher,
    ) -> tuple[bool, float | None]:
        """Return (is_allowed, crawl_delay_seconds) for the target URL."""
        origin = self._origin(url)
        policy = self._policies.get(origin)
        if policy is None:
            async with self._get_lock(origin):
                policy = self._policies.get(origin)
                if policy is None:
                    policy = await self._load_policy(origin, user_agent, fetcher)
                    self._policies[origin] = policy

        if policy.parser is None:
            return policy.allow_all, policy.crawl_delay

        allowed = policy.parser.can_fetch(user_agent, url)
        return allowed, policy.crawl_delay

    def clear_cache(self) -> None:
        """Clear cached robots.txt policies."""
        self._policies.clear()
