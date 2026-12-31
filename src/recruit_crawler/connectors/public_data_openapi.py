"""Korean Public Data Portal (data.go.kr) official recruitment OpenAPI connector."""

from __future__ import annotations

import json
import os
from typing import Any

from pydantic import ValidationError

from recruit_crawler.connectors._helpers import format_yyyymmdd, normalize_employment_type
from recruit_crawler.core.exceptions import ConnectorConfigError, ParseError
from recruit_crawler.core.interfaces import SourceConnector
from recruit_crawler.core.models import JobPosting, RawRecord, SourceMetrics
from recruit_crawler.fetcher.http_client import PoliteHttpClient


def _extract_items_and_total(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int | None]:
    """Support common data.go.kr JSON response envelopes."""
    if isinstance(payload.get("result"), list):
        items = [item for item in payload["result"] if isinstance(item, dict)]
        total_raw = payload.get("totalCount")
        total = (
            int(total_raw)
            if isinstance(total_raw, (int, str)) and str(total_raw).isdigit()
            else None
        )
        return items, total

    response = payload.get("response")
    if isinstance(response, dict):
        body = response.get("body")
        if isinstance(body, dict):
            total_raw = body.get("totalCount")
            total = (
                int(total_raw)
                if isinstance(total_raw, (int, str)) and str(total_raw).isdigit()
                else None
            )
            raw_items = body.get("items")
            if isinstance(raw_items, list):
                return [i for i in raw_items if isinstance(i, dict)], total
            if isinstance(raw_items, dict):
                inner = raw_items.get("item")
                if isinstance(inner, list):
                    return [i for i in inner if isinstance(i, dict)], total
                if isinstance(inner, dict):
                    return [inner], total
            return [], total

    raise ParseError("Unrecognized Public Data OpenAPI response envelope")


class PublicDataOpenApiConnector(SourceConnector):
    """Connects to the official Public Data Portal recruitment OpenAPI.

    Requires an API key stored in an environment variable (default: PUBLIC_DATA_API_KEY).
    When the key is unset, raises ConnectorConfigError so the pipeline cleanly skips it.
    """

    def __init__(
        self,
        name: str,
        *,
        base_url: str = "https://apis.data.go.kr/1051000/recruitment/list",
        api_key_env: str = "PUBLIC_DATA_API_KEY",
        num_of_rows: int = 20,
        max_pages: int = 2,
        result_type: str = "json",
    ) -> None:
        super().__init__(name)
        self.base_url = base_url
        self.api_key_env = api_key_env
        self.num_of_rows = max(1, num_of_rows)
        self.max_pages = max(1, max_pages)
        self.result_type = result_type

    def _resolve_api_key(self) -> str:
        key = os.environ.get(self.api_key_env, "").strip()
        if not key:
            raise ConnectorConfigError(
                f"Missing API key environment variable '{self.api_key_env}' "
                f"for source '{self.name}'"
            )
        return key

    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        api_key = self._resolve_api_key()
        records: list[RawRecord] = []

        for page_no in range(1, self.max_pages + 1):
            params: dict[str, object] = {
                "serviceKey": api_key,
                "pageNo": page_no,
                "numOfRows": self.num_of_rows,
                "resultType": self.result_type,
            }
            result = await client.get(self.base_url, params=params, metrics=metrics)
            try:
                data = json.loads(result.text)
            except json.JSONDecodeError as exc:
                raise ParseError(f"Invalid JSON from Public Data OpenAPI: {exc}") from exc

            items, total_count = _extract_items_and_total(data)
            if not items:
                break

            for idx, item in enumerate(items):
                ext_id = str(item.get("recrutPblntSn") or item.get("id") or f"p{page_no}-{idx}")
                records.append(
                    RawRecord(
                        source=self.name,
                        external_id=ext_id,
                        payload=item,
                        source_url=result.url,
                    )
                )

            if len(items) < self.num_of_rows:
                break
            if total_count is not None and page_no * self.num_of_rows >= total_count:
                break

        return records

    def parse(self, raw: RawRecord) -> JobPosting:
        if not isinstance(raw.payload, dict):
            raise ParseError("Public Data OpenAPI payload must be a JSON object")
        item = raw.payload
        ext_id = str(item.get("recrutPblntSn") or raw.external_id).strip()
        title = str(item.get("recrutPbancTtl") or "").strip()
        company = str(item.get("instNm") or "").strip()
        src_url = str(item.get("srcUrl") or "").strip()

        if not ext_id or not title or not company or not src_url:
            raise ParseError(
                f"Public Data record '{ext_id}' missing required fields (title/instNm/srcUrl)"
            )

        tags: list[str] = ["public-data-openapi"]
        for field_name in ("ncsCdNmLst", "recrutSeNm"):
            raw_val = item.get(field_name)
            if isinstance(raw_val, str) and raw_val.strip():
                tags.extend(part.strip() for part in raw_val.split(",") if part.strip())

        try:
            return JobPosting(
                source=self.name,
                external_id=ext_id,
                title=title,
                company=company,
                location=str(item["workRgnNmLst"]).strip() if item.get("workRgnNmLst") else None,
                department=str(item["ncsCdNmLst"]).strip() if item.get("ncsCdNmLst") else None,
                employment_type=normalize_employment_type(
                    str(item.get("hireTypeNmLst") or "")
                ),
                url=src_url,
                posted_at=format_yyyymmdd(item.get("pbancBgngYmd")),
                expires_at=format_yyyymmdd(item.get("pbancEndYmd")),
                tags=tags,
            )
        except ValidationError as exc:
            raise ParseError(f"Validation failed for Public Data record '{ext_id}': {exc}") from exc
