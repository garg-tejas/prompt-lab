from functools import lru_cache
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_WEAK_SECRETS = {"change-me", "change-this-super-secret-key-in-production"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file="../.env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "PromptLab"
    environment: str = "development"
    secret_key: str = "change-me"
    allowed_origins: str = "http://localhost:5173"

    # Database
    database_url: str = "postgresql+asyncpg://promptlab:promptlab_secret@localhost:5432/promptlab"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Clerk
    clerk_secret_key: str = ""
    clerk_jwt_issuer: str = ""

    # LLM
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    # Model endpoints on private addresses (Ollama, vLLM) outside development.
    allow_private_model_hosts: bool = False

    # Eval runs: a worker silent for this long is presumed dead, and a run that outlives
    # the budget is checkpointed and requeued before Celery's hard time limit.
    eval_lease_seconds: float = 90
    eval_run_budget_seconds: float = 2400

    @model_validator(mode="after")
    def _require_real_secret_in_production(self):
        weak = self.secret_key in _WEAK_SECRETS or len(self.secret_key) < 32
        if self.environment == "production" and weak:
            raise ValueError("SECRET_KEY must be a random string of at least 32 characters in production")
        return self

    @property
    def allowed_origins_list(self) -> List[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",")]


@lru_cache
def get_settings() -> Settings:
    return Settings()
