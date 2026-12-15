"""Bounded output helpers for read-only configuration inspection."""

from __future__ import annotations

from typing import Any

PAGE_SIZE = 24000
SENSITIVE_KEYS = {
    "password", "passwd", "secret", "client_secret", "token", "access_token",
    "refresh_token", "api_key", "apikey", "authorization", "cookie",
    "private_key", "credentials",
}


def redact(value: Any) -> Any:
    """Mask conventional credential fields without modifying HA's objects."""
    if isinstance(value, dict):
        return {
            key: (
                "[REDACTED]"
                if str(key).lower().replace("-", "_") in SENSITIVE_KEYS
                else redact(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def page(text: str, offset: int) -> dict[str, Any]:
    """Page large results without silently dropping data."""
    if offset < 0 or offset > len(text):
        raise ValueError("Offset is outside the result")
    end = min(offset + PAGE_SIZE, len(text))
    return {
        "content": text[offset:end],
        "offset": offset,
        "next_offset": end if end < len(text) else None,
        "total_characters": len(text),
    }
