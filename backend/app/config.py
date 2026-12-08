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
    llm_api_key: SecretStr
    llm_base_url: str | None = None  # OpenAI-compatible base URL; None = use OpenAI default
    session_secret: SecretStr
    debug: bool = False
