#!/usr/bin/env python3
"""Create an ephemeral LiveKit room, dispatch the worker, and build the Recall bridge URL."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
from livekit import api


ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


@dataclass(slots=True)
class LaunchResult:
    room_name: str
    bridge_url: str
    bridge_participant_identity: str
    dispatch_id: str | None
    recall_payload: dict


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def get_recall_api_base_url() -> str:
    explicit = os.getenv("RECALL_API_BASE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit if explicit.endswith("/api/v1") else f"{explicit}/api/v1"

    region = os.getenv("RECALL_REGION", "ap-northeast-1").strip() or "ap-northeast-1"
    return f"https://{region}.recall.ai/api/v1"


def build_room_name(bot_name: str) -> str:
    slug = "".join(char.lower() if char.isalnum() else "-" for char in bot_name).strip("-")
    return f"meeting-{slug[:32] or 'assistant'}-{secrets.token_hex(4)}"


def mint_bridge_token(room_name: str, identity: str, bot_name: str) -> str:
    ttl_minutes = int(os.getenv("TOKEN_TTL_MINUTES", "480"))
    return (
        api.AccessToken(require_env("LIVEKIT_API_KEY"), require_env("LIVEKIT_API_SECRET"))
        .with_identity(identity)
        .with_name(f"{bot_name} Bridge")
        .with_ttl(timedelta(minutes=ttl_minutes))
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
                can_publish_data=False,
            )
        )
        .to_jwt()
    )


def build_bridge_url(room_name: str, bridge_token: str) -> str:
    query = urlencode(
        {
            "livekitUrl": require_env("LIVEKIT_URL"),
            "token": bridge_token,
            "avatarIdentity": os.getenv("AVATAR_IDENTITY_HINT", "anam-avatar"),
            "room": room_name,
        }
    )
    return f"{require_env('BRIDGE_BASE_URL')}?{query}"


def build_recall_variant() -> dict[str, str]:
    default_variant = os.getenv("RECALL_OUTPUT_MEDIA_VARIANT", "web_4_core")
    return {
        "zoom": os.getenv("RECALL_OUTPUT_MEDIA_VARIANT_ZOOM", default_variant),
        "google_meet": os.getenv("RECALL_OUTPUT_MEDIA_VARIANT_GOOGLE_MEET", default_variant),
        "microsoft_teams": os.getenv("RECALL_OUTPUT_MEDIA_VARIANT_MICROSOFT_TEAMS", default_variant),
    }


async def create_room(room_name: str) -> None:
    lkapi = api.LiveKitAPI(
        url=require_env("LIVEKIT_URL"),
        api_key=require_env("LIVEKIT_API_KEY"),
        api_secret=require_env("LIVEKIT_API_SECRET"),
    )
    try:
        await lkapi.room.create_room(
            api.CreateRoomRequest(
                name=room_name,
                empty_timeout=10 * 60,
                max_participants=6,
            )
        )
    except Exception as exc:
        if "already exists" not in str(exc).lower():
            raise
    finally:
        await lkapi.aclose()


async def dispatch_agent(room_name: str, metadata: dict) -> str | None:
    lkapi = api.LiveKitAPI(
        url=require_env("LIVEKIT_URL"),
        api_key=require_env("LIVEKIT_API_KEY"),
        api_secret=require_env("LIVEKIT_API_SECRET"),
    )
    try:
        response = await lkapi.agent_dispatch.create_dispatch(
            api.CreateAgentDispatchRequest(
                agent_name=os.getenv("LIVEKIT_AGENT_NAME", "meeting-assistant"),
                room=room_name,
                metadata=json.dumps(metadata),
            )
        )
        return getattr(response, "id", None) or getattr(response, "dispatch_id", None)
    finally:
        await lkapi.aclose()


def build_recall_payload(meeting_url: str, bot_name: str, bridge_url: str) -> dict:
    return {
        "meeting_url": meeting_url,
        "bot_name": bot_name,
        "output_media": {
            "camera": {
                "kind": "webpage",
                "config": {
                    "url": bridge_url,
                },
            }
        },
        "variant": build_recall_variant(),
    }


async def maybe_create_recall_bot(payload: dict) -> dict | None:
    api_key = os.getenv("RECALL_API_KEY", "").strip()
    if not api_key:
        return None

    base_url = get_recall_api_base_url()
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{base_url}/bot/",
            headers={
                "Authorization": f"Token {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        return response.json()


async def launch(meeting_url: str, bot_name: str, meeting_title: str) -> LaunchResult:
    room_name = build_room_name(bot_name)
    bridge_identity = os.getenv("BRIDGE_PARTICIPANT_IDENTITY", "recall-bridge")
    bridge_token = mint_bridge_token(room_name=room_name, identity=bridge_identity, bot_name=bot_name)
    bridge_url = build_bridge_url(room_name=room_name, bridge_token=bridge_token)

    metadata = {
        "room_name": room_name,
        "meeting_url": meeting_url,
        "meeting_title": meeting_title,
        "bot_name": bot_name,
        "bridge_url": bridge_url,
        "bridge_participant_identity": bridge_identity,
        "notes_dir": str(Path(os.getenv("MEETING_NOTES_DIR", ROOT_DIR / "meeting_notes")).resolve()),
        "kb_dir": str((ROOT_DIR / "knowledge_base").resolve()),
    }

    await create_room(room_name)
    dispatch_id = await dispatch_agent(room_name=room_name, metadata=metadata)
    recall_payload = build_recall_payload(meeting_url=meeting_url, bot_name=bot_name, bridge_url=bridge_url)

    return LaunchResult(
        room_name=room_name,
        bridge_url=bridge_url,
        bridge_participant_identity=bridge_identity,
        dispatch_id=dispatch_id,
        recall_payload=recall_payload,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch the LiveKit meeting assistant workflow.")
    parser.add_argument("--meeting-url", required=True)
    parser.add_argument("--bot-name", default=os.getenv("RECALL_BOT_NAME", "Meeting Assistant"))
    parser.add_argument("--meeting-title", default="External Meeting")
    parser.add_argument("--create-recall-bot", action="store_true")
    args = parser.parse_args()

    result = asyncio.run(launch(args.meeting_url, args.bot_name, args.meeting_title))
    print(json.dumps(asdict(result), indent=2))

    if args.create_recall_bot:
        recall_response = asyncio.run(maybe_create_recall_bot(result.recall_payload))
        if recall_response is not None:
            print(json.dumps({"recall_response": recall_response}, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
