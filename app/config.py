from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = Field(default="AI Lead Conversion Assistant for Realtors", alias="APP_NAME")
    app_env: str = Field(default="development", alias="APP_ENV")
    app_debug: bool = Field(default=True, alias="APP_DEBUG")
    app_host: str = Field(default="0.0.0.0", alias="APP_HOST")
    app_port: int = Field(default=8000, alias="APP_PORT")
    app_base_url: str = Field(default="https://your-app.up.railway.app", alias="APP_BASE_URL")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    supabase_url: str = Field(alias="SUPABASE_URL")
    supabase_service_role_key: str = Field(alias="SUPABASE_SERVICE_ROLE_KEY")
    supabase_anon_key: str = Field(default="", alias="SUPABASE_ANON_KEY")

    groq_api_key: str = Field(default="", alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.1-8b-instant", alias="GROQ_MODEL")

    sendgrid_inbound_token: str = Field(default="", alias="SENDGRID_INBOUND_TOKEN")
    sendgrid_inbound_domain: str = Field(default="leads.yourdomain.com", alias="SENDGRID_INBOUND_DOMAIN")

    smtp_host: str = Field(default="", alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_username: str = Field(default="", alias="SMTP_USERNAME")
    smtp_password: str = Field(default="", alias="SMTP_PASSWORD")
    smtp_use_tls: bool = Field(default=True, alias="SMTP_USE_TLS")
    default_from_email: str = Field(default="no-reply@example.com", alias="DEFAULT_FROM_EMAIL")

    imap_enabled: bool = Field(default=False, alias="IMAP_ENABLED")
    imap_host: str = Field(default="", alias="IMAP_HOST")
    imap_port: int = Field(default=993, alias="IMAP_PORT")
    imap_username: str = Field(default="", alias="IMAP_USERNAME")
    imap_password: str = Field(default="", alias="IMAP_PASSWORD")
    imap_folder: str = Field(default="INBOX", alias="IMAP_FOLDER")
    imap_use_ssl: bool = Field(default=True, alias="IMAP_USE_SSL")

    http_timeout_seconds: float = Field(default=12.0, alias="HTTP_TIMEOUT_SECONDS")
    request_retry_count: int = Field(default=3, alias="REQUEST_RETRY_COUNT")
    request_retry_backoff_ms: int = Field(default=400, alias="REQUEST_RETRY_BACKOFF_MS")
    conversation_memory_messages: int = Field(default=6, alias="CONVERSATION_MEMORY_MESSAGES")
    fallback_reply_text: str = Field(
        default="Got it - I'll have the agent follow up shortly.",
        alias="FALLBACK_REPLY_TEXT",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
