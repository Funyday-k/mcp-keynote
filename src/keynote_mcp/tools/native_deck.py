"""Inspect and mutate slides, embedded images and tables without selecting them."""

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from mcp.types import TextContent, Tool

from ..utils.deck_archive import CALC, Deck, Op
from ..utils.deck_images import describe_image, edit_image
from ..utils.deck_tables import Table
from ..utils.equation_archive import single
from ..utils.iwa import check, integer, one, values
from ..utils.live_equations import _commit, _compile, _sha, _state, document_lock
from ..utils.table_borders import EDGES, STYLES, borders, edit_borders
from ..utils.table_plan import STRUCTURAL, TablePlan, needs_worker
from ..utils.table_references import verify_adjustments
from ..utils.table_stage import confirm, preview, read_formulas, serialize
from .layout import _stage
from .slide_preview import export_page, render_pages

OPS = {
    "add_slide": ("", "slide_id position"),
    "delete_slide": ("slide_id", ""),
    "duplicate_slide": ("slide_id", "position"),
    "move_slide": ("slide_id position", ""),
    "reorder_slides": ("slide_ids", ""),
    "set_slide_skipped": ("slide_id skipped", ""),
    "add_image": ("slide_id image_path x y", "width height"),
    "replace_image": ("slide_id id image_path", "x y width height"),
    "edit_image": ("slide_id id", "x y width height"),
    "delete_image": ("slide_id id", ""),
    "set_table_borders": ("slide_id id range edge style", "width color"),
    "edit_table": ("slide_id id", "cells x y column_widths row_heights"),
}


def _schema() -> Op:
    positive = {"type": "integer", "minimum": 1}
    value = {"type": ["string", "number", "boolean"]}

    def items(props: Op) -> Op:
        return dict(
            type="array",
            minItems=1,
            maxItems=1000,
            items=dict(
                type="object", required=list(props), properties=props, additionalProperties=False
            ),
        )

    sizes = items(dict(index=positive, points=dict(type="number", minimum=1)))
    props: Op = dict(
        slide_id=positive,
        id=positive,
        range={"type": "string", "minLength": 1},
        edge={"enum": list(EDGES)},
        style={"enum": list(STYLES)},
        color={"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"},
        position=positive,
        skipped=dict(type="boolean"),
        slide_ids=dict(type="array", minItems=1, uniqueItems=True, items=positive),
        image_path=dict(type="string", minLength=1),
        column_widths=sizes,
        row_heights=sizes,
        cells=items(dict(row=positive, column=positive, expected=value, value=value)),
    )
    literal = {"type": ["string", "number", "boolean", "null"]}
    string = {"type": "string", "minLength": 1}
    table_props: Op = dict(
        row=positive,
        column=positive,
        formula={"type": ["string", "null"], "pattern": "^=", "maxLength": 2048},
        expected_formula={"type": ["string", "null"], "pattern": "^="},
        rows=positive,
        columns=positive,
        header_rows={"type": "integer", "minimum": 0, "maximum": 5},
        header_columns={"type": "integer", "minimum": 0, "maximum": 5},
        index=positive,
        count=positive,
        alias=string,
        name=string,
        id={"oneOf": [positive, string]},
        cells=items(dict(row=positive, column=positive, expected=literal, value=value)),
        values=dict(type="array", items=dict(type="array", items=literal)),
        wrap={"type": "boolean"},
        range=string,
        fill=string,
        text_color=string,
        font_name=string,
        alignment={"enum": ["left", "right", "center", "justify"]},
        vertical_alignment={"enum": ["top", "center", "bottom"]},
    )
    variants = []
    for action, (required, optional) in (OPS | STRUCTURAL).items():
        fields = props | table_props if action in STRUCTURAL else props
        args = {k: fields.get(k, {"type": "number"}) for k in (required + " " + optional).split()}
        args["op"] = {"const": action, "type": "string"}
        variants.append(
            dict(
                type="object",
                properties=args,
                required=["op", *required.split()],
                additionalProperties=False,
            )
        )
    return dict(type="object", oneOf=variants)


def details(deck: Deck, sid: int) -> Op:
    parts = deck.page(sid)
    sl = single(parts, 5)
    ids = [integer(v) for v in values(sl.body, 7)]
    local = {r.uid: r for r in parts}
    tables = []
    images = []
    unknown = []
    external = (
        {r.uid: r for r in deck.read(CALC) if r.kind == 6000}
        if CALC in deck.z.namelist() and set(ids) - set(local)
        else {}
    )
    for i in ids:
        if i in external:
            try:
                table = Table(deck, sid, external[i])
                data = table.describe()
                try:
                    data["border_runs"] = borders(table)
                except (KeyError, ValueError):
                    data["borders_read_only"] = True
                tables.append(data)
            except (KeyError, ValueError) as exc:
                tables.append(dict(id=i, read_only=True, reason=str(exc)))
        elif i in local:
            r = local[i]
            if r.kind == 3005 and not one(r.body, 103, b""):
                images.append(describe_image(deck, r))
        else:
            unknown.append(i)
    return dict(
        slide_id=sid,
        master_id=integer(one(sl.body, 17)),
        layers=ids,
        images=images,
        tables=tables,
        unsupported_ids=unknown,
    )


def apply(deck: Deck, op: Op, selected: int) -> Op:
    action = op["op"]
    check(action in OPS, "Unknown background operation")
    required, optional = OPS[action]
    check(
        set(required.split()) <= op.keys() <= set((required + " " + optional).split()) | {"op"},
        "Incorrect operation arguments",
    )
    if "slide_ids" in op:
        check(
            isinstance(op["slide_ids"], list)
            and all(type(i) is int and i > 0 for i in op["slide_ids"]),
            "Expected numeric slide IDs",
        )
    for k in ("slide_id", "id", "position"):
        if k in op:
            check(type(op[k]) is int and op[k] > 0, "Expected a positive integer")
    if "skipped" in op:
        check(type(op["skipped"]) is bool, "Expected a Boolean")
    if action in ("edit_table", "set_table_borders"):
        sid = op["slide_id"]
        sl = single(deck.page(sid), 5)
        check(op["id"] in [integer(v) for v in values(sl.body, 7)], "Table is not on this slide")
        matches = [r for r in deck.read(CALC) if r.kind == 6000 and r.uid == op["id"]]
        check(len(matches) == 1, "Unknown table")
        table = Table(deck, sid, matches[0])
        if action == "set_table_borders":
            return edit_borders(table, op)
        return table.edit(op)
    if action.endswith("_image"):
        return edit_image(deck, op)
    return deck.slide_op(op, selected)


def verify(path: Path, expected: Op, changes: dict[str, bytes], members: set[str]) -> None:
    with ZipFile(path) as z:
        check(
            set(z.namelist()) == members and len(members) == len(z.namelist()),
            "Archive members changed",
        )
        check(
            all(z.read(n) == b for n, b in changes.items()),
            "Changed component failed byte readback",
        )
        saved = Deck(z)
        saved.changes()  # Validate the persisted metadata map and unique digests.
        check(saved.summary() == expected["deck"], "Slide tree mismatch")
        for page in expected["pages"]:
            saved.validate_slide(page["slide_id"])
            check(details(saved, page["slide_id"]) == page, "Slide readback failed")


def run(
    path: Path,
    page: int,
    ops: list[Op] | None,
    expected: str,
    dry: bool,
    saved_only: bool = False,
    output: Path | None = None,
    include_formulas: bool = False,
) -> Op:
    check(path.is_file() and path.suffix.lower() == ".key", "Use a saved, open .key file")
    check(type(dry) is bool and type(page) is int and page >= 0, "Invalid preview or page")
    check(
        type(include_formulas) is bool and (not include_formulas or (page > 0 and ops is None)),
        "Formula inspection requires a slide_number",
    )
    check(type(saved_only) is bool, "Invalid saved_only flag")
    if output is not None:
        check(
            output.suffix.lower() == ".key" and not os.path.lexists(output),
            "Choose a new .key output path",
        )
    offline = saved_only or output is not None
    check(
        not (ops is not None and offline and output is None),
        "Offline edits require a new output path",
    )
    state = None if offline else _state(path, 0)
    digest = _sha(path)
    if ops is not None:
        check(digest == expected, "Stale document hash. Reinspect before editing.")
        check(isinstance(ops, list) and 1 <= len(ops) <= 100, "Supply 1 to 100 operations")
    reply: Op = dict(
        file_path=str(path), document_id=state[0] if state else None, sha256=digest, changed=False
    )
    with ZipFile(path) as z:
        deck = Deck(z)
        pos = int(state[2]) if state else 1
        check(1 <= pos <= len(deck.order) and page <= len(deck.order), "Invalid slide number")
        if state:
            check(
                int(state[3]) == len(deck.order), "Keynote is still loading the saved slide list."
            )
        selected = deck.order[pos - 1] if state else 0
        reply["selected_slide_id"] = selected or None
        if ops is None:
            reply["deck"] = deck.summary()
            if page:
                reply["page"] = details(deck, deck.order[page - 1])
                if include_formulas:
                    read_formulas(path, digest, deck, page, reply["page"]["tables"])
            check(
                (state is None or _state(path, 0) == state) and _sha(path) == digest,
                "File changed during inspection",
            )
            return reply
        plan = TablePlan(deck, ops, selected) if needs_worker(deck, ops) else None
        if plan is not None:
            reply.update(dry_run=dry, **preview(plan))
            changes: dict[str, bytes] = {}
        else:
            results = []
            for index, op in enumerate(ops, 1):
                try:
                    results.append(apply(deck, op, selected))
                except (
                    TypeError,
                    KeyError,
                    ValueError,
                    IndexError,
                    OverflowError,
                    StopIteration,
                ) as exc:
                    raise ValueError(f"Operation {index} rejected: {exc}") from exc
            reply.update(
                dry_run=dry,
                deck=deck.summary(),
                results=results,
                pages=[details(deck, i) for i in sorted(deck.affected)],
            )
            changes = deck.changes()
            members = (set(z.namelist()) - deck.removed) | changes.keys()
        check(
            (state is None or _state(path, 0) == state) and _sha(path) == digest,
            "Document changed during planning",
        )
        if dry:
            return reply
        with (
            tempfile.TemporaryDirectory(prefix=".deck-", dir=(output or path).parent) as tmp,
            tempfile.TemporaryDirectory(prefix="kn-coord-") as build,
        ):
            candidate = Path(tmp) / "candidate.key"
            if plan is None:
                _stage(z, candidate, changes, deck.removed)
            else:
                sources = serialize(path, candidate, digest, plan.job)
                if any(step.get("references") for step in plan.steps):
                    reply["reference_changes"] = verify_adjustments(plan.steps, sources)
                    for change in reply["reference_changes"]:
                        if change["token"] in plan.order:
                            plan.changed.add(change["token"])
                        del change["token"]
                with ZipFile(candidate) as staged:
                    saved = Deck(staged)
                    mapping = confirm(plan, saved)
                    if plan.filled:
                        reply["auto_filled"] = plan.filled
                    affected = {mapping[token] for token in plan.changed}
                    reply.update(
                        deck=saved.summary(),
                        results=plan.results,
                        pages=[details(saved, i) for i in sorted(affected)],
                    )
                    members = set(staged.namelist())
                    deck.order = saved.order
                    deck.affected = affected
                check(
                    state is None or _state(path, 0) == state,
                    "Selection changed during table staging",
                )

            verify(candidate, reply, changes, members)
            pages = {deck.order.index(i) + 1 for i in deck.affected}
            if not pages:
                pages = {deck.order.index(selected) + 1 if selected else 1}
            render_pages(candidate, pages)
            reply["rendered_slide_numbers"] = sorted(pages)
            new = _sha(candidate)
            if output is not None:
                check(_sha(path) == digest, "Source changed during export")
                os.link(candidate, output)
                reply.update(
                    output_path=str(output),
                    output_sha256=new,
                    verified=True,
                    verification="new_archive_and_quick_look",
                )
                return reply
            check(state is not None, "Live edits require an open presentation")
            helper = _compile(Path(build).resolve())
            check(_state(path, 0) == state, "Open document or selection changed before commit")
            _commit(helper, path, candidate, digest, new)
    reply.update(changed=True, verified=False, sha256=new)
    try:
        # File coordination completes before Keynote finishes updating its slide list.
        # Poll only the read-only state. Never replay the write on a stale response.
        position = deck.order.index(selected) + 1
        for delay in (0.35, 0.15, 0.25, 0.5, 0.75, 1.0):
            time.sleep(delay)
            current = _state(path, 0)
            check(state is not None and current[0] == state[0], "Open document changed")
            if int(current[2]) == position and int(current[3]) == len(deck.order):
                break
        else:
            raise ValueError("Keynote did not confirm the expected page count and position")
        check(_sha(path) == new, "File changed after commit")
        verify(path, reply, changes, members)
        reply.update(verified=True, verification="archive_document_count_and_selected_position")
    except Exception as exc:
        reply["warning"] = (
            f"Write completed. Verification incomplete ({type(exc).__name__}). Inspect before retrying."
        )
    return reply


def execute(
    file_path: str,
    page: int = 0,
    ops: list[Op] | None = None,
    expected: str = "",
    dry: bool = True,
    saved_only: bool = False,
    output_path: str | None = None,
    include_formulas: bool = False,
) -> Op:
    with document_lock():
        try:
            return run(
                Path(file_path).expanduser().resolve(),
                page,
                ops,
                expected,
                dry,
                saved_only,
                Path(output_path).expanduser().absolute() if output_path is not None else None,
                include_formulas,
            )
        except BadZipFile as exc:
            raise ValueError("Expected a single-file Keynote archive") from exc


class NativeDeckTools:
    def get_tools(self) -> list[Tool]:
        path = dict(
            type="string",
            description="Exact path to a saved local .key file. Live operations require it to be open.",
        )
        return [
            Tool(
                name="export_native_slide",
                description="Render a saved slide to a new PDF using macOS Quick Look. Includes skipped slides. Does not open Keynote.",
                inputSchema=dict(
                    type="object",
                    required=["file_path", "slide_number", "output_path"],
                    properties=dict(
                        file_path=dict(type="string"),
                        slide_number=dict(type="integer", minimum=1),
                        output_path=dict(type="string"),
                    ),
                ),
            ),
            Tool(
                name="inspect_native_deck",
                description="Read slide IDs in presentation order, selected slide ID and SHA-256. Supply a one-based slide_number for image IDs, table IDs and cell values.",
                inputSchema=dict(
                    type="object",
                    required=["file_path"],
                    properties=dict(
                        file_path=path,
                        slide_number=dict(type="integer", minimum=1),
                        include_formulas=dict(
                            type="boolean",
                            default=False,
                            description="Read exact formula sources for one slide from a hidden Keynote copy. Requires slide_number.",
                        ),
                        saved_only=dict(
                            type="boolean",
                            default=False,
                            description="Skip live document checks. Explicit formula source inspection still requires a hidden process.",
                        ),
                    ),
                ),
            ),
            Tool(
                name="edit_native_deck",
                description="Preview or apply a coordinated batch on an open file. Use stable slide_id from inspect_native_deck. Positions, rows and columns start at 1. add_slide creates a blank slide inheriting the source slide master. Supply absolute PNG/JPEG paths. For native table structure use add_table, insert_rows, delete_rows, insert_columns, delete_columns, set_table_cells or style_table. Use merge_cells or unmerge_cells with an exact A1 range. set_table_formula requires row, column, formula and expected_formula (null for an empty cell, otherwise exact source from include_formulas). Use A1 ranges, one-based index and an inspected table id or new alias. Use a unique table name for cross-table references, including on another slide, e.g. =SUM(Inputs::B2:B5). Use set_table_cells for inputs that feed formulas. Row and column edits adjust merged ranges and native formulas. Apply verifies references in a hidden Keynote process. Keep them separate from direct archive operations including set_table_borders (range, edge, style, optional width in points and #RRGGBB color). Set dry_run=false only for intended writes.",
                inputSchema=dict(
                    type="object",
                    required=["file_path", "expected_sha256", "operations"],
                    properties=dict(
                        file_path=path,
                        expected_sha256=dict(type="string", pattern="^[a-f0-9]{64}$"),
                        dry_run=dict(type="boolean", default=True),
                        output_path=dict(
                            type="string",
                            minLength=1,
                            description="Only on explicit request, write a new .key from disk. Table operations still require hidden staging. Omit for in-place editing.",
                        ),
                        operations=dict(type="array", minItems=1, maxItems=100, items=_schema()),
                    ),
                ),
            ),
        ]

    async def export_native_slide(
        self, file_path: str, slide_number: int, output_path: str
    ) -> list[TextContent]:
        result = await asyncio.to_thread(export_page, file_path, slide_number, output_path)
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]

    async def inspect_native_deck(
        self,
        file_path: str,
        slide_number: int = 0,
        saved_only: bool = False,
        include_formulas: bool = False,
    ) -> list[TextContent]:
        result = await asyncio.to_thread(
            execute,
            file_path,
            slide_number,
            saved_only=saved_only,
            include_formulas=include_formulas,
        )
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]

    async def edit_native_deck(
        self,
        file_path: str,
        expected_sha256: str,
        operations: list[dict[str, Any]],
        dry_run: bool = True,
        output_path: str | None = None,
    ) -> list[TextContent]:
        result = await asyncio.to_thread(
            execute, file_path, 0, operations, expected_sha256, dry_run, output_path=output_path
        )
        return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
