"""Build and verify a table candidate. Never pass the original path to Keynote."""

import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

from .deck_archive import Deck, Op
from .iwa import check, integer, one
from .live_equations import _sha
from .table_cells import validate_formula_positions
from .table_plan import TablePlan, table_records


def serialize(source: Path, destination: Path | None, digest: str, job: Op) -> list[str]:
    with tempfile.TemporaryDirectory(prefix="keynote-tables-") as folder:
        root = Path(folder).resolve()
        staged = root / "Stage.key"
        shutil.copyfile(source, staged)
        check(_sha(staged) == digest, "Source changed before table staging")
        program = root / "worker"
        try:
            subprocess.run(  # noqa: S603
                [
                    "/usr/bin/clang",
                    "-fobjc-arc",
                    "-framework",
                    "Cocoa",
                    "-framework",
                    "ScriptingBridge",
                    str(Path(__file__).with_name("table_worker.m")),
                    "-o",
                    str(program),
                ],
                cwd=root,
                capture_output=True,
                timeout=35,
                check=True,
            )
            result = subprocess.run(  # noqa: S603
                [str(program)],
                cwd=root,
                input=json.dumps(job, allow_nan=False).encode(),
                capture_output=True,
                timeout=145,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                "Table staging failed. Check Keynote and Xcode Command Line Tools."
            ) from exc
        if result.returncode:
            reason = result.stderr.decode(errors="replace").strip().splitlines()
            raise ValueError(
                "Private Keynote staging failed. " + (reason[-1][:220] if reason else "No reply.")
            )
        check(staged.is_file() and not staged.is_symlink(), "Expected a single-file staging result")
        count = (
            len(job["queries"])
            if destination is None
            else 2 * sum(len(op.get("references", [])) for op in job["steps"])
        )
        data = []
        if count:
            data = json.loads(result.stdout)
            check(
                isinstance(data, list)
                and len(data) == count
                and all(isinstance(x, str) and x.startswith("=") for x in data),
                "Unexpected formula reply",
            )
        if destination is not None:
            shutil.copyfile(staged, destination)
        return list(data)


def read_formulas(path: Path, digest: str, deck: Deck, page: int, tables: list[Op]) -> None:
    queries = []
    results = []
    for table in tables:
        for item in table.get("formula_results", []):
            name = table["name"]
            check(
                name and sum(t.get("name", "").casefold() == name.casefold() for t in tables) == 1,
                "Ambiguous table name",
            )
            queries.append(dict(page=page, name=name, row=item["row"], column=item["column"]))
            results.append(item)
    if queries:
        check(len(queries) <= 500, "Too many formulas on this page")
        plan = TablePlan(deck, [], 0)
        sources = serialize(path, None, digest, dict(count=plan.job["count"], queries=queries))
        for result, source in zip(results, sources, strict=True):
            result["formula"] = source


def preview(plan: TablePlan) -> Op:
    slides = []
    pages = []
    for page, token in enumerate(plan.order, 1):
        sid = plan.sources.get(token, token)
        slides.append(
            dict(
                slide_number=page,
                slide_id=token if token > 0 else None,
                skipped=bool(integer(plan.deck.nodes[sid].body, 4)),
            )
        )
        if token in plan.changed:
            pages.append(
                dict(
                    slide_id=token if token > 0 else None,
                    slide_number=page,
                    tables=[
                        {
                            k: v
                            for k, v in t.items()
                            if k
                            in (
                                "id",
                                "rows",
                                "columns",
                                "name",
                                "cells",
                                "column_widths",
                                "row_heights",
                                "header_rows",
                                "merged_ranges",
                                "formula_cells",
                                "fill_candidates",
                                "header_columns",
                            )
                        }
                        | ({"id": None} if token < 0 else {})
                        for t in plan.tables[token]
                    ],
                )
            )
    return dict(
        deck=plan.deck.summary() | dict(slides=slides, slide_count=len(slides)),
        pages=pages,
        results=[dict(r, slide_id=None) if r["slide_id"] < 0 else r for r in plan.results],
    )


def _equations(deck: Deck, sid: int) -> list[bytes]:
    return sorted(
        one(r.body, 103) for r in deck.page(sid) if r.kind == 3005 and one(r.body, 103, b"")
    )


def confirm(plan: TablePlan, saved: Deck) -> dict[int, int]:
    """Relate generated IDs to planned pages and verify each table and its owner."""
    before = plan.deck
    check(len(plan.order) == len(saved.order), "Saved slide count mismatch")
    mapping = dict(zip(plan.order, saved.order, strict=True))
    check(
        any(not integer(saved.nodes[i].body, 4) for i in saved.order),
        "Keep at least one visible slide",
    )
    check(
        all(
            sid == token if token > 0 else sid not in before.order for token, sid in mapping.items()
        ),
        "Unexpected slide order or ID",
    )
    models: set[int] = set()
    stores: set[int] = set()
    removed = set(before.order) - set(saved.order)
    for sid in removed:
        check(sid not in saved.comps, "Deleted slide still referenced")
    for token, sid in mapping.items():
        src = plan.sources.get(token, token)
        check(
            integer(before.nodes[src].body, 4) == integer(saved.nodes[sid].body, 4),
            "Skip status changed",
        )
        check(_equations(before, src) == _equations(saved, sid), "Unrelated equations changed")
        if token in plan.changed:
            saved.validate_slide(sid)
        expected = plan.load(token)
        tables = table_records(saved, sid)
        check(len(tables) == len(expected), "Unexpected number of native tables")
        for item in expected:
            matches = [
                t
                for t in tables
                if (
                    one(t.model.body, 8, b"").decode() == item["name"]
                    if token < 0 or item["id"] is None
                    else t.obj.uid == item["id"]
                )
            ]
            check(len(matches) == 1, "Unexpected saved table identity")
            t = matches[0]
            data = t.describe()
            validate_formula_positions(item, data)
            extra = [
                x
                for x in data["formula_cells"]
                if x in item.get("fill_candidates", []) and x not in item.get("formula_cells", [])
            ]
            if extra:
                plan.filled.append(dict(slide_id=sid, id=t.obj.uid, cells=extra))
            if item.get("formula_results", []) != data["formula_results"]:
                plan.changed.add(token)
                saved.validate_slide(sid)
            check(
                data["rows"] == item["rows"]
                and data["columns"] == item["columns"]
                and data["name"] == item["name"]
                and data["cells"] == item["cells"]
                and all(
                    isinstance(a, bool) == isinstance(b, bool)
                    for line, other in zip(data["cells"], item["cells"], strict=True)
                    for a, b in zip(line, other, strict=True)
                ),
                "Saved table data differs from the requested values",
            )
            check(t.model.uid not in models, "Shared table model")
            models.add(t.model.uid)
            parts = {t.strings.uid, *(tile.uid for tile in t.tiles.values())}
            check(not stores.intersection(parts), "Tables share cell storage")
            stores.update(parts)
            if token < 0:
                check(item["id"] != t.obj.uid, "Duplicate reused a table ID")
            check(
                all(
                    data[key] == item.get(key, 0)
                    for key in ("header_rows", "header_columns", "footer_rows")
                ),
                "Table header mismatch",
            )
            for key in ("row_heights", "column_widths"):
                check(
                    len(data[key]) == len(item[key])
                    and all(
                        math.isclose(a, b, abs_tol=0.05)
                        for a, b in zip(data[key], item[key], strict=True)
                    ),
                    "Table dimensions changed unexpectedly",
                )
            check(
                all(math.isclose(data[key], item[key], abs_tol=0.05) for key in ("x", "y")),
                "Unexpected table position",
            )
            for r in plan.results:
                if r["slide_id"] == token and r.get("name") == item["name"]:
                    r["id"] = t.obj.uid
    for row in plan.results:
        if row["slide_id"] < 0:
            row["slide_id"] = mapping[row["slide_id"]]
    return mapping
