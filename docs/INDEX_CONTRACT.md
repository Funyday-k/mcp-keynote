# Object identity

Slide numbers start at 1. Inspect after each write and keep references scoped to the same file and slide.

| Interface | Reference |
| --- | --- |
| Deck | Use `slide_id` and the table or image `id` from `inspect_native_deck`. New table aliases expire after one batch. Inspect a duplicate before editing it. |
| Layout | Numeric `id` from `inspect_native_slide`. Use the same response's `sha256`. Creation aliases expire after the batch. |
| Live equations | Slide-local ordinals such as `box:4`, `inline:4:1` and `floating:1`. Insertion can shift them. |
| Offline equations | Numeric `object_id` from `list_equations` plus `slide_number`. |

Text offsets use UTF-16 code units. Prefer unique literal anchors. Avoid converting an index from one interface into a target for another.
