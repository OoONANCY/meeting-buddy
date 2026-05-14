from __future__ import annotations

import hmac
import logging
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, HTTPException, Request, status

from app.core.config import Settings
from app.core.redaction import redact
from app.schemas.meetings import (
    AddAvatarRequest,
    AddAvatarResponse,
    DeleteMeetingBotResponse,
    JoinMeetingRequest,
    ListMeetingBotsResponse,
    MeetingBot,
    MeetingBotStatusResponse,
)
from app.services.anam import AnamService
from app.services.recall import RecallService, extract_bot_status, extract_meeting_url
from app.services.store import BotRecord, InMemoryBotStore

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/meetings", tags=["meetings"])


@router.post(
    "/add-avatar",
    response_model=AddAvatarResponse,
    status_code=status.HTTP_201_CREATED,
)
async def add_avatar_to_meeting(
    payload: AddAvatarRequest,
    request: Request,
) -> AddAvatarResponse:
    _require_access(request)
    return await _create_avatar_bot(payload, request)


@router.post(
    "/join",
    response_model=AddAvatarResponse,
    status_code=status.HTTP_201_CREATED,
)
async def join_meeting_from_web_page(
    payload: JoinMeetingRequest,
    request: Request,
) -> AddAvatarResponse:
    _require_access(request)
    settings = _settings(request)
    avatar_payload = AddAvatarRequest(
        meeting_url=payload.meeting_url,
        persona_id=settings.web_persona_id,
        bot_name=settings.web_bot_name,
    )
    return await _create_avatar_bot(avatar_payload, request)


async def _create_avatar_bot(
    payload: AddAvatarRequest,
    request: Request,
) -> AddAvatarResponse:
    settings = _settings(request)
    anam = _anam_service(request)
    recall = _recall_service(request)
    store = _store(request)

    session_token = await anam.create_session_token(payload)
    output_media_url = _build_meet_page_url(settings.meet_page_url, session_token)

    recall_bot = await recall.create_bot(
        meeting_url=payload.meeting_url,
        output_media_url=output_media_url,
        bot_name=payload.bot_name,
        metadata=_without_none_values({
            "source": "anam-avatar-service",
            "persona_id": payload.persona_id,
            "avatar_id": payload.avatar_id or settings.default_avatar_id,
        }),
    )

    bot_id = recall_bot.get("id")
    if not bot_id:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Recall created a bot response without an id",
        )

    bot_status = extract_bot_status(recall_bot)
    await store.add(
        bot_id=bot_id,
        meeting_url=payload.meeting_url,
        bot_name=payload.bot_name,
        status=bot_status,
        persona_id=payload.persona_id,
        avatar_id=payload.avatar_id or settings.default_avatar_id,
    )

    logger.info("Avatar bot created bot_id=%s status=%s", bot_id, bot_status)
    return AddAvatarResponse(
        bot_id=bot_id,
        status=bot_status,
        meeting_url=payload.meeting_url,
        bot_name=payload.bot_name,
        persona_id=payload.persona_id,
        avatar_id=payload.avatar_id or settings.default_avatar_id,
        info={
            "message": "Avatar bot requested to join the meeting",
            "latest_recall_status": bot_status,
        },
    )


@router.get("/{bot_id}/status", response_model=MeetingBotStatusResponse)
async def get_meeting_bot_status(bot_id: str, request: Request) -> MeetingBotStatusResponse:
    _require_access(request)
    recall = _recall_service(request)
    store = _store(request)

    recall_bot = await recall.get_bot(bot_id)
    bot_status = extract_bot_status(recall_bot)
    meeting_url = extract_meeting_url(recall_bot)

    record = await store.update_status(bot_id, bot_status, meeting_url=meeting_url)
    if record is None:
        record = await _record_from_provider(bot_id, recall_bot, bot_status, meeting_url, store)

    return MeetingBotStatusResponse(
        bot=_to_schema(record),
        provider=redact(
            {
                "recall_status": bot_status,
                "status_changes": recall_bot.get("status_changes", []),
                "meeting_url": recall_bot.get("meeting_url"),
            }
        ),
    )


@router.delete("/{bot_id}", response_model=DeleteMeetingBotResponse)
async def remove_avatar_from_meeting(
    bot_id: str,
    request: Request,
) -> DeleteMeetingBotResponse:
    _require_access(request)
    recall = _recall_service(request)
    store = _store(request)

    await recall.leave_call(bot_id)
    await store.mark_inactive(bot_id, "leave_requested")

    return DeleteMeetingBotResponse(
        bot_id=bot_id,
        status="leave_requested",
        message="Recall was asked to remove the avatar from the meeting",
    )


@router.get("", response_model=ListMeetingBotsResponse)
async def list_active_meeting_bots(request: Request) -> ListMeetingBotsResponse:
    _require_access(request)
    records = await _store(request).list_active()
    return ListMeetingBotsResponse(bots=[_to_schema(record) for record in records])


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _anam_service(request: Request) -> AnamService:
    return request.app.state.anam_service


def _recall_service(request: Request) -> RecallService:
    return request.app.state.recall_service


def _store(request: Request) -> InMemoryBotStore:
    return request.app.state.bot_store


def _require_access(request: Request) -> None:
    expected = _settings(request).web_access_token
    if expected is None:
        return

    supplied = request.headers.get("x-access-token")
    authorization = request.headers.get("authorization", "")
    if not supplied and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()

    if not supplied or not hmac.compare_digest(supplied, expected.get_secret_value()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid access token",
        )


def _to_schema(record: BotRecord) -> MeetingBot:
    return MeetingBot(**record.to_dict())


async def _record_from_provider(
    bot_id: str,
    recall_bot: dict,
    bot_status: str,
    meeting_url: str,
    store: InMemoryBotStore,
) -> BotRecord:
    bot_name = recall_bot.get("bot_name") or "Anam Avatar"
    return await store.add(
        bot_id=bot_id,
        meeting_url=meeting_url,
        bot_name=bot_name,
        status=bot_status,
        persona_id=None,
        avatar_id=None,
    )


def _build_meet_page_url(base_url: str, session_token: str) -> str:
    parts = urlsplit(base_url)
    path = parts.path or "/"
    if not path.endswith("/"):
        path = f"{path}/"

    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["token"] = session_token

    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            path,
            urlencode(query),
            parts.fragment,
        )
    )


def _without_none_values(values: dict[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in values.items() if value is not None}
