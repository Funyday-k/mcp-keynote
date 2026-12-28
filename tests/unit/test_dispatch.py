"""Discovery and dispatch must stay background-only for all startup settings."""

import inspect
from unittest.mock import AsyncMock

import pytest

from keynote_mcp.server import KeynoteMCPServer
from keynote_mcp.utils import ParameterError

EXPECTED = {
    "export_native_slide",
    "inspect_native_deck",
    "edit_native_deck",
    "list_native_presentations",
    "inspect_native_slide",
    "edit_native_slide",
    "inspect_live_equations",
    "get_live_equation",
    "add_live_equation",
    "edit_live_equation",
    "list_equations",
    "get_equation",
    "add_equation",
    "edit_equation",
}


@pytest.mark.parametrize("flag", [None, "0", "1", "false", ""])
async def test_only_background_handlers(monkeypatch, flag):
    if flag is None:
        monkeypatch.delenv("KEYNOTE_MCP_BACKGROUND_ONLY", raising=False)
    else:
        monkeypatch.setenv("KEYNOTE_MCP_BACKGROUND_ONLY", flag)
    monkeypatch.setenv("UNSPLASH_KEY", "unused-test-value")
    server = KeynoteMCPServer()
    assert server.background_only
    assert set(server._handlers) == {t.name for t in server.all_tools()} == EXPECTED
    for name in (
        "select_slide",
        "open_presentation",
        "delete_slide",
        "build_deck",
        "screenshot_slide",
        "add_build_in",
        "search_unsplash",
        "__init__",
    ):
        with pytest.raises(ParameterError, match="background-only"):
            await server._dispatch(name, {})


async def test_schema_matches_every_handler_and_rejects_extra_arguments():
    server = KeynoteMCPServer()
    for tool in server.all_tools():
        schema = tool.inputSchema
        assert schema["additionalProperties"] is False
        params = inspect.signature(server._handlers[tool.name]).parameters
        assert set(params) == set(schema["properties"])
        assert set(schema.get("required", [])) == {
            name for name, p in params.items() if p.default is inspect.Parameter.empty
        }
        handler = AsyncMock(return_value=[])
        server._handlers[tool.name] = handler
        with pytest.raises(ParameterError, match="Unexpected"):
            await server._dispatch(tool.name, {"activate": True})
        handler.assert_not_called()
        args = dict.fromkeys(params, "sentinel")
        await server._dispatch(tool.name, args)
        handler.assert_awaited_once_with(**args)
