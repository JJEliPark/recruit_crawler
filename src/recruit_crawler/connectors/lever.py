"""Official read-only Lever public postings API connector."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from pydantic import ValidationError

from recruit_crawler.connectors._helpers import normalize_employment_type
from recruit_crawler.core.exceptions import ParseError
from recruit_crawler.core.interfaces import SourceConnector
from recruit_crawler.core.models import JobPosting, RawRecord, SourceMetrics
from recruit_crawler.fetcher.http_client import PoliteHttpClient


class LeverPublicConnector(SourceConnector):
    """Fetches public postings from Lever's official Postings API."""

    def __init__(
        self,
        name: str,
        *,
        company: str,
        company_name: str | None = None,
        base_url: str = "https://api.lever.co",
    ) -> None:
        super().__init__(name)
        self.company = company.strip()
        self.company_name = company_name or self.company
        self.base_url = base_url.rstrip("/")

    @property
    def endpoint_url(self) -> str:
        return f"{self.base_url}/v0/postings/{self.company}"

    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        result = await client.get(self.endpoint_url, params={"mode": "json"}, metrics=metrics)
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError as exc:
            raise ParseError(f"Invalid JSON from Lever API: {exc}") from exc
        return self.extract_records(data, result.url)

    def extract_records(self, data: Any, source_url: str) -> list[RawRecord]:
        if not isinstance(data, list):
            raise ParseError("Lever API response must be a JSON array")
        records: list[RawRecord] = []
        for idx, job in enumerate(data):
            if not isinstance(job, dict):
                continue
            ext_id = str(job.get("id") or f"lever-{idx}")
            records.append(
                RawRecord(
                    source=self.name,
                    external_id=ext_id,
                    payload=job,
                    source_url=source_url,
                )
            )
        return records

    def parse(self, raw: RawRecord) -> JobPosting:
        if not isinstance(raw.payload, dict):
            raise ParseError("Lever payload must be a JSON object")
        job = raw.payload
        ext_id = str(job.get("id") or raw.external_id).strip()
        title = str(job.get("text") or "").strip()
        hosted_url = str(job.get("hostedUrl") or "").strip()
        if not title or not hosted_url:
            raise ParseError(f"Lever job '{ext_id}' missing text or hostedUrl")

        categories = job.get("categories") if isinstance(job.get("categories"), dict) else {}
        location = categories.get("location")
        department = categories.get("department") or categories.get("team")
        commitment = categories.get("commitment")

        posted_at: str | None = None
        created_at = job.get("createdAt")
        if isinstance(created_at, (int, float)):
            posted_at = (
                datetime.fromtimestamp(created_at / 1000.0, tz=timezone.utc)
                .date()
                .isoformat()
            )
        elif isinstance(created_at, str) and created_at.strip():
            posted_at = created_at.strip()

        try:
            return JobPosting(
                source=self.name,
                external_id=ext_id,
                title=title,
                company=self.company_name,
                location=str(location) if location else None,
                department=str(department) if department else None,
                employment_type=normalize_employment_type(str(commitment) if commitment else None),
                url=hosted_url,
                posted_at=posted_at,
                tags=["lever"],
            )
        except ValidationError as exc:
            raise ParseError(f"Validation failed for Lever job '{ext_id}': {exc}") from exc
