"""Read-only, explicitly approved MCP automation and script diagnostics."""

from __future__ import annotations

import json
import re
from typing import Any

import yaml

from homeassistant.components.automation import DATA_COMPONENT
from homeassistant.components.trace.util import async_get_trace, async_list_traces
from homeassistant.core import HomeAssistant
from homeassistant.helpers.json import ExtendedJSONEncoder
from homeassistant.helpers.llm import LLMContext

ALLOWLIST_KEY = "ha_history_tools_diagnostic_entities"
PAGE_SIZE = 24000
ENTITY_PATTERN = re.compile(r"(automation|script)\.[a-z0-9_]+")
SENSITIVE_KEYS = {
    "password", "passwd", "secret", "client_secret", "token", "access_token",
    "refresh_token", "api_key", "apikey", "authorization", "cookie",
    "private_key", "credentials",
}


def parse_allowlist(value: Any) -> frozenset[str]:
    """Reject wildcard, malformed or non-automation/script entries."""
    if value is None:
        return frozenset()
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not ENTITY_PATTERN.fullmatch(item)
        for item in value
    ):
        raise ValueError("diagnostic_entities must be a list of exact automation or script entity IDs")
    return frozenset(value)


async def approved_entity(
    hass: HomeAssistant, context: LLMContext, entity_id: str
) -> tuple[str, Any]:
    """Match HA admin-only config and trace APIs; require explicit local opt-in."""
    if context.platform != "mcp_server" or not context.context or not context.context.user_id:
        raise PermissionError("Diagnostics require an authenticated MCP administrator")
    user = await hass.auth.async_get_user(context.context.user_id)
    if not user or not user.is_active or not user.is_admin:
        raise PermissionError("Diagnostics require an authenticated MCP administrator")
    if not ENTITY_PATTERN.fullmatch(entity_id) or entity_id not in hass.data.get(
        ALLOWLIST_KEY, frozenset()
    ):
        raise PermissionError("Entity is not in the local diagnostics allowlist")
    domain = entity_id.split(".", 1)[0]
    component = hass.data.get(DATA_COMPONENT if domain == "automation" else "script")
    entity = component.get_entity(entity_id) if component is not None else None
    if entity is None:
        raise ValueError("Approved entity is not currently loaded")
    return domain, entity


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


def json_safe(value: Any) -> Any:
    """Use the same datetime/state serialization as HA's trace websocket API."""
    return redact(json.loads(json.dumps(value, cls=ExtendedJSONEncoder, allow_nan=False)))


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


async def read_definition(
    hass: HomeAssistant, context: LLMContext, entity_id: str, offset: int = 0
) -> dict[str, Any]:
    """Return loaded raw config as YAML (not original file comments/format)."""
    _, entity = await approved_entity(hass, context, entity_id)
    if entity.raw_config is None:
        raise ValueError("No loaded configuration available for this entity")
    content = yaml.safe_dump(json_safe(entity.raw_config), sort_keys=False, allow_unicode=True)
    return {"entity_id": entity_id, "format": "yaml", **page(content, offset)}


async def trace_identity(
    hass: HomeAssistant, context: LLMContext, entity_id: str
) -> tuple[str, str]:
    """Resolve the stable HA unique ID, not an arbitrary caller-provided trace key."""
    domain, entity = await approved_entity(hass, context, entity_id)
    if not entity.unique_id:
        raise ValueError("No stable trace ID; add an id to this automation")
    return domain, f"{domain}.{entity.unique_id}"


def newest_first(traces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort newest first, including restored traces."""
    return sorted(traces, key=lambda item: str(item.get("timestamp", {}).get("start") or ""), reverse=True)


async def list_traces(
    hass: HomeAssistant, context: LLMContext, entity_id: str, limit: int = 10
) -> dict[str, Any]:
    domain, key = await trace_identity(hass, context, entity_id)
    traces = await async_list_traces(hass, domain, key)
    if await trace_identity(hass, context, entity_id) != (domain, key):
        raise PermissionError("Entity identity changed during query")
    safe = json_safe(traces)
    return {
        "entity_id": entity_id,
        "total_retained": len(safe),
        "traces": newest_first(safe)[:limit],
        "note": "Only retained Home Assistant traces are available; missing traces do not prove an automation did not run.",
    }


async def read_trace(
    hass: HomeAssistant, context: LLMContext, entity_id: str,
    run_id: str | None = None, offset: int = 0,
) -> dict[str, Any]:
    domain, key = await trace_identity(hass, context, entity_id)
    if run_id is None:
        traces = newest_first(await async_list_traces(hass, domain, key))
        if not traces:
            raise ValueError("No retained traces for this entity")
        run_id = traces[0]["run_id"]
    try:
        trace = await async_get_trace(hass, key, run_id)
    except KeyError as exc:
        raise ValueError("Requested trace is no longer retained for this entity") from exc
    if await trace_identity(hass, context, entity_id) != (domain, key):
        raise PermissionError("Entity identity changed during query")
    content = json.dumps(json_safe(trace), ensure_ascii=False, indent=2)
    return {"entity_id": entity_id, "run_id": run_id, "format": "json", **page(content, offset)}
