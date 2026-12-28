# Background tool reference

Every entry point exposes exactly these 14 tools. Calls to other names fail before any document access.

| Tool | Result | Write target |
| --- | --- | --- |
| `list_native_presentations` | Saved open presentations and paths | Read only |
| `inspect_native_deck` | Slide order, IDs, images, merged ranges, borders and optional cell formulas | Read only |
| `edit_native_deck` | [Slides, images, merged tables, cross-slide formulas, borders and styles](NATIVE_DECK.md) | Original or explicit new path when `dry_run` is false |
| `export_native_slide` | Quick Look rendering of one saved slide | New PDF |
| `inspect_native_slide` | Object IDs, styles, layers, geometry and SHA-256 | Read only |
| `edit_native_slide` | Preview or apply one batch | Open file only when `dry_run` is false |
| `inspect_live_equations` | Text anchors and equation targets on one slide | Read only |
| `get_live_equation` | Source for one target | Read only |
| `add_live_equation` | Inline or floating equation | Open file |
| `edit_live_equation` | Source replacement guarded by `expected_source` | Open file |
| `list_equations` | Saved formulas across slides or on one slide | Read only |
| `get_equation` | Saved formula by object ID | Read only |
| `add_equation` | New floating equation | New output file |
| `edit_equation` | Revised inline or floating equation | New output file |

[Equation examples](NATIVE_EQUATIONS.md) · [Layout operations](NATIVE_LAYOUT.md) · [Test evidence](FIDELITY_REPORT.md)
