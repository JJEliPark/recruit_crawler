"""Official read-only Greenhouse public job board API connector."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from recruit_crawler.core.exceptions import ParseError
from recruit_crawler.core.interfaces import SourceConnector
from recruit_crawler.core.models import JobPosting, RawRecord, SourceMetrics
from recruit_crawler.fetcher.http_client import PoliteHttpClient


class GreenhousePublicConnector(SourceConnector):
    """Fetches public postings from Greenhouse's official Job Board API."""

    def __init__(
        self,
        name: str,
        *,
        board_token: str,
        company_name: str | None = None,
        base_url: str = "https://boards-api.greenhouse.io",
    ) -> None:
        super().__init__(name)
        self.board_token = board_token.strip()
        self.company_name = company_name or self.board_token
        self.base_url = base_url.rstrip("/")

    @property
    def endpoint_url(self) -> str:
        return f"{self.base_url}/v1/boards/{self.board_token}/jobs"

    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        result = await client.get(self.endpoint_url, metrics=metrics)
        try:
            data = json.loads(result.text)
        except json.JSONDecodeError as exc:
            raise ParseError(f"Invalid JSON from Greenhouse API: {exc}") from exc
        return self.extract_records(data, result.url)

    def extract_records(self, data: dict[str, Any], source_url: str) -> list[RawRecord]:
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        records: list[RawRecord] = []
        for idx, job in enumerate(jobs):
            if not isinstance(job, dict):
                continue
            ext_id = str(job.get("id") or f"gh-{idx}")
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
            raise ParseError("Greenhouse payload must be a JSON object")
        job = raw.payload
        ext_id = str(job.get("id") or raw.external_id).strip()
        title = str(job.get("title") or "").strip()
        abs_url = str(job.get("absolute_url") or "").strip()
        if not title or not abs_url:
            raise ParseError(f"Greenhouse job '{ext_id}' missing title or absolute_url")

        location_obj = job.get("location")
        location = location_obj.get("name") if isinstance(location_obj, dict) else None
        departments = job.get("departments")
        department = None
        if isinstance(departments, list) and departments and isinstance(departments[0], dict):
            department = departments[0].get("name")

        try:
            return JobPosting(
                source=self.name,
                external_id=ext_id,
                title=title,
                company=self.company_name,
                location=str(location) if location else None,
                department=str(department) if department else None,
                url=abs_url,
                posted_at=str(job["updated_at"]) if job.get("updated_at") else None,
                tags=["greenhouse"],
            )
        except ValidationError as exc:
            raise ParseError(f"Validation failed for Greenhouse job '{ext_id}': {exc}") from exc
