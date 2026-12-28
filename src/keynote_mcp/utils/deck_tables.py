"""Read native TST tiles and patch existing cells without rebuilding their styles."""

import math
import struct
from dataclasses import asdict
from decimal import Decimal
from typing import Any

from .deck_archive import CALC, Deck, Op, unique
from .iwa import Record, check, field, integer, one, real, replace, values
from .layout_geometry import frame, placed
from .layout_styles import num
from .table_cells import check_target, merged_ranges


def number128(value: int | float) -> bytes:
    check(math.isfinite(value), "Expected a finite number")
    sign, digits, exponent = Decimal(str(value)).as_tuple()
    check(isinstance(exponent, int) and len(digits) <= 34, "Unsupported decimal")
    mantissa = int("".join(map(str, digits)))
    return ((sign << 127) | ((int(exponent) + 6176) << 113) | mantissa).to_bytes(16, "little")


def decimal_value(data: bytes) -> float:
    n = int.from_bytes(data, "little")
    exponent = ((n >> 113) & 0x3FFF) - 6176
    check(-6176 <= exponent <= 6111, "Unsupported decimal exponent")
    result = float(f"{'-' if n >> 127 else ''}{n & (2**113 - 1)}e{exponent}")
    check(math.isfinite(result), "Out-of-range decimal")
    return result


class Table:
    def __init__(self, deck: Deck, sid: int, obj: Record):
        self.deck = deck
        self.obj = obj
        self.sid = sid
        self.drawable = one(obj.body, 1)
        check(integer(one(self.drawable, 2)) == sid, "Nested table")
        key = integer(one(obj.body, 2))
        models = [r for r in deck.read(CALC) if r.kind == 6001 and r.uid == key]
        check(len(models) == 1, "Missing table model")
        self.model = models[0]
        self.store = one(self.model.body, 4)
        self.rows = integer(self.model.body, 6)
        self.cols = integer(self.model.body, 7)
        check(0 < self.rows * self.cols <= 10000, "Table is too large or empty")
        tiles = one(self.store, 3)
        self.tile_size = integer(tiles, 2)
        check(self.tile_size > 0, "Invalid tile size")
        self.tiles = {
            integer(e): self.component(integer(one(e, 2)), 6002) for e in values(tiles, 1)
        }
        self.strings = self.component(integer(one(self.store, 4)), 6005)
        self.entries = {integer(e): e for e in values(self.strings.body, 3)}
        check(
            integer(self.strings.body) == 1
            and len(self.entries) == len(list(values(self.strings.body, 3))),
            "Unsupported text dictionary",
        )

    def component(self, key: int, kind: int) -> Record:
        comp = self.deck.comps.get(key)
        if not comp:
            raise ValueError("Missing table component")
        name = "Index/" + one(comp, 3, one(comp, 2)).decode() + ".iwa"
        records = self.deck.read(name)
        check(
            len(records) == 1 and records[0].uid == key and records[0].kind == kind,
            "Invalid table component",
        )
        return records[0]

    def mark(self, r: Record) -> None:
        comp = self.deck.comps[r.uid]
        self.deck.dirty.add("Index/" + one(comp, 3, one(comp, 2)).decode() + ".iwa")

    def cell(self, i: int, j: int) -> tuple[Record, bytes, int, bytes]:
        check(1 <= i <= self.rows and 1 <= j <= self.cols, "Cell outside table")
        index, row = divmod(i - 1, self.tile_size)
        t = self.tiles[index]
        buf = unique(v for v in values(t.body, 5) if integer(v) == row)
        check(integer(buf, 5) == 5, "Only version 5 cells are supported")
        data = one(buf, 6)
        offsets = one(buf, 7)
        check(len(offsets) >= j * 2 and len(offsets) % 2 == 0, "Invalid column offsets")
        unit = 4 if one(buf, 8, b"") == b"\x01" else 1
        raw = struct.unpack_from("<H", offsets, (j - 1) * 2)[0]
        check(raw != 65535, "Cell is missing or merged")
        start = raw * unit
        end = next(
            (n * unit for (n,) in struct.iter_unpack("<H", offsets[j * 2 :]) if n != 65535),
            len(data),
        )
        check(start + 12 <= end <= len(data) and data[start] == 5, "Bad table cell")
        return t, buf, start, data[start:end]

    def value(self, cell: bytes) -> Any:
        typ = cell[1]
        flags = int.from_bytes(cell[8:12], "little")
        check(not flags & 0xE00, "Formula, control or error cell")
        if typ == 3 and flags & 31 == 8 and len(cell) >= 16:
            return one(self.entries[int.from_bytes(cell[12:16], "little")], 3).decode()
        if typ == 2 and flags & 31 == 1 and len(cell) >= 28:
            return decimal_value(cell[12:28])
        if typ in (5, 6) and flags & 31 == 2 and len(cell) >= 20:
            return bool(struct.unpack_from("<d", cell, 12)[0])
        raise ValueError("Unsupported cell type")

    def write(self, op: Op) -> None:
        i, j = op["row"], op["column"]
        tile, row, offset, cell = self.cell(i, j)
        current = self.value(cell)
        check(
            current == op["expected"]
            and isinstance(current, bool) == isinstance(op["expected"], bool),
            "Stale table cell value",
        )
        value = op["value"]
        if isinstance(current, str):
            check(
                isinstance(value, str) and len(value.encode()) <= 65535 and "\x00" not in value,
                "Expected plain text",
            )
            idx = int.from_bytes(cell[12:16], "little")
            entry = self.entries[idx]
            count = integer(entry, 2)
            check(count >= 1, "Invalid string reference count")
            body = self.strings.body
            if count == 1:
                new = replace(entry, 3, value.encode())
                body = replace(body, 3, new, entry)
            else:
                # Copy on write when other cells reference the same string.
                self.entries[idx] = replace(entry, 2, count - 1)
                body = replace(body, 3, self.entries[idx], entry)
                idx = max(integer(body, 2), max(self.entries) + 1)
                new = field(1, idx) + field(2, 1) + field(3, value.encode())
                body = replace(body, 2, idx + 1) + field(3, new)
            self.entries[idx] = new
            self.strings.update(body)
            self.mark(self.strings)
            raw = struct.pack("<I", idx)
        elif isinstance(current, bool):
            check(type(value) is bool, "Expected a Boolean value")
            raw = struct.pack("<d", float(value))
        else:
            check(type(value) in (int, float), "Expected a number")
            raw = number128(value)
            check(decimal_value(raw) == value, "Number loses precision")
        data = one(row, 6)
        pos = offset + 12
        changed = replace(row, 6, data[:pos] + raw + data[pos + len(raw) :])
        tile.update(replace(tile.body, 5, changed, row))
        self.mark(tile)
        check(self.value(self.cell(i, j)[3]) == value, "Table readback failed")

    def dimensions(self, axis: str) -> list[float]:
        uid = (
            integer(one(self.store, 2)) if axis == "column" else integer(one(one(self.store, 1), 2))
        )
        header = self.component(uid, 6006)
        rows = sorted(values(header.body, 2), key=integer)
        return [real(v, 2) for v in rows]

    def sizes(self, axis: str, changes: list[Op]) -> float:
        uid = (
            integer(one(self.store, 2)) if axis == "column" else integer(one(one(self.store, 1), 2))
        )
        header = self.component(uid, 6006)
        items = list(values(header.body, 2))
        limit = self.cols if axis == "column" else self.rows
        check(
            len(items) == limit and {integer(v) for v in items} == set(range(limit)),
            "Unsupported header buckets",
        )
        diff = 0.0
        for change in changes:
            original = unique(
                v for v in values(header.body, 2) if integer(v) == change["index"] - 1
            )
            size = num(change["points"], 1, 10000)
            diff += size - real(original, 2)
            header.update(replace(header.body, 2, replace(original, 2, size), original))
        if changes:
            self.mark(header)
        return diff

    def describe(self) -> Op:
        grid = []
        blocked = []
        protected = []
        formulas = []
        results = []
        for i in range(1, self.rows + 1):
            row = []
            for j in range(1, self.cols + 1):
                try:
                    raw = self.cell(i, j)[3]
                    flags = int.from_bytes(raw[8:12], "little")
                    if flags & 0x200:
                        formulas.append([i, j])
                        result: Op = dict(
                            row=i, column=j, error=raw[1] == 8 or bool(flags & 0x800), value=None
                        )
                        results.append(result)
                        if not result["error"]:
                            try:
                                result["value"] = self.value(
                                    raw[:8] + (flags & ~0x200).to_bytes(4, "little") + raw[12:]
                                )
                            except (ValueError, KeyError):
                                result["unsupported_result"] = True
                    try:
                        row.append(self.value(raw))
                    except (ValueError, KeyError):
                        if raw[1] or int.from_bytes(raw[8:12], "little") & 0xE1F:
                            protected.append([i, j])
                        raise
                except (ValueError, KeyError):
                    row.append(None)
                    blocked.append([i, j])
            grid.append(row)
        try:
            widths = self.dimensions("column")
            heights = self.dimensions("row")
        except (KeyError, ValueError):
            widths, heights = [], []
        # Keynote may leave the theme's initial frame in the drawable after resizing.
        geometry = asdict(frame(self.drawable, b""))
        if len(widths) == self.cols and len(heights) == self.rows:
            geometry.update(width=sum(widths), height=sum(heights))
        info = dict(
            formula_cells=formulas,
            formula_results=results,
            footer_rows=integer(self.model.body, 11) if one(self.model.body, 11, b"") else 0,
            merged_ranges=merged_ranges(self.model.body, self.store, self.rows, self.cols),
            header_rows=integer(self.model.body, 9) if one(self.model.body, 9, b"") else 0,
            header_columns=integer(self.model.body, 10) if one(self.model.body, 10, b"") else 0,
            column_widths=widths,
            row_heights=heights,
            id=self.obj.uid,
            name=one(self.model.body, 8, b"").decode(),
            rows=self.rows,
            columns=self.cols,
            cells=grid,
            read_only_cells=blocked,
            protected_cells=protected,
            locked=bool(integer(self.drawable, 5)),
            **geometry,
        )

        return info

    def edit(self, op: Op) -> Op:
        check(not integer(self.drawable, 5), "Locked table")
        check(
            any(k in op for k in ("cells", "x", "y", "column_widths", "row_heights")),
            "No table changes",
        )
        for key, required in (
            ("cells", {"row", "column", "expected", "value"}),
            ("column_widths", {"index", "points"}),
            ("row_heights", {"index", "points"}),
        ):
            if key in op:
                items = op[key]
                check(
                    isinstance(items, list)
                    and 1 <= len(items) <= 1000
                    and all(isinstance(x, dict) and set(x) == required for x in items),
                    "Invalid table entries",
                )
                indices = [
                    (x["row"], x["column"]) if key == "cells" else (x["index"],) for x in items
                ]
                check(
                    all(type(i) is int and i > 0 for pos in indices for i in pos)
                    and len(set(indices)) == len(indices),
                    "Duplicate or invalid table index",
                )
        if op.get("cells"):
            info = self.describe()
            # Even a plain input table can feed formulas on another slide.
            for model in self.deck.read(CALC):
                if model.kind != 6001:
                    continue
                ref = one(one(model.body, 4), 6, b"")
                if ref:
                    formulas = self.component(integer(ref), 6005)
                    check(
                        not any(values(formulas.body, 3)),
                        "Use set_table_cells so Keynote recalculates dependent formulas",
                    )
            for target in op["cells"]:
                check_target(info, target["row"], target["column"])
        for cell in op.get("cells", []):
            self.write(cell)
        if any(k in op for k in ("x", "y", "column_widths", "row_heights")):
            f = frame(self.drawable, b"")
            f.x = num(op.get("x", f.x))
            f.y = num(op.get("y", f.y))
            if "column_widths" in op:
                f.width += self.sizes("column", op["column_widths"])
            if "row_heights" in op:
                f.height += self.sizes("row", op["row_heights"])
            self.drawable = placed(self.drawable, f)
            self.obj.update(replace(self.obj.body, 1, self.drawable))
            self.deck.dirty.add(CALC)
        self.deck.touch(self.sid)
        return dict(op="edit_table", id=self.obj.uid, cells_updated=len(op.get("cells", [])))
