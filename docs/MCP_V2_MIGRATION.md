# MCP SDK compatibility

The package requires `mcp>=1.28,<2`. SDK v2 support remains unverified.

Before widening the range, check server initialization, stdio shutdown, schema generation, error replies and cancellation. Test the console script and module entry point. Compare the [background list](TOOL_MATRIX.md) and explicitly test rejection of an unlisted name. Run the full unit suite and inspect a client handshake before updating the lockfile.
