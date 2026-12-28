"""Read and edit native TST stroke layers attached to the table model."""

from .deck_archive import CALC, Op, refs
from .deck_tables import Table
from .equation_archive import new_record, uid_entry
from .iwa import Record, check, field, integer, one, real, values
from .layout_styles import hex_color, link, num, put, repeated, rgb, update
from .table_cells import bounds, overlaps

SIDES = {4: "left", 5: "right", 6: "top", 7: "bottom"}
EDGES = (*SIDES.values(), "outside", "inside", "horizontal", "vertical", "all")
STYLES = ("solid", "dashed", "dotted", "none")


def _stroke(style: str, color: str, width: float) -> bytes:
    dots = style == "dotted"
    pattern = {"solid": 1, "none": 2, "dotted": 0, "dashed": 0}[style]
    lengths = [0.0001 if dots else 3.0, 2.0] if not pattern else [0.0, 0.0]
    dash = field(1, pattern) + field(2, 0.0) + field(3, 0 if pattern else 2)
    dash += b"".join(field(4, x) for x in lengths + [0.0] * 4)
    return (
        field(1, rgb(color))
        + field(2, width)
        + field(3, int(dots))
        + field(4, int(dots))
        + field(5, 4.0)
        + field(6, dash)
    )


def _layers(t: Table) -> tuple[Record, dict[tuple[int, int], Record]]:
    records = {r.uid: r for r in t.deck.read(CALC) if r.kind in (6305, 6306)}
    side = records[integer(one(t.model.body, 49))]
    check(
        side.kind == 6305 and integer(side.body, 2) == t.cols and integer(side.body, 3) == t.rows,
        "Invalid table stroke storage",
    )
    layers = {}
    ids = set(refs(side))
    for axis in SIDES:
        for ref in values(side.body, axis):
            r = records[integer(ref)]
            key = (axis, integer(r.body))
            check(
                r.kind == 6306
                and r.uid in ids
                and key not in layers
                and key[1] < (t.cols if axis < 6 else t.rows),
                "Invalid stroke layer",
            )
            layers[key] = r
            ids.remove(r.uid)
    check(not ids, "Unexpected stroke layer references")
    return side, layers


def borders(t: Table) -> list[Op]:
    if not one(t.model.body, 49, b""):
        return []
    _, layers = _layers(t)
    out = []
    for (axis, index), layer in sorted(layers.items()):
        for run in values(layer.body, 2):
            stroke = one(run, 3)
            pattern = integer(one(stroke, 6))
            style = (
                "solid"
                if pattern == 1
                else "none"
                if pattern == 2
                else "dotted"
                if integer(stroke, 3) == 1
                else "dashed"
            )
            out.append(
                dict(
                    edge=SIDES[axis],
                    index=index + 1,
                    start=integer(run) + 1,
                    count=integer(run, 2),
                    order=integer(run, 4),
                    color=hex_color(one(stroke, 1)),
                    width=real(stroke, 2),
                    style=style,
                )
            )
    return out


def _replace_run(
    layer: Record, start: int, end: int, stroke: bytes, order: int, limit: int
) -> None:
    # Keep each unaffected segment and its original priority on a shared edge.
    segments = []
    prev = 0
    for run in values(layer.body, 2):
        a = integer(run)
        b = a + integer(run, 2)
        check(prev <= a < b <= limit, "Invalid or overlapping stroke segments")
        prev = b
        if a >= end or b <= start:
            segments.append(run)
            continue
        if a < start:
            segments.append(put(run, 2, start - a))
        if b > end:
            segments.append(put(put(run, 1, end), 2, b - end))
    segments.append(field(1, start) + field(2, end - start) + field(3, stroke) + field(4, order))
    layer.update(repeated(layer.body, 2, sorted(segments, key=integer)))


def edit_borders(t: Table, op: Op) -> Op:
    info = t.describe()
    check(not info["locked"], "Locked table")
    a, b, c, d = rect = bounds(op["range"], t.rows, t.cols)
    edge = op["edge"]
    style = op["style"]
    check(edge in EDGES and style in STYLES, "Unsupported border edge or style")
    if style == "none":
        check("color" not in op and "width" not in op, "Omit color and width to remove a border")
    stroke = _stroke(style, op.get("color", "#000000"), num(op.get("width", 1), 0.1, 24))
    # One layer is indexed by cell row/column and covers a half-open interval.
    spans = []
    for axis, index in ((4, b - 1), (5, d - 1), (6, a - 1), (7, c - 1)):
        if edge in ("outside", "all", SIDES[axis]):
            spans.append((axis, index, a - 1, c) if axis < 6 else (axis, index, b - 1, d))
    if edge in ("inside", "all", "horizontal"):
        spans.extend((7, row, b - 1, d) for row in range(a - 1, c - 1))
    if edge in ("inside", "all", "vertical"):
        spans.extend((5, col, a - 1, c) for col in range(b - 1, d - 1))
    check(bool(spans), "No matching internal edge in range")
    for region in info["merged_ranges"]:
        x, y, z, w = merged = bounds(region, t.rows, t.cols)
        if overlaps(rect, merged):
            check(
                a <= x <= z <= c and b <= y <= w <= d and edge in (*SIDES.values(), "outside"),
                "Outline the entire merged range or unmerge it first",
            )
    side, layers = _layers(t)
    deck = t.deck
    records = deck.read(CALC)
    check(
        sum(r.kind == 6001 and one(r.body, 49, b"") == link(side.uid) for r in records) == 1,
        "Shared stroke sidecar",
    )
    owned = set(refs(side))
    check(
        not any(
            owned.intersection(refs(r)) for r in records if r.kind == 6305 and r.uid != side.uid
        ),
        "Shared stroke layer",
    )
    check(
        len({r.uid for r in records}) == len(records)
        and all(r.uid < deck.next_id for r in records),
        "Invalid calculation identifiers",
    )
    calc = [i for i, part in deck.comps.items() if one(part, 2) == b"CalculationEngine"]
    check(len(calc) == 1, "Missing calculation metadata")
    order = integer(side.body) + 1
    check(
        all(integer(run, 4) < order for layer in layers.values() for run in values(layer.body, 2)),
        "Invalid stroke ordering",
    )
    check(order < 2**32, "Invalid stroke priority")
    body = put(side.body, 1, order)
    added = []
    for axis, index, start, end in spans:
        layer = layers.get((axis, index))
        if layer is None:
            uid = deck.alloc()
            layer = new_record(uid, 6306, field(1, index))
            deck.read(CALC).append(layer)
            deck.comps[calc[0]] += uid_entry(uid)
            added.append(uid)
            layers[(axis, index)] = layer
            body += field(axis, link(uid))
        _replace_run(layer, start, end, stroke, order, t.rows if axis < 6 else t.cols)
    update(side, body, tuple(added))
    deck.dirty.add(CALC)
    deck.touch(t.sid)
    return dict(
        op=op["op"],
        id=t.obj.uid,
        range=op["range"].upper(),
        edge=edge,
        style=style,
        segments=len(spans),
    )
