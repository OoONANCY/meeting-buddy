from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import datetime, timezone


@dataclass
class BotRecord:
    bot_id: str
    meeting_url: str
    bot_name: str
    status: str
    created_at: datetime
    updated_at: datetime
    is_active: bool
    persona_id: str | None = None
    avatar_id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class InMemoryBotStore:
    """Small process-local store. Replace with Redis for multi-instance deployments."""

    def __init__(self) -> None:
        self._records: dict[str, BotRecord] = {}
        self._lock = asyncio.Lock()

    async def add(
        self,
        *,
        bot_id: str,
        meeting_url: str,
        bot_name: str,
        status: str,
        persona_id: str | None,
        avatar_id: str | None,
    ) -> BotRecord:
        now = datetime.now(timezone.utc)
        record = BotRecord(
            bot_id=bot_id,
            meeting_url=meeting_url,
            bot_name=bot_name,
            status=status,
            created_at=now,
            updated_at=now,
            is_active=True,
            persona_id=persona_id,
            avatar_id=avatar_id,
        )
        async with self._lock:
            self._records[bot_id] = record
        return record

    async def get(self, bot_id: str) -> BotRecord | None:
        async with self._lock:
            return self._records.get(bot_id)

    async def update_status(
        self,
        bot_id: str,
        status: str,
        *,
        meeting_url: str | None = None,
        is_active: bool | None = None,
    ) -> BotRecord | None:
        async with self._lock:
            record = self._records.get(bot_id)
            if not record:
                return None

            record.status = status
            record.updated_at = datetime.now(timezone.utc)
            if meeting_url:
                record.meeting_url = meeting_url
            if is_active is not None:
                record.is_active = is_active
            return record

    async def mark_inactive(self, bot_id: str, status: str) -> BotRecord | None:
        return await self.update_status(bot_id, status, is_active=False)

    async def list_active(self) -> list[BotRecord]:
        async with self._lock:
            return [record for record in self._records.values() if record.is_active]
