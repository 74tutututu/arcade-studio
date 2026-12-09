from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = Field(repr=False)
    minio_endpoint: AnyHttpUrl
    minio_public_endpoint: AnyHttpUrl
    minio_access_key: str = Field(repr=False)
    minio_secret_key: SecretStr
    minio_bucket: str
    web_origin: str
    llm_model: str
    llm_vision: bool = False
    llm_reasoning_effort: Literal["", "low", "medium", "high"] = ""
    llm_max_tokens: int = Field(default=8192, gt=0)
    llm_api_key: SecretStr
    llm_base_url: str | None = None  # OpenAI-compatible base URL; None = use OpenAI default
    llm_timeout: int = 300  # streaming chunk gap limit; whole generation may run longer
    session_secret: SecretStr
    debug: bool = False
