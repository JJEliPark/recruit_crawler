"""Safe RSS 2.0 / Atom job feed connector using defusedxml."""

from __future__ import annotations

import hashlib
from xml.etree.ElementTree import Element

from defusedxml import ElementTree as SafeET
from pydantic import ValidationError

from recruit_crawler.core.exceptions import ParseError
from recruit_crawler.core.interfaces import SourceConnector
from recruit_crawler.core.models import JobPosting, RawRecord, SourceMetrics
from recruit_crawler.fetcher.http_client import PoliteHttpClient


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _child_text(element: Element, name: str) -> str | None:
    for child in element:
        if _local_name(child.tag) == name and child.text:
            cleaned = child.text.strip()
            if cleaned:
                return cleaned
    return None


def _child_link(element: Element) -> str | None:
    for child in element:
        if _local_name(child.tag) == "link":
            href = child.attrib.get("href")
            if href and href.strip():
                return href.strip()
            if child.text and child.text.strip():
                return child.text.strip()
    return None


def _child_categories(element: Element) -> list[str]:
    tags: list[str] = []
    for child in element:
        if _local_name(child.tag) == "category":
            term = child.attrib.get("term") or (child.text.strip() if child.text else "")
            if term:
                tags.append(term)
    return tags


class RssJobConnector(SourceConnector):
    """Parses RSS 2.0 and Atom job feeds safely with defusedxml."""

    def __init__(
        self,
        name: str,
        *,
        feed_url: str,
        default_company: str = "Unknown Organization",
    ) -> None:
        super().__init__(name)
        self.feed_url = feed_url
        self.default_company = default_company

    async def fetch_raw(
        self,
        client: PoliteHttpClient,
        metrics: SourceMetrics,
    ) -> list[RawRecord]:
        result = await client.get(self.feed_url, metrics=metrics)
        return self.extract_records(result.text, result.url)

    def extract_records(self, xml_text: str, source_url: str) -> list[RawRecord]:
        try:
            root = SafeET.fromstring(xml_text)
        except Exception as exc:  # noqa: BLE001
            raise ParseError(f"Invalid or unsafe XML feed from {source_url}: {exc}") from exc

        root_name = _local_name(root.tag).lower()
        entries: list[Element] = []
        if root_name == "feed":
            entries = [child for child in root if _local_name(child.tag) == "entry"]
        else:
            for child in root.iter():
                if _local_name(child.tag) == "item":
                    entries.append(child)

        records: list[RawRecord] = []
        for idx, entry in enumerate(entries):
            title = _child_text(entry, "title")
            link = _child_link(entry)
            guid = _child_text(entry, "guid") or _child_text(entry, "id")
            published = (
                _child_text(entry, "pubDate")
                or _child_text(entry, "published")
                or _child_text(entry, "updated")
            )
            company = _child_text(entry, "author") or self.default_company
            categories = _child_categories(entry)

            ext_seed = guid or link or f"{title}-{idx}"
            external_id = (
                guid
                if guid and len(guid) <= 128 and " " not in guid
                else hashlib.sha1(ext_seed.encode("utf-8")).hexdigest()[:16]
            )
            records.append(
                RawRecord(
                    source=self.name,
                    external_id=external_id,
                    payload={
                        "external_id": external_id,
                        "title": title,
                        "link": link,
                        "company": company,
                        "published": published,
                        "tags": categories,
                    },
                    source_url=source_url,
                )
            )
        return records

    def parse(self, raw: RawRecord) -> JobPosting:
        if not isinstance(raw.payload, dict):
            raise ParseError("RSS payload must be a dict")
        data = raw.payload
        title = data.get("title")
        link = data.get("link")
        if not title:
            raise ParseError(f"RSS item '{raw.external_id}' missing title")
        if not link:
            raise ParseError(f"RSS item '{raw.external_id}' missing link")
        try:
            return JobPosting(
                source=self.name,
                external_id=str(data.get("external_id") or raw.external_id),
                title=str(title),
                company=str(data.get("company") or self.default_company),
                url=str(link),
                posted_at=str(data["published"]) if data.get("published") else None,
                tags=[str(t) for t in data.get("tags", [])],
            )
        except ValidationError as exc:
            raise ParseError(f"Validation failed for RSS item '{raw.external_id}': {exc}") from exc
