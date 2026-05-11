"""Formatting helpers for KB tool output."""

from __future__ import annotations

from typing import Protocol


class SearchResult(Protocol):
    text: str
    metadata: dict
    score: float


def format_search_results(results: list[SearchResult]) -> str:
    lines: list[str] = []
    for index, hit in enumerate(results, start=1):
        lines.append(
            f"[{index}] source={hit.metadata.get('source', 'unknown')} "
            f"score={hit.score:.3f} "
            f"date={hit.metadata.get('guessed_date', 'unknown')} "
            f"participants={hit.metadata.get('participants', 'unknown')}\n"
            f"{hit.text}"
        )
    return "\n\n".join(lines)
