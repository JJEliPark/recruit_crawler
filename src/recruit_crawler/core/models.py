"""Standardized data models for metadata-only recruitment crawling."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


def utc_now() -> datetime:
    """Return a timezone-aware UTC datetime (Python 3.10+ compatible)."""
    return datetime.now(timezone.utc)


class EmploymentType(str, Enum):
    """Normalized employment categories."""

    FULL_TIME = "FULL_TIME"
    CONTRACT = "CONTRACT"
    INTERN = "INTERN"
    PART_TIME = "PART_TIME"
    UNKNOWN = "UNKNOWN"


class ChangeStatus(str, Enum):
    """Incremental diff status compared against persisted state."""

    NEW = "NEW"
    UPDATED = "UPDATED"
    UNCHANGED = "UNCHANGED"
    CLOSED = "CLOSED"


class JobPosting(BaseModel):
    """Normalized metadata representation of a public job posting.

    Intentionally excludes copyrighted full job description bodies.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    source: str = Field(..., min_length=1)
    external_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    company: str = Field(..., min_length=1)
    location: str | None = None
    department: str | None = None
    employment_type: EmploymentType = EmploymentType.UNKNOWN
    url: HttpUrl
    posted_at: str | None = None
    expires_at: str | None = None
    tags: list[str] = Field(default_factory=list)
    collected_at: datetime = Field(default_factory=utc_now)

    def dedup_key(self) -> str:
        """Stable unique key across repeated runs."""
        return f"{self.source}:{self.external_id}"

    def content_hash(self) -> str:
        """SHA-256 fingerprint of stable posting fields (excluding collected_at)."""
        canonical = {
            "source": self.source,
            "external_id": self.external_id,
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "department": self.department,
            "employment_type": self.employment_type.value,
            "url": str(self.url),
            "posted_at": self.posted_at,
            "expires_at": self.expires_at,
            "tags": sorted(set(self.tags)),
        }
        encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


class RawRecord(BaseModel):
    """Unnormalized item returned by a connector's fetch phase."""

    source: str
    external_id: str
    payload: Any
    source_url: str


class DeadLetterRecord(BaseModel):
    """Isolated record for a failed parse or item-level processing error."""

    source: str
    source_url: str
    error_type: str
    error_message: str
    raw_excerpt: str
    occurred_at: datetime = Field(default_factory=utc_now)


class SourceMetrics(BaseModel):
    """Per-source execution telemetry."""

    source: str
    requests_made: int = 0
    cache_hits_304: int = 0
    blocked_by_robots: int = 0
    retries: int = 0
    circuit_open_skips: int = 0
    raw_items: int = 0
    parsed_items: int = 0
    failed_items: int = 0
    new_items: int = 0
    updated_items: int = 0
    unchanged_items: int = 0
    closed_items: int = 0
    drift_detected: bool = False
    drift_message: str | None = None
    duration_ms: float = 0.0
    error: str | None = None
    skipped_reason: str | None = None


class RunReport(BaseModel):
    """Aggregated telemetry for a complete pipeline run."""

    run_id: str
    started_at: datetime
    finished_at: datetime
    sources: list[SourceMetrics] = Field(default_factory=list)

    @property
    def total_requests(self) -> int:
        return sum(s.requests_made for s in self.sources)

    @property
    def total_cache_hits(self) -> int:
        return sum(s.cache_hits_304 for s in self.sources)

    @property
    def total_robots_blocked(self) -> int:
        return sum(s.blocked_by_robots for s in self.sources)

    @property
    def total_retries(self) -> int:
        return sum(s.retries for s in self.sources)

    @property
    def total_new(self) -> int:
        return sum(s.new_items for s in self.sources)

    @property
    def total_updated(self) -> int:
        return sum(s.updated_items for s in self.sources)

    @property
    def total_unchanged(self) -> int:
        return sum(s.unchanged_items for s in self.sources)

    @property
    def total_closed(self) -> int:
        return sum(s.closed_items for s in self.sources)

    @property
    def total_failed(self) -> int:
        return sum(s.failed_items for s in self.sources)

    @property
    def drift_sources(self) -> list[str]:
        return [s.source for s in self.sources if s.drift_detected]
