from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    anam_api_key: SecretStr = Field(validation_alias="ANAM_API_KEY")
    recall_api_key: SecretStr = Field(validation_alias="RECALL_API_KEY")

    anam_api_url: str = Field(
        default="https://api.anam.ai",
        validation_alias="ANAM_API_URL",
    )
    recall_api_url: str = Field(
        default="https://us-west-2.recall.ai/api/v1",
        validation_alias="RECALL_API_URL",
    )
    meet_page_url: str = Field(
        default="https://meet.anam.ai",
        validation_alias="MEET_PAGE_URL",
    )

    log_level: str = Field(default="INFO", validation_alias="LOG_LEVEL")
    http_timeout_seconds: float = Field(
        default=30.0,
        validation_alias="HTTP_TIMEOUT_SECONDS",
    )
    recall_bot_variant: str | None = Field(
        default=None,
        validation_alias="RECALL_BOT_VARIANT",
    )
    cors_allowed_origins: str = Field(
        default="",
        validation_alias="CORS_ALLOWED_ORIGINS",
    )
    web_access_token: SecretStr | None = Field(
        default=None,
        validation_alias="ANAM_WEB_ACCESS_TOKEN",
    )
    web_persona_id: str | None = Field(
        default=None,
        validation_alias="ANAM_WEB_PERSONA_ID",
    )
    web_bot_name: str = Field(
        default="Sia",
        validation_alias="ANAM_WEB_BOT_NAME",
    )

    default_avatar_id: str = Field(
        default="30fa96d0-26c4-4e55-94a0-517025942e18",
        validation_alias="ANAM_DEFAULT_AVATAR_ID",
    )
    default_voice_id: str = Field(
        default="6bfbe25a-979d-40f3-a92b-5394170af54b",
        validation_alias="ANAM_DEFAULT_VOICE_ID",
    )
    default_llm_id: str = Field(
        default="7736a22f-2d79-4720-952c-25fdca55ad40",
        validation_alias="ANAM_DEFAULT_LLM_ID",
    )
    default_system_prompt: str = Field(
        default=(
            "You are a helpful, concise AI assistant joining a live meeting. "
            "Respond naturally, keep answers brief unless detail is requested, "
            "and avoid interrupting participants."
        ),
        validation_alias="ANAM_DEFAULT_SYSTEM_PROMPT",
    )
    wake_gate_enabled: bool = Field(default=True, validation_alias="ANAM_WAKE_GATE_ENABLED")
    wake_phrases: str = Field(
        default="hey sia,hey see yeah,a see yeah",
        validation_alias="ANAM_WAKE_PHRASES",
    )
    skip_turn_tool_id: str | None = Field(default=None, validation_alias="ANAM_SKIP_TURN_TOOL_ID")
    max_session_length_seconds: int | None = Field(
        default=1800,
        validation_alias="ANAM_MAX_SESSION_LENGTH_SECONDS",
    )
    skip_greeting: bool = Field(default=True, validation_alias="ANAM_SKIP_GREETING")
    silence_before_session_end_seconds: int | None = Field(
        default=1800,
        validation_alias="ANAM_SILENCE_BEFORE_SESSION_END_SECONDS",
    )

    @field_validator("anam_api_key", "recall_api_key", mode="before")
    @classmethod
    def require_non_empty_secret(cls, value: str | SecretStr) -> str | SecretStr:
        if value is None or not str(value).strip():
            raise ValueError("API keys must not be empty")
        return value

    @field_validator("anam_api_url", "meet_page_url")
    @classmethod
    def strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("recall_api_url")
    @classmethod
    def normalize_recall_api_url(cls, value: str) -> str:
        normalized = value.rstrip("/")
        if not normalized.endswith("/api/v1"):
            normalized = f"{normalized}/api/v1"
        return normalized

    @field_validator("skip_turn_tool_id", "web_persona_id", "web_access_token", mode="before")
    @classmethod
    def empty_string_to_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, SecretStr):
            return value
        if not str(value).strip():
            return None
        return value.strip()

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.cors_allowed_origins.split(",")
            if origin.strip()
        ]

    @field_validator("max_session_length_seconds", "silence_before_session_end_seconds")
    @classmethod
    def require_positive_seconds(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("duration settings must be positive seconds")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
