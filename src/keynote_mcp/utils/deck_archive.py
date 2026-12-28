"""Native Keynote component graph. All changes stay in memory until validated."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any
from zipfile import ZipFile

from .equation_archive import (
    DOC,
    META,
    new_record,
    part,
    single,
    slide_name,
    slide_part,
    slides,
    uid_entry,
    validate_metadata,
)
from .iwa import (
    Record,
    check,
    encode,
    field,
    fields,
    integer,
    one,
    read_int,
    real,
    replace,
    values,
    vint,
)
from .layout_styles import link, put, repeated, update

VIEW = "Index/ViewState.iwa"
CALC = "Index/CalculationEngine.iwa"
Op = dict[str, Any]


def refs(record: Record, key: int = 5) -> list[int]:
    raw = one(one(record.header, 2), key, b"")
    result = []
    pos = 0
    while pos < len(raw):
        uid, pos = read_int(raw, pos)
        result.append(uid)
    return result


def unique(items: Iterator[bytes]) -> bytes:
    result = list(items)
    check(len(result) == 1, "Missing or ambiguous archive reference")
    return result[0]


def without(buf: bytes, key: int, removed: set[int]) -> bytes:
    return repeated(buf, key, [v for v in values(buf, key) if integer(v) not in removed])


def omit(buf: bytes, *keys: int) -> bytes:
    for k in keys:
        buf = repeated(buf, k, [])
    return buf


def uuid_pair() -> bytes:
    u = uuid.uuid4().int
    return field(1, u >> 64) + field(2, u % 2**64)


def remap(buf: bytes, mapping: dict[bytes, bytes], *, text: bool = False, depth: int = 0) -> bytes:
    """Replace complete nested TSP.Reference messages, never scalar IDs or text."""
    check(depth < 32, "Nested slide record too deep")
    try:
        items = list(fields(buf))
    except ValueError:
        return buf
    out = bytearray()
    for k, wire, raw in items:
        if wire == 2:
            if not (text and k == 3) and b"\x08" in raw:
                if raw in mapping:
                    raw = mapping[raw]
                elif len(raw) > 3:
                    raw = remap(raw, mapping, depth=depth + 1)
            out.extend(field(k, raw))
        else:
            out.extend(vint(k << 3 | wire) + raw)
    return bytes(out)


class Deck:
    def __init__(self, z: ZipFile):
        self.z = z
        self.parts: dict[str, list[Record]] = {}
        self.dirty: set[str] = set()
        self.data: dict[str, bytes] = {}
        self.removed: set[str] = set()
        self.doc = self.read(DOC)
        self.meta = single(self.read(META), 11006)
        self.show = single(self.doc, 2)
        self.order = slides(z)
        self.nodes = {
            integer(one(r.body, 2)): r
            for r in self.doc
            if r.kind == 4 and integer(one(r.body, 2)) in self.order
        }
        check(len(self.nodes) == len(self.order), "Ambiguous slide nodes")
        self.names: dict[int, str] = {}
        self.comps = {integer(c): c for c in values(self.meta.body, 3)}
        check(len(self.comps) == len(list(values(self.meta.body, 3))), "Duplicate components")
        self.document = single(self.doc, 1).uid
        self.next_id = (
            max(
                integer(self.meta.body),
                integer(one(self.meta.body, 10)),
                max(self.comps),
                max((integer(e) for c in self.comps.values() for e in values(c, 11)), default=0),
            )
            + 1
        )
        self.next_asset = max((integer(e) for e in values(self.meta.body, 4)), default=0) + 1
        self.affected: set[int] = set()
        self.original_map = one(self.meta.body, 10)

    def read(self, name: str) -> list[Record]:
        if name not in self.parts:
            self.parts[name] = part(self.z, name)
        return self.parts[name]

    def page(self, sid: int) -> list[Record]:
        check(sid in self.order, "Unknown slide_id")
        if sid not in self.names:
            name, records = slide_part(self.z, sid)
            self.names[sid] = name
            self.parts[name] = records
        return self.parts[self.names[sid]]

    def touch(self, sid: int) -> None:
        self.affected.add(sid)
        node = self.nodes[sid]
        node.update(put(node.body, 14, 1))
        self.dirty.add(DOC)

    def alloc(self) -> int:
        uid = self.next_id
        self.next_id += 1
        return uid

    def asset(self, uid: int) -> bytes:
        return unique(v for v in values(self.meta.body, 4) if integer(v) == uid)

    def drop_assets(self, ids: set[int]) -> None:
        used = {integer(v) for c in self.comps.values() for v in values(c, 7)}
        for aid in ids - used:
            entry = self.asset(aid)
            path = one(entry, 4)
            self.meta.update(without(self.meta.body, 4, {aid}))
            if not any(one(e, 4, b"") == path for e in values(self.meta.body, 4)):
                name = "Data/" + path.decode()
                self.data.pop(name, None)
                if name in self.z.namelist():
                    self.removed.add(name)

    def order_changed(self, old: list[int]) -> None:
        tree = one(self.show.body, 3)
        check(
            all(k == 2 for k, _, _ in fields(tree))
            and not any(one(n.body, 1, b"") for n in self.nodes.values()),
            "Only flat slide trees can be changed",
        )
        ids = [self.nodes[i].uid for i in self.order]
        tree = repeated(tree, 2, [link(i) for i in ids])
        check(len(set(ids)) == len(ids) and bool(ids), "Cannot remove the last slide")
        update(self.show, replace(self.show.body, 3, tree), tuple(ids), tuple(old))
        self.dirty.add(DOC)

    def remove_slide(self, sid: int) -> None:
        self.check_independent(sid)
        node = self.nodes[sid]
        comp = self.comps[sid]
        doc = self.comps[self.document]
        assets = {integer(v) for v in values(comp, 7)} | set(refs(node, 6))
        doc = without(without(doc, 6, {sid}), 11, {node.uid})
        for entry in list(values(doc, 7)):
            if any(integer(a) == node.uid for a in values(entry, 2)):
                remaining = without(entry, 2, {node.uid})
                if list(values(remaining, 2)):
                    doc = replace(doc, 7, remaining, entry)
                else:
                    doc = without(doc, 7, {integer(entry)})
        self.comps[self.document] = doc
        del self.comps[sid]
        self.order.remove(sid)
        self.doc.remove(node)
        del self.nodes[sid]
        name = self.names[sid]
        self.dirty.discard(name)
        if name in self.z.namelist():
            self.removed.add(name)
        self.affected.discard(sid)
        self.drop_assets(assets)
        if VIEW in self.z.namelist():
            for r in self.read(VIEW):
                if r.kind == 25 and len(r.bodies) == 1:
                    check(
                        not any(link(node.uid) == v for _, w, v in fields(r.body) if w == 2),
                        "The saved view selects this slide. Select another slide and save first.",
                    )

    def check_independent(self, sid: int) -> None:
        records = self.page(sid)
        local = {r.uid for r in records}
        sl = single(records, 5)
        check(
            all(integer(v) in local for v in values(sl.body, 7)),
            "Slide has external objects such as tables. Move it or edit its cells instead.",
        )
        check(
            not any(
                integer(v) == sid
                for cid, c in self.comps.items()
                if cid not in (self.document, sid)
                for v in values(c, 6)
            ),
            "Other components reference this slide",
        )
        check(
            not any(
                integer(v) == self.document and one(v, 2, b"") == vint(self.nodes[sid].uid)
                for cid, c in self.comps.items()
                if cid != self.document
                for v in values(c, 6)
            ),
            "A link targets this slide",
        )

    def clone(self, sid: int, blank: bool) -> int:
        src = self.page(sid)
        slide = single(src, 5)
        node = self.nodes[sid]
        nid = self.alloc()
        uid = self.alloc()
        name = slide_name(uid)
        check(name not in self.z.namelist() and uid not in self.comps, "Slide identifier collision")
        master = integer(one(slide.body, 17))
        style = integer(one(slide.body, 1))
        original = self.comps[sid]
        comp = put(put(omit(original, 7, 11), 1, uid), 3, f"Slide-{uid}".encode())
        if blank:
            # Use the source theme and background without copying its content.
            body = (
                field(1, link(style))
                + field(4, one(slide.body, 4))
                + field(17, link(master))
                + field(19, 1)
            )
            copy = [new_record(uid, 5, body, field(5, vint(style) + vint(master)))]
            comp = repeated(
                comp,
                6,
                [
                    v
                    for v in values(comp, 6)
                    if integer(v) == master or one(v, 2, b"") == vint(style)
                ],
            )
            comp = omit(comp, 13) + uid_entry(uid)
        else:
            check(
                all(integer(v) in {r.uid for r in src} for v in values(slide.body, 7)),
                "Cannot duplicate a slide containing external objects such as tables",
            )
            check(
                not integer(node.body, 6)
                and all(
                    r.kind in {5, 7, 15, 2001, 2003, 2011, 2043, 3005, 3047, 3097} for r in src
                ),
                "Unsupported builds, groups or complex slide records",
            )
            ids = {r.uid: (uid if r.uid == sid else self.alloc()) for r in src}
            check(len(ids) == len(src), "Duplicate object IDs")
            mapping = {link(a): link(b) for a, b in ids.items()}
            copy = []
            for r in src:
                info = one(r.header, 2)
                if refs(r):
                    info = replace(info, 5, b"".join(vint(ids.get(i, i)) for i in refs(r)))
                b = remap(r.body, mapping, text=r.kind == 2001)
                obj = Record(replace(r.header, 1, ids[r.uid]), [b])
                obj.update(b, info)
                copy.append(obj)
            comp += b"".join(uid_entry(ids[integer(entry)]) for entry in values(original, 11))
            # Keynote interns media by SHA-1. Add the new owners, not identical data.
            for entry in values(original, 7):
                owners = [replace(a, 1, ids[integer(a)]) for a in values(entry, 2)]
                check(bool(owners), "Unsupported media owner")
                comp += field(7, repeated(entry, 2, owners))
        self.comps[uid] = comp
        self.parts[name] = copy
        self.names[uid] = name
        self.dirty.add(name)
        props = omit(node.body, 3, 9, 10, 11, 12, 13, 15, 16)
        props = put(put(replace(props, 2, link(uid)), 14, 1), 29, uuid_pair())
        if blank:
            for key in (4, 6, 8, 18):
                props = put(props, key, 0)
        new_node = new_record(nid, 4, props, field(5, vint(uid)))
        self.doc.append(new_node)
        self.nodes[uid] = new_node
        self.comps[self.document] += field(6, link(uid)) + uid_entry(nid)
        self.affected.add(uid)
        return uid

    def slide_op(self, op: Op, selected: int) -> Op:
        action = op["op"]
        old = [self.nodes[i].uid for i in self.order]
        sid = op.get("slide_id", self.order[-1])
        check(sid in self.order, "Unknown slide_id")
        if action == "set_slide_skipped":
            node = self.nodes[sid]
            node.update(put(node.body, 4, int(op["skipped"])))
            self.dirty.add(DOC)
        elif action == "reorder_slides":
            order = op["slide_ids"]
            check(
                len(order) == len(self.order) and set(order) == set(self.order),
                "Expected an exact permutation of slide IDs",
            )
            self.order = order.copy()
        elif action == "delete_slide":
            check(
                len(self.order) > 1 and sid != selected, "Cannot delete the selected or last slide"
            )
            self.remove_slide(sid)
        else:
            default = len(self.order) + 1 if action == "add_slide" else self.order.index(sid) + 2
            pos = op.get("position", default)
            if action == "move_slide":
                self.order.remove(sid)
            else:
                sid = self.clone(sid, action == "add_slide")
            check(1 <= pos <= len(self.order) + 1, "Position outside slide list")
            self.order.insert(pos - 1, sid)
        if action != "set_slide_skipped":
            self.order_changed(old)
        check(
            any(not integer(self.nodes[i].body, 4) for i in self.order),
            "Keep at least one visible slide",
        )
        return dict(op=action, slide_id=sid) if action != "reorder_slides" else dict(op=action)

    def summary(self) -> Op:
        size = one(self.show.body, 4)
        return dict(
            width=real(size, 1),
            height=real(size, 2),
            slide_count=len(self.order),
            slides=[
                dict(slide_id=i, slide_number=n, skipped=bool(integer(self.nodes[i].body, 4)))
                for n, i in enumerate(self.order, 1)
            ],
        )

    def validate_slide(self, sid: int) -> None:
        records = self.page(sid)
        objects = {r.uid: r for r in records}
        check(
            len(objects) == len(records) and single(records, 5).uid == sid,
            "Invalid slide object IDs",
        )
        check(
            self.nodes[sid].uid in refs(self.show) and sid in refs(self.nodes[sid]),
            "Missing slide tree reference",
        )
        sl = single(records, 5)
        layers = [integer(v) for v in values(sl.body, 7)]
        check(
            len(layers) == len(set(layers)) and layers == [integer(v) for v in values(sl.body, 42)],
            "Layer order is inconsistent",
        )
        owned = {
            (integer(owner), integer(entry))
            for entry in values(self.comps[sid], 7)
            for owner in values(entry, 2)
        }
        for r in records:
            if r.kind != 3005:
                continue
            for asset in refs(r, 6):
                check((r.uid, asset) in owned, "Image owner is missing")
                path = "Data/" + one(self.asset(asset), 4).decode()
                check(
                    path in self.data or (path not in self.removed and path in self.z.namelist()),
                    "Image resource is missing",
                )
            check(integer(one(r.body, 11)) in refs(r, 6), "Image resource link mismatch")

    def changes(self) -> dict[str, bytes]:
        if (
            self.comps != {integer(c): c for c in values(self.meta.body, 3)}
            or self.data
            or self.removed
        ):
            b = repeated(self.meta.body, 3, list(self.comps.values()))
            b = replace(b, 1, self.next_id)
            self.meta.update(b)
            self.dirty.add(META)
        check(one(self.meta.body, 10) == self.original_map, "Data metadata map changed")
        validate_metadata(self.read(META))
        for sid in self.affected:
            self.validate_slide(sid)
        return {**{n: encode(self.parts[n]) for n in self.dirty}, **self.data}
