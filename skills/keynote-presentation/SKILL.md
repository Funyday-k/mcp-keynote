---
name: keynote-presentation
description: Edit saved Apple Keynote presentations with keynote-mcp. Use for native inline and floating equations, text formatting, shape editing, layers and layout.
license: MIT
metadata:
  author: ByAxe
  mcp-server: keynote-mcp
---

# Edit a Keynote presentation

Use only the [background tools](../../docs/TOOL_MATRIX.md). Keep the current app, slide selection and clipboard undisturbed. Never switch to foreground automation to resolve a missing tool.

1. Identify the saved open file with `list_native_presentations`. If the path is ambiguous, resolve it before writing. Slide numbers start at 1.
2. For [math](../../docs/NATIVE_EQUATIONS.md), inspect the slide with `inspect_live_equations`. Insert at a unique anchor or update a returned target using its exact source. Live edits write immediately.
3. For [layout](../../docs/NATIVE_LAYOUT.md), call `inspect_native_slide`. Preview one batch with its SHA-256. Check warnings and set `dry_run` to false only for an authorized write.
4. For [slides, images and tables](../../docs/NATIVE_DECK.md), inspect the deck and preview a batch. Check the saved result and live verification flag before making further edits.
5. Reinspect. Report any verification warning or remaining visual check. Do not repeat an uncertain insertion.

Use offline equation writes only for a requested separate output. For unavailable features, explain the boundary. See [file handling](references/existing-presentation-guide.md), [coordinates](references/coordinate-reference.md), [styles](references/shape-and-styling.md) and [troubleshooting](references/troubleshooting-and-limitations.md).
