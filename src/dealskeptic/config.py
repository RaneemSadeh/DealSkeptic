"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # Language model: "ollama" runs locally and is free, "anthropic" uses Claude.
    llm_provider: Literal["ollama", "anthropic"] = "ollama"
    anthropic_model: str = "claude-opus-5-6"
    anthropic_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b"
    ollama_context: int = 8192
    ollama_gpu_layers: int | None = None  # 99 = keep the whole model on the graphics card
    # Let the local skeptic write long free-text reasoning first. Off by default: the fact-by-fact
    # answer already makes it reason, and qwen3:4b often ran out of space in free text.
    ollama_reasoning: bool = False
    llm_concurrency: int = 0  # 0 = pick a safe value for the provider

    # Search database. Leave QDRANT_URL empty to use an embedded database on disk.
    qdrant_url: str = ""
    qdrant_api_key: str = ""
    collection: str = "filings"

    # MCP server
    mcp_url: str = "http://127.0.0.1:9000/mcp"
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 9000
    mcp_allowed_hosts: str = ""  # comma-separated, needed inside Docker

    # Web app
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    # Set to false on a public server: visitors read the saved reports but cannot start a review.
    reviews_enabled: bool = True

    # Stop starting new reviews once this much has been spent today (Claude only).
    daily_budget_usd: float = 5.0

    # The SEC asks automated clients to name themselves and give a contact address.
    sec_user_agent: str = ""

    data_dir: Path = ROOT / "data"
    models_dir: Path = ROOT / "data" / "models"
    runs_dir: Path = ROOT / "runs"
    evals_dir: Path = ROOT / "evals"
    examples_dir: Path = ROOT / "examples"

    @property
    def model_name(self) -> str:
        return self.anthropic_model if self.llm_provider == "anthropic" else self.ollama_model

    @property
    def concurrency(self) -> int:
        if self.llm_concurrency:
            return self.llm_concurrency
        return 6 if self.llm_provider == "anthropic" else 1


@lru_cache
def get_settings() -> Settings:
    return Settings()
