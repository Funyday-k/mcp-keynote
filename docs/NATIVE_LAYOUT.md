# Edit one slide in the background

1. Save the open file. Use `list_native_presentations` to find its `file_path`.
2. Call `inspect_native_slide` with that path and a one-based `slide_number`. Keep the returned `sha256` and numeric object IDs. Layers run from back to front.
3. Send `edit_native_slide` a batch of 1–150 operations. Replace the sample digest with the inspected value. The default `dry_run: true` previews geometry and warnings in memory.
4. Review the preview. Send the same batch with `dry_run: false` to write once. Reinspect after changes. A stale revision or invalid operation blocks the write.

```json
{
  "file_path": "/path/to/talk.key",
  "slide_number": 3,
  "expected_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "dry_run": true,
  "operations": [
    {"op":"create","alias":"label","text":"Initial state","x":120,"y":320,"width":480,"height":120},
    {"op":"font","id":"label","match":"Initial","font_name":"HelveticaNeue","font_size":42,"bold":true},
    {"op":"paragraph","id":"label","alignment":"center","space_after":0,"line_spacing":1},
    {"op":"create","alias":"arrow","shape":"arrow_right","x":640,"y":380,"width":160,"height":48,"fill":"#17496F"},
    {"op":"align","ids":["label","arrow"],"axis":"center_y"},
    {"op":"layer","id":"arrow","position":"below","relative_to":"label"}
  ]
}
```

## Operations

Use `id` for one object and `ids` for a set. An alias works only after creation in the same batch. Positions use points from the upper left. Use `#RRGGBB` colors.

| Operation | Arguments |
| --- | --- |
| `font` | Optional unique `match`, then `font_name`, `font_size`, `color`, `bold`, `italic`, `underline`, `strike`, `tracking` or `baseline`. Attachments are skipped. |
| `paragraph` | Optional `match`. Set `alignment`, `line_spacing` (multiplier), `space_before`, `space_after`, `left_indent`, `right_indent` or `first_line_indent` (points). |
| `replace_text` | Unique `match` and nonempty `text` within one run. Avoid attachments and line breaks. |
| `create` | Unique `alias`, `x`, `y`, `width`, `height` and optional `text` or styling. Shapes include `rectangle`, `ellipse`, `diamond`, `triangle`, `arrow_left` and `arrow_right`. |
| `appearance` | `fill`, `stroke`, `stroke_width` with stroke color, or `opacity` from 0 to 1. Use `none` to remove fill or stroke. |
| `frame` | Change position or dimensions. Media and equations support movement only. |
| `layer` | Set `position` to `front` or `back`, or use `above` or `below` with `relative_to`. |
| `align` | Set `axis` to `left`, `center_x`, `right`, `top`, `center_y` or `bottom`. The first object anchors the group unless `to` gives a coordinate. |
| `distribute` | At least three objects along `x` or `y`. Preserve outer bounds or set a nonnegative `gap`. |

The preview cannot detect glyph clipping. Review [limits](CEILING.md) and [visual checks](FIDELITY_REPORT.md) before relying on the layout.
