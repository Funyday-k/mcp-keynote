"""Native equations in open presentations and offline archives."""

import asyncio
import json
import math
from typing import Any

from mcp.types import TextContent, Tool

from ..utils.equation_archive import process
from ..utils.iwa import check
from ..utils.live_equations import live


async def _call(**kwargs: Any) -> list[TextContent]:
    result = await asyncio.to_thread(process, **kwargs)
    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]


async def _live(
    operation: str, file_path: str, slide_number: int, **kwargs: Any
) -> list[TextContent]:
    result = await asyncio.to_thread(live, operation, file_path, slide_number, **kwargs)
    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]


class EquationTools:
    def get_tools(self) -> list[Tool]:
        props: dict[str, dict[str, Any]] = {
            "file_path": dict(
                type="string", description="Saved, unencrypted single-file .key path."
            ),
            "slide_number": dict(type="integer", minimum=1, description="1-based slide number."),
            "object_id": dict(
                type="integer",
                minimum=1,
                description="Native ID from list_equations, independent of the image index.",
            ),
            "source": dict(
                type="string",
                minLength=1,
                maxLength=8192,
                description="Bare LaTeX or self-contained MathML.",
            ),
            "expected_source": dict(
                type="string",
                description="Exact current source from get_equation, checked before editing.",
            ),
            "output_path": dict(
                type="string",
                description="New .key file path. Existing files are never overwritten.",
            ),
            "x": dict(type="number", description="Left edge in slide points."),
            "y": dict(type="number", description="Top edge in slide points."),
            "font_size": dict(
                type="number",
                minimum=1,
                maximum=512,
                default=36,
                description="Font size in points.",
            ),
        }

        def tool(name: str, description: str, required: list[str], *optional: str) -> Tool:
            return Tool(
                name=name,
                description=description,
                inputSchema=dict(
                    type="object",
                    required=required,
                    properties={k: props[k] for k in [*required, *optional]},
                ),
            )

        target = ["file_path", "slide_number", "object_id"]
        offline = [
            tool(
                "list_equations",
                "List native equations from a saved Keynote file, optionally on one slide. Ignores unsaved changes.",
                ["file_path"],
                "slide_number",
            ),
            tool(
                "get_equation",
                "Read one saved native equation, including its source and style.",
                target,
            ),
            tool(
                "add_equation",
                "Insert a floating native equation in a new copy using local Keynote 16 frameworks. Experimental. Check the resulting layout.",
                ["file_path", "slide_number", "source", "output_path", "x", "y"],
                "font_size",
            ),
            tool(
                "edit_equation",
                "Replace a saved native equation in a new copy using local Keynote 16 frameworks. Experimental. Check the resulting layout.",
                [*target, "expected_source", "source", "output_path"],
            ),
        ]

        props.update(
            {
                "file_path": dict(
                    type="string",
                    description="Path of an open, saved .key file. Writes change this file directly and may reset undo history.",
                ),
                "slide_number": dict(
                    type="integer",
                    minimum=1,
                    description="1-based slide number. No need to navigate to it.",
                ),
                "target": dict(
                    type="string",
                    description="Insert with floating or box:N. Read/edit with floating:N or inline:N:M. Get current targets with inspect_live_equations.",
                ),
                "expected_source": dict(
                    type="string",
                    description="Exact source from get_live_equation. Stale values abort the edit.",
                ),
                "anchor": dict(
                    type="string",
                    minLength=1,
                    description="Unique plain-text match inside the targeted box, required for inline insertion.",
                ),
                "mode": dict(
                    type="string",
                    enum=["before", "after", "replace"],
                    description="Place inline formula before or after anchor, or replace just the anchor (default).",
                ),
                "x": dict(
                    type="integer",
                    minimum=0,
                    maximum=100000,
                    description="Optional left in points. Pair with y for floating inserts.",
                ),
                "y": dict(
                    type="integer",
                    minimum=0,
                    maximum=100000,
                    description="Optional top in points. Pair with x for floating inserts.",
                ),
            }
        )
        page = ["file_path", "slide_number"]
        return [
            tool(
                "inspect_live_equations",
                "Inspect a saved slide of an open document in the background. Returns text boxes and native equation sources. Reinspect after insertion.",
                page,
            ),
            tool(
                "get_live_equation",
                "Read a native equation source in the open document's saved archive without UI interaction.",
                [*page, "target"],
            ),
            tool(
                "add_live_equation",
                "Insert a native equation in place via a coordinated background file write. Requires a saved document. Use floating with x,y or box:N with anchor and mode. May reset undo history.",
                [*page, "target", "source"],
                "anchor",
                "mode",
                "x",
                "y",
            ),
            tool(
                "edit_live_equation",
                "Edit a native floating or inline equation in the saved original via a coordinated background file write. Checks expected source. May reset undo history.",
                [*page, "target", "expected_source", "source"],
            ),
            *offline,
        ]

    async def inspect_live_equations(self, file_path: str, slide_number: int) -> list[TextContent]:
        return await _live("inspect", file_path, slide_number)

    async def get_live_equation(
        self, file_path: str, slide_number: int, target: str
    ) -> list[TextContent]:
        return await _live("get", file_path, slide_number, target=target)

    async def add_live_equation(
        self,
        file_path: str,
        slide_number: int,
        target: str,
        source: str,
        anchor: str = "",
        mode: str = "replace",
        x: int | None = None,
        y: int | None = None,
    ) -> list[TextContent]:
        return await _live(
            "add",
            file_path,
            slide_number,
            target=target,
            source=source,
            anchor=anchor,
            mode=mode,
            x=x,
            y=y,
        )

    async def edit_live_equation(
        self, file_path: str, slide_number: int, target: str, expected_source: str, source: str
    ) -> list[TextContent]:
        return await _live(
            "edit",
            file_path,
            slide_number,
            target=target,
            expected_source=expected_source,
            source=source,
        )

    async def list_equations(self, file_path: str, slide_number: int = 0) -> list[TextContent]:
        return await _call(file_path=file_path, slide_number=slide_number)

    async def get_equation(
        self, file_path: str, slide_number: int, object_id: int
    ) -> list[TextContent]:
        check(object_id > 0 and slide_number > 0, "Positive slide and object ID required")
        return await _call(file_path=file_path, slide_number=slide_number, object_id=object_id)

    async def add_equation(
        self,
        file_path: str,
        slide_number: int,
        source: str,
        output_path: str,
        x: float,
        y: float,
        font_size: float = 36,
    ) -> list[TextContent]:
        check(math.isfinite(x) and math.isfinite(y), "Coordinates must be finite")
        return await _call(
            file_path=file_path,
            slide_number=slide_number,
            source=source,
            output_path=output_path,
            x=x,
            y=y,
            font_size=font_size,
        )

    async def edit_equation(
        self,
        file_path: str,
        slide_number: int,
        object_id: int,
        expected_source: str,
        source: str,
        output_path: str,
    ) -> list[TextContent]:
        check(object_id > 0 and slide_number > 0, "Positive slide and object ID required")
        return await _call(
            file_path=file_path,
            slide_number=slide_number,
            object_id=object_id,
            expected_source=expected_source,
            source=source,
            output_path=output_path,
        )
