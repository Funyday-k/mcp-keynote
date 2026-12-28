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

## Deck operations

An early test caused Keynote to exit while reloading a temporary file. The diagnostics identified duplicate resource digests and an invalid metadata map reference. The corrected writer checks both invariants before committing. The original failure case is rejected.

The corrected file passed archive and Quick Look checks. A 79-slide sample contained 22 native tables. A separate live test used smaller disposable presentations.

### Native reload on Keynote 16.0

The harness launched separate hidden processes with state restoration disabled. It routed state queries to the test PID and verified the temporary path. The editor used its regular file coordinator. The original Keynote process remained running. No test instance took focus or crashed.

- A blank slide, a duplicate and a PNG were added in one write. Keynote reported four pages instead of two in the same document. The original and duplicate matched pixel for pixel in the native PDF.
- Subsequent batches moved, deleted, reordered and skipped slides, resized and removed an image. A fresh instance reopened the result with three slides. Its two visible pages matched the final PDF.
- Replacing an image and editing a copied inline equation each changed only the target page in successive native exports.
- Keynote returned the updated text and number from two cells in a test table. Native exports showed the row and column size changes.

### Native table round trip

A hidden Keynote 16.0 instance kept the test file open while separate workers prepared each write. A 3 × 3 table was created and styled. A duplicate had independent storage and rendered identically. Row and column changes, two new cell values and range styling produced a 4 × 3 table on the copy. All three rendered pages matched after reopening. Deleting the copy restored the earlier two-page rendering.

Inserting a copy before the selected page moved its position from 2 to 3 and back after deletion. Another test populated a blank cell, inserted a column before it and appended a row. The value moved from B2 to C2. A two-table test caught Boolean values being serialized as numbers. With the corrected worker, the stored cells retained their Boolean type and the rendered table showed TRUE and FALSE. The original process remained running and Keynote never became the active app during these checks.

### Cell editing on Keynote 16.0

A hidden instance kept a two-slide fixture open. A second process merged A1:C1 and set three formulas. Replacing a sum with a product plus an offset changed 12 to 14. Changing a referenced input recalculated 49 to 59. A stale source, division by zero and a destructive merge were rejected without changing the file digest.

Direct archive edits added an outline, a dashed divider and dotted inner lines. After unmerging, the worker filled a released cell and cleared one formula. Replacing part of a divider preserved both ends. Native exports of both pages matched after reopening the merged and split states. The monitor detected no Keynote activation or change to the original process.

### Row and column reference adjustment

A two-slide Keynote 16.0 fixture contained three linked tables, horizontal and vertical merges, ranges and absolute references. Inserting a row and column produced 13 verified changes to formula addresses or sources across the two steps. A newly populated input increased the other slide's total from 120 to 132. Removing the inserted column and row restored both original page renders. A deletion that would have produced a broken reference left the file digest unchanged. A valid deletion narrowed the sum and changed the linked total to 90.

Native exports matched after reopening both expanded and contracted files. The test process retained its document ID and selected slide. The activation monitor recorded no Keynote activation or exit of the original process. Separate checks exercised Chinese table names, spaces, multiple insertions, headers and native formula fill.

One early read during reordering reported the previous position. The writer now polls document identity, slide count and position after committing once. These checks cover the tested files and version. They do not guarantee compatibility with other versions or shared presentations.
