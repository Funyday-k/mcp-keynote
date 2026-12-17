"""Local EquationKit renderer. Never load private frameworks into the MCP server."""

import json
import math
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from .iwa import check


def validate_source(source: str) -> int:
    check(
        0 < len(source.strip()) and len(source) <= 8192 and "\0" not in source,
        "Supply 1-8192 characters of equation source",
    )
    fmt = 2
    if source.lstrip().startswith("<"):
        check("<!" not in source and "<?" not in source, "Only plain MathML is supported")
        try:
            root = ET.fromstring(source)  # noqa: S314 - declarations rejected above
        except ET.ParseError as exc:
            raise ValueError("Invalid MathML") from exc
        check(
            root.tag in ("math", "{http://www.w3.org/1998/Math/MathML}math")
            and not any(k.endswith(("href", "src")) for el in root.iter() for k in el.attrib),
            "Expected self-contained MathML",
        )
        fmt = 1
    return fmt


def render(
    source: str, font: str, size: float, rgba: list[float]
) -> tuple[bytes, float, float, float]:
    fmt = validate_source(source)
    check(
        1 <= size <= 512 and len(rgba) == 4 and all(0 <= v <= 1 for v in rgba),
        "Unsupported font size or color",
    )
    app = Path("/Applications/Keynote Creator Studio.app/Contents")
    if not app.is_dir():
        app = Path("/Applications/Keynote.app/Contents")
    frameworks = app / "Frameworks"
    library = frameworks / "TSText.framework/TSText"
    check(library.is_file(), "Keynote with bundled EquationKit and TSText is required")
    with tempfile.TemporaryDirectory(prefix="keynote-equation-") as tmp:
        work = Path(tmp).resolve()
        for name in (
            "EQKitDefaultEnvironment.plist",
            "EQKitOperatorDictionary.plist",
            "MathMLProlog.xml",
        ):
            resource = app / "Resources" / name
            check(resource.is_file(), f"Missing Keynote resource {name}")
            (work / name).symlink_to(resource)
        executable = work / "renderer"
        try:
            subprocess.run(  # noqa: S603 - fixed compiler and bundled source
                [
                    "/usr/bin/clang",
                    "-fobjc-arc",
                    "-framework",
                    "Cocoa",
                    "-Wl,-rpath," + str(frameworks),
                    str(Path(__file__).with_suffix(".m")),
                    "-o",
                    str(executable),
                ],
                capture_output=True,
                cwd=work,
                timeout=30,
                check=True,
                env={**os.environ, "TMPDIR": str(work)},
            )
            result = subprocess.run(  # noqa: S603 - private temporary executable
                [str(executable), str(library)],
                cwd=work,
                timeout=10,
                capture_output=True,
                input=json.dumps(
                    dict(source=source, font=font, size=size, rgba=rgba, format=fmt)
                ).encode(),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                "Cannot run EquationKit helper. Check Xcode command line tools."
            ) from exc
        check(result.returncode != 2, "Keynote rejected the equation source")
        check(
            result.returncode == 0, f"EquationKit render or round-trip failed ({result.returncode})"
        )
        width, height, depth = map(float, result.stdout.split())
        check(
            0 < width < 100000 and 0 < height < 100000 and math.isfinite(depth),
            "Invalid equation dimensions",
        )
        return (work / "output.pdf").read_bytes(), width, height, depth
