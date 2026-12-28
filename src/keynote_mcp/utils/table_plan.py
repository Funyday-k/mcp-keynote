"""Plan native table operations against a saved deck without launching Keynote."""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

from .deck_archive import CALC, Deck, Op
from .deck_tables import Table
from .equation_archive import single
from .iwa import check, fields, integer, one, values
from .layout_styles import num, rgb
from .table_cells import address, bounds, check_target, merge
from .table_references import formula, relocate, reshape

STYLE = {"fill", "text_color", "font_name", "font_size", "alignment", "vertical_alignment", "wrap"}
AXES = {"insert_rows", "delete_rows", "insert_columns", "delete_columns"}
STRUCTURAL = {
    "merge_cells": ("slide_id id range", ""),
    "unmerge_cells": ("slide_id id range", ""),
    "set_table_formula": ("slide_id id row column expected_formula formula", ""),
    "add_table": (
        "slide_id rows columns x y",
        "name alias values header_rows header_columns row_height column_width",
    ),
    "style_table": ("slide_id id range", " ".join(sorted(STYLE))),
    "set_table_cells": ("slide_id id cells", ""),
    **{
        k: ("slide_id id index", "count points" if k.startswith("insert") else "count")
        for k in sorted(AXES)
    },
}
SLIDE_OPS = {"delete_slide", "duplicate_slide"}


def positive(n: Any, limit: int = 10000) -> int:
    if type(n) is not int or not 1 <= n <= limit:
        raise ValueError(f"Expected an integer from 1 to {limit}")
    return n


def table_records(deck: Deck, sid: int) -> list[Table]:
    ids = {integer(v) for v in values(single(deck.page(sid), 5).body, 7)}
    if not ids or CALC not in deck.z.namelist():
        return []
    return [Table(deck, sid, r) for r in deck.read(CALC) if r.kind == 6000 and r.uid in ids]


def needs_worker(deck: Deck, ops: list[Op]) -> bool:
    for index, op in enumerate(ops, 1):
        check(
            isinstance(op, dict) and isinstance(op.get("op"), str),
            f"Operation {index} rejected: expected a named action",
        )
        kind = op.get("op")
        if kind in STRUCTURAL:
            return True
        if (
            kind in SLIDE_OPS
            and op.get("slide_id") in deck.order
            and table_records(deck, op["slide_id"])
        ):
            return True
    return False


def _label(value: Any) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= 128 or not value.isprintable():
        raise ValueError("Expected a short printable name")
    return value


def _literal(value: Any) -> Any:
    if isinstance(value, str):
        check(
            0 < len(value) <= 8000 and "\x00" not in value and not value.lstrip().startswith("="),
            "Use nonempty literal text, not a formula",
        )
    else:
        check(
            type(value) is bool
            or (type(value) in (int, float) and math.isfinite(value) and abs(value) < 2**53),
            "Expected plain text, a finite number or a Boolean",
        )
    return value


def _style(op: Op, t: Op) -> None:
    bounds(op["range"], t["rows"], t["columns"])
    op["range"] = op["range"].upper()
    check(bool(op.keys() & STYLE), "Supply at least one style property")
    for k in ("fill", "text_color"):
        if k in op:
            rgb(op[k])
    if "font_size" in op:
        num(op["font_size"], 1, 512)
    if "font_name" in op:
        _label(op["font_name"])
    if "wrap" in op:
        check(type(op["wrap"]) is bool, "wrap must be Boolean")
    check(
        op.get("alignment", "left") in ("left", "right", "center", "justify"), "Invalid alignment"
    )
    check(
        op.get("vertical_alignment", "top") in ("top", "center", "bottom"),
        "Invalid vertical alignment",
    )


def _axis(op: Op, t: Op) -> None:
    rows = op["op"].endswith("_rows")
    insert = op["op"].startswith("insert")
    key = "rows" if rows else "columns"
    sizes = t["row_heights" if rows else "column_widths"]
    n = t[key]
    count = op.setdefault("count", 1)
    positive(count, 100)
    index = positive(op["index"], n + int(insert)) - 1
    check(len(sizes) == n, "Unsupported table dimensions")
    if insert:
        check(n + count <= (500 if rows else 100), "Table size limit exceeded")
        value = num(op.get("points", sizes[min(index, n - 1)]), 1, 10000)
        sizes[index:index] = [value] * count
    else:
        check(
            index + count <= n
            and n - count > t.get("header_" + key, 0) + (t.get("footer_rows", 0) if rows else 0),
            "Keep at least one body row and column",
        )
        del sizes[index : index + count]
    reshape(op, t)
    if rows:
        t["cells"][index : index + (0 if insert else count)] = [
            [None] * t["columns"] for _ in range(count if insert else 0)
        ]
    else:
        for line in t["cells"]:
            line[index : index + (0 if insert else count)] = [None] * (count if insert else 0)
    t[key] = len(sizes)
    check(t["rows"] * t["columns"] <= 10000, "Table exceeds 10000 cells")
    op["sizes"] = sizes.copy()


def _create(op: Op) -> Op:
    rows, cols = positive(op["rows"], 500), positive(op["columns"], 100)
    check(
        rows * cols <= 10000 and min(rows, cols) >= 2,
        "Use at least 2 rows and columns and at most 10000 cells",
    )
    for key, d in (("header_rows", rows), ("header_columns", cols)):
        n = op.setdefault(key, 0)
        check(type(n) is int and 0 <= n <= min(d - 1, 5), "Invalid table header count")
    for k in ("x", "y"):
        num(op[k])
    for k, default in (("row_height", 44), ("column_width", 160)):
        num(op.setdefault(k, default), 1, 10000)
    grid = [[None] * cols for _ in range(rows)]
    data = op.get("values", [])
    check(isinstance(data, list) and len(data) <= rows, "Too many table rows")
    for i, line in enumerate(data):
        check(isinstance(line, list) and len(line) <= cols, "Too many table columns")
        for j, value in enumerate(line):
            if value is not None:
                grid[i][j] = _literal(value)
    return dict(
        name=op["name"],
        id=None,
        rows=rows,
        columns=cols,
        cells=grid,
        x=op["x"],
        y=op["y"],
        header_rows=op["header_rows"],
        header_columns=op["header_columns"],
        row_heights=[op["row_height"]] * rows,
        column_widths=[op["column_width"]] * cols,
    )


def _cells(op: Op, t: Op) -> None:
    changes = op["cells"]
    check(isinstance(changes, list) and 1 <= len(changes) <= 500, "Provide 1 to 500 cells")
    seen = set()
    for item in changes:
        check(
            isinstance(item, dict) and set(item) == {"row", "column", "expected", "value"},
            "Missing or unknown cell field",
        )
        i = positive(item["row"], t["rows"]) - 1
        j = positive(item["column"], t["columns"]) - 1
        check((i, j) not in seen, "Duplicate cell")
        seen.add((i, j))
        check_target(t, i + 1, j + 1)
        check([i + 1, j + 1] not in t.get("protected_cells", []), "Unsupported or formula cell")
        if [i + 1, j + 1] in t.get("fill_candidates", []):
            t["fill_candidates"].remove([i + 1, j + 1])
        current = t["cells"][i][j]
        check(
            current == item["expected"]
            and isinstance(current, bool) == isinstance(item["expected"], bool),
            "Cell value changed",
        )
        t["cells"][i][j] = _literal(item["value"])


class TablePlan:
    """Translate stable archive IDs into positions in a private staging document."""

    def __init__(self, deck: Deck, ops: list[Op], selected: int):
        check(
            one(deck.show.body, 18, b"\x00") == b"\x00",
            "Refusing to stage a presentation that plays on open",
        )
        check(
            all(k == 2 for k, _, _ in fields(one(deck.show.body, 3)))
            and not any(one(n.body, 1, b"") for n in deck.nodes.values()),
            "Only flat slide trees are supported",
        )
        self.deck = deck
        self.selected = selected
        self.order = deck.order.copy()
        self.tables: dict[int, list[Op]] = {}
        self.steps: list[Op] = []
        self.results: list[Op] = []
        self.aliases: dict[str, tuple[int, Op]] = {}
        self.sources: dict[int, int] = {}
        self.changed: set[int] = set()
        self.filled: list[Op] = []
        self.budget = 0
        for index, op in enumerate(ops, 1):
            try:
                self.add(deepcopy(op))
            except (
                TypeError,
                ValueError,
                KeyError,
                IndexError,
                OverflowError,
                AttributeError,
            ) as exc:
                raise ValueError(f"Operation {index} rejected: {exc}") from exc
        deck.changes()
        self.job = dict(
            count=len(deck.order),
            selected=deck.order.index(selected) + 1 if selected else 0,
            steps=self.steps,
        )

    def load(self, sid: int) -> list[Op]:
        if sid not in self.tables:
            self.tables[sid] = [t.describe() for t in table_records(self.deck, sid)]
            for item in self.tables[sid]:
                item["existing_errors"] = [
                    [r["row"], r["column"]] for r in item["formula_results"] if r["error"]
                ]
        return self.tables[sid]

    def reference_pairs(self, op: Op, edited: Op) -> list[Op]:
        # Pair every surviving formula with its new host cell, including dependents on other slides.
        pairs = []
        op.setdefault("count", 1)
        positive(op["count"], 100)
        positive(op["index"])
        for page, sid in enumerate(self.order, 1):
            items = self.load(sid)
            for item in items:
                if not item.get("formula_cells"):
                    continue
                name = _label(item["name"])
                check(
                    sum(x["name"].casefold() == name.casefold() for x in items) == 1,
                    "Ambiguous formula owner",
                )
                for i, j in item["formula_cells"]:
                    new = relocate(op, i, j) if item is edited else (i, j)
                    if new is not None:
                        pairs.append(
                            {
                                "page": page,
                                "token": sid,
                                "name": name,
                                "local": item is edited,
                                "from": address(i, j),
                                "to": address(*new),
                            }
                        )
        return pairs

    def add(self, op: Op) -> None:
        kind = op["op"]
        check(
            kind in STRUCTURAL or kind in SLIDE_OPS,
            "Use a separate batch for other slide or image operations",
        )
        sid = op["slide_id"]
        check(type(sid) is int and sid > 0 and sid in self.order, "Unknown slide_id")
        page = self.order.index(sid) + 1
        items = self.load(sid)
        if kind in SLIDE_OPS:
            check(
                set(op)
                <= (
                    {"op", "slide_id", "position"}
                    if kind == "duplicate_slide"
                    else {"op", "slide_id"}
                ),
                "Unknown slide option",
            )
            step = dict(op=kind, page=page)
            if kind == "duplicate_slide":
                pos = positive(op.get("position", page + 1), len(self.order) + 1)
                step["position"] = pos
                token = -len(self.steps) - 1
                self.order.insert(pos - 1, token)
                self.sources[token] = sid
                self.tables[token] = deepcopy(items)
                self.changed.add(token)
                sid = token
            else:
                check(
                    sid != self.selected and len(self.order) > 1,
                    "Cannot delete the selected or last slide",
                )
                self.order.remove(sid)
                self.changed.discard(sid)
                check(
                    any(
                        not integer(self.deck.nodes[self.sources.get(k, k)].body, 4)
                        for k in self.order
                    ),
                    "Keep at least one visible slide",
                )
            self.steps.append(step)
            self.results.append(dict(op=kind, slide_id=sid))
            return
        req, opt = STRUCTURAL[kind]
        check(
            {"op", *req.split()} <= op.keys() <= {"op", *req.split(), *opt.split()},
            "Missing or unknown table fields",
        )
        if kind == "add_table":
            if "name" not in op:
                names = {x["name"].casefold() for x in items}
                op["name"] = next(
                    f"Table {i}" for i in range(1, len(items) + 2) if f"table {i}" not in names
                )
            name = _label(op["name"])
            check(
                all(t["name"].casefold() != name.casefold() for t in items),
                "Table name already exists on this slide",
            )
            t = _create(op)
            items.append(t)
            if "alias" in op:
                alias = _label(op["alias"])
                check(alias not in self.aliases, "Duplicate table alias")
                self.aliases[alias] = (sid, t)
            self.budget += sum(v is not None for row in t["cells"] for v in row)
        else:
            target = op["id"]
            if isinstance(target, str):
                source, t = self.aliases[target]
                check(source == sid, "Table alias belongs to another slide")
            else:
                matches = [x for x in items if type(target) is int and x["id"] == target]
                check(len(matches) == 1, "Unknown native table ID")
                t = matches[0]
            check(not t.get("locked"), "Locked table")
            name = _label(t["name"])
            check(
                sum(x["name"].casefold() == name.casefold() for x in items) == 1,
                "Ambiguous table name",
            )
            if kind in ("merge_cells", "unmerge_cells"):
                merge(op, t)
                self.budget += len(op.get("check_empty", []))
            elif kind == "set_table_formula":
                tables = (
                    [x for key in self.order for x in self.load(key)]
                    if "::" in str(op["formula"])
                    else [t]
                )
                formula(op, t, tables)
                self.budget += 1
            elif kind in AXES:
                op["references"] = self.reference_pairs(op, t)
                _axis(op, t)

                self.budget += op["count"] + len(op["references"]) + len(op["split_ranges"])
            elif kind == "style_table":
                _style(op, t)
            else:
                _cells(op, t)
                self.budget += len(op["cells"])
        check(self.budget <= 1000, "Split large edits into smaller batches")
        op.update(page=page, name=name, rows=t["rows"], columns=t["columns"])
        self.steps.append(op)
        self.results.append(
            dict(op=kind, slide_id=sid, name=name, rows=t["rows"], columns=t["columns"])
            | {k: op[k] for k in ("range", "row", "column", "formula") if k in op}
        )
        self.changed.add(sid)
