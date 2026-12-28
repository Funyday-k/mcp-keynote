"""Create or edit ordinary raster objects without touching equation previews."""

import re
import subprocess
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from .deck_archive import Deck, Op, omit, refs, without
from .equation_archive import STYLES, digest, new_record, pair, single, uid_entry
from .iwa import LIMIT, Record, check, field, integer, one, replace, values, vint
from .layout_geometry import Frame, frame, placed
from .layout_styles import link, num, put, repeated, update


def raster(path: str) -> tuple[str, bytes, int, int]:
    source = Path(path)
    check(
        source.is_absolute() and source.is_file() and source.stat().st_size <= LIMIT,
        "Supply a local PNG or JPEG up to 64 MiB",
    )
    with source.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    check(len(data) <= LIMIT, "Image too large")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    else:
        check(
            data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"),
            "Only PNG and JPEG images are supported",
        )
        ext = "jpg"
    # Query bytes in private staging so an external change cannot race metadata.
    with TemporaryDirectory(prefix="keynote-image-") as folder:
        p = Path(folder) / f"image.{ext}"
        p.write_bytes(data)
        try:
            result = subprocess.run(  # noqa: S603
                [
                    "/usr/bin/sips",
                    "-g",
                    "pixelWidth",
                    "-g",
                    "pixelHeight",
                    "-g",
                    "orientation",
                    str(p),
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Cannot inspect image with macOS ImageIO") from exc
    info = dict(re.findall(r"(pixelWidth|pixelHeight|orientation):\s*(\d+)", result.stdout))
    w, h = int(info.get("pixelWidth", 0)), int(info.get("pixelHeight", 0))
    check(
        w > 0 and h > 0 and w * h <= 100_000_000 and info.get("orientation", "1") == "1",
        "Invalid, rotated or oversized raster. Export it upright first.",
    )
    return ext, data, w, h


def describe_image(deck: Deck, r: Record) -> Op:
    asset = integer(one(r.body, 11))
    d = one(r.body, 1)
    return dict(
        id=r.uid,
        filename=one(deck.asset(asset), 4).decode(),
        locked=bool(integer(d, 5)),
        **asdict(frame(d, b"")),
    )


def dimensions(op: Op, f: Frame) -> Frame:
    x = num(op.get("x", f.x))
    y = num(op.get("y", f.y))
    width = num(op.get("width", f.width), 1)
    height = num(op.get("height", f.height), 1)
    if "width" in op and "height" not in op:
        height = num(width * f.height / f.width, 1)
    elif "height" in op and "width" not in op:
        width = num(height * f.width / f.height, 1)
    return Frame(x, y, width, height)


def detach(deck: Deck, sid: int, r: Record) -> None:
    ids = set(refs(r, 6))
    check(
        bool(ids) and ids == {integer(v) for k in (11, 12) for v in values(r.body, k)},
        "Unsupported image resources",
    )
    comp = deck.comps[sid]
    entries = []
    seen = set()
    for e in values(comp, 7):
        if integer(e) in ids:
            check(sum(integer(v) == r.uid for v in values(e, 2)) == 1, "Missing image ownership")
            e = without(e, 2, {r.uid})
            seen.add(integer(e))
            if not list(values(e, 2)):
                continue
        entries.append(e)
    check(seen == ids, "Image ownership mismatch")
    deck.comps[sid] = repeated(comp, 7, entries)
    deck.drop_assets(ids)


def edit_image(deck: Deck, op: Op) -> Op:
    sid = op["slide_id"]
    parts = deck.page(sid)
    sl = single(parts, 5)
    order = [integer(v) for v in values(sl.body, 7)]
    check(order == [integer(v) for v in values(sl.body, 42)], "Ambiguous layer order")
    action = op["op"]
    deck.touch(sid)
    deck.dirty.add(deck.names[sid])
    if action == "add_image":
        sheet = deck.read(STYLES)
        styles = [
            r.uid
            for r in sheet
            if r.kind == 3016 and one(one(r.body, 1), 2, b"") == b"image-0-imageStyle"
        ]
        check(len(styles) == 1, "Theme has no standard image style")
        uid = deck.alloc()
        left, right = deck.alloc(), deck.alloc()
        geom = field(1, pair(0, 0)) + field(2, pair(1, 1)) + field(3, 3) + field(4, 0.0)
        wrap = field(1, 4) + field(2, 2) + field(3, 1) + field(4, 0.0) + field(5, 0.5) + field(6, 0)
        drawable = (
            field(1, geom)
            + field(2, link(sid))
            + field(3, wrap)
            + field(5, 0)
            + field(7, 1)
            + field(10, link(right))
            + field(11, link(left))
            + field(12, 0)
            + field(13, 0)
        )
        body = field(1, drawable) + field(3, link(styles[0])) + field(7, 0) + field(18, 0)
        extra = b"".join(
            field(4, field(1, field(1, bytes((1, i)))) + field(3, 1)) for i in (12, 13)
        )
        r = new_record(
            uid, 3005, body, extra + field(5, vint(right) + vint(left) + vint(styles[0]))
        )
        parts.extend([r, new_record(left, 3097, b""), new_record(right, 3097, b"")])
        update(sl, sl.body + field(7, link(uid)) + field(42, link(uid)), (uid,))
        style = link(single(sheet, 401).uid) + field(2, styles[0])
        if style not in values(deck.comps[sid], 6):
            deck.comps[sid] += field(6, style)
        deck.comps[sid] += b"".join(uid_entry(i) for i in (uid, left, right))
    else:
        uid = op["id"]
        images = [r for r in parts if r.kind == 3005 and r.uid == uid and not one(r.body, 103, b"")]
        check(len(images) == 1 and uid in order, "Expected a top-level image, not an equation")
        r = images[0]
        drawable = one(r.body, 1)
        check(
            integer(one(drawable, 2)) == sid and not integer(drawable, 5), "Locked or nested image"
        )
        check(not one(r.body, 5, b""), "Masked images are unsupported")
        if action == "delete_image":
            ids = {uid} | {integer(v) for k in (10, 11) for v in values(drawable, k)}
            check(
                all(x.kind == 3097 for x in parts if x.uid in ids - {uid}),
                "Unsupported image attachments",
            )
            check(
                not any(set(refs(x)) & ids for x in parts if x.uid not in ids and x != sl),
                "Other objects use this image",
            )
            detach(deck, sid, r)
            parts[:] = [x for x in parts if x.uid not in ids]
            deck.comps[sid] = without(deck.comps[sid], 11, ids)
            update(sl, without(without(sl.body, 7, ids), 42, ids), remove=(uid,))
            return dict(op=action, id=uid)
        if action == "replace_image":
            detach(deck, sid, r)
        check(
            action != "edit_image" or bool(op.keys() & {"x", "y", "width", "height"}),
            "Supply frame fields",
        )
    body = r.body
    info = one(r.header, 2)
    f = frame(drawable, b"")
    if "image_path" in op:
        ext, data, w, h = raster(op["image_path"])
        if action == "add_image":
            f = Frame(0, 0, float(w), float(h))
        existing = [
            entry for entry in values(deck.meta.body, 4) if one(entry, 2, b"") == digest(data)
        ]
        if existing:
            check(len(existing) == 1, "Duplicate image resources")
            aid = integer(existing[0])
            data_path = "Data/" + one(existing[0], 4).decode()
            check(
                data_path in deck.data
                or (
                    data_path in deck.z.namelist()
                    and deck.z.getinfo(data_path).file_size == len(data)
                ),
                "Inconsistent image data",
            )
            check(
                (deck.data[data_path] if data_path in deck.data else deck.z.read(data_path))
                == data,
                "Inconsistent image digest",
            )
        else:
            aid = deck.next_asset
            deck.next_asset += 1
            name = f"image-{aid}.{ext}"
            check("Data/" + name not in deck.z.namelist(), "Image resource collision")
            deck.data["Data/" + name] = data
            attributes = field(1, pair(w, h)) + field(3, 0) + field(5, 0) + field(7, 0)
            entry = (
                link(aid)
                + field(2, digest(data))
                + field(3, f"image.{ext}".encode())
                + field(4, name.encode())
                + field(10, field(100, attributes))
                + field(18, len(data))
            )
            deck.meta.update(deck.meta.body + field(4, entry))
        owner = field(2, link(uid) + field(2, 1))
        comp = deck.comps[sid]
        owned = [entry for entry in values(comp, 7) if integer(entry) == aid]
        if owned:
            check(len(owned) == 1, "Ambiguous image owners")
            deck.comps[sid] = replace(comp, 7, owned[0] + owner, owned[0])
        else:
            deck.comps[sid] += field(7, link(aid) + owner)
        info = put(info, 6, vint(aid))
        body = put(put(omit(body, 12, 19), 9, pair(w, h)), 11, link(aid))
    f = dimensions(op, f)
    if "height" in op or "width" in op:
        body = omit(body, 19)
    r.update(put(replace(body, 1, placed(drawable, f)), 4, pair(f.width, f.height)), info)
    return dict(op=action, **describe_image(deck, r))
