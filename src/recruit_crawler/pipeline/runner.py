"""Async crawler pipeline runner with concurrency control and fault isolation."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence

from recruit_crawler.core.exceptions import ConnectorConfigError
from recruit_crawler.core.interfaces import Sink, SourceConnector
from recruit_crawler.core.models import (
    ChangeStatus,
    DeadLetterRecord,
    JobPosting,
    RunReport,
    SourceMetrics,
    utc_now,
)
from recruit_crawler.fetcher.http_client import PoliteHttpClient
from recruit_crawler.pipeline.drift import DriftDetector
from recruit_crawler.pipeline.state_store import SqliteStateStore

logger = logging.getLogger(__name__)


class CrawlerPipeline:
    """Coordinates connectors, compliance fetching, diffing, drift detection, and sinks."""

    def __init__(
        self,
        *,
        client: PoliteHttpClient,
        state_store: SqliteStateStore,
        sinks: Sequence[Sink] = (),
        drift_detector: DriftDetector | None = None,
        max_concurrency: int = 4,
    ) -> None:
        self.client = client
        self.state_store = state_store
        self.sinks = list(sinks)
        self.drift_detector = drift_detector or DriftDetector()
        self.max_concurrency = max(1, max_concurrency)

    async def _run_source(
        self,
        connector: SourceConnector,
        semaphore: asyncio.Semaphore,
    ) -> tuple[SourceMetrics, list[tuple[JobPosting, ChangeStatus]], list[DeadLetterRecord]]:
        async with semaphore:
            metrics = SourceMetrics(source=connector.name)
            classified: list[tuple[JobPosting, ChangeStatus]] = []
            dead_letters: list[DeadLetterRecord] = []
            t0 = time.perf_counter()

            try:
                raw_records = await connector.fetch_raw(self.client, metrics)
                metrics.raw_items = len(raw_records)

                parsed_postings: list[JobPosting] = []
                for raw in raw_records:
                    try:
                        posting = connector.parse(raw)
                        parsed_postings.append(posting)
                        metrics.parsed_items += 1
                    except Exception as exc:  # noqa: BLE001
                        metrics.failed_items += 1
                        excerpt = str(raw.payload)
                        if len(excerpt) > 300:
                            excerpt = f"{excerpt[:300]}..."
                        dead_letters.append(
                            DeadLetterRecord(
                                source=connector.name,
                                source_url=raw.source_url,
                                error_type=type(exc).__name__,
                                error_message=str(exc),
                                raw_excerpt=excerpt,
                            )
                        )

                drift = self.drift_detector.evaluate(metrics.raw_items, metrics.failed_items)
                metrics.drift_detected = drift.detected
                metrics.drift_message = drift.message
                if drift.detected:
                    logger.warning(
                        "Schema drift detected for %s: %s",
                        connector.name,
                        drift.message,
                    )

                # Never mark existing postings CLOSED when drift or fetch errors occur.
                allow_close = not drift.detected
                active_classified, closed_postings = self.state_store.reconcile(
                    connector.name,
                    parsed_postings,
                    allow_close=allow_close,
                )
                for posting, status in active_classified:
                    if status == ChangeStatus.NEW:
                        metrics.new_items += 1
                    elif status == ChangeStatus.UPDATED:
                        metrics.updated_items += 1
                    elif status == ChangeStatus.UNCHANGED:
                        metrics.unchanged_items += 1
                    classified.append((posting, status))

                for closed in closed_postings:
                    metrics.closed_items += 1
                    classified.append((closed, ChangeStatus.CLOSED))

            except ConnectorConfigError as exc:
                metrics.skipped_reason = str(exc)
                logger.info("Skipping source %s: %s", connector.name, exc)
            except Exception as exc:  # noqa: BLE001
                metrics.error = f"{type(exc).__name__}: {exc}"
                logger.error("Source %s failed: %s", connector.name, metrics.error)
                dead_letters.append(
                    DeadLetterRecord(
                        source=connector.name,
                        source_url=connector.name,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                        raw_excerpt="source-level failure",
                    )
                )
            finally:
                metrics.duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            return metrics, classified, dead_letters

    async def run(self, connectors: Sequence[SourceConnector]) -> RunReport:
        """Execute all connectors with bounded concurrency and dispatch to sinks."""
        started_at = utc_now()
        run_id = uuid.uuid4().hex[:12]
        semaphore = asyncio.Semaphore(self.max_concurrency)

        results = await asyncio.gather(
            *(self._run_source(connector, semaphore) for connector in connectors)
        )

        all_metrics: list[SourceMetrics] = []
        all_postings: list[tuple[JobPosting, ChangeStatus]] = []
        all_dead_letters: list[DeadLetterRecord] = []

        for metrics, classified, dead_letters in results:
            all_metrics.append(metrics)
            all_postings.extend(classified)
            all_dead_letters.extend(dead_letters)

        finished_at = utc_now()
        report = RunReport(
            run_id=run_id,
            started_at=started_at,
            finished_at=finished_at,
            sources=all_metrics,
        )

        for sink in self.sinks:
            sink.write(all_postings, all_dead_letters, report)

        return report
