"""Meeting note persistence helpers used by the agent tool layer."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or "meeting-note"


def normalize_action_items(action_items: str) -> list[str]:
    lines = [line.strip(" -\t") for line in action_items.splitlines()]
    return [line for line in lines if line]


def save_meeting_note(
    notes_dir: Path,
    meeting_title: str,
    summary: str,
    action_items: str,
    extra_metadata: dict[str, str] | None = None,
) -> Path:
    notes_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().strftime("%Y-%m-%d_%H%M%S")
    note_path = notes_dir / f"{timestamp}_{slugify(meeting_title)}.md"

    metadata_lines = []
    for key, value in (extra_metadata or {}).items():
        metadata_lines.append(f"- {key}: {value}")

    action_lines = normalize_action_items(action_items)
    action_block = "\n".join(f"- {item}" for item in action_lines) if action_lines else "None"

    note_path.write_text(
        "\n".join(
            [
                f"# Meeting note - {meeting_title}",
                "",
                "## Summary",
                summary.strip() or "None",
                "",
                "## Action items",
                action_block,
                "",
                "## Metadata",
                *(metadata_lines or ["- none"]),
                "",
            ]
        ),
        encoding="utf-8",
    )
    return note_path
