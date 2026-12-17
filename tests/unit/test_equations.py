"""Exercise the same archive paths as real files without shipping Keynote assets."""

import json
from zipfile import ZipFile

import pytest

from keynote_mcp.server import KeynoteMCPServer
from keynote_mcp.utils import equation_archive as archive
from keynote_mcp.utils.equation_renderer import render
from keynote_mcp.utils.iwa import (
    compress,
    decompress,
    encode,
    field,
    integer,
    one,
    replace,
    values,
    vint,
)


@pytest.fixture
def blank(tmp_path, monkeypatch):
    # Deliberately put the lower-numbered slide second. Include a regular image.
    path = tmp_path / "blank.key"
    rec = archive.new_record
    tree = field(2, field(1, 3)) + field(2, field(1, 4))
    doc = [
        rec(2, 2, field(3, tree)),
        rec(3, 4, field(2, field(1, 80))),
        rec(4, 4, field(2, field(1, 30))),
    ]
    meta = field(1, 100) + field(10, field(1, 100)) + field(4, field(1, 5))
    meta += field(3, field(1, 45) + field(2, b"DocumentStylesheet"))
    style = rec(47, 3016, field(1, field(2, b"equation-0-imageStyle")))
    with ZipFile(path, "w") as z:
        for sid in (30, 80):
            meta += field(3, field(1, sid) + archive.uid_entry(sid))
            slide = rec(sid, 5, field(7, field(1, sid + 1)), field(5, vint(sid + 1)))
            image = rec(sid + 1, 3005, field(11, field(1, 5)))
            z.writestr(archive.slide_name(sid), encode([slide, image]))
        z.writestr(archive.DOC, encode(doc))
        z.writestr(archive.META, encode([rec(1, 11006, meta)]))
        z.writestr(archive.STYLES, encode([style]))
        z.writestr("Data/original.pdf", b"keep intact")

    def fake_render(source, font, size, rgba):
        return b"%PDF-" + source.encode(), float(len(source) * 10), 30.0, 4.0

    monkeypatch.setattr(archive, "render", fake_render)
    return path


async def test_saved_equation_dispatch(blank, tmp_path):
    server = KeynoteMCPServer()

    async def run(name, **kwargs):
        result = await server._dispatch(name, kwargs)
        return json.loads(result[0].text)

    initial = blank.read_bytes()
    assert (await run("list_equations", file_path=str(blank)))["equations"] == []
    draft = tmp_path / "added.key"
    new = await run(
        "add_equation",
        file_path=str(blank),
        slide_number=1,
        source="x",
        output_path=str(draft),
        x=106,
        y=208,
        font_size=40,
    )
    assert blank.read_bytes() == initial
    eq = new["equation"]
    assert eq["placement"] == "floating"
    assert eq["font_size"] == 40
    assert (eq["x"], eq["y"]) == (106, 208)
    assert (await run("list_equations", file_path=str(draft), slide_number=2))["equations"] == []
    target = dict(file_path=str(draft), slide_number=1, object_id=eq["object_id"])
    assert (await run("get_equation", **target))["equations"] == [eq]
    output = tmp_path / "edited.key"
    edit_args = dict(**target, output_path=str(output), source="x^2")
    with pytest.raises(ValueError, match="changed"):
        await run("edit_equation", **edit_args, expected_source="wrong")
    assert not output.exists()
    result = await run("edit_equation", **edit_args, expected_source="x")
    assert result["equation"] == {**eq, "source": "x^2", "width": 30.0}
    with pytest.raises(ValueError, match="never overwritten"):
        await run("edit_equation", **edit_args, expected_source="x")
    with ZipFile(output) as saved, ZipFile(draft) as original:
        assert original.read("Data/equation-6.pdf") == b"%PDF-x"
        assert saved.read("Data/equation-6.pdf") == b"%PDF-x^2"
        assert saved.read("Data/original.pdf") == b"keep intact"
        assert saved.read(archive.slide_name(30)) == original.read(archive.slide_name(30))
        assert saved.read(archive.slide_name(80)) != original.read(archive.slide_name(80))
    with pytest.raises(ValueError, match="one native"):
        await run("get_equation", **{**target, "object_id": 81})


def test_inline_dual_source_and_shared_resource_guard(blank, tmp_path):
    first = tmp_path / "first.key"
    info = archive.process(str(blank), 1, source="x", output_path=str(first))["equation"]
    with ZipFile(first) as z:
        parts = archive.part(z, archive.slide_name(80))
        eq = next(r for r in parts if r.uid == info["object_id"])
        text = archive.new_record(98, 2001, b"")
        parts.append(text)
        drawable = replace(one(eq.body, 1), 2, field(1, text.uid))
        eq.update(replace(eq.body, 1, drawable) + field(100, b"x"))
        meta = archive.single(archive.part(z, archive.META), 11006)
        dest = tmp_path / "inline.key"
        with ZipFile(dest, "w") as out:
            for item in z.namelist():
                out.writestr(
                    item, encode(parts) if item == archive.slide_name(80) else z.read(item)
                )
    with ZipFile(dest) as z:
        assert archive.inventory(z)[0]["placement"] == "inline"
        original = meta.body
        other = field(1, 30) + field(7, field(1, 6) + field(2, field(1, 25)))
        meta.update(original + field(3, other))
        with pytest.raises(ValueError, match="Shared"):
            archive.edit(z, parts, meta, 1, eq.uid, "x", "y")
        meta.update(original)
        archive.edit(z, parts, meta, 1, eq.uid, "x", "y")
        assert one(eq.body, 100) == one(eq.body, 103) == b"y"
        assert integer(one(eq.body, 11)) == 6


@pytest.mark.parametrize("size", [1, 60, 61, 256, 32768, 65537])
def test_snappy_round_trip(size):
    data = b"a" * size
    assert decompress(compress(data)) == data


def test_snappy_copies_and_truncation():
    # Literal "ab", then a six-byte copy from distance two.
    chunk = bytes([8, 4, 97, 98, 22, 2, 0])
    framed = bytes([0, len(chunk), 0, 0]) + chunk
    assert decompress(framed) == b"abababab"
    with pytest.raises(ValueError):
        decompress(framed[:-1])
    with pytest.raises(ValueError):
        decompress(framed[:-2] + bytes([0, 0]))
    with pytest.raises(ValueError):
        one(field(1, b"x") + field(1, b"y"), 1)
    with pytest.raises(ValueError):
        list(values(b"\x0a\xff", 1))


@pytest.mark.parametrize(
    "invalid", ["", "<!DOCTYPE math><math/>", "<math><mi>", '<math src="file:///x"/>', "x\x00y"]
)
def test_renderer_input_rejected_before_launch(invalid):
    with pytest.raises(ValueError):
        render(invalid, "HelveticaNeue", 36, [0.0, 0.0, 0.0, 1.0])


def test_unsuffixed_slide_uses_embedded_id(blank, tmp_path):
    deck = tmp_path / "unsuffixed.key"
    with ZipFile(blank) as source, ZipFile(deck, "w") as dest:
        for name in source.namelist():
            target = "Index/Slide.iwa" if name == archive.slide_name(30) else name
            dest.writestr(target, source.read(name))
    out = tmp_path / "updated.key"
    archive.process(str(deck), 2, source="x", output_path=str(out))
    assert archive.process(str(out))["equations"][0]["slide_number"] == 2
    with ZipFile(out) as saved:
        with pytest.raises(ValueError, match="mismatched"):
            archive.slide_part(saved, 99)
