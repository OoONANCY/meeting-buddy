from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ExternalServiceError
from app.core.redaction import redact

logger = logging.getLogger(__name__)


class RecallService:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def create_bot(
        self,
        *,
        meeting_url: str,
        output_media_url: str,
        bot_name: str,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "meeting_url": meeting_url,
            "bot_name": bot_name,
            "output_media": {
                "camera": {
                    "kind": "webpage",
                    "config": {
                        "url": output_media_url,
                    },
                },
            },
        }
        if metadata:
            payload["metadata"] = metadata
        if self._settings.recall_bot_variant:
            payload["variant"] = {
                "zoom": self._settings.recall_bot_variant,
                "google_meet": self._settings.recall_bot_variant,
                "microsoft_teams": self._settings.recall_bot_variant,
            }

        logger.info("Creating Recall bot meeting_url=%s bot_name=%s", meeting_url, bot_name)
        return await self._request("POST", "/bot/", json=payload, expected_status={200, 201})

    async def get_bot(self, bot_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/bot/{bot_id}/")

    async def list_bots(self, *, limit: int = 20, offset: int | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if offset is not None:
            params["offset"] = offset
        return await self._request("GET", "/bot/", params=params)

    async def leave_call(self, bot_id: str) -> dict[str, Any]:
        logger.info("Requesting Recall bot leave_call bot_id=%s", bot_id)
        return await self._request("POST", f"/bot/{bot_id}/leave_call/")

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        expected_status: set[int] | None = None,
    ) -> dict[str, Any]:
        expected_status = expected_status or {200, 201, 204}
        url = f"{self._settings.recall_api_url}{path}"

        for attempt in range(1, 4):
            try:
                response = await self._client.request(
                    method,
                    url,
                    headers=self._headers(),
                    json=json,
                    params=params,
                )
            except httpx.RequestError as exc:
                raise ExternalServiceError(
                    "recall",
                    f"Unable to reach Recall API: {exc}",
                ) from exc

            if response.status_code in {429, 503, 507} and attempt < 3:
                wait_seconds = self._retry_wait_seconds(response)
                logger.warning(
                    "Recall API returned retryable status=%s attempt=%s wait_seconds=%s",
                    response.status_code,
                    attempt,
                    wait_seconds,
                )
                await asyncio.sleep(wait_seconds)
                continue

            if response.status_code not in expected_status:
                raise self._build_error(response)

            if response.status_code == 204 or not response.content:
                return {}
            return response.json() or {}

        raise ExternalServiceError("recall", "Recall API retry attempts exhausted")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Token {self._settings.recall_api_key.get_secret_value()}",
            "Content-Type": "application/json",
        }

    @staticmethod
    def _retry_wait_seconds(response: httpx.Response) -> int:
        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            return min(max(int(retry_after), 1), 60)
        if response.status_code == 507:
            return 30
        if response.status_code == 503:
            return 10
        return 5

    @staticmethod
    def _build_error(response: httpx.Response) -> ExternalServiceError:
        try:
            details = response.json()
            message = details.get("detail") or details.get("error") or str(details)
        except ValueError:
            details = {"body": response.text}
            message = response.text or f"HTTP {response.status_code}"

        if response.status_code == 401:
            message = "Invalid Recall API key or region"
        elif response.status_code == 403:
            message = f"Recall access denied: {message}"
        elif response.status_code == 404:
            message = "Recall bot or endpoint not found"
        elif response.status_code == 429:
            message = "Recall rate limit exceeded"
        elif response.status_code == 507:
            message = "Recall bot capacity is temporarily unavailable"

        return ExternalServiceError(
            "recall",
            message,
            upstream_status_code=response.status_code,
            details=redact(details),
        )


def extract_bot_status(bot: dict[str, Any]) -> str:
    status_changes = bot.get("status_changes") or []
    if status_changes:
        latest = status_changes[-1] or {}
        return latest.get("code") or "unknown"
    return bot.get("status") or "created"


def extract_meeting_url(bot: dict[str, Any], fallback: str = "") -> str:
    meeting_url = bot.get("meeting_url")
    if isinstance(meeting_url, dict):
        return meeting_url.get("url") or fallback
    if isinstance(meeting_url, str):
        return meeting_url
    return fallback
