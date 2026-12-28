"""Predict native table geometry and verify the references Keynote rewrites."""

from __future__ import annotations

import re

from .deck_archive import Op
from .iwa import check
from .table_cells import address, bounds, check_target

# Keynote returns a qualified range as Table Name::A1:B2, including across slides.
_CELL = r"\$?[A-Za-z]{1,3}\$?[1-9][0-9]{0,4}"
REFERENCE = re.compile(
    rf"(?<![\w$])(?:(?P<table>[^\W\d][\w ]{{0,127}}?)::)?"
    rf"(?P<start>{_CELL})(?:\s*:\s*(?P<end>{_CELL}))?(?![\w$:(])"
)


def validate_references(text: str, owner: Op, row: int, column: int, tables: list[Op]) -> str:
    """Validate each reference in its own table and mask it for function validation."""

    def check_ref(match: re.Match[str]) -> str:
        name = match["table"]
        target = owner
        if name:
            matches = [t for t in tables if t["name"].casefold() == name.casefold()]
            check(len(matches) == 1, "Missing or ambiguous table name in formula")
            target = matches[0]
            check(target is not owner, "Use unqualified references in the current table")
        region = match["start"] + (":" + match["end"] if match["end"] else "")
        a, b, c, d = bounds(region.replace("$", ""), target["rows"], target["columns"])
        if target is owner:
            check(not (a <= row <= c and b <= column <= d), "Circular cell or range reference")
        if (a, b) == (c, d):
            check_target(target, a, b)
        return "0"

    return REFERENCE.sub(check_ref, text)


def interval(op: Op, low: int, high: int) -> tuple[int, int] | None:
    """Transform an inclusive span in one-based coordinates."""
    index, count = int(op["index"]), int(op["count"])
    if op["op"].startswith("insert"):
        return low + count * (low >= index), high + count * (high >= index)

    # The endpoints are boundaries in a half-open interval. Both boundaries
    # collapse to the deletion point if the entire span is removed.
    def boundary(x: int) -> int:
        return x - min(max(x - index, 0), count)

    start, end = boundary(low), boundary(high + 1)
    return (start, end - 1) if start < end else None


def relocate(op: Op, row: int, col: int) -> tuple[int, int] | None:
    rows = op["op"].endswith("_rows")
    value = row if rows else col
    moved = interval(op, value, value)
    if moved is None:
        return None
    return (moved[0], col) if rows else (row, moved[0])


def reshape(op: Op, t: Op) -> None:
    """Move formula guards and temporarily split only intersecting merges."""
    formulas = t.get("formula_cells", [])
    check(
        sorted(t.get("protected_cells", [])) == sorted(formulas),
        "Unsupported rich text, control or error cells",
    )
    check(not t.get("existing_errors"), "Fix formula errors before resizing a table")
    rows = op["op"].endswith("_rows")
    insert = op["op"].startswith("insert")
    first = op["index"]
    last = first + (0 if insert else op["count"] - 1)
    ranges = []
    split = []
    restore = []
    for old in t.get("merged_ranges", []):
        a, b, c, d = bounds(old, t["rows"], t["columns"])
        low, high = (a, c) if rows else (b, d)
        intersects = first <= high and last >= low
        if intersects:
            split.append(old)
        span = interval(op, low, high)
        if span is None:
            continue
        if not insert and first <= low <= last:
            check(
                t["cells"][a - 1][b - 1] is None and [a, b] not in formulas,
                "Deletion would orphan a merged value. Unmerge it first.",
            )
        if rows:
            a, c = span
        else:
            b, d = span
        if (a, b) != (c, d):
            new = address(a, b) + ":" + address(c, d)
            ranges.append(new)
            if intersects:
                restore.append(new)
    op["split_ranges"] = split
    op["restore_ranges"] = restore
    t["merged_ranges"] = sorted(ranges)
    moved = [list(pair) for i, j in formulas if (pair := relocate(op, i, j)) is not None]
    # Keynote sometimes continues a run of formulas into an inserted band.
    # A new formula is legal only in a new cell adjacent to a formula series.
    candidates = {
        pair for i, j in t.get("fill_candidates", []) if (pair := relocate(op, i, j)) is not None
    }
    if insert:
        previous = {(i, j) if rows else (j, i) for i, j in formulas}
        for x, y in previous:
            if x not in (first - 1, first):
                continue
            if not any((x + offset, y) in previous for offset in (-1, 1)):
                continue
            for k in range(first, first + op["count"]):
                candidates.add((k, y) if rows else (y, k))
    t["fill_candidates"] = [list(x) for x in sorted(candidates)]
    t["formula_cells"] = moved
    t["protected_cells"] = moved.copy()


def _coordinate(raw: str, row: int, column: int) -> str:
    cell = address(row, column)
    return ("$" if raw.startswith("$") else "") + cell.replace(
        str(row), ("$" if "$" in raw[1:] else "") + str(row)
    )


def adjusted(text: str, op: Op, local: bool) -> str:
    """Independently predict A1 movement, including absolute references."""

    def change(m: re.Match[str]) -> str:
        name = m["table"]
        refers_here = name.casefold() == op["name"].casefold() if name else local
        if not refers_here:
            return m[0]
        region = m["start"] + (":" + m["end"] if m["end"] else "")
        a, b, c, d = bounds(region.replace("$", ""), 99999, 18278)
        rows = op["op"].endswith("_rows")
        span = interval(op, a, c) if rows else interval(op, b, d)
        if span is None:
            raise ValueError("Deletion would break a surviving formula reference")
        if rows:
            a, c = span
        else:
            b, d = span
        result = (name + "::" if name else "") + _coordinate(m["start"], a, b)
        if m["end"] and (a, b) != (c, d):
            result += ":" + _coordinate(m["end"], c, d)
        return result

    check(
        '"' not in text and "'" not in text and "#REF!" not in text.upper(),
        "Unsupported formula in reference check",
    )
    return REFERENCE.sub(change, text)


def verify_adjustments(steps: list[Op], sources: list[str]) -> list[Op]:
    changes = []
    check(
        len(sources) == 2 * sum(len(op.get("references", [])) for op in steps),
        "Incomplete formula audit",
    )
    offset = 0
    for index, op in enumerate(steps, 1):
        for pair in op.get("references", []):
            before, after = sources[offset : offset + 2]
            offset += 2
            expected = adjusted(before, op, pair["local"])
            check(
                "#REF!" not in after.upper() and after == expected,
                "Keynote reference adjustment did not match the expected range",
            )
            if before != after or pair["from"] != pair["to"]:
                changes.append(
                    dict(
                        token=pair["token"],
                        operation=index,
                        table=pair["name"],
                        page=pair["page"],
                        old_cell=pair["from"],
                        new_cell=pair["to"],
                        before=before,
                        after=after,
                    )
                )
    return changes


def formula(op: Op, t: Op, tables: list[Op]) -> None:
    i, j = op["row"], op["column"]
    check_target(t, i, j)
    pos = [i, j]
    if pos in t.get("fill_candidates", []):
        t["fill_candidates"].remove(pos)
    protected = t.setdefault("protected_cells", [])
    formulas = t.setdefault("formula_cells", [])
    expected = op["expected_formula"]
    if pos in formulas:
        check(
            isinstance(expected, str) and expected.startswith("=") and len(expected) > 1,
            "Supply the current formula",
        )
    else:
        check(
            expected is None and pos not in protected and t["cells"][i - 1][j - 1] is None,
            "Expected an empty cell",
        )
    if pos in t.get("existing_errors", []):
        t["existing_errors"].remove(pos)
    text = op["formula"]
    if text is None:
        check(pos in formulas, "No formula to clear")
        formulas.remove(pos)
        protected.remove(pos)
        return
    check(
        isinstance(text, str) and 2 <= len(text) <= 2048 and text.startswith("="),
        "Expected a formula starting with =",
    )
    text = text.translate(str.maketrans("\u00d7\u00f7\u2212", "*/-"))
    masked = validate_references(text, t, i, j, tables)
    check(
        re.fullmatch(r"=[A-Za-z0-9.,;()+*/^%<>= -]+", masked) is not None
        and bool(text[1:].strip()),
        "Use A1 references and supported numeric functions",
    )
    allowed = {
        "SUM",
        "AVERAGE",
        "MIN",
        "MAX",
        "COUNT",
        "COUNTA",
        "PRODUCT",
        "ABS",
        "ROUND",
        "ROUNDUP",
        "ROUNDDOWN",
        "SQRT",
        "POWER",
        "IF",
        "AND",
        "OR",
        "NOT",
        "MOD",
        "MEDIAN",
        "STDEV",
        "STDEVP",
        "SUMIF",
        "COUNTIF",
        "IFERROR",
        "LOG",
        "LN",
        "EXP",
        "SIN",
        "COS",
        "TAN",
        "PI",
        "INT",
    }
    check(text.count("(") == text.count(")"), "Unbalanced expression")
    for token in re.finditer(r"[A-Za-z][A-Za-z0-9]*", masked):
        check(
            masked[token.end() :].lstrip().startswith("(") and token[0].upper() in allowed,
            "Unsupported formula function or identifier",
        )
    op["formula"] = text
    if pos not in formulas:
        formulas.append(pos)
        protected.append(pos)
        formulas.sort()
