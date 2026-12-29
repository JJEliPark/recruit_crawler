"""Abstract interfaces for connectors and output sinks."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from recruit_crawler.core.models import (
    ChangeStatus,
    DeadLetterRecord,
    JobPosting,
    RawRecord,
    RunReport,
    SourceMetrics,
)

if TYPE_CHECKING:
    from recruit_crawler.fetcher.http_client import PoliteHttpClient


class SourceConnector(ABC):
    """Contract implemented by all data source adapters."""

    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    @abstractmethod
    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        """Fetch raw unnormalized items using the compliance-enforced HTTP client."""

    @abstractmethod
    def parse(self, raw: RawRecord) -> JobPosting:
        """Convert a single RawRecord into a normalized JobPosting."""


class Sink(ABC):
    """Contract for outputting normalized postings, dead letters, and run reports."""

    @abstractmethod
    def write(
        self,
        postings: list[tuple[JobPosting, ChangeStatus]],
        dead_letters: list[DeadLetterRecord],
        report: RunReport,
    ) -> None:
        """Persist or display the results of a pipeline run."""
