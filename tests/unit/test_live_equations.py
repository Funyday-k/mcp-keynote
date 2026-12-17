"""Live document selection and submission checks without driving the desktop."""

import json
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from keynote_mcp.server import KeynoteMCPServer
from keynote_mcp.utils import equation_archive as archive
from keynote_mcp.utils import live_equations as module
from keynote_mcp.utils.inline_equations import Insertion
from keynote_mcp.utils.iwa import encode, field, vint


@pytest.fixture
def deck(tmp_path):
    path = tmp_path / 'open "文稿".key'
    path.write_bytes(b"saved state")
    return str(path)


@pytest.fixture
def session(monkeypatch):
    runner = Mock(return_value="id-123|-1|3||")
    bridge = Mock(return_value={"verified": True})
    monkeypatch.setattr(module.AppleScriptRunner, "run", runner)
    monkeypatch.setattr(module, "_change", bridge)
    return runner, bridge


@pytest.mark.parametrize(
    ("operation", "kwargs"),
    [
        ("edit", dict(target="box:1", source="x", expected_source="y")),
        ("edit", dict(target="inline:1:1", source="x")),
        ("get", dict(target="floating:0")),
        ("get", dict(target="inline:1")),
        ("add", dict(target="box:1", source="x")),
        ("add", dict(target="box:1", source="x", anchor="\ufffc")),
        ("add", dict(target="box:1", source="x", anchor="a", mode="bogus")),
        ("add", dict(target="floating", source="x", anchor="a")),
        ("add", dict(target="floating", source="x", x=40)),
        ("add", dict(target="box:2", source="x", x=40, y=0, anchor="value")),
        ("add", dict(target="floating", source="<!DOCTYPE math><math/>")),
        ("add", dict(target="floating", source=" ")),
    ],
)
def test_invalid_target_stops_before_automation(deck, session, operation, kwargs):
    with pytest.raises(ValueError):
        module.live(operation, deck, 1, **kwargs)
    for mock in session:
        mock.assert_not_called()


@pytest.mark.parametrize("mode", ["replace", "after", "before"])
async def test_inline_dispatch_no_output_copy(deck, session, mode, tmp_path):
    runner, bridge = session
    args = dict(
        file_path=deck,
        slide_number=2,
        target="box:4",
        mode=mode,
        anchor="锚点 😃",
        source=r"\Gamma_A",
    )
    res = await KeynoteMCPServer()._dispatch("add_live_equation", args)
    assert json.loads(res[0].text)["verified"]
    runner.assert_not_called()
    assert bridge.call_args.args[0]["mode"] == mode
    assert bridge.call_args.args[0]["anchor"] == args["anchor"]
    assert [p.read_bytes() for p in tmp_path.iterdir()] == [b"saved state"]


@pytest.fixture
def native(deck, monkeypatch):
    """Archive with styled text, an astral character, and a different current page."""
    rec = archive.new_record
    doc = [rec(2, 2, field(3, field(2, field(1, 3)))), rec(3, 4, field(2, field(1, 80)))]
    meta = field(1, 100) + field(10, field(1, 100)) + field(4, field(1, 5))
    meta += field(3, field(1, 45) + field(2, b"DocumentStylesheet"))
    meta += field(3, field(1, 80) + archive.uid_entry(80))
    style = rec(47, 3016, field(1, field(2, b"equation-0-imageStyle")))
    color = field(1, 1) + field(3, 0.0) + field(4, 0.0) + field(5, 0.5) + field(6, 1.0)
    font = field(3, 38.0) + field(5, b"HelveticaNeue") + field(7, color)
    text_style = rec(48, 2022, field(1, b"") + field(11, font))
    slide = rec(80, 5, field(7, field(1, 81)), field(5, vint(81)))
    shape = rec(81, 2011, field(1, field(1, field(5, 0))) + field(2, field(1, 82)))
    text = field(3, "🚀 [X] end".encode()) + field(
        5, field(1, field(1, 0) + field(2, field(1, 48)))
    )
    storage = rec(82, 2001, text, field(5, vint(48)))
    with ZipFile(deck, "w") as z:
        z.writestr(archive.DOC, encode(doc))
        z.writestr(archive.META, encode([rec(1, 11006, meta)]))
        z.writestr(archive.STYLES, encode([style, text_style]))
        z.writestr(archive.slide_name(80), encode([slide, shape, storage]))
    monkeypatch.setattr(
        archive, "render", lambda src, *args: (b"%PDF-" + src.encode(), 40.0, 30.0, 2.0)
    )
    monkeypatch.setattr(module, "_compile", lambda work: work / "coord")
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    runner = Mock(return_value="id-123|-1|3||")
    monkeypatch.setattr(module.AppleScriptRunner, "run", runner)

    def apply(binary, path, candidate, old, new):
        assert module._sha(path) == old
        assert module._sha(candidate) == new
        candidate.replace(path)

    commit = Mock(side_effect=apply)
    monkeypatch.setattr(module, "_commit", commit)
    return runner, commit


@pytest.mark.parametrize("mode", ["before", "after", "replace"])
def test_native_inline_roundtrip(native, deck, tmp_path, mode):
    _runner, commit = native
    out = module.live("add", deck, 1, target="box:1", mode=mode, anchor="[X]", source="x")
    assert out["verified"] and out["target"] == "inline:1:1"
    items = module._items(Path(deck), 1)
    assert items["inline:1:1"]["offset"] == (6 if mode == "after" else 3)
    assert items["box:1"]["value"] == Insertion(82, "[X]", mode).locate("🚀 [X] end")[0]
    assert archive.process(deck)["equations"][0]["font_size"] == 38
    second = module.live("add", deck, 1, target="box:1", mode="after", anchor="🚀", source="y")
    assert second["verified"]
    assert module.live("get", deck, 1, target="inline:1:2")["source"] == "x"
    changed = module.live("edit", deck, 1, target="inline:1:2", expected_source="x", source="z")
    assert changed["object_id"] == out["object_id"]
    assert module.live("get", deck, 1, target="inline:1:1")["source"] == "y"
    assert module.live("get", deck, 1, target="inline:1:2")["source"] == "z"
    assert commit.call_count == 3
    assert list(tmp_path.iterdir()) == [Path(deck)]


def test_native_float_insert_and_stale_edit(native, deck):
    _runner, commit = native
    out = module.live("add", deck, 1, target="floating", x=30, y=450, source="x")
    assert out["x"] == 30 and out["y"] == 450
    with pytest.raises(ValueError, match="mismatch"):
        module.live("edit", deck, 1, target="floating:1", source="y", expected_source="wrong")
    commit.assert_called_once()
    assert module.live("get", deck, 1, target="floating:1")["source"] == "x"


def test_conflicting_change_never_overwrites(native, deck):
    runner, commit = native
    runner.side_effect = ["id-123|-1|3||", "other|-1|3||"]
    with pytest.raises(ValueError, match="changed"):
        module.live("add", deck, 1, target="floating", source="x")
    commit.assert_not_called()


def test_missing_confirmation_after_write_never_retries(native, deck):
    runner, commit = native
    runner.side_effect = ["id-123|-1|3||", "id-123|-1|3||", ValueError("closed")]
    result = module.live("add", deck, 1, target="floating", source="x")
    assert result["changed"] and not result["verified"] and "warning" in result
    commit.assert_called_once()


def test_unsaved_blocks_before_staging(native, deck):
    runner, commit = native
    runner.side_effect = ValueError("unsaved")
    with pytest.raises(ValueError, match="unsaved"):
        module.live("add", deck, 1, target="floating", source="x")
    commit.assert_not_called()


@pytest.mark.parametrize(
    "result", [CompletedProcess([], 3), CompletedProcess([], 4), TimeoutExpired(["coord"], 35)]
)
def test_coordinator_failure_does_not_retry(monkeypatch, tmp_path, result):
    call = Mock(side_effect=[result])
    monkeypatch.setattr(module.subprocess, "run", call)
    with pytest.raises(ValueError):
        module._commit(tmp_path / "helper", tmp_path / "original", tmp_path / "candidate", "a", "b")
    call.assert_called_once()


def test_no_ui_automation_or_activation():
    source = Path(module.__file__).with_suffix(".m").read_text()
    for token in ("AXUIElement", "CGEvent", "AXFrontmost", "NSPasteboard", "activateWithOptions"):
        assert token not in source
    assert "coordinateWritingItemAtURL:original options:0" in source
    assert "set current slide" not in module._SESSION
    assert "activate" not in module._SESSION
