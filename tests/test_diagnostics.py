"""Shared output helper tests for configuration inspection."""

from custom_components.ha_history_tools import diagnostics as d


def test_redaction():
    data = {"nested": [{"access-token": "secret-value", "name": "keep"}]}
    assert d.redact(data) == {
        "nested": [{"access-token": "[REDACTED]", "name": "keep"}]
    }
    assert data["nested"][0]["access-token"] == "secret-value"


def test_pagination():
    data = "a" * (d.PAGE_SIZE + 10)
    first = d.page(data, 0)
    second = d.page(data, first["next_offset"])
    assert first["content"] + second["content"] == data
    assert second["next_offset"] is None
