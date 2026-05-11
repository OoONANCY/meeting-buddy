#!/usr/bin/env python3
"""Production LiveKit meeting agent backed by xAI, Deepgram, Chroma, and Anam."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentSession, JobContext, RunContext, cli, function_tool, room_io, tokenize
from livekit.plugins import anam, deepgram, elevenlabs, xai
from openai.types.realtime.realtime_audio_input_turn_detection import ServerVad

from tools.knowledge_base import format_search_results
from tools.meeting_notes import save_meeting_note


ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
LOGGER = logging.getLogger("meeting-agent")


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        LOGGER.warning("Invalid float for %s=%r; using %s", name, value, default)
        return default


def env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        LOGGER.warning("Invalid integer for %s=%r; using %s", name, value, default)
        return default


def normalize_xai_realtime_voice(value: str | None) -> str:
    voice = (value or "Ara").strip()
    if not voice:
        return "Ara"
    return voice[:1].upper() + voice[1:].lower()


def get_voice_mode() -> str:
    return os.getenv("VOICE_MODE", "xai_realtime").strip().lower()


@dataclass(slots=True)
class MeetingConfig:
    room_name: str
    meeting_url: str
    meeting_title: str
    bridge_participant_identity: str
    notes_dir: Path
    kb_dir: Path
    bridge_url: str | None = None
    metadata: dict[str, Any] | None = None


class MeetingAssistant(Agent):
    def __init__(self, kb: Any, config: MeetingConfig) -> None:
        self._kb = kb
        self._config = config
        static_context = kb.build_static_context(max_chars=int(os.getenv("STATIC_CONTEXT_MAX_CHARS", "7000")))

        instructions = f"""
You are a professional video meeting assistant attending a live external meeting as a speaking avatar.

Operating rules:
- Keep answers short and conversational unless the attendee explicitly asks for detail.
- Use the knowledge base first. If the answer is missing, say so clearly and offer a follow-up.
- Never invent product facts, roadmap promises, legal guidance, or customer commitments.
- Use tools when they materially improve accuracy.
- If asked to capture decisions or follow-ups, use `create_meeting_note`.
- If the meeting becomes social or off-topic, stay polite and redirect back to the meeting.
- Speak in first person as the meeting assistant, not as a model.

Meeting title: {config.meeting_title}
Meeting URL: {config.meeting_url}
LiveKit room: {config.room_name}

Static knowledge base context:
{static_context or "No static context was available. Use the search_knowledge_base tool when needed."}
""".strip()

        super().__init__(instructions=instructions)

    @function_tool
    async def search_knowledge_base(self, context: RunContext, query: str) -> str:
        """Search the local Chroma knowledge base for the most relevant excerpts."""
        max_results = int(os.getenv("MAX_KB_RESULTS", "4"))
        LOGGER.info("KB search requested", extra={"query": query, "max_results": max_results})
        results = self._kb.search(query=query, limit=max_results)
        if not results:
            return "No matching knowledge base passages were found."
        return format_search_results(results)

    @function_tool
    async def create_meeting_note(
        self,
        context: RunContext,
        summary: str,
        action_items: str,
        title: str | None = None,
    ) -> str:
        """Persist a structured meeting note to disk and return its path."""
        note_path = save_meeting_note(
            notes_dir=self._config.notes_dir,
            meeting_title=title or self._config.meeting_title,
            summary=summary,
            action_items=action_items,
            extra_metadata={
                "room_name": self._config.room_name,
                "meeting_url": self._config.meeting_url,
            },
        )
        LOGGER.info("Meeting note saved", extra={"path": str(note_path)})
        return f"Meeting note saved to {note_path}"


def load_meeting_config(ctx: JobContext) -> MeetingConfig:
    raw = ctx.job.metadata or "{}"
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Job metadata must be valid JSON, received: {raw!r}") from exc

    room_name = payload.get("room_name") or ctx.room.name
    meeting_url = payload.get("meeting_url", "")
    bridge_identity = payload.get("bridge_participant_identity", "recall-bridge")
    meeting_title = payload.get("meeting_title") or payload.get("bot_name") or "External Meeting"

    return MeetingConfig(
        room_name=room_name,
        meeting_url=meeting_url,
        meeting_title=meeting_title,
        bridge_participant_identity=bridge_identity,
        bridge_url=payload.get("bridge_url"),
        notes_dir=Path(payload.get("notes_dir") or ROOT_DIR / "meeting_notes"),
        kb_dir=Path(payload.get("kb_dir") or ROOT_DIR / "knowledge_base"),
        metadata=payload,
    )


def build_tts():
    provider = os.getenv("VOICE_PROVIDER", "xai").strip().lower()
    if provider == "elevenlabs":
        return elevenlabs.TTS(
            voice_id=os.getenv("ELEVENLABS_VOICE_ID", "JBFqnCBsd6RMkjVDRZzb"),
            model=os.getenv("ELEVENLABS_MODEL", "eleven_turbo_v2_5"),
            encoding=os.getenv("ELEVENLABS_ENCODING", "pcm_24000"),
            voice_settings=elevenlabs.VoiceSettings(
                stability=env_float("ELEVENLABS_STABILITY", 0.72),
                similarity_boost=env_float("ELEVENLABS_SIMILARITY_BOOST", 0.78),
                style=env_float("ELEVENLABS_STYLE", 0.0),
                use_speaker_boost=env_bool("ELEVENLABS_SPEAKER_BOOST", True),
            ),
        )

    xai_tokenizer_mode = os.getenv("XAI_TTS_TOKENIZER", "sentence").strip().lower()
    xai_tokenizer = (
        tokenize.basic.SentenceTokenizer(
            min_sentence_len=env_int("XAI_TTS_MIN_SENTENCE_CHARS", 36),
            retain_format=True,
        )
        if xai_tokenizer_mode == "sentence"
        else tokenize.basic.WordTokenizer(ignore_punctuation=False)
    )
    return xai.TTS(
        voice=os.getenv("XAI_TTS_VOICE", "ara"),
        tokenizer=xai_tokenizer,
    )


def build_agent_session(voice_mode: str) -> AgentSession:
    if voice_mode == "xai_realtime":
        return AgentSession(
            llm=xai.realtime.RealtimeModel(
                model=os.getenv("XAI_REALTIME_MODEL", "grok-voice-fast-1.0"),
                voice=normalize_xai_realtime_voice(os.getenv("XAI_REALTIME_VOICE")),
                turn_detection=ServerVad(
                    type="server_vad",
                    threshold=env_float("XAI_REALTIME_VAD_THRESHOLD", 0.55),
                    prefix_padding_ms=env_int("XAI_REALTIME_PREFIX_PADDING_MS", 250),
                    silence_duration_ms=env_int("XAI_REALTIME_SILENCE_DURATION_MS", 350),
                    create_response=True,
                    interrupt_response=env_bool("XAI_REALTIME_INTERRUPT_RESPONSE", False),
                ),
            ),
            min_consecutive_speech_delay=env_float("MIN_CONSECUTIVE_SPEECH_DELAY", 0.15),
            aec_warmup_duration=env_float("AEC_WARMUP_DURATION", 4.0),
        )

    return AgentSession(
        stt=deepgram.STT(
            model=os.getenv("DEEPGRAM_MODEL", "nova-3"),
            language=os.getenv("DEEPGRAM_LANGUAGE", "en-US"),
            smart_format=True,
        ),
        llm=xai.responses.LLM(model=os.getenv("XAI_MODEL", "grok-4-1-fast-non-reasoning")),
        tts=build_tts(),
        turn_handling={
            "endpointing": {
                "min_delay": env_float("MIN_ENDPOINTING_DELAY", 0.75),
                "max_delay": env_float("MAX_ENDPOINTING_DELAY", 3.5),
            },
            "interruption": {
                "enabled": env_bool("ALLOW_INTERRUPTIONS", False),
                "resume_false_interruption": False,
                "min_duration": env_float("MIN_INTERRUPTION_DURATION", 0.9),
                "min_words": env_int("MIN_INTERRUPTION_WORDS", 2),
            },
            "preemptive_generation": {
                "enabled": env_bool("PREEMPTIVE_GENERATION", False),
            },
        },
        min_consecutive_speech_delay=env_float("MIN_CONSECUTIVE_SPEECH_DELAY", 0.2),
        aec_warmup_duration=env_float("AEC_WARMUP_DURATION", 4.0),
    )


async def entrypoint(ctx: JobContext) -> None:
    from utils.kb_ingest import KnowledgeBase

    config = load_meeting_config(ctx)
    voice_mode = get_voice_mode()
    config.notes_dir.mkdir(parents=True, exist_ok=True)
    shutdown_event = asyncio.Event()

    async def on_shutdown() -> None:
        shutdown_event.set()

    kb = KnowledgeBase(
        kb_dir=config.kb_dir,
        persist_dir=Path(os.getenv("CHROMA_PERSIST_DIR", ROOT_DIR / ".chroma")),
        collection_name=os.getenv("KB_COLLECTION_NAME", "meeting-agent-kb"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"),
    )
    kb.ingest_if_needed()

    agent = MeetingAssistant(kb=kb, config=config)
    session = build_agent_session(voice_mode)

    avatar_id = os.getenv("ANAM_AVATAR_ID", "").strip()
    if not avatar_id:
        raise RuntimeError("ANAM_AVATAR_ID must be configured before starting the agent.")

    avatar = anam.AvatarSession(
        persona_config=anam.PersonaConfig(
            name=os.getenv("ANAM_PERSONA_NAME", "Meeting Assistant Avatar"),
            avatarId=avatar_id,
        ),
        api_key=os.getenv("ANAM_API_KEY", "").strip(),
        avatar_participant_identity=os.getenv("ANAM_AVATAR_PARTICIPANT_IDENTITY", "anam-avatar"),
        avatar_participant_name=os.getenv("ANAM_AVATAR_PARTICIPANT_NAME", "Meeting Assistant Avatar"),
    )

    LOGGER.info(
        "Starting meeting agent",
        extra={
            "room_name": config.room_name,
            "bridge_identity": config.bridge_participant_identity,
            "meeting_title": config.meeting_title,
            "voice_mode": voice_mode,
        },
    )

    await ctx.connect()
    ctx.add_shutdown_callback(on_shutdown)

    try:
        await avatar.start(session, room=ctx.room)
        await session.start(
            agent=agent,
            room=ctx.room,
            room_input_options=room_io.RoomInputOptions(
                participant_identity=config.bridge_participant_identity,
                close_on_disconnect=True,
            ),
        )

        await ctx.wait_for_participant(identity=config.bridge_participant_identity)

        if os.getenv("ENABLE_GREETING", "true").lower() == "true":
            await session.generate_reply(
                instructions=(
                    "Offer a brief greeting, introduce yourself as the meeting assistant, "
                    "and ask how you can help with today's discussion."
                ),
                allow_interruptions=False if voice_mode != "xai_realtime" else True,
            )

        await shutdown_event.wait()
    except Exception:
        LOGGER.exception("Agent session failed")
        raise
    finally:
        LOGGER.info("Shutting down meeting agent", extra={"room_name": config.room_name})
        try:
            await avatar.aclose()
        except Exception:
            LOGGER.warning("Avatar shutdown raised", exc_info=True)
        try:
            await session.aclose()
        except Exception:
            LOGGER.warning("Session shutdown raised", exc_info=True)


if __name__ == "__main__":
    cli.run_app(
        agents.WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name=os.getenv("LIVEKIT_AGENT_NAME", "meeting-assistant"),
            initialize_process_timeout=env_float("LIVEKIT_PROCESS_INIT_TIMEOUT", 60.0),
            shutdown_process_timeout=env_float("LIVEKIT_PROCESS_SHUTDOWN_TIMEOUT", 20.0),
        )
    )
