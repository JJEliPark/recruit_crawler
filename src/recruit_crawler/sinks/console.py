"""ASCII-safe Rich console summary reporter."""

from __future__ import annotations

from rich import box
from rich.console import Console
from rich.table import Table

from recruit_crawler.core.interfaces import Sink
from recruit_crawler.core.models import ChangeStatus, DeadLetterRecord, JobPosting, RunReport


class ConsoleReportSink(Sink):
    """Prints a compact per-source metrics summary table to the terminal."""

    def __init__(
        self,
        *,
        title: str = "Recruit Crawler Run Report",
        console: Console | None = None,
    ) -> None:
        self.title = title
        if console is not None:
            self.console = console
        else:
            default_width = max(112, Console().width)
            self.console = Console(width=default_width, safe_box=True, legacy_windows=False)

    def write(
        self,
        postings: list[tuple[JobPosting, ChangeStatus]],
        dead_letters: list[DeadLetterRecord],
        report: RunReport,
    ) -> None:
        table = Table(title=f"{self.title} (run_id={report.run_id})", box=box.ASCII)
        table.add_column("Source", style="bold", no_wrap=True)
        table.add_column("Req", justify="right", no_wrap=True)
        table.add_column("304", justify="right", no_wrap=True)
        table.add_column("Robots", justify="right", no_wrap=True)
        table.add_column("Retry", justify="right", no_wrap=True)
        table.add_column("New", justify="right", no_wrap=True)
        table.add_column("Upd", justify="right", no_wrap=True)
        table.add_column("Same", justify="right", no_wrap=True)
        table.add_column("Fail", justify="right", no_wrap=True)
        table.add_column("Status", no_wrap=True)

        for s in report.sources:
            if s.skipped_reason:
                status = "SKIPPED (no key)"
            elif s.error:
                status = f"ERROR: {s.error[:24]}"
            elif s.drift_detected:
                status = "DRIFT DETECTED"
            else:
                status = f"OK ({s.duration_ms:.0f}ms)"

            table.add_row(
                s.source,
                str(s.requests_made),
                str(s.cache_hits_304),
                str(s.blocked_by_robots),
                str(s.retries),
                str(s.new_items),
                str(s.updated_items),
                str(s.unchanged_items),
                str(s.failed_items),
                status,
            )

        self.console.print(table)
        if dead_letters:
            self.console.print(f"Dead letters recorded: {len(dead_letters)}")
