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
| `duplicate_slide` | Simple slide by `slide_id`. Defaults to the next position. Images and equations share unchanged assets. Editing separates them. |
| `move_slide`, `reorder_slides` | Move one ID to its final `position`, or provide every ID exactly once in `slide_ids`. |
| `delete_slide`, `set_slide_skipped` | Supply `slide_id`. Skipping takes a Boolean `skipped`. Preserve a visible slide. Selected pages cannot be deleted. |
| `add_image`, `replace_image` | Absolute `image_path` to an upright PNG or JPEG. Add with `x` and `y`. Replace by `id` to keep the frame. |
| `edit_image`, `delete_image` | Target a top-level image by `id`. Edit `x`, `y`, `width` or `height` in points. A single dimension preserves the frame ratio. |
| `edit_table` | Move by `x` or `y`. Set `row_heights` or `column_widths` using arrays of `index` and `points`. Each cell needs `row`, `column`, `expected` and a same-type `value` (text, number or Boolean). |

Only flat slide lists are supported. External objects such as tables prevent slide duplication or deletion. Complex builds, groups, masks and locked objects can restrict edits. Version 5 table tiles support existing plain cells. Blank storage slots, merged regions, rich text and formulas are read-only. Table creation and structural row changes are unavailable.

## Saved files

For an explicitly requested separate file, inspect with `saved_only: true` and pass a fresh `output_path` to the edit. This path reads the saved archive without contacting Keynote. The returned `changed` flag describes the original. `output_sha256` identifies the result. Omitting `output_path` keeps the normal in-place workflow.

## Single-slide PDF

Call `export_native_slide` with `file_path`, `slide_number` and a new PDF `output_path`. The server uses macOS Quick Look in file-output mode and reads the saved version, even for a skipped slide. Rendering can differ from Keynote playback.
