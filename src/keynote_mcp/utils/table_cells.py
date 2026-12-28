"""Native cell coordinates, merged ranges and guarded formula operations."""

import re

from .deck_archive import Op
from .iwa import check, integer, one, values

Rect = tuple[int, int, int, int]


def address(row: int, col: int) -> str:
    name = ""
    while col:
        col, d = divmod(col - 1, 26)
        name = chr(65 + d) + name
    return name + str(row)


def bounds(text: str, rows: int, cols: int) -> Rect:
    check(isinstance(text, str), "Expected an A1 range")
    points = []
    for item in text.upper().split(":"):
        m = re.fullmatch("([A-Z]{1,3})([1-9][0-9]{0,4})", item)
        if not m:
            raise ValueError("Expected an A1 cell or A1:C3 range")
        n = 0
        for c in m[1]:
            n = n * 26 + ord(c) - 64
        points.append((int(m[2]), n))
    a, b = points[0]
    c, d = points[-1]
    check(len(points) <= 2 and a <= c <= rows and b <= d <= cols, "Reversed or out-of-bounds range")
    return a, b, c, d


def overlaps(x: Rect, y: Rect) -> bool:
    return x[0] <= y[2] and y[0] <= x[2] and x[1] <= y[3] and y[1] <= x[3]


def merged_ranges(model: bytes, store: bytes, rows: int, cols: int) -> list[str]:
    # Modern Keynote stores absolute zero-based ranges in the merge owner's formula store.
    check(not one(store, 13, b""), "Legacy merge map is read-only")
    result = []

    def axis(raw: bytes) -> tuple[int, int]:
        start = integer(raw) + 1
        return start, integer(raw, 2) + 1 if one(raw, 2, b"") else start

    owner = one(model, 47, b"")
    for pair in values(one(owner, 2, b""), 3):
        node = next(values(one(one(pair, 2), 1), 1), b"")
        check(integer(node) == 67, "Unsupported merge expression")
        tract = one(node, 40)
        a, c = axis(one(tract, 4))
        b, d = axis(one(tract, 3))
        check(a <= c <= rows and b <= d <= cols, "Invalid merge geometry")
        result.append(address(a, b) + ":" + address(c, d))
    return sorted(result)


def check_target(t: Op, row: int, column: int) -> None:
    check(
        type(row) is int
        and type(column) is int
        and 1 <= row <= t["rows"]
        and 1 <= column <= t["columns"],
        "Cell outside table",
    )
    for region in t.get("merged_ranges", []):
        a, b, c, d = bounds(region, t["rows"], t["columns"])
        check(
            not (a <= row <= c and b <= column <= d) or (a, b) == (row, column),
            "Use the merged cell's top-left anchor",
        )


def merge(op: Op, t: Op) -> None:
    a, b, c, d = rect = bounds(op["range"], t["rows"], t["columns"])
    check((a, b) != (c, d), "Select at least two cells")
    ranges = t.setdefault("merged_ranges", [])
    name = op["range"] = op["range"].upper()
    if op["op"] == "unmerge_cells":
        check(name in ranges, "Specify exactly one existing merged range")
        ranges.remove(name)
        return
    check(
        not any(overlaps(rect, bounds(x, t["rows"], t["columns"])) for x in ranges),
        "Overlapping merged ranges",
    )
    check(
        not (
            a <= t["header_rows"] < c
            or b <= t["header_columns"] < d
            or a <= t["rows"] - t.get("footer_rows", 0) < c
        ),
        "Merge cannot cross a header or footer",
    )
    op["check_empty"] = []
    blocked = {tuple(x) for x in t.get("protected_cells", [])}
    for i in range(a, c + 1):
        for j in range(b, d + 1):
            check(
                (i, j) not in blocked and ((i, j) == (a, b) or t["cells"][i - 1][j - 1] is None),
                "Merge would overwrite data or a protected cell",
            )
            if (i, j) != (a, b):
                op["check_empty"].append(address(i, j))
    ranges.append(name)
    ranges.sort()


def formula(op: Op, t: Op) -> None:
    i, j = op["row"], op["column"]
    check_target(t, i, j)
    pos = [i, j]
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
    check(
        re.fullmatch(r"=[A-Za-z0-9$.,:;()+*/^%<>= -]+", text) is not None
        and bool(text[1:].strip()),
        "Use local arithmetic or numeric functions",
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
    check("::" not in text and text.count("(") == text.count(")"), "Invalid local expression")
    for region in re.finditer(r"([A-Za-z]+[0-9]+)\s*:\s*([A-Za-z]+[0-9]+)", text.replace("$", "")):
        x, y, z, w = bounds(region[1] + ":" + region[2], t["rows"], t["columns"])
        check(not (x <= i <= z and y <= j <= w), "Circular range reference")
    for token in re.finditer(r"[A-Za-z$][A-Za-z0-9$]*", text):
        name = token[0].upper()
        if text[token.end() :].lstrip().startswith("("):
            check(name in allowed, "Unsupported formula function")
        else:
            check(
                re.fullmatch(r"\$?[A-Z]{1,3}\$?[1-9][0-9]*", name) is not None,
                "Use A1 references within this table",
            )
            a, b, _, _ = bounds(name.replace("$", ""), t["rows"], t["columns"])
            check((a, b) != (i, j), "Circular cell reference")
    op["formula"] = text
    if pos not in formulas:
        formulas.append(pos)
        protected.append(pos)
        formulas.sort()


def validate_formula_positions(t: Op, actual: Op) -> None:
    check(
        actual["merged_ranges"] == t.get("merged_ranges", []),
        "Saved merged ranges differ from the plan",
    )
    check(
        actual["formula_cells"] == t.get("formula_cells", []),
        "Saved formula positions differ from the plan",
    )
    check(
        not any(
            r["error"] and [r["row"], r["column"]] not in t.get("existing_errors", [])
            for r in actual["formula_results"]
        ),
        "A formula produced an error",
    )
