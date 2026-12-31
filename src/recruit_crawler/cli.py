"""Command-line interface for recruit_crawler."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import click

from recruit_crawler.connectors.greenhouse import GreenhousePublicConnector
from recruit_crawler.connectors.lever import LeverPublicConnector
from recruit_crawler.connectors.public_data_openapi import PublicDataOpenApiConnector
from recruit_crawler.connectors.registry import build_connector
from recruit_crawler.connectors.rss import RssJobConnector
from recruit_crawler.connectors.sandbox_html import SandboxHtmlConnector
from recruit_crawler.core.config import CrawlerSettings, load_sources_config
from recruit_crawler.fetcher.http_client import PoliteHttpClient
from recruit_crawler.observability.logging import configure_logging
from recruit_crawler.pipeline.drift import DriftDetector
from recruit_crawler.pipeline.runner import CrawlerPipeline
from recruit_crawler.pipeline.state_store import SqliteStateStore
from recruit_crawler.sandbox.server import SandboxJobBoardServer
from recruit_crawler.sinks.console import ConsoleReportSink
from recruit_crawler.sinks.jsonl import JsonlSink
from recruit_crawler.sinks.sqlite_sink import SqliteSink


@click.group()
def main() -> None:
    """Compliance-first recruitment metadata crawler CLI."""


@main.command("sandbox-demo")
@click.option(
    "--output-dir",
    default="output/sandbox_demo",
    show_default=True,
    help="Directory to write JSONL, JSON report, and SQLite outputs.",
)
@click.option(
    "--log-format",
    type=click.Choice(["pretty", "json"]),
    default="pretty",
    show_default=True,
    help="Log formatting style.",
)
def sandbox_demo(output_dir: str, log_format: str) -> None:
    """Run a zero-risk, two-pass demo against the built-in local sandbox server."""
    configure_logging("INFO", log_format=log_format)
    out_path = Path(output_dir)
    state_db = out_path / "state.db"
    if state_db.exists():
        state_db.unlink()

    demo_key_env = "SANDBOX_DEMO_PUBLIC_DATA_KEY"
    prev_demo_key = os.environ.get(demo_key_env)
    os.environ[demo_key_env] = "sandbox-demo-key"

    try:
        with SandboxJobBoardServer() as server:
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
                    api_key_env=demo_key_env,
                ),
                PublicDataOpenApiConnector(
                    "public_data_no_key",
                    base_url=f"{base}/api/public-data/recruitment",
                    api_key_env="UNSET_PUBLIC_DATA_API_KEY_DEMO",
                ),
                GreenhousePublicConnector(
                    "greenhouse_mock",
                    board_token="sandbox",
                    company_name="Sandbox Greenhouse Co",
                    base_url=f"{base}/api/greenhouse",
                ),
                LeverPublicConnector(
                    "lever_mock",
                    company="sandbox",
                    company_name="Sandbox Lever Co",
                    base_url=f"{base}/api/lever",
                ),
            ]

            async def _execute_demo() -> None:
                settings = CrawlerSettings(
                    default_min_delay_sec=0.02,
                    base_backoff_sec=0.03,
                    max_retries=3,
                    drift_failure_threshold=0.2,
                    max_concurrency=4,
                )
                async with PoliteHttpClient(
                    user_agent=settings.user_agent,
                    respect_robots_txt=True,
                    default_min_delay_sec=settings.default_min_delay_sec,
                    max_retries=settings.max_retries,
                    base_backoff_sec=settings.base_backoff_sec,
                    request_timeout_sec=settings.request_timeout_sec,
                    trust_env=False,
                ) as client:
                    with SqliteStateStore(state_db) as state_store:
                        pipeline_run1 = CrawlerPipeline(
                            client=client,
                            state_store=state_store,
                            sinks=[
                                ConsoleReportSink(title="Sandbox Demo - Pass 1 (Initial Crawl)"),
                                JsonlSink(out_path),
                                SqliteSink(state_db),
                            ],
                            drift_detector=DriftDetector(settings.drift_failure_threshold),
                            max_concurrency=settings.max_concurrency,
                        )
                        await pipeline_run1.run(connectors)

                        pipeline_run2 = CrawlerPipeline(
                            client=client,
                            state_store=state_store,
                            sinks=[
                                ConsoleReportSink(
                                    title="Sandbox Demo - Pass 2 (ETag 304 + Idempotent)"
                                ),
                                JsonlSink(out_path),
                                SqliteSink(state_db),
                            ],
                            drift_detector=DriftDetector(settings.drift_failure_threshold),
                            max_concurrency=settings.max_concurrency,
                        )
                        await pipeline_run2.run(connectors)

            asyncio.run(_execute_demo())
            stats = server.stats_snapshot()
            click.echo(
                f"Sandbox server verification: admin_hits={stats['admin_hits']} "
                f"(must be 0), flaky_hits={stats['flaky_hits']}, "
                f"not_modified_hits={stats['not_modified_hits']}"
            )
            click.echo(f"Outputs written to: {out_path.resolve()}")
    finally:
        if prev_demo_key is None:
            os.environ.pop(demo_key_env, None)
        else:
            os.environ[demo_key_env] = prev_demo_key


@main.command("run")
@click.option(
    "--config",
    "config_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
)
@click.option("--output-dir", default="output", show_default=True)
@click.option(
    "--log-format",
    type=click.Choice(["pretty", "json"]),
    default="pretty",
    show_default=True,
)
def run_cmd(config_path: str, output_dir: str, log_format: str) -> None:
    """Run enabled connectors defined in a YAML source configuration file."""
    settings = CrawlerSettings(
        output_dir=Path(output_dir),
        state_db_path=Path(output_dir) / "state.db",
    )
    configure_logging(settings.log_level, log_format=log_format)

    sources_cfg = load_sources_config(config_path)
    connectors = [build_connector(item) for item in sources_cfg.sources if item.enabled]
    if not connectors:
        click.echo("No enabled sources found in configuration.")
        return

    async def _execute() -> None:
        async with PoliteHttpClient(
            user_agent=settings.user_agent,
            respect_robots_txt=settings.respect_robots_txt,
            default_min_delay_sec=settings.default_min_delay_sec,
            max_retries=settings.max_retries,
            base_backoff_sec=settings.base_backoff_sec,
            request_timeout_sec=settings.request_timeout_sec,
        ) as client:
            with SqliteStateStore(settings.state_db_path) as state_store:
                pipeline = CrawlerPipeline(
                    client=client,
                    state_store=state_store,
                    sinks=[
                        ConsoleReportSink(title="Recruit Crawler Run Report"),
                        JsonlSink(settings.output_dir),
                        SqliteSink(settings.state_db_path),
                    ],
                    drift_detector=DriftDetector(settings.drift_failure_threshold),
                    max_concurrency=settings.max_concurrency,
                )
                await pipeline.run(connectors)

    asyncio.run(_execute())


@main.command("validate-config")
@click.option(
    "--config",
    "config_path",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
)
def validate_config_cmd(config_path: str) -> None:
    """Validate a YAML source configuration and check optional API key env vars."""
    sources_cfg = load_sources_config(config_path)
    click.echo(f"Config valid: {len(sources_cfg.sources)} source(s) defined in {config_path}")
    for entry in sources_cfg.sources:
        build_connector(entry)
        state = "enabled" if entry.enabled else "disabled"
        note = ""
        if entry.type.strip().lower() == "public_data_openapi":
            env_name = str(entry.options.get("api_key_env", "PUBLIC_DATA_API_KEY"))
            has_key = bool(os.environ.get(env_name, "").strip())
            note = f" [api_key_env={env_name}: {'SET' if has_key else 'NOT SET - will skip'}]"
        click.echo(f"  - {entry.name} ({entry.type}, {state}){note}")


@main.command("sandbox-serve")
@click.option("--host", default="127.0.0.1", show_default=True)
@click.option("--port", default=8765, show_default=True, type=int)
def sandbox_serve_cmd(host: str, port: int) -> None:
    """Start the standalone local mock job board server."""
    SandboxJobBoardServer(host=host, port=port).serve_forever_blocking()


if __name__ == "__main__":
    main()
