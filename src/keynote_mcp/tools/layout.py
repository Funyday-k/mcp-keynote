"""Native editing of an open presentation, one coordinated write per batch."""

import asyncio
import json
import tempfile
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from mcp.types import TextContent, Tool

from ..utils.applescript_runner import AppleScriptRunner
from ..utils.iwa import check
from ..utils.layout_archive import OPTIONS, Layout, Op
from ..utils.live_equations import _commit, _compile, _sha, _state, document_lock

_HELP = {
    "create": "New editable shape. Provide a unique alias, x, y, width, height. Optional shape, text and appearance fields. Later operations can use the alias as an ID.",
    "font": "Style plain text by ID, optionally limited to a unique literal match. Skips equations.",
    "paragraph": "Style paragraphs containing a unique match or all paragraphs of an object. Line spacing is a multiplier. Indents and paragraph gaps are points.",
    "replace_text": "Replace a unique literal match with text in a single style run. No newlines or attachments.",
    "appearance": "Override this shape's fill, stroke and opacity. Pair stroke_width with stroke.",
    "layer": "Move in the stacking order. Above and below require relative_to.",
    "frame": "Set position or dimensions in points. Automatic heights and media resizing are unsupported.",
    "align": "Align ids by axis to the first object's edge or an explicit coordinate to.",
    "distribute": "Space three or more ids evenly along x or y, optionally with a specified gap.",
}


def _operation_schema() -> Op:
    ref = {"type": ["integer", "string"], "description": "Native object ID or earlier alias"}
    props: Op = {
        "id": ref,
        "relative_to": ref,
        "ids": {"type": "array", "items": ref, "uniqueItems": True, "minItems": 2, "maxItems": 100},
        "shape": {
            "type": "string",
            "enum": ["rectangle", "ellipse", "diamond", "triangle", "arrow_right", "arrow_left"],
        },
        "alignment": {"type": "string", "enum": ["left", "center", "right", "justify", "natural"]},
        "position": {"type": "string", "enum": ["front", "back", "above", "below"]},
        "axis": {
            "type": "string",
            "enum": ["x", "y", "left", "right", "top", "bottom", "center_x", "center_y"],
        },
        "opacity": {"type": "number", "minimum": 0, "maximum": 1},
    }
    for k in ("font_name", "alias", "match", "text", "fill", "stroke", "color"):
        props[k] = {"type": "string"}
    for k in ("bold", "italic", "underline", "strike"):
        props[k] = {"type": "boolean"}
    variants = []
    for action, keys in OPTIONS.items():
        required = ["op"]
        if action == "create":
            required += ["alias", "x", "y", "width", "height"]
        elif action in ("align", "distribute"):
            required += ["ids", "axis"]
        else:
            required.append("id")
        if action == "layer":
            required.append("position")
        if action == "replace_text":
            required += ["match", "text"]
        fields = {k: props.get(k, {"type": "number"}) for k in sorted(keys)}
        fields["op"] = {"type": "string", "const": action}
        variants.append(
            dict(
                type="object",
                description=_HELP[action],
                properties=fields,
                required=required,
                additionalProperties=False,
            )
        )
    return {"type": "object", "oneOf": variants}


def _stage(z: ZipFile, candidate: Path, changes: dict[str, bytes]) -> None:
    check(len(z.namelist()) == len(set(z.namelist())), "Duplicate archive members")
    with ZipFile(candidate, "x", compression=ZIP_DEFLATED) as dest:
        for item in z.infolist():
            if item.filename in changes:
                dest.writestr(item.filename, changes[item.filename])
            else:
                with (
                    z.open(item) as src,
                    dest.open(item.filename, "w", force_zip64=item.file_size >= 2**31) as dst,
                ):
                    while chunk := src.read(1024 * 1024):
                        dst.write(chunk)


def _run(path: Path, page: int, operations: list[Op] | None, expected: str, preview: bool) -> Op:
    check(
        type(page) is int and page > 0 and path.is_file() and path.suffix.lower() == ".key",
        "Use a saved single-file .key presentation and a positive slide number.",
    )
    if operations is not None:
        check(
            isinstance(operations, list) and 1 <= len(operations) <= 150,
            "Supply 1 to 150 operations.",
        )
        check(type(preview) is bool, "dry_run must be boolean")
    state = _state(path, 0)
    digest = _sha(path)
    if operations is not None:
        check(digest == expected, "Stale document hash. Inspect the slide again before editing.")
    response: Op = dict(
        file_path=str(path), slide_number=page, sha256=digest, document_id=state[0], changed=False
    )
    with ZipFile(path) as z:
        layout = Layout(z, page)
        if operations is None:
            response.update(layout.describe())
            check(
                _state(path, 0) == state and _sha(path) == digest,
                "Document changed while inspecting.",
            )
            return response
        for index, op in enumerate(operations, 1):
            try:
                layout.apply(op)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"Operation {index}: {exc}") from exc
        changes = layout.changes()
        planned = layout.describe()
        response.update(planned, aliases=layout.aliases, dry_run=preview)
        if preview:
            check(
                _state(path, 0) == state and _sha(path) == digest,
                "Document changed during preview.",
            )
            return response
        with (
            tempfile.TemporaryDirectory(prefix=".layout-", dir=path.parent) as staging,
            tempfile.TemporaryDirectory(prefix="keynote-coordinator-") as build,
        ):
            candidate = Path(staging) / "candidate.key"
            _stage(z, candidate, changes)
            with ZipFile(candidate) as saved:
                check(set(saved.namelist()) == set(z.namelist()), "Archive member mismatch")
                check(Layout(saved, page).describe() == planned, "Native layout readback mismatch")
            helper = _compile(Path(build).resolve())
            new = _sha(candidate)
            check(
                _state(path, 0) == state,
                "Document or selected slide changed while preparing the edit.",
            )
            _commit(helper, path, candidate, digest, new)
    response.update(changed=True, sha256=new, verified=False)
    try:
        time.sleep(0.35)
        current = _state(path, 0)
        check(current == state, "Open document or selected page changed")
        check(_sha(path) == new, "File changed after commit")
        with ZipFile(path) as saved:
            check(Layout(saved, page).describe() == planned, "Saved layout mismatch")
        response.update(verified=True, verification="saved_archive_and_document_identity")
    except Exception as exc:
        response["warning"] = (
            f"Write completed. Verification incomplete ({type(exc).__name__}). Reinspect before further edits. Do not replay the batch."
        )
    return response


def execute(
    file_path: str,
    slide_number: int,
    operations: list[Op] | None = None,
    expected: str = "",
    preview: bool = True,
) -> Op:
    with document_lock():
        try:
            return _run(
                Path(file_path).expanduser().resolve(), slide_number, operations, expected, preview
            )
        except (BadZipFile, OSError) as exc:
            raise ValueError(f"Cannot process Keynote file: {exc}") from exc


_OPEN_FILES = """
if not (application id "com.apple.Keynote" is running) then return ""
tell application id "com.apple.Keynote"
    set paths to ""
    repeat with d in documents
        try
            set p to POSIX path of (file of d as alias)
            if p does not contain linefeed and p does not contain return then
                set paths to paths & p & linefeed
            end if
        end try
    end repeat
    return paths
end tell
"""


class LayoutTools:
    def get_tools(self) -> list[Tool]:
        base = dict(
            file_path=dict(
                type="string",
                description="Exact path to an open, saved single-file Keynote document.",
            ),
            slide_number=dict(
                type="integer",
                minimum=1,
                description="1-based slide number. No page selection needed.",
            ),
        )
        edit = dict(
            **base,
            expected_sha256=dict(
                type="string",
                pattern="^[a-f0-9]{64}$",
                description="Revision returned by inspect_native_slide.",
            ),
            operations=dict(
                type="array",
                minItems=1,
                maxItems=150,
                items=_operation_schema(),
                description="Ordered atomic batch with object IDs or aliases. Coordinates in points. Colors #RRGGBB or none for fill and stroke.",
            ),
            dry_run=dict(
                type="boolean",
                default=True,
                description="Preview only by default. Explicit false writes to the original and may reset undo history.",
            ),
        )
        return [
            Tool(
                name="list_native_presentations",
                description="List paths of already open, saved Keynote presentations without activating the application.",
                inputSchema=dict(type="object", properties={}),
            ),
            Tool(
                name="inspect_native_slide",
                description="Inspect saved native object IDs, frames, styles, UTF-16 runs, layer order and layout warnings without activating Keynote. Overlaps can be intentional. Auto-height bounds are estimates.",
                inputSchema=dict(type="object", properties=base, required=list(base)),
            ),
            Tool(
                name="edit_native_slide",
                description="Background native slide formatting and layout. Supports font, paragraph, replace_text, create, appearance, frame, layer, align and distribute. Preview by default. No UI fallback. Check warnings and resulting layout.",
                inputSchema=dict(
                    type="object",
                    properties=edit,
                    required=[*base, "operations", "expected_sha256"],
                ),
            ),
        ]

    async def list_native_presentations(self) -> list[TextContent]:
        paths = await asyncio.to_thread(AppleScriptRunner().run, _OPEN_FILES, timeout=8)
        return [
            TextContent(
                type="text", text=json.dumps({"file_paths": paths.splitlines()}, ensure_ascii=False)
            )
        ]

    async def inspect_native_slide(self, file_path: str, slide_number: int) -> list[TextContent]:
        result = await asyncio.to_thread(execute, file_path, slide_number)
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]

    async def edit_native_slide(
        self,
        file_path: str,
        slide_number: int,
        expected_sha256: str,
        operations: list[Op],
        dry_run: bool = True,
    ) -> list[TextContent]:
        result = await asyncio.to_thread(
            execute, file_path, slide_number, operations, expected_sha256, dry_run
        )
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
