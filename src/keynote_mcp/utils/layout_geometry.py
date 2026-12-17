"""Native shape paths and frame operations in slide points."""

from dataclasses import dataclass
from typing import Any

from .equation_archive import pair
from .iwa import check, field, integer, one, real, replace
from .layout_styles import link, num


@dataclass
class Frame:
    x: float
    y: float
    width: float
    height: float
    auto: bool = False

    def edge(self, axis: str) -> float:
        return {
            "left": self.x,
            "center_x": self.x + self.width / 2,
            "right": self.x + self.width,
            "top": self.y,
            "center_y": self.y + self.height / 2,
            "bottom": self.y + self.height,
        }[axis]

    def align(self, axis: str, to: float) -> None:
        if axis in ("left", "center_x", "right"):
            self.x += to - self.edge(axis)
        else:
            self.y += to - self.edge(axis)


def frame(drawable: bytes, shape: bytes) -> Frame:
    geometry = one(drawable, 1)
    pos = one(geometry, 1)
    size = one(geometry, 2)
    x, y = real(pos, 1), real(pos, 2)
    w, h = real(size, 1), real(size, 2)
    auto = integer(geometry, 3) == 1 and h == 0
    if auto:
        source = one(one(shape, 3, b""), 5, b"")
        if source and one(source, 2, b""):
            h = real(one(source, 2), 2)
        y -= h / 2
    return Frame(x, y, w, h, auto)


def placed(drawable: bytes, f: Frame) -> bytes:
    geom = one(drawable, 1)
    check(integer(geom, 3) in (1, 3) and real(geom, 4) == 0, "Unsupported or rotated geometry")
    check(f.width > 0 and f.height > 0, "Missing frame size")
    geom = replace(geom, 1, pair(f.x, f.y + f.height / 2 if f.auto else f.y))
    return replace(drawable, 1, replace(geom, 2, pair(f.width, 0 if f.auto else f.height)))


def path_source(shape: str, width: float, height: float) -> bytes:
    def node(kind: int, *coords: tuple[float, float]) -> bytes:
        return field(1, field(1, kind) + b"".join(field(2, pair(x, y)) for x, y in coords))

    if shape == "ellipse":
        c = 27.61423749
        path = (
            node(1, (50, 0))
            + node(4, (50 + c, 0), (100, 50 - c), (100, 50))
            + node(4, (100, 50 + c), (50 + c, 100), (50, 100))
            + node(4, (50 - c, 100), (0, 50 + c), (0, 50))
            + node(4, (0, 50 - c), (50 - c, 0), (50, 0))
            + node(5)
        )
    else:
        shapes = {
            "arrow_right": [(0, 30), (62, 30), (62, 0), (100, 50), (62, 100), (62, 70), (0, 70)],
            "arrow_left": [(100, 30), (38, 30), (38, 0), (0, 50), (38, 100), (38, 70), (100, 70)],
            "rectangle": [(0, 0), (100, 0), (100, 100), (0, 100)],
            "triangle": [(50, 0), (100, 100), (0, 100)],
            "diamond": [(50, 0), (100, 50), (50, 100), (0, 50)],
        }
        check(shape in shapes, "Unknown shape")
        points = shapes[shape]
        path = node(1, points[0]) + b"".join(node(2, p) for p in points[1:]) + node(5)
    return field(1, 0) + field(2, 0) + field(5, field(2, pair(width, height)) + field(3, path))


def make_shape(uid: int, slide: int, style: int, f: Frame, kind: str, text_id: int) -> bytes:
    geom = (
        field(1, pair(f.x, f.y)) + field(2, pair(f.width, f.height)) + field(3, 3) + field(4, 0.0)
    )
    wrap = field(1, 4) + field(2, 2) + field(3, 1) + field(4, 12.0) + field(5, 0.5) + field(6, 0)
    drawable = (
        field(1, geom)
        + field(2, link(slide))
        + field(3, wrap)
        + field(5, 0)
        + field(7, 0)
        + field(10, link(uid + 2))
        + field(11, link(uid + 1))
        + field(12, 0)
        + field(13, 0)
    )
    data = (
        field(1, drawable)
        + field(2, link(style))
        + field(3, path_source(kind, f.width, f.height))
        + field(6, 0.0)
    )
    return field(1, data) + field(2, link(text_id)) + field(4, link(text_id)) + field(6, 1)


def arrange(frames: list[Frame], op: dict[str, Any]) -> None:
    axis = str(op.get("axis"))
    if op["op"] == "align":
        check(
            axis in ("left", "right", "top", "bottom", "center_x", "center_y"), "Invalid alignment"
        )
        to = num(op["to"]) if "to" in op else frames[0].edge(axis)
        for f in frames:
            f.align(axis, to)
    else:
        check(
            axis in ("x", "y") and len(frames) >= 3,
            "Distribution needs x or y and at least three objects",
        )
        start, end = ("left", "right") if axis == "x" else ("top", "bottom")
        frames.sort(key=lambda f: f.edge(start))
        space = (
            frames[-1].edge(end)
            - frames[0].edge(start)
            - sum(f.edge(end) - f.edge(start) for f in frames)
        )
        gap = num(op["gap"], 0) if "gap" in op else space / (len(frames) - 1)
        check(gap >= -1e-4, "Insufficient space to distribute without overlap")
        for i in range(1, len(frames)):
            frames[i].align(start, frames[i - 1].edge(end) + gap)
