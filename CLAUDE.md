# Working on Keynote MCP

Start with the [README](README.md) and [tool reference](docs/TOOL_MATRIX.md). Set `KEYNOTE_MCP_BACKGROUND_ONLY=1` for unattended work. Keep foreground commands out of both discovery and dispatch.

- Follow the [identity rules](docs/INDEX_CONTRACT.md). Preserve document identity, slide selection, revision checks and untouched archive records.
- Keep rendering and file coordination local. Preserve the distinction between live writes, offline outputs and dry runs.
- After a timeout or post-write warning, read the current state. Never replay an insertion blindly.
- Follow [contribution checks](CONTRIBUTING.md). Run desktop tests only when requested on a disposable file.
