# Security and document safety

Use trusted local files and clients. Live writes can modify the original presentation immediately. Keep a recoverable version and avoid concurrent edits. Treat tool output as private because it may contain paths, slide text and formulas.

Use [background mode](README.md) to restrict the available tools. It still has the host process's file access and uses Apple Events. Keep any proxy local and grant only the permissions required by the selected mode. Leave optional external integrations unconfigured unless needed.

Report suspected vulnerabilities privately to the repository owner through GitHub's private reporting option when available. Include the affected commit, impact and a minimal synthetic example. Keep sensitive details out of public issues.
