"""Unit tests for diagnostics; run in a Home Assistant development environment."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.ha_history_tools import diagnostics as d


def fixture_context(*, admin=True, platform="mcp_server", allow=True):
    entity = SimpleNamespace(unique_id="1234", raw_config={"alias": "test", "action": []})
    component = Mock()
    component.get_entity.return_value = entity
    user = SimpleNamespace(is_admin=admin, is_active=True)
    hass = SimpleNamespace(
        auth=SimpleNamespace(async_get_user=AsyncMock(return_value=user)),
        data={
            d.ALLOWLIST_KEY: frozenset({"automation.test"} if allow else []),
            d.DATA_COMPONENT: component,
        },
    )
    context = SimpleNamespace(platform=platform, context=SimpleNamespace(user_id="user"))
    return hass, context, entity


def test_allowlist():
    assert d.parse_allowlist(None) == frozenset()
    assert d.parse_allowlist(["automation.test", "script.test"]) == {
        "automation.test", "script.test",
    }
    for invalid in ("automation.test", ["automation.*"], ["sensor.test"], [None]):
        with pytest.raises(ValueError):
            d.parse_allowlist(invalid)


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [{"admin": False}, {"platform": "conversation"}, {"allow": False}])
async def test_denied(kwargs):
    hass, context, _ = fixture_context(**kwargs)
    with pytest.raises(PermissionError):
        await d.read_definition(hass, context, "automation.test")


@pytest.mark.asyncio
async def test_yaml_and_stable_trace_key(monkeypatch):
    hass, context, _ = fixture_context()
    result = await d.read_definition(hass, context, "automation.test")
    assert "alias: test" in result["content"]
    assert result["next_offset"] is None
    listing = AsyncMock(return_value=[
        {"run_id": "old", "timestamp": {"start": "2026-11-27T10:00:00Z"}},
        {"run_id": "new", "timestamp": {"start": "2026-11-28T10:00:00Z"}},
    ])
    reader = AsyncMock(return_value={"result": True, "token": "example-secret"})
    monkeypatch.setattr(d, "async_list_traces", listing)
    monkeypatch.setattr(d, "async_get_trace", reader)
    traces = await d.list_traces(hass, context, "automation.test", 1)
    assert traces["traces"][0]["run_id"] == "new"
    listing.assert_awaited_with(hass, "automation", "automation.1234")
    result = await d.read_trace(hass, context, "automation.test")
    reader.assert_awaited_with(hass, "automation.1234", "new")
    assert "example-secret" not in result["content"]
    assert "[REDACTED]" in result["content"]


@pytest.mark.asyncio
async def test_revocation_and_missing_trace(monkeypatch):
    hass, context, _ = fixture_context()
    async def revoke(*args):
        hass.data[d.ALLOWLIST_KEY] = frozenset()
        return []
    monkeypatch.setattr(d, "async_list_traces", revoke)
    with pytest.raises(PermissionError):
        await d.list_traces(hass, context, "automation.test")
    hass.data[d.ALLOWLIST_KEY] = frozenset({"automation.test"})
    monkeypatch.setattr(d, "async_get_trace", AsyncMock(side_effect=KeyError))
    with pytest.raises(ValueError, match="no longer retained"):
        await d.read_trace(hass, context, "automation.test", "expired")


def test_pagination():
    data = "a" * (d.PAGE_SIZE + 10)
    first = d.page(data, 0)
    second = d.page(data, first["next_offset"])
    assert first["content"] + second["content"] == data
    assert second["next_offset"] is None
