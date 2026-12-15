"""Environment-backed settings for the local demo."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration without real-data credentials or service secrets."""

    app_name: str = "PSB DMS Coverage MVP"
    database_url: str = "postgresql+psycopg://postgres@localhost:5432/coverage"
    storage_dir: Path = Path("storage")
    preview_ttl_seconds: int = 30 * 60
    max_upload_bytes: int = 10 * 1024 * 1024
    max_upload_rows: int = 50_000
    document_llm_enabled: bool = False
    document_llm_approved_sha256: str = ""
    document_llm_max_input_chars: int = 40_000
    document_llm_max_fragment_tokens: int = 6_000
    document_llm_max_requests: int = 12
    document_llm_request_timeout_seconds: int = 120
    document_llm_total_timeout_seconds: int = 240
    document_llm_endpoint: str = "https://foundation-models.api.cloud.ru/v1/chat/completions"
    document_llm_model: str = "GigaChat/GigaChat-4-708B-A41"
    document_llm_tokenizer_file: Path | None = None
    allowed_origin: str = "http://127.0.0.1:8000"
    demo_timezone: str = "Asia/Yekaterinburg"

    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=None,
        extra="ignore",
    )


settings = Settings()
