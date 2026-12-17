"""Private, per-object Keynote style overrides and UTF-16 text runs."""

import math
import re
from typing import Any

from .inline_equations import utf16_len
from .iwa import Record, check, field, fields, integer, one, read_int, real, replace, values, vint


def num(v: Any, low: float = -100000, high: float = 100000) -> float:
    check(
        type(v) in (float, int) and math.isfinite(v) and low <= v <= high,
        f"Expected a number in [{low}, {high}]",
    )
    return float(v)


def put(buf: bytes, k: int, v: bytes | float | int) -> bytes:
    return replace(buf, k, v) if any(True for _ in values(buf, k)) else buf + field(k, v)


def repeated(buf: bytes, k: int, entries: list[bytes]) -> bytes:
    out = bytearray()
    for n, w, raw in fields(buf):
        if n != k:
            out += vint(n << 3 | w) + (vint(len(raw)) if w == 2 else b"") + raw
    return bytes(out) + b"".join(field(k, v) for v in entries)


def link(uid: int) -> bytes:
    return field(1, uid)


def update(
    rec: Record, body: bytes, add: tuple[int, ...] = (), remove: tuple[int, ...] = ()
) -> None:
    info = one(rec.header, 2)
    if add or remove:
        raw = one(info, 5, b"")
        refs = []
        i = 0
        while i < len(raw):
            uid, i = read_int(raw, i)
            if uid not in remove:
                refs.append(uid)
        for uid in add:
            if uid not in refs:
                refs.append(uid)
        info = put(info, 5, b"".join(vint(uid) for uid in refs))
    rec.update(body, info)


def rgb(value: str) -> bytes:
    check(
        isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value) is not None,
        "Expected #RRGGBB",
    )
    comps = bytes.fromhex(value[1:])
    return (
        field(1, 1)
        + b"".join(field(k, c / 255) for k, c in enumerate(comps, 3))
        + field(6, 1.0)
        + field(12, 1)
        + field(13, 1.0)
    )


def hex_color(color: bytes) -> str:
    if not color or integer(color) != 1:
        return "other"
    return "#" + "".join(f"{round(real(color, k) * 255):02X}" for k in (3, 4, 5))


FONT = {
    "font_name",
    "font_size",
    "color",
    "bold",
    "italic",
    "underline",
    "strike",
    "tracking",
    "baseline",
}
PARA = {
    "alignment",
    "line_spacing",
    "space_before",
    "space_after",
    "left_indent",
    "right_indent",
    "first_line_indent",
}
SHAPE = {"fill", "stroke", "stroke_width", "opacity"}
ALIGN = {"left": 0, "right": 1, "center": 2, "justify": 3, "natural": 4}


def properties(op: dict[str, Any], kind: int) -> bytes:
    allowed = {2021: FONT, 2022: PARA, 2025: SHAPE}[kind]
    check(bool(allowed & op.keys()), "No style properties supplied")
    pieces = []
    if kind == 2021:
        for name, k in (("bold", 1), ("italic", 2), ("underline", 11), ("strike", 12)):
            if name in op:
                check(type(op[name]) is bool, f"{name} must be boolean")
                pieces.append(field(k, int(op[name])))
        if "font_name" in op:
            name = op["font_name"]
            check(
                isinstance(name, str) and 0 < len(name.strip()) <= 128 and "\0" not in name,
                "Invalid font name",
            )
            pieces.append(field(5, name.encode()))
        for name, k, lo in (("font_size", 3, 1), ("tracking", 27, -100), ("baseline", 14, -512)):
            if name in op:
                pieces.append(field(k, num(op[name], lo, 512)))
        if "color" in op:
            color = rgb(op["color"])
            pieces.extend([field(7, color), field(46, field(1, color))])
    elif kind == 2022:
        if "alignment" in op:
            check(op["alignment"] in ALIGN, "Unknown paragraph alignment")
            pieces.append(field(1, ALIGN[op["alignment"]]))
        if "line_spacing" in op:
            pieces.append(field(13, field(1, 0) + field(2, num(op["line_spacing"], 0.1, 10))))
        for name, k in (
            ("first_line_indent", 7),
            ("left_indent", 11),
            ("right_indent", 19),
            ("space_after", 20),
            ("space_before", 21),
        ):
            if name in op:
                pieces.append(field(k, num(op[name], 0, 4096)))
    else:
        if "fill" in op:
            pieces.append(field(1, b"" if op["fill"] == "none" else field(1, rgb(op["fill"]))))
        if "opacity" in op:
            pieces.append(field(3, num(op["opacity"], 0, 1)))
        check("stroke_width" not in op or "stroke" in op, "Specify stroke color with stroke_width")
        if "stroke" in op:
            enabled = op["stroke"] != "none"
            color = rgb(op["stroke"]) if enabled else rgb("#000000")
            width = num(op.get("stroke_width", 1), 0.01, 1024)
            pattern = field(1, 1 if enabled else 2) + field(2, 0.0) + field(3, 0)
            pieces.append(
                field(
                    2,
                    field(1, color)
                    + field(2, width)
                    + field(3, 0)
                    + field(4, 0)
                    + field(5, 4.0)
                    + field(6, pattern),
                )
            )
    return b"".join(pieces)


def style_body(kind: int, parent: int, sheet: int, props: bytes) -> bytes:
    base = field(3, link(parent)) + field(4, 1) + field(5, link(sheet))
    count = sum(1 for _ in fields(props))
    style = field(1, base) + field(10, count) + field(12 if kind == 2022 else 11, props)
    if kind == 2025:
        return field(1, style) + field(10, 0) + field(11, b"")
    return style


def runs(body: bytes, key: int) -> dict[int, int]:
    result = {}
    for run in values(one(body, key, b""), 1):
        pos = integer(run)
        ref = one(run, 2, b"")
        check(
            pos not in result and all(k in (1, 2) for k, _, _ in fields(run)),
            "Unsupported text run",
        )
        result[pos] = integer(ref) if ref else 0
    return result


def active(table: dict[int, int], at: int) -> int:
    return table.get(max((p for p in table if p <= at), default=-1), 0)


def spans(text: str, op: dict[str, Any], paragraph: bool) -> list[tuple[int, int]]:
    check(bool(text), "Cannot style empty text")
    a, b = 0, len(text)
    if "match" in op:
        match = op["match"]
        check(
            isinstance(match, str)
            and bool(match)
            and text.find(match) >= 0
            and text.find(match) == text.rfind(match),
            "Match must occur exactly once",
        )
        a = text.index(match)
        b = a + len(match)
    if paragraph:
        a = text.rfind("\n", 0, a) + 1
        end = text.find("\n", b - 1)
        b = len(text) if end < 0 else end + 1
        return [(utf16_len(text[:a]), utf16_len(text[:b]))]
    # Inline equations, attachments and paragraph separators stay untouched.
    offsets = [0]
    for c in text:
        offsets.append(offsets[-1] + (2 if ord(c) > 65535 else 1))
    result = [
        (offsets[a + m.start()], offsets[a + m.end()])
        for m in re.finditer(r"[^\ufffc\r\n]+", text[a:b])
    ]
    check(bool(result), "No plain characters selected")
    return result


def apply_runs(storage: Record, op: dict[str, Any], kind: int, derive: Any, default: int) -> None:
    key = 5 if kind == 2022 else 8
    raw = storage.body
    text = one(raw, 3).decode()
    original = runs(raw, key)
    selected = spans(text, op, kind == 2022)
    length = utf16_len(text)
    points = set(original)
    for start, end in selected:
        points.add(start)
        if end < length:
            points.add(end)
    props = properties(op, kind)
    new: dict[int, int] = {}
    for pos in sorted(points):
        parent = active(original, pos)
        value = parent
        if any(a <= pos < b for a, b in selected):
            check(bool(parent or default), "Cannot infer style parent")
            value = derive(kind, parent or default, props)
        if not new or value != next(reversed(new.values())) or pos in original:
            new[pos] = value
    encoded = b"".join(
        field(1, field(1, pos) + (field(2, link(uid)) if uid else b"")) for pos, uid in new.items()
    )
    update(
        storage,
        put(raw, key, encoded),
        tuple(dict.fromkeys(v for v in new.values() if v)),
        tuple(set(original.values()) - set(new.values())),
    )


def replace_text(store: Record, op: dict[str, Any]) -> None:
    """Replace a single literal without moving across a style or attachment boundary."""
    b = store.body
    text = one(b, 3).decode()
    old = op["match"]
    new = op["text"]
    check(
        isinstance(old, str)
        and isinstance(new, str)
        and 0 < len(new) <= 32000
        and bool(old)
        and not any(c in old + new for c in "\r\n\0\ufffc"),
        "Expected nonempty single-line literal strings",
    )
    i = text.find(old)
    check(i >= 0 and i == text.rfind(old), "Text match must be unique")
    start = utf16_len(text[:i])
    end = start + utf16_len(old)
    delta = utf16_len(new) - utf16_len(old)
    check(
        all(k in (2, 3, 5, 6, 7, 8, 9, 10, 14, 24, 28) for k, _, _ in fields(b)),
        "Annotated text cannot be replaced safely",
    )
    for key in (5, 6, 7, 8, 9, 14, 24, 28):
        table = one(b, key, b"")
        if not table:
            continue
        shifted = []
        for k, w, run in fields(table):
            check(k == 1 and w == 2, "Unsupported run table")
            pos = integer(run)
            check(not start < pos < end, "Match crosses a style boundary")
            shifted.append(field(1, replace(run, 1, pos + delta) if pos >= end else run))
        b = replace(b, key, b"".join(shifted))
    store.update(replace(b, 3, text.replace(old, new, 1).encode()))


def resolved(records: dict[int, Record], uid: int, block: int) -> dict[int, bytes]:
    result: dict[int, bytes] = {}
    seen: set[int] = set()
    while uid in records and uid not in seen:
        seen.add(uid)
        rec = records[uid]
        body = one(rec.body, 1) if rec.kind == 2025 else rec.body
        for k, _, raw in fields(one(body, block, b"")):
            result.setdefault(k, raw)
        parent = one(one(body, 1), 3, b"")
        uid = integer(parent) if parent else 0
    return result


def _float(val: bytes) -> float:
    return round(real(vint(13) + val, 1), 4)


def style_summary(records: dict[int, Record], shape_style: int, store: Record) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    shape = resolved(records, shape_style, 11)
    if 1 in shape:
        fill = one(shape[1], 1, b"")
        summary["fill"] = hex_color(fill) if fill else ("complex" if shape[1] else "none")
    if 3 in shape:
        summary["opacity"] = _float(shape[3])
    if 2 in shape:
        stroke = shape[2]
        pattern = one(stroke, 6, b"")
        if pattern and integer(pattern) == 2:
            summary["stroke"] = "none"
        elif one(stroke, 1, b""):
            summary["stroke"] = hex_color(one(stroke, 1))
            if one(stroke, 2, b""):
                summary["stroke_width"] = real(stroke, 2)
    paragraphs = runs(store.body, 5)
    character = runs(store.body, 8)
    pp = []
    for pos, uid in paragraphs.items():
        p = resolved(records, uid, 12)
        row: dict[str, Any] = {"start": pos}
        if 1 in p:
            row["alignment"] = {v: k for k, v in ALIGN.items()}.get(read_int(p[1], 0)[0], "unknown")
        for name, k in (
            ("space_before", 21),
            ("space_after", 20),
            ("left_indent", 11),
            ("right_indent", 19),
            ("first_line_indent", 7),
        ):
            if k in p:
                row[name] = _float(p[k])
        if 13 in p and not p[13]:
            row["spacing_amount"] = 1.0
            row["spacing_mode"] = 0
        if 13 in p and one(p[13], 2, b""):
            row["spacing_amount"] = real(p[13], 2)
            row["spacing_mode"] = integer(p[13]) if one(p[13], 1, b"") else 0
        pp.append(row)
    fonts = []
    for pos in sorted(set(character) | set(paragraphs)):
        c = resolved(records, active(paragraphs, pos), 11)
        c.update(resolved(records, active(character, pos), 11))
        row = {"start": pos}
        if 5 in c:
            row["font_name"] = c[5].decode()
        if 7 in c:
            row["color"] = hex_color(c[7])
        for name, k in (("bold", 1), ("italic", 2), ("underline", 11), ("strike", 12)):
            if k in c:
                row[name] = bool(read_int(c[k], 0)[0])
        for name, k in (("font_size", 3), ("tracking", 27), ("baseline", 14)):
            if k in c:
                row[name] = _float(c[k])
        fonts.append(row)
    return dict(appearance=summary, fonts=fonts, paragraphs=pp)
