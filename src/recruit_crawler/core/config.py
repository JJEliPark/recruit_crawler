"""Runtime settings and YAML source configuration models."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CrawlerSettings(BaseSettings):
    """Environment-configurable crawler runtime settings."""

    model_config = SettingsConfigDict(
        env_prefix="RECRUIT_CRAWLER_",
        env_file=".env",
        extra="ignore",
    )

    user_agent: str = (
        "RecruitCrawlerBot/0.1 "
        "(+https://github.com/example/recruit_crawler; contact: maintainer@example.com)"
    )
    default_min_delay_sec: float = Field(default=0.25, ge=0.0)
    max_retries: int = Field(default=3, ge=0)
    base_backoff_sec: float = Field(default=0.1, ge=0.0)
    request_timeout_sec: float = Field(default=10.0, gt=0.0)
    respect_robots_txt: bool = True
    drift_failure_threshold: float = Field(default=0.2, ge=0.0, le=1.0)
    max_concurrency: int = Field(default=4, ge=1)
    log_level: str = "INFO"
    state_db_path: Path = Path("output/state.db")
    output_dir: Path = Path("output")


class SourceConfig(BaseModel):
    """Configuration entry for a single connector."""

    name: str = Field(..., min_length=1)
    type: str = Field(..., min_length=1)
    enabled: bool = True
    options: dict[str, Any] = Field(default_factory=dict)


class SourcesFileConfig(BaseModel):
    """Top-level schema for YAML source configuration files."""

    sources: list[SourceConfig] = Field(default_factory=list)


def load_sources_config(path: str | Path) -> SourcesFileConfig:
    """Load and validate a YAML sources configuration file."""
    config_path = Path(path)
    raw_text = config_path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw_text) or {}
    return SourcesFileConfig.model_validate(data)
