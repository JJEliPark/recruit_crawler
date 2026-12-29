"""Domain-specific exception hierarchy for recruit_crawler."""

from __future__ import annotations


class CrawlerError(Exception):
    """Base exception for all crawler framework errors."""


class RobotsDisallowedError(CrawlerError):
    """Raised when a URL is disallowed by robots.txt or fail-closed policy."""

    def __init__(self, url: str, reason: str = "disallowed by robots.txt") -> None:
        self.url = url
        self.reason = reason
        super().__init__(f"{reason}: {url}")


class CircuitOpenError(CrawlerError):
    """Raised when requests to a domain are short-circuited by an open breaker."""

    def __init__(self, domain: str) -> None:
        self.domain = domain
        super().__init__(f"circuit breaker open for domain: {domain}")


class RateLimitExceededError(CrawlerError):
    """Raised when a domain continues returning HTTP 429 after max retries."""

    def __init__(self, url: str, retry_after: float | None = None) -> None:
        self.url = url
        self.retry_after = retry_after
        detail = f" (Retry-After={retry_after})" if retry_after is not None else ""
        super().__init__(f"rate limit exceeded for {url}{detail}")


class ConnectorConfigError(CrawlerError):
    """Raised when a connector is missing required configuration or API keys."""


class ParseError(CrawlerError):
    """Raised when a raw record cannot be normalized into a valid JobPosting."""
