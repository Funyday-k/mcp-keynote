"""File-only Quick Look rendering in private temporary directories."""

import os
import re
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

from ..utils.deck_archive import Deck
from ..utils.equation_archive import DOC
from ..utils.iwa import LIMIT, check, encode, integer
from ..utils.layout_styles import put
from ..utils.live_equations import _sha, document_lock
from .layout import _stage


def render_pages(path: Path, numbers: set[int]) -> list[bytes]:
    """Render selected pages, including skipped slides, without changing the source."""
    with tempfile.TemporaryDirectory(prefix="keynote-verify-") as folder:
        root = Path(folder)
        source = root / "preview.key"
        with ZipFile(path) as z:
            deck = Deck(z)
            check(
                bool(numbers) and all(1 <= n <= len(deck.order) for n in numbers),
                "Invalid slide number",
            )
            for i, sid in enumerate(deck.order, 1):
                node = deck.nodes[sid]
                if bool(integer(node.body, 4)) != (i not in numbers):
                    node.update(put(node.body, 4, int(i not in numbers)))
            _stage(z, source, {DOC: encode(deck.doc)})
        try:
            # -o is mandatory. Without it qlmanage would open a preview window.
            subprocess.run(  # noqa: S603
                ["/usr/bin/qlmanage", "-p", "-o", str(root), str(source)],
                capture_output=True,
                timeout=45,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("Background Quick Look failed. No write was made.") from exc
        output = root / "preview.key.qlpreview"
        html = output / "Preview.html"
        check(
            output.is_dir()
            and not output.is_symlink()
            and html.is_file()
            and not html.is_symlink()
            and html.stat().st_size <= LIMIT,
            "Missing Quick Look page index",
        )
        names = re.findall(r'<img\s+src="(Attachment\d+\.pdf)"', html.read_text())
        check(len(names) == len(numbers), "Rendered page count mismatch")
        pdfs = []
        for name in names:
            p = output / name
            check(
                p.is_file() and not p.is_symlink() and p.stat().st_size <= LIMIT,
                "Invalid rendered page",
            )
            data = p.read_bytes()
            check(data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:], "Incomplete rendered PDF")
            if len(numbers) == 1:
                pdfs.append(data)
        return pdfs


def export_page(file_path: str, slide_number: int, output_path: str) -> dict[str, str | int]:
    src = Path(file_path).expanduser().resolve()
    dest = Path(output_path).expanduser().absolute()
    check(src.suffix.lower() == ".key" and src.is_file(), "Expected a saved .key file")
    check(type(slide_number) is int and slide_number > 0, "Invalid slide number")
    check(
        dest.suffix.lower() == ".pdf" and not os.path.lexists(dest), "Choose a new PDF output path"
    )
    with document_lock(), tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        original = _sha(src)
        pdf = render_pages(src, {slide_number})[0]
        staged = Path(folder) / "page.pdf"
        staged.write_bytes(pdf)
        check(_sha(src) == original, "Document changed during rendering")
        os.link(staged, dest)
    return dict(
        slide_number=slide_number,
        output_path=str(dest),
        sha256=original,
        renderer="macOS Quick Look",
    )
