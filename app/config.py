"""Typed, explicit application configuration."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, model_validator


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Settings(BaseModel):
    """Runtime settings loaded once and safe to inject in tests."""

    model_config = ConfigDict(frozen=True)

    project_root: Path = PROJECT_ROOT
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    auth_origin: str = "http://127.0.0.1:8000"
    database_url: str = "sqlite:///data/surabayasambat_unified.db"
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:8000", "http://localhost:8000")

    llm_provider: str = "sahabat_ai"
    llm_model_id: str = "csalab/sahabatai1:llama3_instruct_Q4_K_M"
    llm_base_url: str = "http://127.0.0.1:11434/v1"
    llm_model_version: str = "local-ollama"
    llm_quantization: str = "Q4_K_M"
    llm_temperature: float = 0.0
    llm_max_tokens: int = 400
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    prompt_version: str = "complaint-extraction-v3"
    taxonomy_version: str = "taxonomy-v2"

    circuit_failure_threshold: int = 2
    circuit_cooldown_seconds: float = 30.0
    circuit_half_open_successes: int = 1

    scheduler_enabled: bool = True
    analysis_interval_seconds: int = 30
    analysis_batch_size: int = 2

    apify_tokens: tuple[str, ...] = ()
    apify_request_timeout_seconds: int = 300
    apify_estimated_cost_per_call: float = 0.032
    external_geocoding_enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def normalize_database_url(cls, data):
        data = dict(data or {})
        value = data.get("database_url", "sqlite:///data/surabayasambat_unified.db")
        if value.startswith("sqlite:///data/"):
            relative = value.removeprefix("sqlite:///")
            root = Path(data.get("project_root", PROJECT_ROOT))
            data["database_url"] = f"sqlite:///{(root / relative).resolve().as_posix()}"
        return data

    @property
    def config_dir(self) -> Path:
        return self.project_root / "config"

    @property
    def data_dir(self) -> Path:
        return self.project_root / "data"

    @property
    def prompt_path(self) -> Path:
        filename = f"{self.prompt_version.replace('-', '_')}.txt"
        candidate = self.project_root / "app" / "modules" / "intelligence" / "prompts" / filename
        if candidate.exists():
            return candidate
        return self.project_root / "app" / "modules" / "intelligence" / "prompts" / "complaint_extraction_v3.txt"

    @property
    def verifier_prompt_path(self) -> Path:
        return self.project_root / "app" / "modules" / "intelligence" / "prompts" / "complaint_verification_v1.txt"

    def ensure_directories(self) -> None:
        if os.getenv("VERCEL") == "1":
            return
        for relative in ("data", "data/raw", "data/snapshots", "data/annotations", "data/evaluation", "data/exports"):
            (self.project_root / relative).mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    tokens = tuple(
        token.strip()
        for key, token in sorted(os.environ.items())
        if key.startswith("APIFY_TOKEN_") and token.strip()
    )
    origins = tuple(
        item.strip()
        for item in os.getenv("CORS_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000").split(",")
        if item.strip()
    )
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=int(os.getenv("APP_PORT", "8000")),
        auth_origin=os.getenv("AUTH_ORIGIN", f'http://127.0.0.1:{os.getenv("APP_PORT", "8000")}'),
        database_url=os.getenv("DATABASE_URL", "sqlite:///data/surabayasambat_unified.db"),
        cors_origins=origins,
        llm_provider=os.getenv("LLM_PROVIDER", "sahabat_ai"),
        llm_model_id=os.getenv("LLM_MODEL_ID", "csalab/sahabatai1:llama3_instruct_Q4_K_M"),
        llm_base_url=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1"),
        llm_model_version=os.getenv("LLM_MODEL_VERSION", "local-ollama"),
        llm_quantization=os.getenv("LLM_QUANTIZATION", "Q4_K_M"),
        llm_temperature=float(os.getenv("LLM_TEMPERATURE", "0")),
        llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "400")),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "60")),
        llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
        prompt_version=os.getenv("PROMPT_VERSION", "complaint-extraction-v3"),
        taxonomy_version=os.getenv("TAXONOMY_VERSION", "taxonomy-v2"),
        circuit_failure_threshold=int(os.getenv("CIRCUIT_FAILURE_THRESHOLD", "2")),
        circuit_cooldown_seconds=float(os.getenv("CIRCUIT_COOLDOWN_SECONDS", "30")),
        circuit_half_open_successes=int(os.getenv("CIRCUIT_HALF_OPEN_SUCCESSES", "1")),
        scheduler_enabled=_env_bool("SCHEDULER_ENABLED", True),
        analysis_interval_seconds=int(os.getenv("ANALYSIS_INTERVAL_SECONDS", "30")),
        analysis_batch_size=int(os.getenv("ANALYSIS_BATCH_SIZE", "2")),
        apify_tokens=tokens,
        apify_request_timeout_seconds=int(os.getenv("APIFY_REQUEST_TIMEOUT_SECONDS", "300")),
        apify_estimated_cost_per_call=float(os.getenv("APIFY_ESTIMATED_COST_PER_CALL", "0.032")),
        external_geocoding_enabled=_env_bool("EXTERNAL_GEOCODING_ENABLED", True),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = load_settings()
    settings.ensure_directories()
    return settings
