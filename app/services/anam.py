from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ExternalServiceError
from app.core.redaction import redact
from app.schemas.meetings import AddAvatarRequest

logger = logging.getLogger(__name__)

WAKE_GATE_INSTRUCTIONS = """

[Wake phrase gating]
You are in a live meeting as {bot_name}. You must only respond when the latest user
utterance explicitly addresses you with one of these wake phrases: {wake_phrases}.
Treat obvious speech-to-text variants of those phrases as valid only when the
speaker is clearly addressing you.

If the latest user utterance does not include one of those wake phrases, stay
completely silent. Do not greet, acknowledge, explain that you are waiting, or
say anything like "I'm here". If the skip_turn tool is available, use it to skip
your response and produce no spoken reply.

When a valid wake phrase is present, ignore the wake phrase itself and answer
only the actual request. Keep replies concise and natural for speech.
""".strip()


class AnamService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def create_session_token(self, request: AddAvatarRequest) -> str:
        persona_config = self._build_persona_config(request)
        payload: dict[str, Any] = {
            "clientLabel": request.bot_name,
            "personaConfig": persona_config,
        }

        logger.info(
            "Creating Anam session token persona_id=%s avatar_id=%s",
            request.persona_id,
            request.avatar_id or self._settings.default_avatar_id,
        )

        try:
            response = await self._client.post(
                f"{self._settings.anam_api_url}/v1/auth/session-token",
                headers=self._headers(),
                json=payload,
            )
        except httpx.RequestError as exc:
            raise ExternalServiceError(
                "anam",
                f"Unable to reach Anam API: {exc}",
            ) from exc

        if response.status_code >= 400:
            raise self._build_error(response)

        data = response.json()
        session_token = data.get("sessionToken")
        if not session_token:
            raise ExternalServiceError(
                "anam",
                "Anam did not return a sessionToken",
                details=redact(data),
            )

        return session_token

    def _build_persona_config(self, request: AddAvatarRequest) -> dict[str, Any]:
        if request.persona_id:
            return {"personaId": request.persona_id}

        config: dict[str, Any] = {
            "name": request.bot_name,
            "avatarModel": request.avatar_model,
            "avatarId": request.avatar_id or self._settings.default_avatar_id,
            "voiceId": request.voice_id or self._settings.default_voice_id,
            "llmId": request.llm_id or self._settings.default_llm_id,
            "systemPrompt": self._build_system_prompt(request),
            "skipGreeting": self._settings.skip_greeting,
        }
        if self._settings.max_session_length_seconds:
            config["maxSessionLengthSeconds"] = self._settings.max_session_length_seconds
        if self._settings.silence_before_session_end_seconds:
            config["voiceDetectionOptions"] = {
                "silenceBeforeSessionEndSeconds": (
                    self._settings.silence_before_session_end_seconds
                ),
            }
        if self._settings.skip_turn_tool_id:
            config["toolIds"] = [self._settings.skip_turn_tool_id]
        return config

    def _build_system_prompt(self, request: AddAvatarRequest) -> str:
        base_prompt = request.system_prompt or self._settings.default_system_prompt
        if not self._settings.wake_gate_enabled:
            return base_prompt

        wake_phrases = ", ".join(
            phrase.strip()
            for phrase in self._settings.wake_phrases.split(",")
            if phrase.strip()
        )
        if not wake_phrases:
            return base_prompt

        return (
            f"{base_prompt}\n\n"
            f"{WAKE_GATE_INSTRUCTIONS.format(bot_name=request.bot_name, wake_phrases=wake_phrases)}"
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._settings.anam_api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _build_error(response: httpx.Response) -> ExternalServiceError:
        try:
            details = response.json()
            message = details.get("message") or details.get("error") or str(details)
        except ValueError:
            details = {"body": response.text}
            message = response.text or f"HTTP {response.status_code}"

        if response.status_code == 401:
            message = "Invalid Anam API key"
        elif response.status_code == 403:
            message = f"Anam access denied: {message}"
        elif response.status_code == 429:
            message = "Anam rate limit exceeded"

        return ExternalServiceError(
            "anam",
            message,
            upstream_status_code=response.status_code,
            details=redact(details),
        )
