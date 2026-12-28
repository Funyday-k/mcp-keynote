"""Background transactions on synthetic Keynote slides, image data and TST tiles."""

import json
import struct
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from keynote_mcp.server import KeynoteMCPServer
from keynote_mcp.tools import native_deck as api
from keynote_mcp.utils import deck_images
from keynote_mcp.utils.deck_archive import CALC, Deck, refs
from keynote_mcp.utils.deck_tables import decimal_value, number128
from keynote_mcp.utils.equation_archive import (
    DOC,
    META,
    STYLES,
    new_record,
    pair,
    slide_name,
    uid_entry,
)
from keynote_mcp.utils.iwa import encode, field, integer, one, values, vint
from keynote_mcp.utils.layout_styles import link
from keynote_mcp.utils.live_equations import _sha


def table_parts():
    # Two shared strings, then a numeric, a Boolean and a formula.
    def cell(typ, flag, value):
        return bytes([5, typ]) + bytes(6) + struct.pack("<I", flag) + value

    data = [cell(3, 8, struct.pack("<I", 1))] * 2 + [
        cell(2, 1, number128(12)),
        cell(5, 2, struct.pack("<d", 1)),
        cell(3, 520, struct.pack("<I", 1)),
    ]
    row = (
        field(1, 0)
        + field(2, 5)
        + field(5, 5)
        + field(6, b"".join(data))
        + field(7, struct.pack("<5H", 0, 16, 32, 60, 80))
    )
    strings = link(1) + field(2, 2) + field(3, link(1) + field(2, 2) + field(3, b"Same"))

    def header(n, size):
        return link(1) + b"".join(field(2, link(i) + field(2, float(size))) for i in range(n))

    return [
        (101, "Tile", 6002, field(5, row)),
        (102, "DataList", 6005, strings),
        (103, "HeaderStorageBucket", 6006, header(1, 45)),
        (104, "HeaderStorageBucket", 6006, header(5, 80)),
    ]


@pytest.fixture
def example(tmp_path, monkeypatch):
    path = tmp_path / "sample.key"
    ids = [80, 90, 95]
    tree = b"".join(field(2, link(i)) for i in (3, 4, 5))
    doc = [
        new_record(1, 1, b""),
        new_record(2, 2, field(3, tree) + field(4, pair(1000, 600)), field(5, bytes([3, 4, 5]))),
    ]
    meta = link(120) + field(10, link(120))
    info = link(1) + field(2, b"Document")
    with ZipFile(path, "w") as z:
        for i, sid in enumerate(ids, 3):
            doc.append(
                new_record(
                    i, 4, field(2, link(sid)) + field(4, 0) + field(6, 0), field(5, vint(sid))
                )
            )
            info += field(6, link(sid)) + uid_entry(i)
            slide = field(1, link(41)) + field(4, b"") + field(17, link(45)) + field(19, 1)
            if sid == 95:
                slide += field(7, link(100)) + field(42, link(100))
            z.writestr(slide_name(sid), encode([new_record(sid, 5, slide)]))
            meta += field(3, link(sid) + field(2, b"Slide") + uid_entry(sid) + field(6, link(45)))
        meta += field(3, info)
        for i, name, kind, body in table_parts():
            key = f"Tables/{name}-{i}"
            meta += field(3, link(i) + field(2, key.encode()))
            z.writestr("Index/" + key + ".iwa", encode([new_record(i, kind, body)]))
        store = (
            field(1, field(2, link(103)))
            + field(2, link(104))
            + field(3, field(1, link(0) + field(2, link(101))) + field(2, 256))
            + field(4, link(102))
        )
        model = field(4, store) + field(6, 1) + field(7, 5) + field(8, b"Example")
        geo = field(1, pair(10, 11)) + field(2, pair(400, 45)) + field(3, 3) + field(4, 0.0)
        table = field(1, field(1, geo) + field(2, link(95)) + field(5, 0)) + field(2, link(105))
        model += field(49, link(106))
        sidecar = field(1, 2) + field(2, 5) + field(3, 1)
        meta += field(
            3,
            link(110)
            + field(2, b"CalculationEngine")
            + uid_entry(100)
            + uid_entry(105)
            + uid_entry(106),
        )
        z.writestr(
            CALC,
            encode(
                [
                    new_record(100, 6000, table),
                    new_record(105, 6001, model, field(5, vint(106))),
                    new_record(106, 6305, sidecar),
                ]
            ),
        )
        z.writestr(DOC, encode(doc))
        z.writestr(
            STYLES,
            encode(
                [
                    new_record(40, 401, b""),
                    new_record(41, 3016, field(1, field(2, b"image-0-imageStyle"))),
                ]
            ),
        )
        z.writestr(META, encode([new_record(0, 11006, meta)]))
        z.writestr("Data/untouched", b"keep")
    state = Mock(return_value=("open", -1, "1", "3"))

    def commit(_helper, p, candidate, old, new):
        assert old == _sha(p) and new == _sha(candidate)
        with ZipFile(candidate) as z:
            deck = Deck(z)
            state.return_value = ("open", -1, str(deck.order.index(80) + 1), str(len(deck.order)))
            assert z.read("Data/untouched") == b"keep"
        candidate.replace(p)

    monkeypatch.setattr(api, "render_pages", Mock(return_value=[]))
    monkeypatch.setattr(api, "_state", state)
    monkeypatch.setattr(api, "_compile", lambda _: Path("helper"))
    monkeypatch.setattr(api, "_commit", Mock(side_effect=commit))
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    return path


def apply(path, *ops):
    result = api.execute(str(path), ops=list(ops), expected=_sha(path), dry=False)
    assert result["changed"] and result["verified"] and _sha(path) == result["sha256"]
    return result


async def test_stdio_handlers_and_preview(example):
    server = KeynoteMCPServer()
    path = str(example)
    reply = await server._dispatch("inspect_native_deck", dict(file_path=path, slide_number=3))
    info = json.loads(reply[0].text)
    assert info["selected_slide_id"] == 80 and info["deck"]["slide_count"] == 3
    assert info["page"]["tables"][0]["cells"] == [["Same", "Same", 12, True, None]]
    args = dict(
        file_path=path,
        operations=[dict(op="add_slide", position=1)],
        expected_sha256=info["sha256"],
    )
    reply = await server._dispatch("edit_native_deck", args)
    plan = json.loads(reply[0].text)
    assert not plan["changed"] and plan["deck"]["slide_count"] == 4
    assert _sha(example) == info["sha256"]
    api._commit.assert_not_called()


def test_slide_tree_and_selection(example):
    result = apply(
        example,
        dict(op="reorder_slides", slide_ids=[95, 90, 80]),
        dict(op="move_slide", slide_id=80, position=2),
        dict(op="duplicate_slide", slide_id=80),
        dict(op="delete_slide", slide_id=90),
        dict(op="add_slide", slide_id=80, position=1),
        dict(op="set_slide_skipped", slide_id=95, skipped=True),
    )
    with ZipFile(example) as z:
        deck = Deck(z)
        assert deck.order == [
            result["results"][4]["slide_id"],
            95,
            80,
            result["results"][2]["slide_id"],
        ]
        assert 90 not in deck.comps and slide_name(90) not in z.namelist()
        assert refs(deck.show) == [deck.nodes[i].uid for i in deck.order]
        assert deck.summary()["slides"][1]["skipped"]
    api._commit.assert_called_once()


@pytest.mark.parametrize(
    "op",
    [
        dict(op="delete_slide", slide_id=80),
        dict(op="move_slide", slide_id=80, position=9),
        dict(op="delete_slide", slide_id=404),
        dict(op="duplicate_slide", slide_id=404),
        dict(op="reorder_slides", slide_ids=[80, 90, 90]),
        dict(op="edit_image", slide_id=90, id=41, width=44),
        dict(op="edit_table", slide_id=90, id=100, x=38),
        dict(
            op="edit_table",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=1, expected="Old", value="R")],
        ),
        dict(
            op="edit_table",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=5, expected="Same", value="R")],
        ),
        dict(
            op="edit_table",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=3, expected=12, value="R")],
        ),
        dict(op="activate"),
        dict(op="add_slide", activate=True),
    ],
)
def test_invalid_batch_never_writes(example, op):
    before = _sha(example)
    with pytest.raises(ValueError, match="Operation 2"):
        apply(example, dict(op="add_slide"), op)
    assert before == _sha(example)
    api._commit.assert_not_called()


def test_stale_and_post_write_guard(example):
    with pytest.raises(ValueError, match="Stale"):
        api.execute(str(example), ops=[dict(op="add_slide")], expected="stale", dry=False)
    api._commit.assert_not_called()
    initial = api._state.return_value
    api._state.side_effect = [initial] * 3 + [ValueError("closed")]
    reply = api.execute(str(example), ops=[dict(op="add_slide")], expected=_sha(example), dry=False)
    assert reply["changed"] and not reply["verified"] and "warning" in reply
    api._commit.assert_called_once()


def test_table_text_numbers_and_geometry(example):
    cells = [
        dict(row=1, column=j, expected=a, value=b)
        for j, a, b in [(1, "Same", "独立"), (3, 12, -1.25), (4, True, False)]
    ]
    result = apply(
        example,
        dict(
            op="edit_table",
            slide_id=95,
            id=100,
            cells=cells,
            x=100,
            column_widths=[dict(index=1, points=90)],
            row_heights=[dict(index=1, points=48)],
        ),
    )
    t = result["pages"][0]["tables"][0]
    assert t["cells"] == [["独立", "Same", -1.25, False, None]]
    assert t["read_only_cells"] == [[1, 5]] and (t["x"], t["width"], t["height"]) == (100, 410, 48)
    result = apply(
        example,
        dict(
            op="edit_table",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=1, expected="独立", value="Final")],
        ),
    )
    assert result["pages"][0]["tables"][0]["cells"][0][:2] == ["Final", "Same"]


@pytest.mark.parametrize("value", [0, 1.25, -4.7, 1e-23, 1e90])
def test_decimal_round_trip(value):
    assert decimal_value(number128(value)) == value


def test_images_and_independent_resource_copy(example, tmp_path, monkeypatch):
    p = tmp_path / "i.png"
    p.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    mock = Mock(return_value=CompletedProcess([], 0, "pixelWidth: 140\npixelHeight: 70\n", ""))
    monkeypatch.setattr(deck_images.subprocess, "run", mock)
    image = apply(
        example, dict(op="add_image", slide_id=90, x=10, y=20, width=90, image_path=str(p))
    )["results"][0]
    assert image["height"] == 45
    duplicate = apply(example, dict(op="duplicate_slide", slide_id=90))
    page = duplicate["pages"][0]
    copied = page["images"][0]
    assert copied["id"] != image["id"] and copied["filename"] == image["filename"]
    with ZipFile(example) as z:
        deck = Deck(z)
        ids = {r.uid for r in deck.page(90)}
        for r in deck.page(page["slide_id"]):
            assert not ids.intersection(refs(r))
            if r.kind == 3005:
                assert integer(one(one(r.body, 1), 2)) == page["slide_id"]
    p.write_bytes(b"\xff\xd8\xfffixture\xff\xd9")
    apply(
        example,
        dict(op="replace_image", slide_id=90, id=image["id"], image_path=str(p), height=80),
        dict(op="edit_image", slide_id=90, id=image["id"], x=25),
    )
    apply(example, dict(op="delete_image", slide_id=90, id=image["id"]))
    with ZipFile(example) as z:
        assert z.read("Data/" + copied["filename"]).endswith(b"fixture")
        assert "Data/" + image["filename"] in z.namelist()
    apply(example, dict(op="delete_slide", slide_id=page["slide_id"]))
    with ZipFile(example) as z:
        assert "Data/" + copied["filename"] not in z.namelist()


def test_strong_data_map_reference_and_duplicate_asset_guard():
    from keynote_mcp.utils.equation_archive import validate_metadata

    data = field(4, link(7) + field(2, b"x" * 20))
    meta = new_record(2, 11006, link(100) + field(10, link(98)) + data, field(5, vint(98)))
    records = [meta, new_record(98, 11015, b"")]
    validate_metadata(records)
    meta.update(link(200) + field(10, link(200)) + data)
    with pytest.raises(ValueError, match="metadata map"):
        validate_metadata(records)
    meta.update(link(200) + field(10, link(98)) + data + field(4, link(8) + field(2, b"x" * 20)))
    with pytest.raises(ValueError, match="Duplicate resource"):
        validate_metadata(records)


def test_same_image_reuses_one_asset(example, tmp_path, monkeypatch):
    img = tmp_path / "img.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nplaceholder")
    monkeypatch.setattr(
        deck_images.subprocess,
        "run",
        Mock(return_value=CompletedProcess([], 0, "pixelWidth: 10\npixelHeight: 5\n", "")),
    )
    add = dict(op="add_image", slide_id=90, x=0, y=0, image_path=str(img))
    results = apply(example, add, dict(add, x=30))["results"]
    assert results[0]["filename"] == results[1]["filename"]
    with ZipFile(example) as z:
        deck = Deck(z)
        assert len(list(values(deck.meta.body, 4))) == 1
        assert len(list(values(one(deck.comps[90], 7), 2))) == 2
    apply(example, dict(op="delete_image", slide_id=90, id=results[0]["id"]))
    with ZipFile(example) as z:
        assert "Data/" + results[1]["filename"] in z.namelist()


def test_render_failure_blocks_commit(example, monkeypatch):
    before = _sha(example)
    monkeypatch.setattr(api, "render_pages", Mock(side_effect=ValueError("Renderer unavailable")))
    with pytest.raises(ValueError, match="Renderer unavailable"):
        apply(example, dict(op="add_slide"))
    assert _sha(example) == before
    api._commit.assert_not_called()


async def test_file_only_export(example, monkeypatch, tmp_path):
    from keynote_mcp.tools import slide_preview

    before = _sha(example)

    def fake(cmd, **kwargs):
        assert cmd[:3] == ["/usr/bin/qlmanage", "-p", "-o"]
        with ZipFile(cmd[4]) as z:
            d = Deck(z)
            assert [i["skipped"] for i in d.summary()["slides"]] == [True, False, True]
        output = Path(cmd[3]) / "preview.key.qlpreview"
        output.mkdir()
        (output / "Preview.html").write_text('<img src="Attachment5.pdf">')
        (output / "Attachment5.pdf").write_bytes(b"%PDF-1.7\n%%EOF")

    monkeypatch.setattr(slide_preview.subprocess, "run", fake)
    target = tmp_path / "export.pdf"
    args = dict(file_path=str(example), slide_number=2, output_path=str(target))
    result = await KeynoteMCPServer()._dispatch("export_native_slide", args)
    assert json.loads(result[0].text)["sha256"] == before == _sha(example)
    assert target.read_bytes().startswith(b"%PDF-")
    with pytest.raises(ValueError, match="new PDF"):
        slide_preview.export_page(**args)


async def test_saved_only_is_explicit_and_never_opens_or_replaces(example, tmp_path):
    server = KeynoteMCPServer()
    reply = await server._dispatch(
        "inspect_native_deck", dict(file_path=str(example), saved_only=True)
    )
    info = json.loads(reply[0].text)
    assert info["document_id"] is None
    output = tmp_path / "separate.key"
    op = dict(
        file_path=str(example),
        operations=[dict(op="add_slide")],
        expected_sha256=info["sha256"],
        output_path=str(output),
    )
    await server._dispatch("edit_native_deck", op)
    assert not output.exists()
    result = await server._dispatch("edit_native_deck", dict(op, dry_run=False))
    reply = json.loads(result[0].text)
    assert reply["verified"] and not reply["changed"]
    assert _sha(example) == info["sha256"] and _sha(output) == reply["output_sha256"]
    with pytest.raises(ValueError, match=r"new \.key"):
        await server._dispatch("edit_native_deck", dict(op, dry_run=False))
    api._commit.assert_not_called()
    api._state.assert_not_called()


def test_live_reload_waits_for_native_count_and_position(example):
    before = api._state.return_value
    api._state.side_effect = [before] * 4 + [("open", -1, "2", "3"), ("open", -1, "2", "4")]
    result = apply(example, dict(op="add_slide", position=1))
    assert result["verified"]
    assert api._state.call_count == 6
    api._commit.assert_called_once()


def test_native_count_never_updates_does_not_reapply(example):
    before = api._state.return_value
    api._state.side_effect = lambda *_: before
    result = api.execute(
        str(example), ops=[dict(op="add_slide")], expected=_sha(example), dry=False
    )
    assert result["changed"] and not result["verified"] and "warning" in result
    api._commit.assert_called_once()


def test_stale_native_count_blocks_commit(example):
    api._state.return_value = ("open", -1, "1", "2")
    with pytest.raises(ValueError, match="still loading"):
        apply(example, dict(op="add_slide"))
    api._commit.assert_not_called()


def plan(path, *ops):
    return api.execute(str(path), ops=list(ops), expected=_sha(path))


def new_table(**kwargs):
    return dict(
        dict(
            op="add_table",
            slide_id=90,
            alias="t",
            rows=3,
            columns=3,
            x=15,
            y=25,
            header_rows=1,
            values=[["Label", "N", None], ["A", 12, True]],
        ),
        **kwargs,
    )


def test_table_batch_preview_never_starts_keynote(example, monkeypatch):
    worker = Mock(side_effect=AssertionError("Unexpected launch"))
    monkeypatch.setattr(api, "serialize", worker)
    result = plan(
        example,
        new_table(),
        dict(
            op="style_table",
            slide_id=90,
            id="t",
            range="a1:c1",
            fill="#184062",
            text_color="#FFFFFF",
            font_name="Helvetica",
            font_size=20,
            alignment="center",
            vertical_alignment="top",
            wrap=True,
        ),
        dict(op="insert_rows", slide_id=90, id="t", index=2, count=2, points=60),
        dict(op="delete_rows", slide_id=90, id="t", index=3),
        dict(op="insert_columns", slide_id=90, id="t", index=4, points=200),
        dict(op="delete_columns", slide_id=90, id="t", index=3),
        dict(
            op="set_table_cells",
            slide_id=90,
            id="t",
            cells=[dict(row=2, column=3, expected=None, value=4.5)],
        ),
    )
    t = result["pages"][0]["tables"][0]
    assert t["row_heights"] == [44, 60, 44, 44] and t["column_widths"] == [160, 160, 200]
    assert t["cells"] == [["Label", "N", None], [None, None, 4.5], ["A", 12, None], [None] * 3]
    assert result["dry_run"] and not result["changed"] and t["id"] is None
    worker.assert_not_called()
    api._commit.assert_not_called()


def test_table_slide_preview_preserves_identity(example):
    preview = plan(
        example,
        dict(op="duplicate_slide", slide_id=95, position=1),
        dict(op="delete_slide", slide_id=95),
    )
    assert [s["slide_id"] for s in preview["deck"]["slides"]] == [None, 80, 90]
    table = preview["pages"][0]["tables"][0]
    assert table["id"] is None and table["cells"] == [["Same", "Same", 12, True, None]]
    assert preview["selected_slide_id"] == 80
    api._commit.assert_not_called()


@pytest.mark.parametrize(
    "op",
    [
        new_table(rows=True),
        new_table(header_columns=3),
        new_table(columns=101),
        new_table(values=[["=1+2"]]),
        new_table(values=[[float("inf")]]),
        new_table(values=[[""]]),
        new_table(values=[[1, 2, 3, 4]]),
        new_table(slide_id=95, name="example"),
        new_table(alias="bad\nname"),
        dict(op="insert_columns", slide_id=95, id=100, index=7),
        dict(op="style_table", slide_id=95, id=100, range="A1"),
        dict(op="style_table", slide_id=95, id=100, range="A1", fill="red"),
        dict(op="style_table", slide_id=95, id=100, range="A1:C2", font_size=20),
        dict(op="style_table", slide_id=95, id=100, range="C1:A1", font_size=20),
        dict(op="style_table", slide_id=95, id=100, range="A1;B1", font_size=20),
        dict(op="style_table", slide_id=95, id=100, range="A1", wrap=1),
        dict(op="style_table", slide_id=95, id=100, range="A1", alignment="bad"),
        dict(
            op="set_table_cells",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=5, expected=None, value=1)],
        ),
        dict(
            op="set_table_cells",
            slide_id=95,
            id=100,
            cells=[dict(row=1, column=4, expected=1, value=2)],
        ),
        dict(op="set_table_cells", slide_id=90, id=100, cells=[]),
    ],
)
def test_invalid_table_step_fails_before_staging(example, op, monkeypatch):
    before = _sha(example)
    worker = Mock()
    monkeypatch.setattr(api, "serialize", worker)
    with pytest.raises(ValueError, match="Operation 1"):
        apply(example, op)
    assert before == _sha(example)
    worker.assert_not_called()
    api._commit.assert_not_called()


@pytest.mark.parametrize(
    "step",
    [
        new_table(),
        dict(op="add_slide"),
        dict(op="delete_slide", slide_id=80),
        dict(op="delete_rows", slide_id=90, id="t", index=2, count=2),
        dict(op="insert_columns", slide_id=90, id="t", index=5),
        dict(op="insert_rows", slide_id=95, id="t", index=1),
        dict(op="insert_rows", slide_id=90, id="t", index=0),
        dict(op="insert_rows", slide_id=90, id="t", index=1, count=0),
        dict(op="delete_columns", slide_id=90, id="t", index=3, count=2),
    ],
)
def test_table_batch_rejects_invalid_second_step(example, step):
    with pytest.raises(ValueError, match="Operation 2"):
        plan(example, new_table(), step)


def test_table_worker_cannot_commit_an_unmodified_copy_for_structural_edits(example, monkeypatch):
    def ignore_job(source, dest, digest, job):
        assert str(source) not in json.dumps(job) and digest == _sha(source)
        dest.write_bytes(source.read_bytes())

    monkeypatch.setattr(api, "serialize", ignore_job)
    for op in (
        new_table(),
        dict(op="delete_slide", slide_id=95),
        dict(op="duplicate_slide", slide_id=95),
    ):
        with pytest.raises(ValueError, match=r"number of native tables|count mismatch"):
            apply(example, op)
    api._commit.assert_not_called()


def test_table_staging_temporary_copy_and_cleanup(example, monkeypatch):
    from keynote_mcp.utils import table_stage

    folders = []

    def run(command, *, cwd, **kwargs):
        assert (cwd / "Stage.key").read_bytes() == example.read_bytes()
        assert str(example) not in str(command)
        if "input" in kwargs:
            folders.append(cwd)
            assert json.loads(kwargs["input"])["steps"][0]["page"] == 3
        return CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(table_stage.subprocess, "run", run)
    result = apply(
        example, dict(op="style_table", slide_id=95, id=100, range="A1:B1", font_size=24)
    )
    assert result["results"][0]["id"] == 100 and len(folders) == 1 and not folders[0].exists()
    api._commit.assert_called_once()


def test_table_worker_failure_never_commits(example, monkeypatch):
    from keynote_mcp.utils import table_stage

    monkeypatch.setattr(
        table_stage.subprocess,
        "run",
        Mock(return_value=CompletedProcess([], 1, b"", b"Isolation lost")),
    )
    with pytest.raises(ValueError, match="Isolation lost"):
        apply(example, new_table())
    api._commit.assert_not_called()


def test_auto_play_never_opens_in_a_worker(example):
    with ZipFile(example) as z:
        deck = Deck(z)
        deck.show.update(deck.show.body + field(18, 1))
        with pytest.raises(ValueError, match="plays on open"):
            api.TablePlan(deck, [new_table()], 80)


def test_native_table_dimensions_follow_the_actual_grid(example, monkeypatch):
    from keynote_mcp.utils.deck_tables import Table

    monkeypatch.setattr(Table, "dimensions", lambda _, axis: [90] * 5 if axis == "column" else [52])
    result = api.execute(str(example), page=3)
    t = result["page"]["tables"][0]
    assert (t["width"], t["height"]) == (450, 52)
    assert t["protected_cells"] == [[1, 5]]


def test_table_state_change_during_staging_blocks_commit(example, monkeypatch):
    def switched(source, dest, *_):
        dest.write_bytes(source.read_bytes())
        api._state.return_value = ("open", -1, "2", "3")

    monkeypatch.setattr(api, "serialize", switched)
    with pytest.raises(ValueError, match="Selection changed"):
        apply(example, dict(op="style_table", slide_id=95, id=100, range="A1", fill="#445566"))
    api._commit.assert_not_called()


@pytest.mark.parametrize("value", [True, False])
def test_keynote_boolean_storage_and_number_coercion(example, value):
    with ZipFile(example) as z:
        deck = Deck(z)
        from keynote_mcp.utils.table_plan import table_records

        t = table_records(deck, 95)[0]
        raw = bytes.fromhex("050600000000000002100400") + struct.pack("<d", float(value))
        assert t.value(raw) is value
        plan = api.TablePlan(
            deck, [dict(op="style_table", slide_id=95, id=100, range="A1", font_size=18)], 80
        )
        plan.tables[95][0]["cells"][0][3] = 1.0
        with pytest.raises(ValueError, match="data differs"):
            api.confirm(plan, deck)


def cell_op(op, **kw):
    return dict(op=op, slide_id=90, id="t", **kw)


def equation(source, expected=None, row=3, column=3):
    return cell_op(
        "set_table_formula", row=row, column=column, formula=source, expected_formula=expected
    )


def test_merge_and_formula_preview_is_local(example, monkeypatch):
    worker = Mock(side_effect=AssertionError("unexpected worker"))
    monkeypatch.setattr(api, "serialize", worker)
    add = new_table(values=[["Heading"], [2, 4]])
    result = plan(example, add, cell_op("merge_cells", range="a1:c1"), equation("=SUM(A2:B2)"))
    t = result["pages"][0]["tables"][0]
    assert t["merged_ranges"] == ["A1:C1"] and t["formula_cells"] == [[3, 3]]
    assert result["results"][-1]["formula"] == "=SUM(A2:B2)"
    assert result["dry_run"]
    worker.assert_not_called()
    api._commit.assert_not_called()


def test_split_formula_replace_and_clear(example):
    result = plan(
        example,
        new_table(values=[]),
        cell_op("merge_cells", range="A2:B3"),
        cell_op("unmerge_cells", range="A2:B3"),
        equation("=1+1"),
        equation("=A2*B2", "=1+1"),
        equation(None, "=A2*B2"),
    )
    t = result["pages"][0]["tables"][0]
    assert t["merged_ranges"] == [] and t["formula_cells"] == []


@pytest.mark.parametrize(
    "ops",
    [
        [cell_op("merge_cells", range="A1:C1")],
        [cell_op("merge_cells", range="A1:A2")],
        [cell_op("merge_cells", range="A3")],
        [cell_op("merge_cells", range="B3:D3")],
        [cell_op("unmerge_cells", range="A3:C3")],
        [cell_op("merge_cells", range="A3:B3"), cell_op("merge_cells", range="B3:C3")],
        [cell_op("merge_cells", range="A3:B3"), equation("=1+1", column=2)],
        [cell_op("merge_cells", range="A3:B3"), cell_op("insert_rows", index=6)],
        [equation("=C3+1")],
        [equation("=SUM(A3:C3)")],
        [equation("=SUM(B2:C4)")],
        [equation("=A1::A2")],
        [equation("=1+1", row=True)],
        [equation("=A1", row=1, column=2)],
        [equation("SUM(A1:B2)")],
        [equation("=SUM(A1:B2")],
        [equation('=HYPERLINK("url")')],
        [equation("=UNKNOWN(A1)")],
        [equation("=A1", expected="=1")],
        [equation(None)],
        [equation("=1"), equation("=2")],
        [equation("=1"), cell_op("merge_cells", range="B3:C3")],
        [
            equation("=A1"),
            cell_op("set_table_cells", cells=[dict(row=3, column=3, expected=None, value=9)]),
        ],
    ],
)
def test_invalid_cell_edit_never_commits(example, monkeypatch, ops):
    worker = Mock()
    monkeypatch.setattr(api, "serialize", worker)
    before = _sha(example)
    with pytest.raises(ValueError, match="Operation"):
        apply(example, new_table(), *ops)
    worker.assert_not_called()
    api._commit.assert_not_called()
    assert _sha(example) == before


def test_native_merge_store_and_formula_error():
    from keynote_mcp.utils.table_cells import merged_ranges, validate_formula_positions

    tract = field(3, field(1, 25) + field(2, 27)) + field(4, field(1, 2))
    node = field(1, 67) + field(40, tract)
    pair = field(2, field(1, field(1, node)))
    model = field(47, field(2, field(3, pair)))
    assert merged_ranges(model, b"", 5, 28) == ["Z3:AB3"]
    with pytest.raises(ValueError, match="geometry"):
        merged_ranges(model, b"", 5, 27)
    data = dict(
        merged_ranges=[],
        formula_cells=[[1, 1]],
        formula_results=[dict(row=1, column=1, error=True)],
    )
    with pytest.raises(ValueError, match="produced an error"):
        validate_formula_positions(data, data)
    with pytest.raises(ValueError, match="positions"):
        validate_formula_positions({}, data)
    with pytest.raises(ValueError, match="merged ranges"):
        validate_formula_positions(dict(merged_ranges=["A1:C1"]), data)


def test_source_reads_are_opt_in_and_page_scoped(example, monkeypatch):
    from keynote_mcp.utils import table_stage

    def fake(command, **kwargs):
        if "input" in kwargs:
            job = json.loads(kwargs["input"])
            assert job["queries"] == [dict(page=3, name="Example", row=1, column=5)]
            assert "steps" not in job and str(example) not in str(job)
        return CompletedProcess(command, 0, b'["=SUM(A1:D1)"]', b"")

    worker = Mock(side_effect=fake)
    monkeypatch.setattr(table_stage.subprocess, "run", worker)
    before = _sha(example)
    with pytest.raises(ValueError, match="slide_number"):
        api.execute(str(example), saved_only=True, include_formulas=True)
    info = api.execute(str(example), page=3, saved_only=True)
    assert "formula" not in info["page"]["tables"][0]["formula_results"][0]
    worker.assert_not_called()
    info = api.execute(str(example), page=3, saved_only=True, include_formulas=True)
    assert info["page"]["tables"][0]["formula_results"][0]["formula"] == "=SUM(A1:D1)"
    assert worker.call_count == 2 and _sha(example) == before
    api._commit.assert_not_called()


def border(**kwargs):
    return dict(
        dict(
            op="set_table_borders",
            slide_id=95,
            id=100,
            range="A1:E1",
            edge="bottom",
            style="dashed",
        ),
        **kwargs,
    )


def test_direct_border_roundtrip_preserves_adjacent_runs(example, monkeypatch):
    worker = Mock(side_effect=AssertionError("unexpected worker"))
    monkeypatch.setattr(api, "serialize", worker)
    before = plan(example, border(color="#a04433", width=4))
    assert before["pages"][0]["tables"][0]["border_runs"][0]["color"] == "#A04433"
    apply(example, border(color="#a04433", width=4))
    result = apply(example, border(range="B1:D1", style="dotted", width=2))
    data = result["pages"][0]["tables"][0]
    assert [(b["start"], b["count"], b["style"]) for b in data["border_runs"]] == [
        (1, 1, "dashed"),
        (2, 3, "dotted"),
        (5, 1, "dashed"),
    ]
    apply(example, border(range="C1", style="none"), border(edge="outside", style="solid"))
    data = api.execute(str(example), page=3)["page"]["tables"][0]
    assert len(data["border_runs"]) == 4 and all(b["style"] == "solid" for b in data["border_runs"])
    assert data["cells"][0] == ["Same", "Same", 12, True, None]
    assert apply(example, border(edge="all"))["results"][0]["segments"] == 8
    worker.assert_not_called()


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(width=0),
        dict(width=True),
        dict(edge="bad"),
        dict(style="none", color="#ffffff"),
        dict(style="bad"),
        dict(range="C2"),
        dict(range="A1", edge="inside"),
        dict(color="white"),
    ],
)
def test_bad_borders_fail_closed(example, kwargs):
    with pytest.raises(ValueError, match="Operation"):
        apply(example, border(**kwargs))
    api._commit.assert_not_called()


def test_formula_table_resize_dry_run_shifts_protection(example, monkeypatch):
    worker = Mock(side_effect=AssertionError("preview opened Keynote"))
    monkeypatch.setattr(api, "serialize", worker)
    insert = dict(op="insert_columns", slide_id=95, id=100, index=1, count=2)
    result = plan(example, insert)
    t = result["pages"][0]["tables"][0]
    assert t["columns"] == 7 and t["formula_cells"] == [[1, 7]]
    with pytest.raises(ValueError, match="formula cell"):
        plan(
            example,
            insert,
            dict(
                op="set_table_cells",
                slide_id=95,
                id=100,
                cells=[dict(row=1, column=7, expected=None, value=14)],
            ),
        )
    with ZipFile(example) as z:
        table_plan = api.TablePlan(Deck(z), [insert], 80)
    pair = table_plan.job["steps"][0]["references"][0]
    assert (pair["from"], pair["to"], pair["local"]) == ("E1", "G1", True)
    worker.assert_not_called()


def test_cross_slide_merge_and_resize_with_new_aliases(example):
    steps = [
        new_table(name="Inputs", values=[["Group"], [12, 4], [8, 3]]),
        cell_op("merge_cells", range="A1:C1"),
        equation("=SUM(A2:B2)", row=2),
        new_table(slide_id=80, name="Totals", alias="out", values=[]),
        dict(
            op="set_table_formula",
            slide_id=80,
            id="out",
            row=2,
            column=2,
            formula="=SUM(Inputs::B2:B3)",
            expected_formula=None,
        ),
        cell_op("insert_columns", index=2),
    ]
    result = plan(example, *steps)
    source = next(p for p in result["pages"] if p["slide_id"] == 90)["tables"][0]
    assert source["merged_ranges"] == ["A1:D1"] and source["formula_cells"] == [[2, 4]]
    with ZipFile(example) as z:
        batch = api.TablePlan(Deck(z), steps, 80)
    edit = batch.steps[-1]
    assert edit["split_ranges"] == ["A1:C1"] and edit["restore_ranges"] == ["A1:D1"]
    assert any(
        not x["local"] and x["page"] == 1 and x["name"] == "Totals" for x in edit["references"]
    )
    api._commit.assert_not_called()


def test_worker_reference_mismatch_blocks_commit(example, monkeypatch):
    before = _sha(example)
    monkeypatch.setattr(api, "serialize", Mock(return_value=["=A1", "=A1"]))
    with pytest.raises(ValueError, match="adjustment"):
        apply(example, dict(op="insert_columns", slide_id=95, id=100, index=1))
    assert before == _sha(example)
    api._commit.assert_not_called()
