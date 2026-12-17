"""Batch editing for native slide objects. Preserve unknown records and shared styles."""

import re
from dataclasses import asdict
from typing import Any
from zipfile import ZipFile

from .equation_archive import (
    DOC,
    META,
    STYLES,
    new_record,
    pair,
    part,
    single,
    slide_part,
    slides,
    uid_entry,
)
from .inline_equations import utf16_len
from .iwa import Record, check, encode, field, integer, one, real, replace, values, vint
from .layout_geometry import Frame, arrange, frame, make_shape, placed
from .layout_styles import (
    FONT,
    PARA,
    SHAPE,
    apply_runs,
    link,
    num,
    properties,
    repeated,
    replace_text,
    style_body,
    style_summary,
    update,
)

Op = dict[str, Any]
BOUNDS = {"x", "y", "width", "height"}
OPTIONS = {
    "replace_text": {"id", "match", "text"},
    "font": FONT | {"match", "id"},
    "paragraph": PARA | {"match", "id"},
    "appearance": SHAPE | {"id"},
    "create": BOUNDS | SHAPE | {"shape", "text", "alias"},
    "frame": BOUNDS | {"id"},
    "layer": {"id", "position", "relative_to"},
    "align": {"ids", "axis", "to"},
    "distribute": {"ids", "axis", "gap"},
}


class Layout:
    def __init__(self, z: ZipFile, number: int):
        order = slides(z)
        check(1 <= number <= len(order), "Invalid slide number")
        size = one(single(part(z, DOC), 2).body, 4)
        self.width, self.height = real(size, 1), real(size, 2)
        self.name, self.parts = slide_part(z, order[number - 1])
        self.slide = single(self.parts, 5)
        self.styles = part(z, STYLES)
        self.sheet = single(self.styles, 401)
        self.metadata = part(z, META)
        self.meta = single(self.metadata, 11006)
        self.records = {r.uid: r for r in self.parts + self.styles}
        self.ids = [integer(v) for v in values(self.slide.body, 7)]
        check(len(self.ids) == len(set(self.ids)), "Duplicate object references")
        self.original = self.ids.copy()
        self.aliases: dict[str, int] = {}
        self.style_cache: dict[tuple[int, int, bytes], int] = {}
        self.added: dict[int, list[int]] = {self.slide.uid: [], self.sheet.uid: []}
        self.next_id = (
            max(
                integer(self.meta.body),
                integer(one(self.meta.body, 10)),
                max(integer(v) for comp in values(self.meta.body, 3) for v in values(comp, 11)),
            )
            + 1
        )
        self.next_id = max(self.next_id, max(self.records) + 1)
        self.style_names = {}
        for r in self.styles:
            if r.kind not in (2021, 2022, 2023, 2025):
                continue
            base = one(r.body, 1)
            if r.kind == 2025:
                base = one(base, 1)
            name = one(base, 2, b"")
            if name:
                self.style_names[name] = r.uid

    def alloc(self, component: int, n: int = 1) -> int:
        uid = self.next_id
        self.added[component].extend(range(uid, uid + n))
        self.next_id += n
        return uid

    def derive(self, kind: int, parent: int, props: bytes) -> int:
        key = kind, parent, props
        if key in self.style_cache:
            return self.style_cache[key]
        check(
            parent in self.records and self.records[parent].kind == kind, "Unsupported base style"
        )
        uid = self.alloc(self.sheet.uid)
        body = style_body(kind, parent, self.sheet.uid, props)
        flags = b""
        if kind == 2021 and one(props, 46, b""):
            flags = field(4, field(1, field(1, bytes((11, 46)))) + field(2, 3) + field(3, 1))
        record = new_record(uid, kind, body, flags + field(5, vint(parent)))
        self.styles.append(record)
        self.records[uid] = record
        self.style_cache[key] = uid
        return uid

    def resolve(self, target: Any) -> int:
        uid = self.aliases.get(target) if isinstance(target, str) else target
        if type(uid) is not int or uid not in self.ids:
            raise ValueError(f"Unknown slide object {target}")
        return uid

    def parts_for(self, uid: int) -> tuple[Record, bytes, bytes]:
        r = self.records.get(uid)
        if r is None or r.kind not in (2011, 7, 3005):
            raise ValueError(f"Unsupported or grouped object {uid}")
        body = one(r.body, 1) if r.kind == 7 else r.body
        shape = one(body, 1) if r.kind != 3005 else b""
        return r, shape, one(shape or body, 1)

    def storage(self, r: Record) -> Record:
        check(r.kind in (2011, 7), "Expected a text shape")
        b = one(r.body, 1) if r.kind == 7 else r.body
        uid = integer(one(b, 2))
        check(uid in self.records and self.records[uid].kind == 2001, "No simple text storage")
        return self.records[uid]

    def writable(self, uid: int, *, text_only: bool = False) -> tuple[Record, bytes, bytes]:
        r, shape, drawable = self.parts_for(uid)
        check(
            integer(drawable, 5) == 0 and integer(one(drawable, 2)) == self.slide.uid,
            "Locked or detached object",
        )
        check(
            r.kind != 7 or (text_only and bool(one(self.storage(r).body, 3, b""))),
            "Only existing placeholder text can be edited",
        )
        return r, shape, drawable

    def create(self, op: Op) -> None:
        alias = op.get("alias")
        check(
            isinstance(alias, str)
            and bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,63}", alias))
            and alias not in self.aliases,
            "Provide a unique alias",
        )
        kind = op.get("shape", "rectangle")
        text = op.get("text", "")
        check(
            isinstance(text, str)
            and len(text) <= 32000
            and not any(c in text for c in "\r\0\ufffc"),
            "Invalid text",
        )
        check(BOUNDS <= op.keys(), "Creation requires x, y, width and height")
        f = Frame(num(op["x"]), num(op["y"]), num(op["width"], 1), num(op["height"], 1))
        uid = self.alloc(self.slide.uid, 4)

        def named(name: bytes) -> int:
            check(name in self.style_names, "Missing theme style " + name.decode())
            return self.style_names[name]

        check("stroke_width" not in op or "stroke" in op, "Specify stroke color with stroke_width")
        base = named(b"shape-0-shapestyle")
        props = properties({"fill": "none", "stroke": "none", **op}, 2025)
        style = self.derive(2025, base, props)
        paragraph = named(b"text-8-paragraphstyle-Body")
        listing = named(b"text-0-liststyle-None")
        text_id = uid + 3
        offsets = [0] + [
            utf16_len(text[: m.end()]) for m in re.finditer("\n", text) if m.end() < len(text)
        ]
        data = field(2, link(self.sheet.uid)) + (field(3, text.encode()) if text else b"")
        for k in (5, 6, 7, 14, 24, 28):
            if k == 5:
                spec = field(2, link(paragraph))
            elif k == 7:
                spec = field(2, link(listing))
            elif k == 28:
                spec = b""
            else:
                spec = field(2, 0) + field(3, 0)
            data += field(k, b"".join(field(1, field(1, i) + spec) for i in offsets))
        data += field(10, 1)
        refs = field(5, vint(uid + 1) + vint(uid + 2) + vint(style) + vint(text_id))
        flags = b"".join(
            field(4, field(1, field(1, bytes(p))) + field(3, 1))
            for p in [[6], [1, 1, 12], [1, 1, 13]]
        )
        for rec in (
            new_record(
                uid, 2011, make_shape(uid, self.slide.uid, style, f, kind, text_id), flags + refs
            ),
            new_record(uid + 1, 3097, b""),
            new_record(uid + 2, 3097, b""),
            new_record(text_id, 2001, data, field(5, vint(paragraph) + vint(listing))),
        ):
            self.parts.append(rec)
            self.records[rec.uid] = rec
        self.ids.append(uid)
        self.aliases[str(alias)] = uid

    def set_frame(self, uid: int, f: Frame) -> None:
        r, shape, drawable = self.writable(uid)
        new = placed(drawable, f)
        if shape:
            # Keynote 16 paints a fixed-size Bezier using its natural size
            # even when the drawable's nominal width and height have changed.
            source = one(shape, 3, b"")
            bezier = one(source, 5, b"")
            size = one(bezier, 2, b"")
            current = frame(drawable, shape)
            if size:
                height = real(size, 2) if f.auto else f.height
                source = replace(source, 5, replace(bezier, 2, pair(f.width, height)))
                shape = replace(shape, 3, source)
            elif (f.width, f.height) != (current.width, current.height):
                raise ValueError("Cannot resize this shape path safely")
        r.update(replace(r.body, 1, replace(shape, 1, new) if shape else new))

    def apply(self, op: Op) -> None:
        check(isinstance(op, dict), "Each operation must be an object")
        action = op.get("op", "")
        check(isinstance(action, str) and action in OPTIONS, "Unknown layout operation")
        check(not (op.keys() - OPTIONS[action] - {"op"}), f"Unknown fields for {action}")
        if action == "create":
            self.create(op)
            return
        if action in ("align", "distribute"):
            check(
                isinstance(op.get("ids"), list) and 2 <= len(op["ids"]) <= 100,
                "Supply a list of object IDs",
            )
            ids = [self.resolve(t) for t in op["ids"]]
            check(len(set(ids)) == len(ids), "Repeated object ID")
            frames = {}
            for uid in ids:
                _, shape, drawable = self.writable(uid)
                frames[uid] = frame(drawable, shape)
            arrange(list(frames.values()), op)
            for uid, f in frames.items():
                self.set_frame(uid, f)
            return
        uid = self.resolve(op.get("id"))
        r, shape, drawable = self.writable(
            uid, text_only=action in ("font", "paragraph", "replace_text")
        )
        if action == "layer":
            pos = op.get("position")
            check(pos in ("front", "back", "above", "below"), "Invalid layer position")
            order = self.ids.copy()
            order.remove(uid)
            if pos in ("above", "below"):
                ref = self.resolve(op.get("relative_to"))
                check(uid != ref, "Cannot order an object relative to itself")
                index = order.index(ref) + int(pos == "above")
            else:
                check("relative_to" not in op, "Only relative moves accept a reference")
                index = len(order) if pos == "front" else 0
            order.insert(index, uid)
            self.ids = order
        elif action == "frame":
            f = frame(drawable, shape)
            check(bool(op.keys() & BOUNDS), "Missing geometry")
            check(not (f.auto and "height" in op), "Text height is automatic")
            check(
                not (r.kind == 3005 and ("height" in op or "width" in op)),
                "Image and equation resizing is unsupported",
            )
            for key in op.keys() & BOUNDS:
                setattr(f, key, num(op[key], 1 if key in ("width", "height") else -100000))
            self.set_frame(uid, f)
        elif action == "replace_text":
            replace_text(self.storage(r), op)
        elif action == "appearance":
            check(r.kind == 2011, "Shape appearance requires a native shape")
            base = integer(one(shape, 2))
            derived = self.derive(2025, base, properties(op, 2025))
            update(r, replace(r.body, 1, replace(shape, 2, link(derived))), (derived,), (base,))
        else:
            kind = 2021 if action == "font" else 2022
            default = self.style_names.get(b"character-style-null", 0) if kind == 2021 else 0
            apply_runs(self.storage(r), op, kind, self.derive, default)

    def changes(self) -> dict[str, bytes]:
        slide = self.slide
        if self.ids != self.original:
            body = slide.body
            for k in (7, 42):
                order = [integer(v) for v in values(body, k)]
                check(order == self.original, "Inconsistent or unsupported layer order")
                body = repeated(body, k, [link(i) for i in self.ids])
            update(slide, body, tuple(self.aliases.values()))
        result = {self.name: encode(self.parts)}
        if not any(self.added.values()):
            return result
        style_ids = self.added[self.sheet.uid]
        if style_ids:
            update(
                self.sheet,
                self.sheet.body + b"".join(field(1, link(i)) for i in style_ids),
                tuple(style_ids),
            )
            result[STYLES] = encode(self.styles)
        meta = self.meta.body
        for cid, ids in self.added.items():
            matches = [v for v in values(meta, 3) if integer(v) == cid]
            check(len(matches) == 1, "Missing or ambiguous component")
            old = matches[0]
            new = old + b"".join(uid_entry(i) for i in ids)
            if cid == slide.uid:
                links = set(values(old, 6))
                extra = set(style_ids)
                if self.aliases:
                    extra.update(
                        self.style_names[k]
                        for k in (b"text-8-paragraphstyle-Body", b"text-0-liststyle-None")
                    )
                for i in sorted(extra):
                    ref = link(self.sheet.uid) + field(2, i)
                    if ref not in links:
                        new += field(6, ref)
            meta = replace(meta, 3, new, old)
        self.meta.update(
            replace(replace(meta, 1, self.next_id), 10, replace(one(meta, 10), 1, self.next_id))
        )
        result[META] = encode(self.metadata)
        return result

    def describe(self) -> Op:
        items = []
        warnings = []
        frames: dict[int, Frame] = {}
        for index, uid in enumerate(self.ids):
            item: Op = dict(id=uid, layer=index + 1)
            items.append(item)
            try:
                r, shape, d = self.parts_for(uid)
                f = frame(d, shape)
                item.update(asdict(f), locked=bool(integer(d, 5)))
                if shape:
                    store = self.storage(r)
                    item.update(
                        kind="placeholder" if r.kind == 7 else "shape",
                        text=one(store.body, 3, b"").decode(),
                        style_id=integer(one(shape, 2)),
                        **style_summary(self.records, integer(one(shape, 2)), store),
                    )
                else:
                    item["kind"] = "equation" if one(r.body, 103, b"") else "image"
                if not item.get("text") and (r.kind == 7 or (r.kind == 2011 and f.auto)):
                    continue
                if f.auto:
                    warnings.append(dict(id=uid, issue="estimated_auto_height"))
                if real(one(d, 1), 4) != 0:
                    warnings.append(dict(id=uid, issue="rotated_bounds_unchecked"))
                    continue
                if (
                    f.x < -0.1
                    or f.y < -0.1
                    or f.edge("right") > self.width + 0.1
                    or f.edge("bottom") > self.height + 0.1
                ):
                    warnings.append(dict(id=uid, issue="outside_slide"))
                for other, q in frames.items():
                    if (
                        min(f.edge("right"), q.edge("right")) > max(f.x, q.x) + 0.1
                        and min(f.edge("bottom"), q.edge("bottom")) > max(f.y, q.y) + 0.1
                    ):
                        warnings.append(dict(ids=[other, uid], issue="intersecting_frames"))
                frames[uid] = f
            except ValueError:
                item["kind"] = "unsupported"
        return dict(width=self.width, height=self.height, items=items, warnings=warnings)
