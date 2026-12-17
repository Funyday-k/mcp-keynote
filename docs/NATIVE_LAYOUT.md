# Background slide editing

Use the fork's stdio entry point with `KEYNOTE_MCP_BACKGROUND_ONLY=1` to limit the
server to the three presentation and layout tools below and the eight
[existing equation tools](NATIVE_EQUATIONS.md). Other calls are rejected even
when invoked directly by name. The standard entry point still exposes legacy
commands that can activate Keynote. Neither mode changes system permissions.

The live tools require a saved, unencrypted single-file presentation open in
Keynote, macOS Apple Events access and Xcode command line tools. The active
application, pointer, clipboard and slide selection are left alone. They use
no screenshots, Accessibility actions or simulated input. Tested on local
files with Keynote Creator Studio 16.0. Archive compatibility depends on the
Keynote version. Do not use on a coauthored document or while typing in the
same deck. Background changes go directly to disk. Keynote can reset the undo
stack or selection as it reloads the file.

## Workflow

1. Call `list_native_presentations` for the paths of saved open documents.
2. Call `inspect_native_slide` with `file_path` and a one-based `slide_number`.
   It returns a SHA-256 revision, native IDs, shapes, text, resolved styles,
   layer order from back to front, and layout warnings. Text start offsets
   are UTF-16 code units. Use the numeric IDs from this result, independent
   of the image and text indices used by older commands.
3. Call `edit_native_slide` with the revision in `expected_sha256` and an array
   of 1 to 150 operations on that slide. The default `dry_run: true` computes
   the planned structure and warnings in memory without writing a file.
4. Set `dry_run` to false to apply the batch. An invalid operation stops the
   entire batch before writing. Example aliases last only within a batch.
   Reinspect after saving, rearranging or editing elsewhere.

The following example creates an editable label and a native arrow. Substitute
the real path and revision. A label with no fill or stroke acts as a text box.

```json
{
  "file_path": "/path/to/talk.key",
  "slide_number": 3,
  "expected_sha256": "REPLACE_WITH_INSPECTED_SHA256",
  "dry_run": true,
  "operations": [
    {"op":"create","alias":"label","text":"Initial state","x":120,"y":320,"width":480,"height":120},
    {"op":"font","id":"label","match":"Initial","font_name":"HelveticaNeue","font_size":42,"color":"#17496F","bold":true},
    {"op":"paragraph","id":"label","alignment":"center","space_before":0,"space_after":0,"line_spacing":1},
    {"op":"create","alias":"arrow","shape":"arrow_right","x":640,"y":380,"width":160,"height":48,"fill":"#17496F"},
    {"op":"align","ids":["label","arrow"],"axis":"center_y"},
    {"op":"layer","id":"arrow","position":"below","relative_to":"label"}
  ]
}
```

## Operations

All positions and dimensions use slide points measured from the upper left.
Use `#RRGGBB` colors and opacity from 0 to 1. Font names are passed to Keynote.
Verify the rendered output for missing fonts and unsupported faces.

| Operation | Fields and behavior |
| --- | --- |
| `font` | Use `id` and optionally a unique literal `match`. Supports `font_name`, `font_size`, `color`, `bold`, `italic`, `underline`, `strike`, `tracking` and `baseline`. Inline attachments are skipped. |
| `paragraph` | Use `id` and optionally a unique `match` within the target paragraphs. Set `alignment` to left, center, right, justify or natural. Use a multiplier for `line_spacing`. Gaps and indents use points in `space_before`, `space_after`, `left_indent`, `right_indent` and `first_line_indent`. |
| `replace_text` | Use `id`, unique `match` and nonempty `text`. Replacements must stay in one run and cannot cross line breaks or include attachments. |
| `create` | Supply a unique `alias`, `x`, `y`, `width`, `height` and optionally `text` and appearance fields. Choose rectangle, ellipse, diamond, triangle, arrow_left or arrow_right for `shape`. Paths are native vectors. Arrows are filled shapes, without connector behavior. |
| `appearance` | Set `fill`, `stroke`, `stroke_width` and `opacity` by `id`. Use `none` for no fill or stroke. Include stroke color when specifying width. |
| `frame` | Set one or more of `x`, `y`, `width`, `height` by `id`. Fixed Bezier path dimensions and the drawable frame are updated together. Only move media and equations. |
| `layer` | Set `position` to front, back, above or below. For relative moves include `relative_to`. The two native layer lists must agree. |
| `align` | Pass `ids` and `axis` of left, center_x, right, top, center_y or bottom. Uses the first object or optional numeric `to`. |
| `distribute` | Supply at least three `ids` and `axis` x or y. The outer edges stay fixed unless an explicit nonnegative `gap` is provided. |

## Limits and checks

The editor derives new character, paragraph and shape styles, leaving theme
styles shared by other objects unchanged. It supports simple top-level objects.
Existing placeholder text can be formatted. Placeholder geometry, groups,
locked objects, complex text annotations and rotated frame changes are
restricted. Shape creation needs standard body, list and shape styles in the
theme. Text can still reflow. Automatic-height frames are estimates based on
the cached path. Intersections may be intentional, and the geometric checks
do not establish whether glyphs fit or overlap. Preview is structural.

The server checks document identity, page selection, unsaved edits and the file
revision. A temporary archive is validated before a single coordinated write.
The helper compares the original and staged digests while holding file access.
A successful `verified` result covers the saved archive and continued document
identity. It does not promise a particular visual rendering. If post-write
verification fails, inspect before any further write. Never replay an insert
blindly. Source references for the archive vocabulary include
[TSWPArchives](https://github.com/obriensp/iWorkFileFormat/blob/master/iWorkFileInspector/iWorkFileInspector/Messages/Proto/TSWPArchives.proto)
and [TSDArchives](https://github.com/obriensp/iWorkFileFormat/blob/master/iWorkFileInspector/iWorkFileInspector/Messages/Proto/TSDArchives.proto).
