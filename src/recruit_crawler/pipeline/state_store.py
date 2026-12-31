"""SQLite-backed state store for idempotent incremental diff detection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from recruit_crawler.core.models import ChangeStatus, JobPosting, utc_now


class SqliteStateStore:
    """Persists posting fingerprints to classify NEW, UPDATED, UNCHANGED, and CLOSED."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS posting_state (
                dedup_key TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                status TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
            """
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_posting_state_source ON posting_state(source)"
        )
        self._conn.commit()

    def reconcile(
        self,
        source: str,
        postings: list[JobPosting],
        *,
        allow_close: bool = True,
    ) -> tuple[list[tuple[JobPosting, ChangeStatus]], list[JobPosting]]:
        """Reconcile a source's latest postings against stored state.

        Returns:
            (classified_active_postings, closed_postings)
        """
        now_iso = utc_now().isoformat()
        existing_rows = self._conn.execute(
            (
                "SELECT dedup_key, content_hash, status, payload_json "
                "FROM posting_state WHERE source = ?"
            ),
            (source,),
        ).fetchall()
        existing = {row["dedup_key"]: row for row in existing_rows}

        classified: list[tuple[JobPosting, ChangeStatus]] = []
        seen_keys: set[str] = set()

        for posting in postings:
            key = posting.dedup_key()
            if key in seen_keys:
                continue
            seen_keys.add(key)
            c_hash = posting.content_hash()
            payload_json = posting.model_dump_json()

            prev = existing.get(key)
            if prev is None:
                status = ChangeStatus.NEW
                self._conn.execute(
                    """
                    INSERT INTO posting_state (
                        dedup_key, source, content_hash, status,
                        payload_json, first_seen_at, last_seen_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (key, source, c_hash, status.value, payload_json, now_iso, now_iso),
                )
            elif prev["content_hash"] != c_hash or prev["status"] == ChangeStatus.CLOSED.value:
                status = ChangeStatus.UPDATED
                self._conn.execute(
                    """
                    UPDATE posting_state
                    SET content_hash = ?, status = ?, payload_json = ?, last_seen_at = ?
                    WHERE dedup_key = ?
                    """,
                    (c_hash, status.value, payload_json, now_iso, key),
                )
            else:
                status = ChangeStatus.UNCHANGED
                self._conn.execute(
                    "UPDATE posting_state SET status = ?, last_seen_at = ? WHERE dedup_key = ?",
                    (status.value, now_iso, key),
                )
            classified.append((posting, status))

        closed_postings: list[JobPosting] = []
        if allow_close:
            for key, prev in existing.items():
                if key not in seen_keys and prev["status"] != ChangeStatus.CLOSED.value:
                    self._conn.execute(
                        "UPDATE posting_state SET status = ?, last_seen_at = ? WHERE dedup_key = ?",
                        (ChangeStatus.CLOSED.value, now_iso, key),
                    )
                    closed_postings.append(JobPosting.model_validate_json(prev["payload_json"]))

        self._conn.commit()
        return classified, closed_postings

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> SqliteStateStore:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
