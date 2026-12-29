"""Schema drift detection based on item-level parse failure rates."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class DriftAssessment:
    detected: bool
    failure_rate: float
    message: str | None = None


class DriftDetector:
    """Flags likely upstream HTML/API schema drift when parse failures spike."""

    def __init__(self, failure_threshold: float = 0.2) -> None:
        self.failure_threshold = min(1.0, max(0.0, failure_threshold))

    def evaluate(self, raw_items: int, failed_items: int) -> DriftAssessment:
        """Evaluate whether a source run exhibits schema drift."""
        if raw_items <= 0:
            return DriftAssessment(detected=False, failure_rate=0.0)

        rate = failed_items / raw_items
        if rate >= self.failure_threshold and failed_items > 0:
            msg = (
                f"Parse failure rate {rate:.0%} ({failed_items}/{raw_items}) "
                f"reached threshold {self.failure_threshold:.0%}"
            )
            return DriftAssessment(detected=True, failure_rate=rate, message=msg)
        return DriftAssessment(detected=False, failure_rate=rate)
