"""Ensure redundant MCP tools are not registered."""

from types import SimpleNamespace

from custom_components.ha_history_tools.llm import async_get_tools, LLM_API_ASSIST


def test_mcp_inventory():
    context = SimpleNamespace(assistant="conversation", platform="mcp_server")
    result = async_get_tools(None, context, LLM_API_ASSIST)
    assert {tool.name for tool in result.tools} == {
        "ha_history_tools__get_entity_history",
        "ha_history_tools__get_recent_activity",
        "ha_history_tools__get_home_context",
        "ha_history_tools__inspect_configuration",
    }


def test_assist_inventory():
    context = SimpleNamespace(assistant="conversation", platform="conversation")
    result = async_get_tools(None, context, LLM_API_ASSIST)
    assert {tool.name for tool in result.tools} == {
        "ha_history_tools__get_entity_history",
        "ha_history_tools__get_recent_activity",
        "ha_history_tools__get_home_context",
        "ha_history_tools__get_entity_details",
    }


def test_other_api_or_missing_assistant():
    context = SimpleNamespace(assistant=None, platform="mcp_server")
    assert async_get_tools(None, context, LLM_API_ASSIST) is None
    context.assistant = "conversation"
    assert async_get_tools(None, context, "other") is None


def test_opt_in_editor_mcp_only():
    from custom_components.ha_history_tools.editing import FILES

    hass = SimpleNamespace(data={FILES: {"packages/example.yaml"}})
    context = SimpleNamespace(assistant="conversation", platform="mcp_server")
    name = "ha_history_tools__edit_yaml"
    assert name in {t.name for t in async_get_tools(hass, context, LLM_API_ASSIST).tools}
    context.platform = "conversation"
    assert name not in {t.name for t in async_get_tools(hass, context, LLM_API_ASSIST).tools}
