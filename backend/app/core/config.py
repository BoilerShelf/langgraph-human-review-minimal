"""Settings. The only place that reads the environment."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # openai, anthropic, google_genai, groq (LangChain), llamaindex:openai, or custom.
    model_provider: str = "openai"
    model_name: str = "gpt-6-luna"
    # Secrets: loaded from the environment only, masked in repr and logs, never given a value here.
    model_api_key: SecretStr = SecretStr("")
    # Each provider's own variable, so that it also works from backend/.env without Docker.
    openai_api_key: SecretStr = SecretStr("")
    anthropic_api_key: SecretStr = SecretStr("")
    google_api_key: SecretStr = SecretStr("")
    groq_api_key: SecretStr = SecretStr("")
    # Used with MODEL_PROVIDER=custom: your own model function, as "module:function".
    model_factory: str = ""
    # A limit on drafts, so that a run cannot go round for ever and keep spending.
    max_revisions: int = Field(3, ge=1)
    model_timeout_seconds: float = Field(60, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
