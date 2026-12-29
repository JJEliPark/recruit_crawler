"""HTML connector targeting the built-in local sandbox job board."""

from __future__ import annotations

from urllib.parse import urljoin

from bs4 import BeautifulSoup
from pydantic import ValidationError

from recruit_crawler.connectors._helpers import normalize_employment_type
from recruit_crawler.core.exceptions import ParseError, RobotsDisallowedError
from recruit_crawler.core.interfaces import SourceConnector
from recruit_crawler.core.models import JobPosting, RawRecord, SourceMetrics
from recruit_crawler.fetcher.http_client import PoliteHttpClient


class SandboxHtmlConnector(SourceConnector):
    """Crawls paginated HTML cards from the local sandbox server."""

    def __init__(
        self,
        name: str,
        *,
        start_url: str,
        max_pages: int = 5,
        probe_disallowed_url: str | None = None,
    ) -> None:
        super().__init__(name)
        self.start_url = start_url
        self.max_pages = max(1, max_pages)
        self.probe_disallowed_url = probe_disallowed_url

    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        if self.probe_disallowed_url:
            try:
                await client.get(self.probe_disallowed_url, metrics=metrics)
            except RobotsDisallowedError:
                pass

        records: list[RawRecord] = []
        current_url: str | None = self.start_url
        visited: set[str] = set()

        for _ in range(self.max_pages):
            if not current_url or current_url in visited:
                break
            visited.add(current_url)

            result = await client.get(current_url, metrics=metrics)
            page_records, next_url = self.extract_records(result.text, result.url)
            records.extend(page_records)
            current_url = next_url

        return records

    def extract_records(self, html: str, page_url: str) -> tuple[list[RawRecord], str | None]:
        """Extract raw card HTML snippets and optional next-page link."""
        soup = BeautifulSoup(html, "html.parser")
        cards = soup.select("article.job-card")
        records: list[RawRecord] = []

        for index, card in enumerate(cards):
            external_id = (card.get("data-job-id") or f"card-{index}").strip()
            records.append(
                RawRecord(
                    source=self.name,
                    external_id=external_id,
                    payload={"html": str(card), "page_url": page_url},
                    source_url=page_url,
                )
            )

        next_link = soup.select_one("a[rel='next']")
        next_url: str | None = None
        if next_link and next_link.get("href"):
            next_url = urljoin(page_url, str(next_link["href"]))
        return records, next_url

    def parse(self, raw: RawRecord) -> JobPosting:
        if not isinstance(raw.payload, dict) or "html" not in raw.payload:
            raise ParseError("Sandbox HTML payload must contain 'html' string")

        card_html = str(raw.payload["html"])
        page_url = str(raw.payload.get("page_url") or raw.source_url)
        soup = BeautifulSoup(card_html, "html.parser")
        card = soup.select_one("article.job-card")
        if card is None:
            raise ParseError("Missing <article class='job-card'> root element")

        external_id = str(card.get("data-job-id") or "").strip()
        title_el = card.select_one(".job-title")
        company_el = card.select_one(".job-company")
        location_el = card.select_one(".job-location")
        dept_el = card.select_one(".job-department")
        type_el = card.select_one(".job-type")
        posted_el = card.select_one(".job-posted")
        link_el = card.select_one("a.job-link")
        tag_els = card.select(".job-tag")

        if not external_id:
            raise ParseError("Missing data-job-id attribute on job card")
        if title_el is None or not title_el.get_text(strip=True):
            raise ParseError(f"Missing .job-title for job '{external_id}'")
        if company_el is None or not company_el.get_text(strip=True):
            raise ParseError(f"Missing .job-company for job '{external_id}'")
        if link_el is None or not link_el.get("href"):
            raise ParseError(f"Missing a.job-link[href] for job '{external_id}'")

        abs_url = urljoin(page_url, str(link_el["href"]).strip())
        try:
            return JobPosting(
                source=self.name,
                external_id=external_id,
                title=title_el.get_text(strip=True),
                company=company_el.get_text(strip=True),
                location=location_el.get_text(strip=True) if location_el else None,
                department=dept_el.get_text(strip=True) if dept_el else None,
                employment_type=normalize_employment_type(
                    type_el.get_text(strip=True) if type_el else None
                ),
                url=abs_url,
                posted_at=posted_el.get_text(strip=True) if posted_el else None,
                tags=[tag.get_text(strip=True) for tag in tag_els if tag.get_text(strip=True)],
            )
        except ValidationError as exc:
            raise ParseError(f"Validation failed for job '{external_id}': {exc}") from exc
