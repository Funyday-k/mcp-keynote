# Contributing

Branch from `master`. Install with `uv sync --locked` and run `make check`. CI checks Ruff, formatting, strict mypy and tests with an 85% coverage floor. Use `uv run pytest tests/unit` for a focused run.

Keep MCP schemas, dispatch, examples and [tool documentation](docs/TOOL_MATRIX.md) consistent. For writes, test stale inputs, unchanged unrelated records and failures after commit. Include a regression test for fixes.

`make test-integration` controls a real Keynote session and can take focus. Run it only in a dedicated session with disposable files. Report unit, live and rendered checks separately. Remove local paths, credentials and private slides from submissions.
