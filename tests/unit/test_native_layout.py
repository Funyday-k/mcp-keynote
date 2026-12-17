"""Synthetic Keynote archives and an isolated file coordinator double."""

import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from keynote_mcp.server import KeynoteMCPServer
from keynote_mcp.tools import layout
from keynote_mcp.utils import ParameterError
from keynote_mcp.utils.equation_archive import (
    DOC,
    META,
    STYLES,
    new_record,
    pair,
    slide_name,
    uid_entry,
)
from keynote_mcp.utils.iwa import encode, field, integer, one, real, values, vint
from keynote_mcp.utils.layout_archive import Layout
from keynote_mcp.utils.layout_geometry import Frame, arrange
from keynote_mcp.utils.layout_styles import apply_runs, link, replace_text, rgb, runs


@pytest.fixture
def example(tmp_path, monkeypatch):
    """No real user document, framework, clipboard or desktop needed."""
    p = tmp_path / "synthetic.key"
    doc = [
        new_record(2, 2, field(3, field(2, link(3))) + field(4, pair(1920, 1080))),
        new_record(3, 4, field(2, link(80))),
    ]
    styles = []
    for i, kind, name in [
        (46, 2021, "character-style-null"),
        (47, 2022, "text-8-paragraphstyle-Body"),
        (48, 2023, "text-0-liststyle-None"),
        (49, 2025, "shape-0-shapestyle"),
    ]:
        b = field(1, field(2, name.encode()) + field(5, link(45)))
        if kind == 2025:
            b = field(1, b)
        if kind == 2022:
            b += field(
                11, field(3, 32.0) + field(5, b"Helvetica") + field(7, rgb("#202020"))
            ) + field(12, field(1, 0))
        styles.append(new_record(i, kind, b))
    sheet = new_record(
        45,
        401,
        b"".join(field(1, link(s.uid)) for s in styles),
        field(5, b"".join(vint(s.uid) for s in styles)),
    )
    meta = field(1, 100) + field(10, link(100))
    meta += field(3, link(80) + uid_entry(80)) + field(3, link(45) + uid_entry(45))
    with ZipFile(p, "w") as z:
        z.writestr(DOC, encode(doc))
        z.writestr(META, encode([new_record(1, 11006, meta)]))
        z.writestr(STYLES, encode([sheet, *styles]))
        z.writestr(slide_name(80), encode([new_record(80, 5, field(19, 1))]))
        z.writestr("Data/equation.pdf", b"unchanged")
    state = Mock(return_value=("open-id", -1, "2", ""))
    monkeypatch.setattr(layout, "_state", state)
    monkeypatch.setattr(layout, "_compile", lambda _: Path("dummy"))
    monkeypatch.setattr(layout.time, "sleep", lambda _: None)

    def apply(helper, path, temp, old, new):
        assert layout._sha(path) == old and layout._sha(temp) == new
        temp.replace(path)

    commit = Mock(side_effect=apply)
    monkeypatch.setattr(layout, "_commit", commit)
    return p, state, commit


def shape(alias="box", x=100, kind="rectangle", text="Hello\nworld"):
    return dict(
        op="create",
        alias=alias,
        x=x,
        y=20,
        width=200,
        height=140,
        text=text,
        shape=kind,
        fill="#43758B",
    )


async def test_text_paragraph_and_style_isolation(example):
    path, _state, commit = example
    original = path.read_bytes()
    api = layout.LayoutTools()
    state = json.loads((await api.inspect_native_slide(str(path), 1))[0].text)
    operations = [
        shape(),
        shape("other", 400),
        dict(
            op="font",
            id="box",
            match="world",
            color="#113355",
            font_size=47,
            bold=True,
            italic=True,
            font_name="HelveticaNeue",
        ),
        dict(
            op="paragraph",
            id="box",
            match="world",
            alignment="center",
            space_after=9,
            space_before=0,
            line_spacing=1.3,
        ),
        dict(op="appearance", id="box", stroke="#112244", stroke_width=4, opacity=0.5),
        dict(op="replace_text", id="box", match="Hello", text="Earth 🌍"),
    ]
    args = [str(path), 1, state["sha256"], operations]
    preview = json.loads((await api.edit_native_slide(*args))[0].text)
    assert not preview["changed"] and path.read_bytes() == original
    commit.assert_not_called()
    result = json.loads((await api.edit_native_slide(*args, dry_run=False))[0].text)
    assert result["verified"] and result["items"] == preview["items"]
    commit.assert_called_once()
    a, b = result["items"]
    assert a["text"] == "Earth 🌍\nworld" and b["text"] == "Hello\nworld"
    assert a["fonts"][-1]["start"] == 9 and a["fonts"][-1]["color"] == "#113355"
    assert a["fonts"][-1]["bold"] and a["fonts"][-1]["italic"]
    assert b["fonts"][-1]["font_size"] == 32
    assert [p["alignment"] for p in a["paragraphs"]] == ["left", "center"]
    assert a["paragraphs"][-1]["spacing_amount"] == pytest.approx(1.3)
    assert a["appearance"]["stroke_width"] == 4 and b["appearance"]["stroke"] == "none"
    assert a["appearance"]["opacity"] == 0.5
    assert list(path.parent.iterdir()) == [path]
    with ZipFile(path) as z:
        assert z.read("Data/equation.pdf") == b"unchanged"
    with pytest.raises(ValueError, match="Stale"):
        await api.edit_native_slide(*args, dry_run=False)
    commit.assert_called_once()


def test_geometry_both_layer_lists_and_natural_size(example):
    path, _, commit = example
    ops = [
        shape("a"),
        shape("b", 350, "ellipse"),
        shape("c", 700, "triangle"),
        shape("d", 1000, "diamond"),
        dict(op="frame", id="b", width=100, height=125),
        dict(op="align", ids=list("abcd"), axis="center_y", to=200),
        dict(op="distribute", ids=list("abcd"), axis="x"),
        dict(op="layer", id="d", position="back"),
        dict(op="layer", id="b", position="above", relative_to="c"),
    ]
    out = layout.execute(str(path), 1, ops, layout._sha(path), False)
    assert out["verified"] and not out["warnings"]
    commit.assert_called_once()
    assert [v["id"] for v in out["items"]] == [out["aliases"][k] for k in "dacb"]
    objects = sorted(out["items"], key=lambda x: x["x"])
    assert all(x["y"] + x["height"] / 2 == 200 for x in objects)
    for i in range(3):
        assert objects[i + 1]["x"] - objects[i]["x"] - objects[i]["width"] == pytest.approx(
            400 / 3, abs=0.001
        )
    with ZipFile(path) as z:
        slide = Layout(z, 1)
        assert [integer(r) for r in values(slide.slide.body, 42)] == slide.ids
        _, data, _ = slide.parts_for(out["aliases"]["b"])
        natural = one(one(one(data, 3), 5), 2)
        assert (real(natural, 1), real(natural, 2)) == (100, 125)


@pytest.mark.parametrize(
    "bad",
    [
        dict(op="unknown", id="a"),
        dict(op="font", id="a", color="red"),
        dict(op="frame", id="a", width=-2),
        dict(op="appearance", id="a", opacity=2),
        dict(op="layer", id="a", position="below", relative_to="a"),
        dict(op="font", id="a", match="l", bold=True),
        dict(op="paragraph", id="a", alignment="wrong"),
        dict(op="frame", id=888, x=2),
        dict(op="align", ids=["a", "a"], axis="top"),
        dict(op="font", id="a", typo=True),
        dict(op="replace_text", id="a", match="Hello", text="X\ufffc"),
        shape("a"),
        shape("z", 100, "invalid"),
    ],
)
def test_reject_entire_batch(example, bad):
    path, _, commit = example
    before = layout._sha(path)
    with pytest.raises(ValueError, match="Operation 2"):
        layout.execute(str(path), 1, [shape("a"), bad], before, False)
    assert layout._sha(path) == before
    commit.assert_not_called()


def test_layout_warnings_and_conflict(example):
    p, state, commit = example
    ops = [shape("a"), shape("b", -2)]
    rev = layout._sha(p)
    out = layout.execute(str(p), 1, ops, rev)
    assert {v["issue"] for v in out["warnings"]} == {"intersecting_frames", "outside_slide"}
    state.side_effect = [("first", -1, "2", ""), ("other", -1, "2", "")]
    with pytest.raises(ValueError, match="changed"):
        layout.execute(str(p), 1, ops, rev, False)
    commit.assert_not_called()


def test_no_retry_if_reload_uncertain(example):
    p, state, commit = example
    same = ("id", -1, "2", "")
    state.side_effect = [same, same, ValueError("closed")]
    result = layout.execute(str(p), 1, [shape()], layout._sha(p), False)
    assert result["changed"] and not result["verified"] and "warning" in result
    commit.assert_called_once()


def test_utf16_style_ranges_skip_attachments_and_move_refs():
    text = "A🌍b\ufffcc"
    table = field(1, field(1, 4) + field(2, link(30)))
    store = new_record(10, 2001, field(3, text.encode()) + field(9, table), field(5, vint(30)))
    apply_runs(store, dict(font_size=30), 2021, lambda *_: 99, 12)
    assert runs(store.body, 8) == {0: 99, 4: 0, 5: 99}
    replace_text(store, dict(match="A🌍b", text="Q"))
    assert runs(store.body, 9) == {1: 30} and runs(store.body, 8) == {0: 99, 1: 0, 2: 99}
    assert one(store.body, 3).decode() == "Q\ufffcc"


def test_vertical_gap_and_align():
    frames = [Frame(0, 60, 50, 20), Frame(30, 0, 25, 15), Frame(15, 120, 20, 60)]
    arrange(frames, dict(op="distribute", axis="y", gap=5))
    assert sorted(f.y for f in frames) == [0, 20, 45]
    arrange(frames, dict(op="align", axis="right", to=90))
    assert all(f.edge("right") == 90 for f in frames)


async def test_background_mode_rejects_direct_ui_calls(monkeypatch):
    monkeypatch.setenv("KEYNOTE_MCP_BACKGROUND_ONLY", "1")
    server = KeynoteMCPServer()
    names = {tool.name for tool in server.all_tools()}
    assert (
        len(names) == 11
        and {"inspect_native_slide", "edit_native_slide", "list_native_presentations"} <= names
    )
    with pytest.raises(ParameterError, match="background-only"):
        await server._dispatch("select_slide", {"slide_number": 1})
    monkeypatch.setattr(layout.AppleScriptRunner, "run", Mock(return_value="/tmp/example.key"))
    res = await server._dispatch("list_native_presentations", {})
    assert json.loads(res[0].text) == {"file_paths": ["/tmp/example.key"]}
