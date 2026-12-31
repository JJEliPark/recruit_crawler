"""In-memory conditional GET cache supporting ETag and Last-Modified."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


@dataclass
class CachedResponse:
    status_code: int
    text: str
    headers: dict[str, str]
    etag: str | None = None
    last_modified: str | None = None


def canonical_cache_key(url: str, params: Mapping[str, object] | None = None) -> str:
    """Build a deterministic cache key from URL and sorted query parameters."""
    parts = urlsplit(url)
    query_items = parse_qsl(parts.query, keep_blank_values=True)
    if params:
        for key, value in params.items():
            if value is not None:
                query_items.append((str(key), str(value)))
    query_items.sort()
    normalized_query = urlencode(query_items)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, normalized_query, ""))


class HttpConditionalCache:
    """Stores validator headers and response bodies for 304 Not Modified revalidation."""

    def __init__(self) -> None:
        self._entries: dict[str, CachedResponse] = {}

    def get(self, key: str) -> CachedResponse | None:
        return self._entries.get(key)

    def conditional_headers(self, key: str) -> dict[str, str]:
        entry = self._entries.get(key)
        if entry is None:
            return {}
        headers: dict[str, str] = {}
        if entry.etag:
            headers["If-None-Match"] = entry.etag
        if entry.last_modified:
            headers["If-Modified-Since"] = entry.last_modified
        return headers

    def store(
        self,
        key: str,
        status_code: int,
        text: str,
        headers: Mapping[str, str],
    ) -> None:
        lower_headers = {k.lower(): v for k, v in headers.items()}
        etag = lower_headers.get("etag")
        last_modified = lower_headers.get("last-modified")
        if etag or last_modified:
            self._entries[key] = CachedResponse(
                status_code=status_code,
                text=text,
                headers=dict(lower_headers),
                etag=etag,
                last_modified=last_modified,
            )

    def clear(self) -> None:
        self._entries.clear()
