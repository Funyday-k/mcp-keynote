# Verification evidence

Prior local checks used saved, single-file presentations in Keynote Creator Studio 16.0.

| Check | Observation |
| --- | --- |
| Offline equations | Keynote opened the output and recognized the new formula in its equation editor. An edited denominator matched the saved source and export. |
| Live equations | Inline and floating edits survived export. Inactive-slide checks preserved the selected slide and document identity. |
| Layout | A two-slide test compared preview and applied operations. The export showed equal 130 pt gaps and aligned centers. A subsequent Keynote save preserved the rendered pixels and equation sources. |

## Verify a new change

Read back the source, object IDs and revision. Check the open document identity and selected slide. For visual claims, compare rendered slides at normal size and inspect line wraps, baselines and clipping at higher zoom.

Unit tests use synthetic archives and renderer doubles. A successful `verified` field covers stored data and document identity. Neither check establishes visual fidelity on another Keynote version.
