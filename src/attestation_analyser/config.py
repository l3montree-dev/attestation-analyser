from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env")

    log_file: Path = Path("logs/attestation_analyser.log")
    log_file_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    cache_path: Path = Path("data/http_cache")
    cache_expiry: timedelta = timedelta(days=7)

    # Rate limits per registry host in the form of (max. requests, per seconds) pairs.
    # e.g. (1, 2) = one request every two seconds, (60, 60) = 60 requests per minute
    # Note: Redundant constraints will fail (e.g. [(1, 2), (60, 60)])
    # https://docs.pypi.org/api/
    # https://guides.rubygems.org/rubygems-org-rate-limits/ -> (10, 1)
    # https://docs.npmjs.com/policies/crawlers -> (1, 1)
    request_limits: dict[str, list[tuple[int, int]]] = {
        "pypi.org": [(2, 1), (60, 60)],
        "rubygems.org": [(2, 1), (60, 60)],
        "registry.npmjs.org": [(1, 2)],
    }
    request_user_agent: str | None = None


settings = Settings()
