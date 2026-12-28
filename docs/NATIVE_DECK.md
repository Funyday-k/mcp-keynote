# Slides, pictures and tables

Live reload was tested in a separate, hidden Keynote 16.0 process. Use saved, local, single-file presentations. Keep a recoverable version and stop typing before a write.

1. Save the open file. Call `inspect_native_deck` with `file_path`. Supply a one-based `slide_number` to include images, tables and current cell values.
2. Copy `sha256` into `expected_sha256`. Use stable `slide_id` and object `id` values from the response. Positions and cell coordinates start at 1.
3. Call `edit_native_deck` with 1–100 ordered operations. The default preview leaves the file untouched. Set `dry_run` to false for one coordinated write after reviewing the plan.
4. The server waits for Keynote to confirm the page count and selected position. Only reads are retried. Reinspect after changes or a timeout. A verification warning means a write may already have occurred. Never replay a batch blindly.

```json
{
  "file_path": "/path/to/talk.key",
  "expected_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "dry_run": true,
  "operations": [
    {"op":"duplicate_slide","slide_id":81,"position":3},
    {"op":"replace_image","slide_id":81,"id":94,"image_path":"/path/to/chart.png"},
    {"op":"edit_table","slide_id":90,"id":120,"cells":[{"row":2,"column":1,"expected":4,"value":5}]}
  ]
}
```

| Operation | Inputs and limits |
| --- | --- |
| `add_slide` | Blank page using the master of `slide_id` or the last page. Optional `position` defaults to the end. |
| `duplicate_slide` | Supply `slide_id` and optional `position`. Defaults to the next position. A slide with native tables uses the hidden worker. |
| `move_slide`, `reorder_slides` | Move one ID to its final `position`, or provide every ID exactly once in `slide_ids`. |
| `delete_slide`, `set_slide_skipped` | Supply `slide_id`. Skipping takes a Boolean `skipped`. Preserve a visible slide. Selected pages cannot be deleted. |
| `add_image`, `replace_image` | Absolute `image_path` to an upright PNG or JPEG. Add with `x` and `y`. Replace by `id` to keep the frame. |
| `edit_image`, `delete_image` | Target a top-level image by `id`. Edit `x`, `y`, `width` or `height` in points. A single dimension preserves the frame ratio. |
| `set_table_borders` | Set [native border runs](#borders) by table ID and A1 range in a direct archive batch. |
| `edit_table` | Move by `x` or `y`. Set `row_heights` or `column_widths` using arrays of `index` and `points`. Each cell needs `row`, `column`, `expected` and a same-type `value` (text, number or Boolean). |

Only flat slide lists are supported. Complex builds, groups, masks and locked objects can restrict edits. Use the first example with a table-free source slide for duplication.

## Native tables

Copying or deleting a slide with a table and the operations below use a separate hidden Keynote process. Preview starts no worker. On apply, the worker edits a temporary copy, reads back requested styles and exits. The server validates the archive before updating the open file once. There is no foreground fallback. Keep these operations separate from direct edits such as images, `set_table_borders`, `edit_table` and slide moves.

```json
{
  "file_path": "/path/to/talk.key",
  "expected_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "operations": [
    {"op":"add_table","slide_id":90,"x":120,"y":160,"rows":3,"columns":2,"header_rows":1,"alias":"data","values":[["Sample","Count"],["A",42]]},
    {"op":"style_table","slide_id":90,"id":"data","range":"A1:B1","fill":"#17496F","text_color":"#FFFFFF","font_size":20,"alignment":"center"},
    {"op":"insert_rows","slide_id":90,"id":"data","index":3,"points":48},
    {"op":"set_table_cells","slide_id":90,"id":"data","cells":[{"row":3,"column":1,"expected":null,"value":"B"}]}
  ]
}
```

Use a numeric table `id` from inspection or the `alias` of a table just created on the same slide. Preview shows null IDs for new objects. Apply returns persisted IDs.

| Operation | Inputs and limits |
| --- | --- |
| `add_table` | Set `rows` (2–500), `columns` (2–100), `x` and `y`. Optional `name`, `alias`, `values` grid, `header_rows`, `header_columns`, `row_height` (44 pt) and `column_width` (160 pt). Omitted cells and nulls start blank. |
| `insert_rows`, `insert_columns` | Insert before `index`, or use length + 1 to append. Optional `count` (1–100) and size in `points`. |
| `delete_rows`, `delete_columns` | Remove `count` entries (default 1) from `index`. Keep a body row and column. |
| `set_table_cells` | Supply `cells` with `row`, `column`, `expected` and a literal `value`. Use `expected` null only for empty cells. Keynote checks for formulas and confirms blanks. |
| `merge_cells` | Specify a rectangular A1 `range`. Only the top-left cell may contain a plain value. Stay within a single header, body or footer region. |
| `unmerge_cells` | Pass one exact range from `merged_ranges`. The top-left cell keeps its content. |
| `set_table_formula` | Set `row`, `column`, `expected_formula` and `formula`. Use null for the previous source on a blank cell or for the new source to clear an existing formula. |
| `style_table` | Use an A1 `range` such as `B2` or `A1:D3`. Set `fill` or `text_color` in #RRGGBB, `font_name`, `font_size`, `alignment` (left, center, right, justify), `vertical_alignment` (top, center, bottom) or Boolean `wrap`. |

Use top-level tables with up to 10,000 cells. `read_only_cells` applies to direct writes. Write to a merged cell through its top-left anchor. Use `set_table_cells` for literal changes whenever the presentation contains formulas, even if the input table has none of its own. Automatic playback on open, a changed selection or unverifiable saved data stops staging.

### Cell formulas

Inspect a slide with `inspect_native_deck`. Each table lists `merged_ranges`, `formula_cells` and cached `formula_results`. Add `include_formulas: true` to read the exact Keynote source on a hidden copy (up to 500 formulas per slide). Copy that source into `expected_formula`, including Keynote's multiplication or division symbol. Preview checks the request locally. Apply also checks the current source, Keynote's interpretation and saved errors.

```json
{
  "file_path": "/path/to/talk.key",
  "expected_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "operations": [
    {"op":"merge_cells","slide_id":90,"id":120,"range":"A1:C1"},
    {"op":"set_table_formula","slide_id":90,"id":120,"row":2,"column":5,"expected_formula":"=SUM(B2:D2)","formula":"=B2*C2+D2"}
  ]
}
```

Use local A1 addresses or a unique table name followed by `::`, even when the source is on another slide of the same file. Examples include `=Inputs::C3`, `=SUM(Input Data::B2:B5)` and `=Inputs::$E$6+Totals::B3`. Use the table's actual name, not a batch alias. Names may contain letters, digits, underscores and spaces and must start with a letter or underscore. Supported expressions include arithmetic and common numeric functions. External files, quoted strings and arbitrary functions are unsupported.

### Resizing tables with formulas

Use `insert_rows`, `delete_rows`, `insert_columns` and `delete_columns` as usual. Each index refers to the result of preceding steps. Preview shows planned merge ranges, formula positions and possible native fill locations. Apply checks the actual formula sources.

```json
{
  "file_path": "/path/to/talk.key",
  "expected_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "operations": [
    {"op":"insert_rows","slide_id":90,"id":120,"index":3},
    {"op":"insert_columns","slide_id":90,"id":120,"index":2}
  ]
}
```

If table 120 is named `Inputs`, the example shifts `=Inputs::C3` to `=Inputs::D4` and expands a merge from `A2:A4` to `A2:A5`. Absolute references also follow moved cells. The result lists `reference_changes` by step. `auto_filled` identifies any cells Keynote filled next to a formula series. Reinspect before editing those cells.

Keynote temporarily splits intersecting merges on the hidden copy and restores their surviving spans. A single remaining cell needs no merge. A deletion that would leave part of a merge without its populated anchor, break a surviving reference or introduce a calculation error is rejected. Resize batches also reject unsupported protected content and unverifiable formula changes. Reference checks count toward the batch limit of 1,000 edits and checks.

### Borders

In a separate direct batch, use `set_table_borders` with `slide_id`, numeric table `id`, `range`, `edge` and `style`. Choose `top`, `bottom`, `left`, `right`, `outside`, `inside`, `horizontal`, `vertical` or `all`. Horizontal and vertical select internal grid lines. Use `solid`, `dashed` or `dotted` with optional #RRGGBB `color` and `width` in points (0.1–24, default 1). Use `none` alone to hide the line. Outline a whole merged range without drawing through it.

Inspection lists explicit `border_runs`. The one-based `index` selects a row for top or bottom and a column for left or right. `start` and `count` locate the segment along that edge. Later strokes have higher `order`.

## Saved files

For an explicitly requested separate file, inspect with `saved_only: true` and pass a fresh `output_path` to the edit. Basic inspection and direct border edits read the saved archive. Exact formula source inspection and structural edits still use the hidden worker. The returned `changed` flag describes the original. `output_sha256` identifies the result. Omitting `output_path` keeps the normal in-place workflow.

## Single-slide PDF

Call `export_native_slide` with `file_path`, `slide_number` and a new PDF `output_path`. The server uses macOS Quick Look in file-output mode and reads the saved version, even for a skipped slide. Rendering can differ from Keynote playback.
