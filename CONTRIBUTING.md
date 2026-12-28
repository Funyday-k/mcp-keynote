# Contributing

Branch from `master`. Install with `uv sync --locked` and run `make check`. Linux runs Ruff, strict mypy and Python 3.11–3.12 tests. One macOS job builds all three helpers for arm64 and x86_64 and runs Python 3.13 tests. Every test job enforces 85% coverage. CI never launches Keynote. Use `uv run pytest tests/unit` for a focused run.

Keep MCP schemas, dispatch, examples and [tool documentation](docs/TOOL_MATRIX.md) consistent. For writes, test stale inputs, unchanged unrelated records and failures after commit. Include a regression test for fixes.

Run live checks only on disposable files with permission. Report unit, live and rendered checks separately. Remove local paths, credentials and private slides from submissions.
