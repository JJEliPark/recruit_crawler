"""JSONL + JSON report sink."""

from __future__ import annotations

import json
from pathlib import Path

from recruit_crawler.core.interfaces import Sink
from recruit_crawler.core.models import ChangeStatus, DeadLetterRecord, JobPosting, RunReport


class JsonlSink(Sink):
    """Writes normalized postings, dead letters, and a run report as UTF-8 JSON/JSONL."""

    def __init__(self, output_dir: str | Path) -> None:
        self.output_dir = Path(output_dir)

    def write(
        self,
        postings: list[tuple[JobPosting, ChangeStatus]],
        dead_letters: list[DeadLetterRecord],
        report: RunReport,
    ) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)

        postings_path = self.output_dir / "postings.jsonl"
        with postings_path.open("w", encoding="utf-8") as fh:
            for posting, status in postings:
                record = posting.model_dump(mode="json")
                record["change_status"] = status.value
                record["dedup_key"] = posting.dedup_key()
                record["content_hash"] = posting.content_hash()
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

        dlq_path = self.output_dir / "dead_letters.jsonl"
        with dlq_path.open("w", encoding="utf-8") as fh:
            for item in dead_letters:
                fh.write(json.dumps(item.model_dump(mode="json"), ensure_ascii=False) + "\n")

        report_path = self.output_dir / "run_report.json"
        report_path.write_text(
            json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
