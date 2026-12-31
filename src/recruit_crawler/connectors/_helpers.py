"""Shared normalization helpers for connector parsers."""

from __future__ import annotations

from recruit_crawler.core.models import EmploymentType


def normalize_employment_type(value: str | None) -> EmploymentType:
    """Map free-form Korean/English employment labels to EmploymentType."""
    if not value:
        return EmploymentType.UNKNOWN
    text = value.strip().lower()
    if any(
        token in text
        for token in ("정규직", "full-time", "full time", "full_time", "permanent")
    ):
        return EmploymentType.FULL_TIME
    if any(token in text for token in ("인턴", "intern", "체험형")):
        return EmploymentType.INTERN
    if any(token in text for token in ("계약직", "contract", "비정규", "무기계약")):
        return EmploymentType.CONTRACT
    if any(token in text for token in ("파트", "시간제", "part-time", "part time", "part_time")):
        return EmploymentType.PART_TIME
    return EmploymentType.UNKNOWN


def format_yyyymmdd(value: str | None) -> str | None:
    """Convert YYYYMMDD strings from public OpenAPIs to YYYY-MM-DD."""
    if not value:
        return None
    cleaned = str(value).strip()
    if len(cleaned) == 8 and cleaned.isdigit():
        return f"{cleaned[:4]}-{cleaned[4:6]}-{cleaned[6:8]}"
    return cleaned or None
