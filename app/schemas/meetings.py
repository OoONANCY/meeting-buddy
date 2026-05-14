from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator


NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OptionalId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=128)]


class AddAvatarRequest(BaseModel):
    meeting_url: str = Field(
        ...,
        description="Google Meet, Zoom, or Microsoft Teams meeting URL.",
    )
    persona_id: OptionalId | None = Field(
        default=None,
        description="Existing Anam persona ID. Mutually exclusive with ephemeral persona fields.",
    )
    avatar_id: OptionalId | None = Field(
        default=None,
        description="Anam avatar ID for an ephemeral persona.",
    )
    voice_id: OptionalId | None = Field(
        default=None,
        description="Anam voice ID for an ephemeral persona.",
    )
    llm_id: OptionalId | None = Field(
        default=None,
        description="Anam LLM ID for an ephemeral persona.",
    )
    system_prompt: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=8000),
    ] | None = Field(
        default=None,
        description="Optional system prompt for an ephemeral persona.",
    )
    bot_name: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    ] = "Anam Avatar"
    avatar_model: Literal["cara-2", "cara-3", "cara-4-latest"] = "cara-3"

    @field_validator("meeting_url")
    @classmethod
    def validate_meeting_url(cls, value: str) -> str:
        stripped = value.strip()
        parsed = urlparse(stripped)
        host = parsed.netloc.lower()

        if parsed.scheme != "https" or not host or not parsed.path:
            raise ValueError("meeting_url must be a valid HTTPS meeting URL")

        if _is_google_meet(host, parsed.path):
            return stripped
        if _is_zoom(host, parsed.path):
            return stripped
        if _is_teams(host, parsed.path):
            return stripped

        raise ValueError("meeting_url must be a Google Meet, Zoom, or Microsoft Teams URL")

    @model_validator(mode="after")
    def validate_persona_config(self) -> "AddAvatarRequest":
        ephemeral_fields = [self.avatar_id, self.voice_id, self.llm_id, self.system_prompt]
        if self.persona_id and any(ephemeral_fields):
            raise ValueError(
                "Use either persona_id or ephemeral persona fields "
                "(avatar_id, voice_id, llm_id, system_prompt), not both"
            )
        return self


class JoinMeetingRequest(BaseModel):
    meeting_url: str = Field(
        ...,
        description="Google Meet, Zoom, or Microsoft Teams meeting URL.",
    )

    @field_validator("meeting_url")
    @classmethod
    def validate_meeting_url(cls, value: str) -> str:
        return AddAvatarRequest.validate_meeting_url(value)


class MeetingBot(BaseModel):
    bot_id: str
    meeting_url: str
    bot_name: str
    status: str
    created_at: datetime
    updated_at: datetime
    is_active: bool
    persona_id: str | None = None
    avatar_id: str | None = None


class AddAvatarResponse(BaseModel):
    bot_id: str
    status: str
    meeting_url: str
    bot_name: str
    persona_id: str | None = None
    avatar_id: str | None = None
    info: dict[str, Any] = Field(default_factory=dict)


class MeetingBotStatusResponse(BaseModel):
    bot: MeetingBot
    provider: dict[str, Any] = Field(default_factory=dict)


class DeleteMeetingBotResponse(BaseModel):
    bot_id: str
    status: str
    message: str


class ListMeetingBotsResponse(BaseModel):
    bots: list[MeetingBot]


def _is_google_meet(host: str, path: str) -> bool:
    if host != "meet.google.com":
        return False
    # Common form: /abc-defg-hij. Also allow Google Meet lookup/scheduling paths.
    return len(path.strip("/")) >= 3


def _is_zoom(host: str, path: str) -> bool:
    return host.endswith("zoom.us") and "/j/" in path


def _is_teams(host: str, path: str) -> bool:
    teams_hosts = {
        "teams.microsoft.com",
        "teams.live.com",
    }
    return host in teams_hosts and len(path.strip("/")) > 0
