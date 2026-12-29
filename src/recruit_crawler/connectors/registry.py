"""Factory registry mapping YAML source configurations to connector instances."""

from __future__ import annotations

from recruit_crawler.connectors.greenhouse import GreenhousePublicConnector
from recruit_crawler.connectors.lever import LeverPublicConnector
from recruit_crawler.connectors.public_data_openapi import PublicDataOpenApiConnector
from recruit_crawler.connectors.rss import RssJobConnector
from recruit_crawler.connectors.sandbox_html import SandboxHtmlConnector
from recruit_crawler.core.config import SourceConfig
from recruit_crawler.core.exceptions import ConnectorConfigError
from recruit_crawler.core.interfaces import SourceConnector


def build_connector(config: SourceConfig) -> SourceConnector:
    """Instantiate a SourceConnector from a validated SourceConfig entry."""
    opts = config.options
    source_type = config.type.strip().lower()

    try:
        if source_type == "sandbox_html":
            return SandboxHtmlConnector(
                name=config.name,
                start_url=str(opts["start_url"]),
                max_pages=int(opts.get("max_pages", 5)),
                probe_disallowed_url=(
                    str(opts["probe_disallowed_url"]) if opts.get("probe_disallowed_url") else None
                ),
            )
        if source_type == "rss":
            return RssJobConnector(
                name=config.name,
                feed_url=str(opts["feed_url"]),
                default_company=str(opts.get("default_company", "Unknown Organization")),
            )
        if source_type == "greenhouse":
            return GreenhousePublicConnector(
                name=config.name,
                board_token=str(opts["board_token"]),
                company_name=str(opts["company_name"]) if opts.get("company_name") else None,
                base_url=str(opts.get("base_url", "https://boards-api.greenhouse.io")),
            )
        if source_type == "lever":
            return LeverPublicConnector(
                name=config.name,
                company=str(opts["company"]),
                company_name=str(opts["company_name"]) if opts.get("company_name") else None,
                base_url=str(opts.get("base_url", "https://api.lever.co")),
            )
        if source_type == "public_data_openapi":
            return PublicDataOpenApiConnector(
                name=config.name,
                base_url=str(
                    opts.get("base_url", "https://apis.data.go.kr/1051000/recruitment/list")
                ),
                api_key_env=str(opts.get("api_key_env", "PUBLIC_DATA_API_KEY")),
                num_of_rows=int(opts.get("num_of_rows", 20)),
                max_pages=int(opts.get("max_pages", 2)),
                result_type=str(opts.get("result_type", "json")),
            )
    except KeyError as exc:
        raise ConnectorConfigError(
            f"Source '{config.name}' ({source_type}) missing required option: {exc}"
        ) from exc

    raise ConnectorConfigError(f"Unsupported connector type '{config.type}' for '{config.name}'")
