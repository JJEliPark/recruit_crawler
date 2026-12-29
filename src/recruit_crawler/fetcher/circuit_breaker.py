"""Per-domain circuit breaker to isolate failing upstream sources."""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum


class BreakerState(str, Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


@dataclass
class _DomainRecord:
    state: BreakerState = BreakerState.CLOSED
    consecutive_failures: int = 0
    opened_at: float = 0.0


class DomainCircuitBreaker:
    """Prevents repeated calls to domains experiencing sustained failures."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout_sec: float = 30.0,
    ) -> None:
        self._failure_threshold = max(1, failure_threshold)
        self._recovery_timeout_sec = max(0.0, recovery_timeout_sec)
        self._records: dict[str, _DomainRecord] = {}

    def _get_record(self, domain: str) -> _DomainRecord:
        record = self._records.get(domain)
        if record is None:
            record = _DomainRecord()
            self._records[domain] = record
        return record

    def state(self, domain: str) -> BreakerState:
        """Return the current effective state for a domain."""
        record = self._get_record(domain)
        if record.state == BreakerState.OPEN:
            if (time.monotonic() - record.opened_at) >= self._recovery_timeout_sec:
                record.state = BreakerState.HALF_OPEN
        return record.state

    def allow_request(self, domain: str) -> bool:
        """Return True if a request to the domain is currently permitted."""
        return self.state(domain) != BreakerState.OPEN

    def record_success(self, domain: str) -> None:
        """Reset failure tracking and close the circuit."""
        record = self._get_record(domain)
        record.state = BreakerState.CLOSED
        record.consecutive_failures = 0
        record.opened_at = 0.0

    def record_failure(self, domain: str) -> None:
        """Track a failure and open the circuit once the threshold is reached."""
        record = self._get_record(domain)
        if record.state == BreakerState.HALF_OPEN:
            record.state = BreakerState.OPEN
            record.opened_at = time.monotonic()
            record.consecutive_failures = self._failure_threshold
            return

        record.consecutive_failures += 1
        if record.consecutive_failures >= self._failure_threshold:
            record.state = BreakerState.OPEN
            record.opened_at = time.monotonic()
