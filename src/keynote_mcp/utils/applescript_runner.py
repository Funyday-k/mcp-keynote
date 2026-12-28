"""Only read saved document paths and already visible slide state."""

import math
import os
import subprocess

from .error_handler import AppleScriptError, AppleScriptTimeout, ParameterError

DEFAULT_TIMEOUT = 30.0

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
                    if pageIndex is 0 then return (id of d as text) & "|-1|" & currentNumber & "|" & (count of slides of d) & "|"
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

_OPEN_FILES = """
if not (application id "com.apple.Keynote" is running) then return ""
tell application id "com.apple.Keynote"
    set paths to ""
    repeat with d in documents
        try
            set p to POSIX path of (file of d as alias)
            if p does not contain linefeed and p does not contain return then
                set paths to paths & p & linefeed
            end if
        end try
    end repeat
    return paths
end tell
"""


class AppleScriptRunner:
    """Execute a fixed document query with a bounded timeout and no UI fallback."""

    def __init__(self) -> None:
        try:
            value = float(os.getenv("KEYNOTE_MCP_TIMEOUT", ""))
        except ValueError:
            value = DEFAULT_TIMEOUT
        self.timeout = value if math.isfinite(value) and value > 0 else DEFAULT_TIMEOUT

    def run(self, script: str, *argv: str, timeout: float | None = None) -> str:
        if not ((script == _OPEN_FILES and not argv) or (script == _SESSION and len(argv) == 2)):
            raise ParameterError("Only fixed read-only Keynote queries are allowed.")
        try:
            result = subprocess.run(  # noqa: S603
                ["/usr/bin/osascript", "-", *argv],
                input=script,
                capture_output=True,
                text=True,
                timeout=self.timeout if timeout is None else timeout,
            )
        except subprocess.TimeoutExpired:
            raise AppleScriptTimeout(
                "Keynote did not respond. Check for a modal dialog and inspect before retrying."
            ) from None
        except OSError as exc:
            raise AppleScriptError(f"Failed to read Keynote state: {exc}") from exc
        if result.returncode:
            error = result.stderr.strip()
            if "(-1743)" in error:
                raise AppleScriptError("Allow the MCP host Automation access to Keynote.")
            raise AppleScriptError(error or f"osascript exited with status {result.returncode}")
        return result.stdout.strip()
