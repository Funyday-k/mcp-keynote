# Object identity

Slide numbers start at 1. Inspect after each write and keep references scoped to the same file and slide.

| Interface | Reference |
| --- | --- |
| Layout | Numeric `id` from `inspect_native_slide`. Use the same response's `sha256`. Creation aliases expire after the batch. |
| Live equations | Slide-local ordinals such as `box:4`, `inline:4:1` and `floating:1`. Insertion can shift them. |
| Offline equations | Numeric `object_id` from `list_equations` plus `slide_number`. |
| Legacy AppleScript | Raw one-based index within each class. A visible placeholder occupies a slot. Suppress duplicate placeholder records without renumbering later objects. |

Text offsets use UTF-16 code units. Prefer unique literal anchors. Avoid converting an index from one interface into a target for another.
