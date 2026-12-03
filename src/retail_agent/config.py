"""Runtime configuration, read from the environment and `.env`. Model names and limits are configuration, not code."""

from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="AGENT_", extra="ignore", frozen=True)

    google_api_key: SecretStr = Field(validation_alias="GOOGLE_API_KEY")
    google_cloud_project: str = Field(validation_alias="GOOGLE_CLOUD_PROJECT")

    primary_model: str = "gemini-3.5-flash-lite"
    fallback_model: str = "gemini-3.1-flash-lite"
    model_http_attempts: PositiveInt = 2
    thinking_level: Literal["minimal", "low", "medium", "high"] = "medium"

    max_llm_calls_per_turn: PositiveInt = 8
    max_tool_retries: int = Field(default=2, ge=0)

    max_scan_bytes: PositiveInt = 1_000_000_000
    max_result_rows: PositiveInt = 200
    query_timeout_seconds: PositiveInt = 60

    users_file: Path = Path("config/users.toml")
    data_dir: Path = Path(".data")

    trace_content: bool = False
    show_thoughts: bool = False
