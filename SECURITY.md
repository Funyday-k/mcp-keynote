# Security and document safety

Use trusted local files and clients. Live writes can modify the original presentation immediately. Keep a recoverable version and avoid concurrent edits. Treat tool output as private because it may contain paths, slide text and formulas.

The [14 tools](docs/TOOL_MATRIX.md) run with the host process’s file access. Keep proxies local. Live operations need Automation permission for Keynote. No Accessibility or screen capture grant is needed.

Table staging opens a private temporary copy in a separate hidden Keynote process. The worker targets its own process ID and checks the file path. It rejects presentations configured to play on open. Use only trusted local presentations. Close confidential material before sharing diagnostic logs.

Report suspected vulnerabilities privately to the repository owner through GitHub's private reporting option when available. Include the affected commit, impact and a minimal synthetic example. Keep sensitive details out of public issues.
