# MCP client integration

- Launch the project’s stdio entry point directly or via a local proxy. No mode configuration is required.
- Refresh discovery after an upgrade. Compare names with the [tool list](docs/TOOL_MATRIX.md) and discard cached legacy schemas.
- Preserve numeric IDs, exact formula strings and SHA-256 revisions. Forward warnings even when the call returns successfully.
- Reinspect after ambiguous writes. Disable automatic retries for inserts and batches.

For a connector issue, include the client, transport, tool name, server commit and a redacted request. State whether direct stdio and the proxy produced different results.
