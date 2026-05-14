from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


SENSITIVE_KEYS = {
    "authorization",
    "api_key",
    "apikey",
    "sessiontoken",
    "session_token",
    "token",
}


def redact(value: Any) -> Any:
    """Redact sensitive values before logging or returning provider payloads."""
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            normalized_key = key.lower().replace("-", "_")
            if normalized_key in SENSITIVE_KEYS:
                redacted[key] = "[redacted]"
            else:
                redacted[key] = redact(item)
        return redacted

    if isinstance(value, list):
        return [redact(item) for item in value]

    if isinstance(value, str):
        return _redact_token_query_param(value)

    return value


def _redact_token_query_param(value: str) -> str:
    if "token=" not in value:
        return value

    try:
        parts = urlsplit(value)
    except ValueError:
        return value.replace("token=", "token=[redacted]")

    if not parts.query:
        return value.replace("token=", "token=[redacted]")

    query = []
    changed = False
    for key, item in parse_qsl(parts.query, keep_blank_values=True):
        if key.lower() == "token":
            query.append((key, "[redacted]"))
            changed = True
        else:
            query.append((key, item))

    if not changed:
        return value

    return urlunsplit(
        (
            parts.scheme,
            parts.netloc,
            parts.path,
            urlencode(query),
            parts.fragment,
        )
    )

