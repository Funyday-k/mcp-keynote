# Keynote MCP

Edit native equations, text and shapes in a saved Keynote presentation while you work in another app. Live edits update the open file in place. The server uses Apple Events for document checks and coordinated writes to the Keynote archive. It sends no keystrokes or mouse clicks in background mode.

## Set up background mode

Use macOS, Python 3.11+, [uv](https://docs.astral.sh/uv/), Keynote and Xcode Command Line Tools. Live editing was tested with Keynote Creator Studio 16.0 on local, unencrypted, single-file `.key` presentations.

```sh
git clone https://github.com/Funyday-k/mcp-keynote.git
cd mcp-keynote
uv sync --locked
pwd
```

In your MCP client, replace `/absolute/path/mcp-keynote` with the path printed by `pwd`. For Codex, use this entry in `~/.codex/config.toml`. If a proxy manages the server, set the command and environment there instead.

```toml
[mcp_servers.keynote-mcp]
command = "/absolute/path/mcp-keynote/.venv/bin/keynote-mcp"
env = { KEYNOTE_MCP_BACKGROUND_ONLY = "1" }
```

Reconnect and check that [11 tools](docs/TOOL_MATRIX.md) appear. **Keep the flag set.** An unconfigured checkout also exposes legacy commands that can bring Keynote forward.

## Edit an open presentation

1. Save the presentation in Keynote. Stop editing that file during the write.
2. Call `list_native_presentations` and use the returned `file_path`. Slide numbers start at 1.
3. Choose an operation below, then inspect the result before making another change.

| Goal | Start here |
| --- | --- |
| Insert or change inline and floating math | [Inspect equations and use the returned target](docs/NATIVE_EQUATIONS.md) |
| Format text, draw shapes or arrange layers | [Inspect the slide and preview a batch](docs/NATIVE_LAYOUT.md) |
| Work on a separate file | [Use offline equation tools with a fresh output path](docs/NATIVE_EQUATIONS.md#offline-files) |

Live writes may reset selection or undo history. Keep a recoverable version of important work. If a write times out, reread the file before retrying. A verified save still needs a visual check for reflow or clipping.

[Setup and troubleshooting](docs/ENVIRONMENT.md) · [Limits](docs/CEILING.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md)

This [MIT-licensed](LICENSE) fork builds on work by [Andy Yaro](https://github.com/andyyaro/mcp-keynote), [ByAxe](https://github.com/ByAxe/keynote-mcp) and [easychen](https://github.com/easychen/keynote-mcp).
