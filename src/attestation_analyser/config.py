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

    # Minimum seconds between requests for each registry host
    request_min_interval_sec: dict[str, float] = {
        "pypi.org": 1,  # https://docs.pypi.org/api/
        "rubygems.org": 1,  # https://guides.rubygems.org/rubygems-org-rate-limits/ (min 0.1)
        "registry.npmjs.org": 2,  # https://docs.npmjs.com/policies/crawlers (min 1)
    }
    requests_user_agent: str | None = None


settings = Settings()
