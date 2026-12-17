# Setup and troubleshooting

Follow [installation](../README.md#set-up-background-mode). Python 3.11+ can read saved equation sources. Live access needs Keynote running with the file open and Automation permission for the launching host. Writes need macOS and the Xcode Command Line Tools. The equation renderer looks in `/Applications` for Keynote Creator Studio or Keynote with EquationKit and TSText.

| Symptom | Check |
| --- | --- |
| Old commands still appear | Set `KEYNOTE_MCP_BACKGROUND_ONLY=1` on the actual stdio process. Refresh the proxy's tool list and reconnect. Expect [11 names](TOOL_MATRIX.md). |
| File missing or modified | Save the document and use the absolute path from `list_native_presentations`. Check Automation access to Keynote. |
| Helper fails to build | Verify `xcrun --find clang` and the installed Keynote app. |
| Stale hash, target or source | Inspect again and rebuild the operation against the current revision. |
| Timeout after writing | Read back the file before retrying. An insert may already exist. |

Background mode requires no Accessibility permission, screen recording, simulated input or clipboard access. The legacy permission script can interact with the desktop. Skip it for background setup.
