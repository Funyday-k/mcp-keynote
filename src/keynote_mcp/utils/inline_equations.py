"""TSWP text storage, character styles and inline equation attachment records."""

from dataclasses import dataclass
from struct import unpack

from .iwa import Record, check, field, fields, integer, one, replace, values, vint


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def positions(text: str) -> list[int]:
    return [utf16_len(text[:i]) for i, c in enumerate(text) if c == "\ufffc"]


def attachments(storage: Record) -> list[tuple[int, int]]:
    return [(integer(run), integer(one(run, 2))) for run in values(one(storage.body, 9, b""), 1)]


@dataclass(frozen=True)
class Insertion:
    storage_id: int
    anchor: str
    mode: str

    def locate(self, text: str) -> tuple[str, int, int]:
        check(
            self.mode in ("before", "after", "replace")
            and bool(self.anchor)
            and not any(c in self.anchor for c in "\r\n\ufffc"),
            "Invalid plain-text anchor or mode",
        )
        pos = text.find(self.anchor)
        check(
            pos >= 0 and text.rfind(self.anchor) == pos,
            "Anchor must occur exactly once in this text box.",
        )
        if self.mode == "after":
            pos += len(self.anchor)
        end = pos + (len(self.anchor) if self.mode == "replace" else 0)
        return text[:pos] + "\ufffc" + text[end:], utf16_len(text[:pos]), utf16_len(text[pos:end])


def _active(storage: bytes, key: int, offset: int) -> int | None:
    ref = None
    for run in values(one(storage, key, b""), 1):
        if integer(run) > offset:
            break
        link = one(run, 2, b"")
        ref = integer(link) if link else None
    return ref


def inherited_text(storage: bytes, offset: int, stylesheet: list[Record]) -> bytes:
    """Resolve direct character overrides before the paragraph style and its ancestors."""
    styles = {r.uid: r.body for r in stylesheet if r.kind in (2021, 2022) and len(r.bodies) == 1}
    props: dict[int, bytes] = {}
    for key in (8, 5):
        uid = _active(storage, key, offset)
        seen: set[int] = set()
        while uid in styles and uid is not None and uid not in seen:
            seen.add(uid)
            style = styles[uid]
            text = one(style, 11, b"")
            for prop in (3, 5, 7):
                val = one(text, prop, b"")
                if val:
                    props.setdefault(prop, val)
            parent = one(one(style, 1), 3, b"")
            uid = integer(parent) if parent else None
    check(3 in props and 5 in props and 7 in props, "Cannot resolve local font, size and color")
    color = props[7]
    check(len(props[3]) == 4, "Unsupported inline font size")
    size = float(unpack("<f", props[3])[0])
    return field(3, size) + field(5, props[5]) + field(7, color) + field(46, field(1, color))


def attach(storage: Record, insertion: Insertion, attachment_id: int) -> int:
    """Keep the storage ID and all existing anchors. Shift UTF-16 offsets only."""
    b = storage.body
    check(storage.kind == 2001 and storage.uid == insertion.storage_id, "Wrong text storage")
    check(
        all(k in (2, 3, 5, 6, 7, 8, 9, 10, 14, 24, 28) for k, _, _ in fields(b)),
        "Unsupported annotated text storage",
    )
    original = one(b, 3).decode()
    text, start, removed = insertion.locate(original)
    check(
        [i for i, _ in attachments(storage)] == positions(original), "Inconsistent text attachments"
    )
    b = replace(b, 3, text.encode())
    for key in (5, 6, 7, 8, 9, 14, 24, 28):
        table = one(b, key, b"")
        if not table and key != 9:
            continue
        runs = []
        for n, kind, run in fields(table):
            check(n == 1 and kind == 2, "Unsupported text run table")
            pos = integer(run)
            check(not start < pos < start + removed, "Anchor crosses a style boundary")
            if pos > start or (key == 9 and pos == start):
                pos += 1 - removed
                run = replace(run, 1, pos)
            runs.append((pos, run))
        if key == 9:
            runs.append((start, field(1, start) + field(2, field(1, attachment_id))))
        updated = b"".join(field(1, v) for _, v in sorted(runs, key=lambda e: e[0]))
        b = replace(b, key, updated) if table else b + field(key, updated)
    info = one(storage.header, 2)
    refs = one(info, 5, b"")
    info = (
        replace(info, 5, refs + vint(attachment_id))
        if refs
        else info + field(5, vint(attachment_id))
    )
    storage.update(b, info)
    check(
        [i for i, _ in attachments(storage)] == positions(text),
        "Inline attachment verification failed",
    )
    return start
