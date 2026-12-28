"""Read native equations and prepare verified Keynote archives."""

import hashlib
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from .equation_renderer import render
from .inline_equations import Insertion, attach, inherited_text
from .iwa import (
    LIMIT,
    Record,
    check,
    encode,
    field,
    integer,
    one,
    real,
    records,
    replace,
    values,
    vint,
)

META = "Index/Metadata.iwa"
DOC = "Index/Document.iwa"
STYLES = "Index/DocumentStylesheet.iwa"


def single(items: list[Record], kind: int) -> Record:
    matches = [rec for rec in items if rec.kind == kind]
    check(len(matches) == 1, f"Expected one Keynote record of type {kind}")
    return matches[0]


def part(z: ZipFile, name: str) -> list[Record]:
    check(
        name in z.namelist() and z.getinfo(name).file_size <= LIMIT,
        f"Missing or oversized {name}. Use an unencrypted, single-file .key presentation.",
    )
    return records(z.read(name))


def slides(z: ZipFile) -> list[int]:
    doc = part(z, DOC)
    nodes = {rec.uid: integer(one(rec.body, 2)) for rec in doc if rec.kind == 4}
    tree = one(single(doc, 2).body, 3)
    ids = [nodes.get(integer(ref), 0) for ref in values(tree, 2)]
    check(bool(ids) and all(ids) and len(set(ids)) == len(ids), "Unsupported slide tree")
    return ids


def slide_name(uid: int) -> str:
    return f"Index/Slide-{uid}.iwa"


def slide_part(z: ZipFile, uid: int) -> tuple[str, list[Record]]:
    # A newly saved slide can use the unsuffixed component name. Check the
    # actual slide record before accepting either filename for a read or write.
    for name in (slide_name(uid), "Index/Slide.iwa"):
        if name in z.namelist():
            parts = part(z, name)
            if single(parts, 5).uid == uid:
                return name, parts
    raise ValueError(f"Missing or mismatched slide component for ID {uid}")


def pair(x: float, y: float) -> bytes:
    return field(1, float(x)) + field(2, float(y))


def style_data(body: bytes) -> tuple[str, float, list[float]]:
    style = one(body, 101)
    color = one(style, 7)
    check(integer(color) == 1, "Unsupported equation color space")
    return one(style, 5).decode(), real(style, 3), [real(color, k) for k in range(3, 7)]


def describe(rec: Record, number: int, slide: Record, types: dict[int, int]) -> dict[str, Any]:
    body = rec.body
    source = one(body, 103).decode()
    drawable = one(body, 1)
    geometry = one(drawable, 1)
    origin = one(geometry, 1)
    size = one(geometry, 2)
    owner = integer(one(drawable, 2))
    floating = owner == slide.uid and any(integer(v) == rec.uid for v in values(slide.body, 7))
    placement = "floating" if floating else ("inline" if types.get(owner) == 2001 else "nested")
    font, points, rgba = style_data(body)
    return dict(
        slide_number=number,
        object_id=rec.uid,
        source=source,
        placement=placement,
        font=font,
        font_size=points,
        rgba=rgba,
        width=real(size, 1),
        height=real(size, 2),
        x=real(origin, 1) if floating else None,
        y=real(origin, 2) if floating else None,
    )


def inventory(z: ZipFile, number: int = 0, uid: int = 0) -> list[dict[str, Any]]:
    ids = slides(z)
    check(0 <= number <= len(ids), "Invalid slide number")
    result = []
    for index, sid in enumerate(ids, 1):
        if number and index != number:
            continue
        _, parts = slide_part(z, sid)
        slide = single(parts, 5)
        types = {rec.uid: rec.kind for rec in parts}
        for rec in parts:
            if rec.kind == 3005 and (not uid or rec.uid == uid) and one(rec.body, 103, b""):
                result.append(describe(rec, index, slide, types))
    if uid:
        check(len(result) == 1, "Expected one native equation with this object_id on the slide")
    return result


def validate_metadata(records: list[Record]) -> None:
    """A data map is a strong object reference, not an ID counter."""
    meta = single(records, 11006)
    maps = [r.uid for r in records if r.kind == 11015]
    if maps or one(one(meta.header, 2), 5, b""):
        target = integer(one(meta.body, 10))
        check(
            maps == [target] and one(one(meta.header, 2), 5) == vint(target),
            "Invalid data metadata map. Re-save a known good file in Keynote before editing.",
        )
    hashes = [one(a, 2) for a in values(meta.body, 4) if one(a, 2, b"")]
    check(len(set(hashes)) == len(hashes), "Duplicate resource digest. Refusing to write.")


def digest(pdf: bytes) -> bytes:
    return hashlib.sha1(pdf, usedforsecurity=False).digest()


def edit(
    z: ZipFile, parts: list[Record], meta: Record, number: int, uid: int, expected: str, source: str
) -> tuple[str, bytes]:
    info = inventory(z, number, uid)[0]
    check(info["source"] == expected, "Equation has changed. Read its current source first.")
    check(info["placement"] in ("floating", "inline"), "Unsupported grouped equation")
    rec = next(r for r in parts if r.uid == uid)
    b = rec.body
    check(one(b, 100, one(b, 103)) == one(b, 103), "Inconsistent equation source fields")
    resource = integer(one(b, 11))
    m = meta.body
    owners = [
        integer(link)
        for comp in values(m, 3)
        for ref in values(comp, 7)
        if integer(ref) == resource
        for link in values(ref, 2)
    ]
    check(owners.count(uid) == 1, "Missing or ambiguous PDF owner")
    if len(owners) > 1:
        # Only split resources that can be traced to real slides.
        slides_in_doc = set(slides(z))
        for comp in values(m, 3):
            if any(integer(e) == resource for e in values(comp, 7)):
                check(integer(comp) in slides_in_doc, "Shared PDF has an unknown owner")
                objects = slide_part(z, integer(comp))[1]
                actual = {
                    r.uid
                    for r in objects
                    if r.kind == 3005
                    and one(r.body, 11, b"") == field(1, resource)
                    and one(r.body, 103, b"")
                }
                declared = {
                    integer(v)
                    for e in values(comp, 7)
                    if integer(e) == resource
                    for v in values(e, 2)
                }
                check(declared == actual and bool(actual), "Shared PDF owner mismatch")
    entries = [entry for entry in values(m, 4) if integer(entry) == resource]
    check(len(entries) == 1, "Missing or ambiguous equation resource")
    entry = entries[0]
    name = "Data/" + one(entry, 4).decode()
    check(
        name.endswith(".pdf")
        and name in z.namelist()
        and z.getinfo(name).file_size <= LIMIT
        and digest(z.read(name)) == one(entry, 2),
        "Equation PDF checksum mismatch",
    )
    drawable = one(b, 1)
    geom = one(drawable, 1)
    check(real(geom, 4) == 0 and integer(drawable, 5) == 0, "Rotated or locked equation")
    pdf, w, h, depth = render(source, *style_data(b))
    size = pair(w, h)
    drawable = replace(drawable, 1, replace(geom, 2, size))
    b = replace(replace(b, 1, drawable), 4, size)
    if info["placement"] == "floating" or one(b, 9, b"") == one(rec.body, 4):
        b = replace(b, 9, size)
    if one(b, 100, b""):
        b = replace(b, 100, source.encode())
    if one(b, 102, b""):
        b = replace(b, 102, depth)
    else:
        b += field(102, depth)
    b = replace(b, 103, source.encode())
    updated = replace(replace(entry, 2, digest(pdf)), 18, len(pdf))
    if len(owners) > 1:
        from .layout_styles import repeated

        new_id = max(integer(v) for v in values(m, 4)) + 1
        new_name = f"equation-{new_id}.pdf"
        name = "Data/" + new_name
        check(name not in z.namelist(), "Equation resource collision")
        old = next(c for c in values(m, 3) if integer(c) == single(parts, 5).uid)
        entries = [e for e in values(old, 7) if integer(e) != resource]
        shared = next(e for e in values(old, 7) if integer(e) == resource)
        links = [v for v in values(shared, 2) if integer(v) != uid]
        if links:
            entries.append(repeated(shared, 2, links))
        entries.append(field(1, new_id) + field(2, field(1, uid) + field(2, 1)))
        m = replace(m, 3, repeated(old, 7, entries), old)
        updated = replace(replace(updated, 1, new_id), 4, new_name.encode())
        meta.update(m + field(4, updated))
        info_header = one(rec.header, 2)
        check(one(info_header, 6) == vint(resource), "Complex shared PDF resource")
        rec.update(replace(b, 11, field(1, new_id)), replace(info_header, 6, vint(new_id)))
    else:
        rec.update(b)
        meta.update(replace(m, 4, updated, entry))
    return name, pdf


def uid_entry(uid: int) -> bytes:
    token = uuid.uuid4().int
    return field(11, field(1, uid) + field(2, field(1, token >> 64) + field(2, token % 2**64)))


def new_record(uid: int, kind: int, body: bytes, extra: bytes = b"") -> Record:
    version = bytes((10, 1, 0)) if kind == 3097 else bytes((1, 0, 5))
    info = field(1, kind) + field(2, version) + field(3, len(body)) + extra
    return Record(field(1, uid) + field(2, info), [body])


def new_equation(
    uid: int,
    parent: int,
    style: int,
    asset: int,
    source: str,
    x: float,
    y: float,
    size: bytes,
    depth: float,
    points: float,
    inline_style: bytes = b"",
) -> Record:
    # TSD.ImageArchive carrying the TSWP equation extensions.
    geometry = field(1, pair(x, y)) + field(2, size) + field(3, 3) + field(4, 0.0)
    wrap = field(1, 4) + field(2, 2) + field(3, 1) + field(4, 0.0) + field(5, 0.5) + field(6, 0)
    if inline_style:
        wrap = (
            field(1, 0) + field(2, 2) + field(3, 0) + field(4, 12.0) + field(5, 0.5) + field(6, 0)
        )
    drawable = (
        field(1, geometry)
        + field(2, field(1, parent))
        + field(3, wrap)
        + field(5, 0)
        + field(7, 1)
        + field(10, field(1, uid + 2))
        + field(11, field(1, uid + 1))
        + field(12, 0)
        + field(13, 0)
    )
    color = (
        field(1, 1)
        + field(3, 0.0)
        + field(4, 0.0)
        + field(5, 0.0)
        + field(6, 1.0)
        + field(12, 1)
        + field(13, 1.0)
    )
    text = (
        field(3, float(points))
        + field(5, b"HelveticaNeue")
        + field(7, color)
        + field(46, field(1, color))
    )
    body = (
        field(1, drawable)
        + field(3, field(1, style))
        + field(4, size)
        + field(7, 0)
        + field(9, size)
        + field(11, field(1, asset))
        + field(18, 0)
        + (field(100, source.encode()) if inline_style else b"")
        + field(101, inline_style or text)
        + field(102, depth)
        + field(103, source.encode())
    )
    flags = b""
    for path, mode in [
        ([102], 0),
        ([101, 46], 3),
        ([101], 3),
        *([([100], 0)] if inline_style else []),
        ([103], 0),
        ([1, 12], 0),
        ([1, 13], 0),
    ]:
        flags += field(
            4, field(1, field(1, bytes(path))) + (field(2, mode) if mode else b"") + field(3, 1)
        )
    refs = field(5, vint(uid + 1) + vint(uid + 2) + vint(style)) + field(6, vint(asset))
    return new_record(uid, 3005, body, flags + refs)


def add(
    z: ZipFile,
    parts: list[Record],
    meta: Record,
    source: str,
    x: float,
    y: float,
    points: float,
    insertion: Insertion | None = None,
) -> tuple[int, str, bytes]:
    slide = single(parts, 5)
    m = meta.body
    stylesheet = part(z, STYLES)
    styles = [
        r
        for r in stylesheet
        if r.kind == 3016 and one(one(r.body, 1), 2, b"") == b"equation-0-imageStyle"
    ]
    check(len(styles) == 1, "This theme has no native equation style")
    style = styles[0].uid
    sheets = [integer(v) for v in values(m, 3) if one(v, 2, b"") == b"DocumentStylesheet"]
    comps = [v for v in values(m, 3) if integer(v) == slide.uid]
    check(len(comps) == len(sheets) == 1, "Unsupported slide metadata")
    comp = comps[0]
    uid = (
        max(
            integer(m),
            integer(one(m, 10)),
            max(integer(v) for c in values(m, 3) for v in values(c, 11)),
        )
        + 1
    )
    asset = max(integer(v) for v in values(m, 4)) + 1
    filename = f"equation-{asset}.pdf"
    name = "Data/" + filename
    check(name not in z.namelist(), "Resource name collision")
    parent = slide.uid
    font, rgba = "HelveticaNeue", [0.0, 0.0, 0.0, 1.0]
    inline_style = b""
    allocated = 3
    if insertion:
        parent = insertion.storage_id
        storage = next(r for r in parts if r.uid == parent)
        _, offset, _ = insertion.locate(one(storage.body, 3).decode())
        inline_style = inherited_text(storage.body, offset, stylesheet)
        font, points, rgba = style_data(field(101, inline_style))
        x = y = 0
        allocated = 4
    pdf, w, h, depth = render(source, font, points, rgba)
    eq = new_equation(
        uid, parent, style, asset, source, x, y, pair(w, h), depth, points, inline_style
    )
    ref = field(1, uid)
    if insertion:
        attach(storage, insertion, uid + 3)
        body = field(1, ref) + field(2, 0) + field(3, 0.0) + field(4, 0) + field(5, 0.0)
        parts.append(new_record(uid + 3, 2003, body, field(5, vint(uid))))
    else:
        info = one(slide.header, 2)
        slide.update(
            slide.body + field(7, ref) + field(42, ref), replace(info, 5, one(info, 5) + vint(uid))
        )
    parts.extend([eq, new_record(uid + 1, 3097, b""), new_record(uid + 2, 3097, b"")])
    updated = comp + b"".join(uid_entry(i) for i in range(uid, uid + allocated))
    if not any(integer(v) == sheets[0] and one(v, 2, b"") == vint(style) for v in values(comp, 6)):
        updated += field(6, field(1, sheets[0]) + field(2, style))
    updated += field(7, field(1, asset) + field(2, ref + field(2, 1)))
    features = (
        [(b"TSWPEquations", (2, 0, 0), (2, 1, 0)), (b"TSWPInlineDrawables", (4, 1, 0), (4, 1, 0))]
        if insertion
        else [(b"TSWPFloatingEquations", (2, 0, 0), (3, 1, 0))]
    )
    for tag, minimum, current in features:
        if not any(one(v, 1, b"") == tag for v in values(comp, 13)):
            updated += field(
                13, field(1, tag) + field(2, bytes(minimum)) + field(3, bytes(current))
            )
    m = replace(m, 3, updated, comp)
    m = replace(m, 1, uid + allocated)
    asset_info = field(100, field(3, 0) + field(5, 0) + field(7, 0))
    entry = (
        field(1, asset)
        + field(2, digest(pdf))
        + field(3, b"equation.pdf")
        + field(4, filename.encode())
        + field(10, asset_info)
        + field(18, len(pdf))
    )
    meta.update(m + field(4, entry))
    return uid, name, pdf


def process(
    file_path: str,
    slide_number: int = 0,
    object_id: int = 0,
    *,
    output_path: str | None = None,
    source: str = "",
    expected_source: str = "",
    x: float = 0,
    y: float = 0,
    font_size: float = 36,
    insertion: Insertion | None = None,
) -> dict[str, Any]:
    path = Path(file_path).expanduser().resolve()
    check(path.suffix.lower() == ".key" and path.is_file(), "Supply a saved single-file .key path")
    try:
        with ZipFile(path) as z:
            check(len(z.namelist()) == len(set(z.namelist())), "Duplicate archive entries")
            if output_path is None:
                return dict(file_path=str(path), equations=inventory(z, slide_number, object_id))
            out = Path(output_path).expanduser().absolute()
            check(
                out.suffix.lower() == ".key" and not os.path.lexists(out),
                "output_path must be a new .key file. Existing files are never overwritten.",
            )
            ids = slides(z)
            check(1 <= slide_number <= len(ids), "Invalid slide number")
            name, parts = slide_part(z, ids[slide_number - 1])
            metadata = part(z, META)
            meta = single(metadata, 11006)
            if object_id:
                asset, pdf = edit(z, parts, meta, slide_number, object_id, expected_source, source)
            else:
                object_id, asset, pdf = add(z, parts, meta, source, x, y, font_size, insertion)
            validate_metadata(metadata)
            changes = {name: encode(parts), META: encode(metadata), asset: pdf}
            with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
                candidate = Path(tmp) / "edited.key"
                with ZipFile(candidate, "x", compression=ZIP_DEFLATED) as dest:
                    for entry in z.infolist():
                        if entry.filename in changes:
                            continue
                        with (
                            z.open(entry) as src,
                            dest.open(
                                entry.filename, "w", force_zip64=entry.file_size >= 2**31
                            ) as dst,
                        ):
                            while chunk := src.read(1024 * 1024):
                                dst.write(chunk)
                    for key, data in changes.items():
                        dest.writestr(key, data)
                with ZipFile(candidate) as saved:
                    equation = inventory(saved, slide_number, object_id)[0]
                    check(
                        equation["source"] == source and saved.read(asset) == pdf,
                        "Equation verification failed",
                    )
                os.link(candidate, out)
            return dict(
                output_path=str(out),
                equation=equation,
                note="Reopen the copy in Keynote to refresh thumbnails and check layout.",
            )
    except (BadZipFile, OSError) as exc:
        raise ValueError(f"Cannot process Keynote file: {exc}") from exc
