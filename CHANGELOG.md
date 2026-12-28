# Changelog

## Unreleased

- Resize tables containing merged cells and formulas. Verify local and cross-table reference adjustments, including links across slides, before committing.

- Merge and split cells, inspect and edit native table formulas, and change borders on an A1 range. Keynote recalculates dependent cells in the hidden worker.

- Duplicate and delete slides containing native tables. Create and style tables, populate blank cells and insert or delete rows and columns in a hidden Keynote process. The open file receives a single coordinated write.

- Added deck inspection, batch slide operations, raster editing, native table updates and single-slide PDF export.
- Preserve the metadata map reference and reuse identical media. Validate resource ownership and render staged deck edits before committing.
- Check the native slide count and selected position after a write. Allow time for reload without replaying the edit.
- Added [background editing](README.md) for native equations, text, shapes, layers and slide layout. Live edits update saved presentations in place.
- Added offline equation reads and copy-based writes. Existing inline formulas can be edited in place or in a new file.
- Removed foreground commands, UI automation and the mode switch. All entry points expose the same [14 tools](docs/TOOL_MATRIX.md).
- Removed unused network and image dependencies.

## Earlier releases

| Version | Main change |
| --- | --- |
| 4.1.0 | Run-level text authoring and field fixes |
| 4.0.0 | Layout fidelity, element indexing and design tokens |
| 3.0.0 | Expanded AppleScript coverage and deck authoring |
| 2.2.0 | Geometry and font placement corrections |
| 2.1.0 | Fixes from live deck tests |
| 2.0.0 | Andy Yaro's server modernization |
| 1.0.1 | ByAxe's packaging, English translation, presentation skill and build tools |
| 1.0.0 | Original project by easychen |

[Detailed upstream history before the native editor](https://github.com/andyyaro/mcp-keynote/blob/faf82a6fc97a15cf4392961ffa0e61fc1fe86e55/CHANGELOG.md)
