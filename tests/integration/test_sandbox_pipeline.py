"""End-to-end integration tests against the built-in SandboxJobBoardServer."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from recruit_crawler.connectors.greenhouse import GreenhousePublicConnector
from recruit_crawler.connectors.lever import LeverPublicConnector
from recruit_crawler.connectors.public_data_openapi import PublicDataOpenApiConnector
from recruit_crawler.connectors.rss import RssJobConnector
from recruit_crawler.connectors.sandbox_html import SandboxHtmlConnector
from recruit_crawler.fetcher.http_client import PoliteHttpClient
from recruit_crawler.pipeline.drift import DriftDetector
from recruit_crawler.pipeline.runner import CrawlerPipeline
from recruit_crawler.pipeline.state_store import SqliteStateStore
from recruit_crawler.sandbox.server import SandboxJobBoardServer
from recruit_crawler.sinks.jsonl import JsonlSink
from recruit_crawler.sinks.sqlite_sink import SqliteSink


class SandboxPipelineIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_two_pass_sandbox_pipeline(self) -> None:
        key_env = "TEST_SANDBOX_OPENAPI_KEY"
        missing_env = "TEST_SANDBOX_MISSING_KEY"
        os.environ[key_env] = "valid-mock-key"
        os.environ.pop(missing_env, None)

        try:
            with tempfile.TemporaryDirectory() as tmpdir, SandboxJobBoardServer() as server:
                out_dir = Path(tmpdir)
                state_db = out_dir / "state.db"
                base = server.base_url

                connectors = [
                    SandboxHtmlConnector(
                        "sandbox_html",
                        start_url=f"{base}/jobs?page=1",
                        max_pages=3,
                        probe_disallowed_url=f"{base}/admin/private-jobs",
                    ),
                    SandboxHtmlConnector(
                        "sandbox_flaky",
                        start_url=f"{base}/jobs-flaky",
                        max_pages=1,
                    ),
                    SandboxHtmlConnector(
                        "sandbox_drifted",
                        start_url=f"{base}/jobs-drifted",
                        max_pages=1,
                    ),
                    RssJobConnector(
                        "sandbox_rss",
                        feed_url=f"{base}/feed.xml",
                        default_company="OpenFeed Studio",
                    ),
                    PublicDataOpenApiConnector(
                        "public_data_mock",
                        base_url=f"{base}/api/public-data/recruitment",
                        api_key_env=key_env,
                    ),
                    PublicDataOpenApiConnector(
                        "public_data_skipped",
                        base_url=f"{base}/api/public-data/recruitment",
                        api_key_env=missing_env,
                    ),
                    GreenhousePublicConnector(
                        "greenhouse_mock",
                        board_token="sandbox",
                        base_url=f"{base}/api/greenhouse",
                    ),
                    LeverPublicConnector(
                        "lever_mock",
                        company="sandbox",
                        base_url=f"{base}/api/lever",
                    ),
                ]

                async with PoliteHttpClient(
                    user_agent="TestRecruitCrawler/0.1",
                    respect_robots_txt=True,
                    default_min_delay_sec=0.01,
                    base_backoff_sec=0.02,
                    max_retries=3,
                    trust_env=False,
                ) as client:
                    with SqliteStateStore(state_db) as state_store:
                        pipeline = CrawlerPipeline(
                            client=client,
                            state_store=state_store,
                            sinks=[JsonlSink(out_dir), SqliteSink(state_db)],
                            drift_detector=DriftDetector(0.2),
                            max_concurrency=4,
                        )
                        report1 = await pipeline.run(connectors)
                        report2 = await pipeline.run(connectors)

                by_src1 = {m.source: m for m in report1.sources}
                by_src2 = {m.source: m for m in report2.sources}
                stats = server.stats_snapshot()

                # robots.txt must block /admin/private-jobs before it ever hits the server.
                self.assertEqual(stats["admin_hits"], 0)
                self.assertEqual(by_src1["sandbox_html"].blocked_by_robots, 1)
                self.assertEqual(by_src1["sandbox_html"].new_items, 3)

                # Flaky endpoint must recover after 429 + 503 retries.
                self.assertEqual(by_src1["sandbox_flaky"].retries, 2)
                self.assertEqual(by_src1["sandbox_flaky"].new_items, 1)
                self.assertIsNone(by_src1["sandbox_flaky"].error)

                # Drifted HTML must flag drift and record dead letters without killing siblings.
                self.assertTrue(by_src1["sandbox_drifted"].drift_detected)
                self.assertEqual(by_src1["sandbox_drifted"].failed_items, 2)
                self.assertEqual(by_src1["sandbox_drifted"].new_items, 1)

                # OpenAPI connector succeeds with key and skips cleanly without key.
                self.assertEqual(by_src1["public_data_mock"].new_items, 2)
                self.assertIsNotNone(by_src1["public_data_skipped"].skipped_reason)
                self.assertIsNone(by_src1["public_data_skipped"].error)

                # RSS, Greenhouse, and Lever normalize properly.
                self.assertEqual(by_src1["sandbox_rss"].new_items, 2)
                self.assertEqual(by_src1["greenhouse_mock"].new_items, 1)
                self.assertEqual(by_src1["lever_mock"].new_items, 1)

                # Second run must hit ETag 304 cache and report UNCHANGED idempotently.
                self.assertGreater(report2.total_cache_hits, 0)
                self.assertGreater(stats["not_modified_hits"], 0)
                self.assertEqual(report2.total_new, 0)
                self.assertEqual(by_src2["sandbox_html"].unchanged_items, 3)
                self.assertEqual(by_src2["public_data_mock"].unchanged_items, 2)

                # Sinks must persist expected files and rows.
                self.assertTrue((out_dir / "postings.jsonl").exists())
                self.assertTrue((out_dir / "dead_letters.jsonl").exists())
                report_json = json.loads((out_dir / "run_report.json").read_text(encoding="utf-8"))
                self.assertEqual(report_json["run_id"], report2.run_id)

                with closing(sqlite3.connect(str(state_db))) as conn:
                    count = conn.execute("SELECT COUNT(*) FROM job_postings").fetchone()[0]
                    runs = conn.execute("SELECT COUNT(*) FROM run_history").fetchone()[0]
                self.assertEqual(count, 11)
                self.assertEqual(runs, 2)
        finally:
            os.environ.pop(key_env, None)


if __name__ == "__main__":
    unittest.main()
