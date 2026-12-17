# Security and document safety

Use trusted local files and clients. Live writes can modify the original presentation immediately. Keep a recoverable version and avoid concurrent edits. Treat tool output as private because it may contain paths, slide text and formulas.

The [11 tools](docs/TOOL_MATRIX.md) run with the host process’s file access. Keep proxies local. Live operations need Automation permission for Keynote. No Accessibility or screen capture grant is needed.

Report suspected vulnerabilities privately to the repository owner through GitHub's private reporting option when available. Include the affected commit, impact and a minimal synthetic example. Keep sensitive details out of public issues.
