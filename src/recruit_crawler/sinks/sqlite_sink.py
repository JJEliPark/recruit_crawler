"""SQLite sink storing normalized job postings and run telemetry history."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from pathlib import Path

from recruit_crawler.core.interfaces import Sink
from recruit_crawler.core.models import ChangeStatus, DeadLetterRecord, JobPosting, RunReport


class SqliteSink(Sink):
    """Persists normalized postings and run reports into a SQLite database."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with closing(sqlite3.connect(str(self.db_path))) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_postings (
                    dedup_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    external_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    location TEXT,
                    department TEXT,
                    employment_type TEXT NOT NULL,
                    url TEXT NOT NULL,
                    posted_at TEXT,
                    expires_at TEXT,
                    tags_json TEXT NOT NULL,
                    change_status TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    collected_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS run_history (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL,
                    report_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def write(
        self,
        postings: list[tuple[JobPosting, ChangeStatus]],
        dead_letters: list[DeadLetterRecord],
        report: RunReport,
    ) -> None:
        with closing(sqlite3.connect(str(self.db_path))) as conn:
            for posting, status in postings:
                conn.execute(
                    """
                    INSERT INTO job_postings (
                        dedup_key, source, external_id, title, company,
                        location, department, employment_type, url,
                        posted_at, expires_at, tags_json, change_status,
                        content_hash, collected_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dedup_key) DO UPDATE SET
                        title = excluded.title,
                        company = excluded.company,
                        location = excluded.location,
                        department = excluded.department,
                        employment_type = excluded.employment_type,
                        url = excluded.url,
                        posted_at = excluded.posted_at,
                        expires_at = excluded.expires_at,
                        tags_json = excluded.tags_json,
                        change_status = excluded.change_status,
                        content_hash = excluded.content_hash,
                        collected_at = excluded.collected_at
                    """,
                    (
                        posting.dedup_key(),
                        posting.source,
                        posting.external_id,
                        posting.title,
                        posting.company,
                        posting.location,
                        posting.department,
                        posting.employment_type.value,
                        str(posting.url),
                        posting.posted_at,
                        posting.expires_at,
                        json.dumps(posting.tags, ensure_ascii=False),
                        status.value,
                        posting.content_hash(),
                        posting.collected_at.isoformat(),
                    ),
                )
            conn.execute(
                """
                INSERT OR REPLACE INTO run_history (run_id, started_at, finished_at, report_json)
                VALUES (?, ?, ?, ?)
                """,
                (
                    report.run_id,
                    report.started_at.isoformat(),
                    report.finished_at.isoformat(),
                    report.model_dump_json(),
                ),
            )
            conn.commit()
