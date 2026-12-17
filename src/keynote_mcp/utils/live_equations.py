"""Background native equations. Apple Events are used for read-only document checks."""

import fcntl
import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from zipfile import BadZipFile, ZipFile

from .applescript_runner import AppleScriptRunner
from .equation_archive import process, single, slide_part, slides
from .equation_renderer import validate_source
from .inline_equations import Insertion, attachments
from .iwa import check, integer, one, values

_LOCK = threading.Lock()

_SESSION = """
on run argv
    set wanted to item 1 of argv
    set pageIndex to (item 2 of argv) as integer
    if not (application id "com.apple.Keynote" is running) then error "Open Keynote first."
    tell application id "com.apple.Keynote"
        repeat with d in documents
            set candidate to ""
            try
                set candidate to POSIX path of (file of d as alias)
            end try
            considering case
                if candidate is wanted then
                    if modified of d then error "Unsaved edits in Keynote. Save before using background equations."
                    set pg to current slide of d
                    set currentNumber to slide number of pg
                    if pageIndex is 0 then return (id of d as text) & "|-1|" & currentNumber & "||"
                    if pageIndex > (count of slides of d) then error "Invalid slide number."
                    if currentNumber is not pageIndex then return (id of d as text) & "|-1|" & currentNumber & "||"
                    set stateInfo to (id of d as text) & "|" & (count of images of pg) & "|"
                    repeat with img in (get images of pg)
                        set stateInfo to stateInfo & (width of img as text) & "," & (height of img as text) & ";"
                    end repeat
                    set plainContents to ""
                    repeat with txt in (get text items of pg)
                        set plainContents to plainContents & linefeed & (object text of txt as text) & linefeed
                    end repeat
                    return stateInfo & "|" & plainContents & "|"
                end if
            end considering
        end repeat
    end tell
    error "No open Keynote document at that path."
end run
"""


def _state(path: Path, number: int) -> tuple[str, int, str, str]:
    reply = AppleScriptRunner().run(_SESSION, str(path), str(number), timeout=12)
    doc, count, dims, text = reply.split("|", 3)
    check(bool(doc) and text.endswith("|"), "Could not confirm open Keynote document")
    return doc, int(count), dims, text[:-1]


def _sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _compile(work: Path) -> Path:
    binary = work / "coordinate"
    try:
        subprocess.run(  # noqa: S603
            [
                "/usr/bin/clang",
                "-fobjc-arc",
                "-framework",
                "Foundation",
                str(Path(__file__).with_suffix(".m")),
                "-o",
                str(binary),
            ],
            capture_output=True,
            check=True,
            timeout=25,
            cwd=work,
            env={**os.environ, "TMPDIR": str(work)},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(
            "Cannot compile file coordinator. Check Xcode command line tools."
        ) from exc
    return binary


def _commit(binary: Path, path: Path, candidate: Path, old: str, new: str) -> None:
    try:
        result = subprocess.run(  # noqa: S603
            [str(binary), str(path), str(candidate), old, new], capture_output=True, timeout=35
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Write status uncertain. Inspect the original before retrying.") from exc
    check(
        result.returncode != 3, "Document changed or is not a regular single-link file. No write."
    )
    check(
        result.returncode == 0,
        "File coordination or replacement failed. Check the document before retrying.",
    )


def _items(path: Path, number: int) -> dict[str, dict[str, Any]]:
    try:
        with ZipFile(path) as z:
            ids = slides(z)
            check(1 <= number <= len(ids), "Invalid slide number")
            _, parts = slide_part(z, ids[number - 1])
            by_id = {p.uid: p for p in parts}
            entries = {}
            box = 0
            floating = 0
            for ref in values(single(parts, 5).body, 7):
                item = by_id.get(integer(ref))
                if not item:
                    continue
                if item.kind == 3005 and one(item.body, 103, b""):
                    floating += 1
                    entries[f"floating:{floating}"] = dict(
                        object_id=item.uid, value=one(item.body, 103).decode()
                    )
                elif item.kind in (7, 2011):
                    box += 1
                    shape = one(item.body, 1) if item.kind == 7 else item.body
                    if not one(shape, 2, b""):
                        continue
                    store = by_id.get(integer(one(shape, 2)))
                    if not store or store.kind != 2001:
                        continue
                    locked = integer(one(one(shape, 1), 1), 5)
                    entries[f"box:{box}"] = dict(
                        storage_id=store.uid,
                        value=one(store.body, 3, b"").decode(),
                        locked=bool(locked),
                    )
                    for order, (offset, link_id) in enumerate(attachments(store), 1):
                        link = by_id.get(link_id)
                        if not link or link.kind != 2003:
                            continue
                        eq = by_id.get(integer(one(link.body, 1)))
                        if not eq or eq.kind != 3005 or not one(eq.body, 103, b""):
                            continue
                        check(
                            integer(one(one(eq.body, 1), 2)) == store.uid,
                            "Mismatched inline object owner",
                        )
                        entries[f"inline:{box}:{order}"] = dict(
                            object_id=eq.uid,
                            value=one(eq.body, 103).decode(),
                            offset=offset,
                            locked=bool(locked),
                        )
            return entries
    except BadZipFile as exc:
        raise ValueError("Use a saved, unencrypted, single-file .key document") from exc


def _change(request: dict[str, Any]) -> dict[str, Any]:
    path = Path(request["file_path"])
    page = request["slide_number"]
    target = request["target"]
    op = request["operation"]
    source = request["source"]
    initial = _state(path, page)
    original = _sha(path) if op in ("edit", "add") else ""
    items = _items(path, page)
    if op in ("inspect", "get"):
        check(_state(path, page) == initial, "Keynote changed during inspection")
    if op == "inspect":
        return dict(items=[dict(target=k, **v) for k, v in items.items()])
    entry = items.get(target, {})
    if op in ("get", "edit"):
        check("object_id" in entry, "Equation missing. Inspect the slide again.")
        if op == "get":
            return dict(target=target, source=entry["value"], object_id=entry["object_id"])
        check(entry["value"] == request["expected_source"], "Source mismatch. No change made.")
        if entry["value"] == source:
            return dict(target=target, source=source, changed=False)
    check(not entry.get("locked"), "Cannot change a locked object")
    insertion = None
    expected_text = None
    if op == "add" and target != "floating":
        check("storage_id" in entry, "Text box missing. Reinspect the slide.")
        insertion = Insertion(entry["storage_id"], request["anchor"], request["mode"])
        expected_text, _, _ = insertion.locate(entry["value"])
        check(
            initial[1] == -1 or "\n" + entry["value"] + "\n" in initial[3],
            "Text in Keynote differs from the stored text",
        )
    with (
        tempfile.TemporaryDirectory(prefix=".equation-", dir=path.parent) as staging,
        tempfile.TemporaryDirectory(prefix="keynote-coordinator-") as build,
    ):
        temp = Path(staging) / "candidate.key"
        result = process(
            str(path),
            page,
            entry.get("object_id", 0),
            output_path=str(temp),
            source=source,
            expected_source=request["expected_source"],
            x=request["x"] or 0,
            y=request["y"] or 0,
            insertion=insertion,
        )
        uid = result["equation"]["object_id"]
        after = _items(temp, page)
        matches = [
            k for k, v in after.items() if v.get("object_id") == uid and v["value"] == source
        ]
        check(len(matches) == 1, "Staged equation cannot be verified")
        if expected_text is not None:
            check(after[target]["value"] == expected_text, "Surrounding text verification failed")
        binary = _compile(Path(build).resolve())
        new = _sha(temp)
        check(_state(path, page) == initial, "Keynote document changed while preparing the edit")
        _commit(binary, path, temp, original, new)
        # After the coordinated write, never retry a mutation automatically.
        reply = dict(target=matches[0], object_id=uid, source=source, changed=True, verified=False)
        try:
            for _ in range(16):
                time.sleep(0.18)
                current = _state(path, page)
                if current[0] != initial[0]:
                    break
                if initial[1] == -1:
                    if current != initial:
                        reply["view_changed"] = True
                elif current[1] != initial[1] + int(op == "add" and not insertion):
                    continue
                if (
                    initial[1] != -1
                    and expected_text is not None
                    and "\n" + expected_text + "\n" not in current[3]
                ):
                    continue
                if _sha(path) != new:
                    break
                if _items(path, page) != after:
                    break
                reply.update(
                    verified=True,
                    verification="saved_source_and_open_document",
                    live_check=(
                        "document_id"
                        if initial[1] == -1
                        else "text_attachment"
                        if insertion
                        else "image_count"
                        if op == "add"
                        else "geometry_change"
                        if current[2] != initial[2]
                        else "document_id"
                    ),
                    document_id=current[0],
                )
                if target == "floating":
                    reply.update(x=result["equation"]["x"], y=result["equation"]["y"])
                return reply
        except Exception as exc:
            reply["verification_error"] = type(exc).__name__
        reply["warning"] = (
            "Write completed but reload is unconfirmed. Inspect before any further write. Do not repeat the insertion."
        )
        return reply


def live(
    operation: str,
    file_path: str,
    slide_number: int,
    *,
    target: str = "",
    source: str = "",
    expected_source: str = "",
    anchor: str = "",
    mode: str = "replace",
    x: int | None = None,
    y: int | None = None,
) -> dict[str, Any]:
    path = Path(file_path).expanduser().resolve()
    check(path.suffix.lower() == ".key" and path.is_file(), "Use the current open .key file path")
    check(slide_number > 0, "A positive slide number is required")
    check(operation in ("inspect", "get", "add", "edit"), "Invalid operation")
    if operation in ("add", "edit"):
        validate_source(source)
    if operation in ("get", "edit"):
        check(
            bool(re.fullmatch(r"floating:[1-9]\d*|inline:[1-9]\d*:[1-9]\d*", target)),
            "Use a floating or inline target from inspect_live_equations",
        )
    if operation == "edit":
        check(bool(expected_source), "Current source is required")
    if operation == "add":
        if target == "floating":
            check(not anchor and mode == "replace", "Anchors apply only to inline inserts")
        else:
            check(bool(re.fullmatch(r"box:[1-9]\d*", target)), "Use floating or a box target")
            check(
                bool(anchor) and "\ufffc" not in anchor and mode in ("before", "after", "replace"),
                "Use a unique plain-text anchor and before, after or replace",
            )
    move = x is not None or y is not None
    if move:
        check(
            operation == "add"
            and target == "floating"
            and type(x) is int
            and type(y) is int
            and 0 <= x <= 100000
            and 0 <= y <= 100000,
            "Only floating insertion accepts paired x and y coordinates",
        )
    request = dict(
        operation=operation,
        x=x,
        y=y,
        file_path=str(path),
        slide_number=slide_number,
        target=target,
        source=source,
        expected_source=expected_source,
        anchor=anchor,
        mode=mode,
    )
    with document_lock():
        reply = _change(request)
        return dict(file_path=str(path), slide_number=slide_number, **reply)


@contextmanager
def document_lock() -> Iterator[None]:
    # Multiple MCP sessions may share the same Keynote process. Use a read-only
    # handle to the bundled helper as a cross-process lock, never the document.
    with _LOCK, Path(__file__).with_suffix(".m").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Another native edit is active.") from exc
        yield
