"""Background-only Keynote MCP server over stdio."""

import asyncio
import logging
import os
import sys
from collections.abc import Awaitable, Callable
from typing import Any, Final

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool

from .tools import EquationTools, LayoutTools
from .tools.native_deck import NativeDeckTools
from .utils.error_handler import AppleScriptError, ParameterError

Handler = Callable[..., Awaitable[list[TextContent]]]


class KeynoteMCPServer:
    """Use the same fixed allowlist for discovery and invocation."""

    background_only: Final = True

    def __init__(self) -> None:
        self.server: Server = Server("keynote-mcp")
        equations = EquationTools()
        layout = LayoutTools()
        deck = NativeDeckTools()
        self._handlers: dict[str, Handler] = {
            "export_native_slide": deck.export_native_slide,
            "inspect_native_deck": deck.inspect_native_deck,
            "edit_native_deck": deck.edit_native_deck,
            "list_native_presentations": layout.list_native_presentations,
            "inspect_native_slide": layout.inspect_native_slide,
            "edit_native_slide": layout.edit_native_slide,
            "inspect_live_equations": equations.inspect_live_equations,
            "get_live_equation": equations.get_live_equation,
            "add_live_equation": equations.add_live_equation,
            "edit_live_equation": equations.edit_live_equation,
            "list_equations": equations.list_equations,
            "get_equation": equations.get_equation,
            "add_equation": equations.add_equation,
            "edit_equation": equations.edit_equation,
        }
        tools = equations.get_tools() + layout.get_tools() + deck.get_tools()
        self._schemas = {tool.name: tool for tool in tools}
        if len(tools) != len(self._handlers) or self._schemas.keys() != self._handlers.keys():
            raise RuntimeError("Background tool schemas and handlers disagree.")
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        self._register_handlers()

    def all_tools(self) -> list[Tool]:
        return list(self._schemas.values())

    async def _dispatch(self, name: str, arguments: dict[str, Any]) -> list[TextContent]:
        handler = self._handlers.get(name)
        if handler is None:
            raise ParameterError(f"{name} is unavailable in background-only mode.")
        unknown = arguments.keys() - self._schemas[name].inputSchema["properties"].keys()
        if unknown:
            raise ParameterError(f"Unexpected arguments for {name}: {', '.join(sorted(unknown))}")
        return await handler(**arguments)

    def _register_handlers(self) -> None:
        @self.server.list_tools()  # type: ignore[no-untyped-call, untyped-decorator]
        async def list_tools() -> list[Tool]:
            return self.all_tools()

        @self.server.call_tool()  # type: ignore[untyped-decorator]
        async def call_tool(
            name: str, arguments: dict[str, Any]
        ) -> list[TextContent] | CallToolResult:
            try:
                return await self._dispatch(name, arguments)
            except (AppleScriptError, OSError, TypeError, ValueError) as exc:
                return CallToolResult(
                    isError=True, content=[TextContent(type="text", text=f"Error: {exc}")]
                )

    async def run(self) -> None:  # pragma: no cover
        async with stdio_server() as (reader, writer):
            await self.server.run(reader, writer, self.server.create_initialization_options())


def main() -> None:  # pragma: no cover
    level = os.getenv("KEYNOTE_MCP_LOG_LEVEL", "INFO").upper()
    logging.basicConfig(
        stream=sys.stderr, level=logging.getLevelNamesMapping().get(level, logging.INFO)
    )
    asyncio.run(KeynoteMCPServer().run())


if __name__ == "__main__":
    main()
