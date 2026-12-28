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


def validate_formula_positions(t: Op, actual: Op) -> None:
    check(
        actual["merged_ranges"] == t.get("merged_ranges", []),
        "Saved merged ranges differ from the plan",
    )
    required = {tuple(x) for x in t.get("formula_cells", [])}
    allowed = required.union(tuple(x) for x in t.get("fill_candidates", []))
    saved = {tuple(x) for x in actual["formula_cells"]}
    check(required <= saved <= allowed, "Saved formula positions differ from the plan")
    check(
        not any(
            r["error"] and [r["row"], r["column"]] not in t.get("existing_errors", [])
            for r in actual["formula_results"]
        ),
        "A formula produced an error",
    )
