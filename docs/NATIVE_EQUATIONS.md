# Editable equations

## Open presentations

Save the open file first. Live writes change it immediately and can reset undo history. Use `inspect_live_equations` with `file_path` and a one-based `slide_number`. Each U+FFFC in the text marks an attachment. Read the formula from `value` or call `get_live_equation` with its target.

| Target | Meaning |
| --- | --- |
| `box:4` | Fourth top-level text shape in archive order |
| `inline:4:1` | First inline attachment in that box |
| `floating:1` | First floating equation on the slide |
| `floating` | Insert a new floating equation |

### Insert with `add_live_equation`

Replace a unique literal within one style run. Avoid line breaks and attachments. The equation inherits the surrounding font, size and color. Use `before` or `after` to retain the anchor and include any desired spaces in the surrounding text.

```json
{
  "file_path": "/path/to/talk.key", "slide_number": 3,
  "target": "box:4", "anchor": "[speed]", "mode": "replace", "source": "v_0"
}
```

For a floating equation, omit the anchor. Supply both coordinates in slide points or omit both to use the top left.

```json
{
  "file_path": "/path/to/talk.key", "slide_number": 3,
  "target": "floating", "source": "E=mc^2", "x": 300, "y": 180
}
```

### Update with `edit_live_equation`

Inspect again after insertion because ordinals can change. Copy the current source exactly into `expected_source`. Use the same call for floating targets.

```json
{
  "file_path": "/path/to/talk.key", "slide_number": 3,
  "target": "inline:4:1", "expected_source": "v_0", "source": "\\frac{v_0}{2}"
}
```

## Offline files

`list_equations` reads a saved file, optionally filtered by slide. `get_equation` takes `file_path`, `slide_number` and `object_id`. These tools read the archive without opening Keynote. Unsaved edits are invisible.

Both writers require a **new** `output_path`. `add_equation` inserts a floating formula with `source`, `x` and `y` on the specified slide. `edit_equation` can change existing inline or floating formulas.

```json
{
  "file_path": "/path/to/talk.key", "slide_number": 3, "object_id": 12345,
  "expected_source": "v_0", "source": "v_1", "output_path": "/path/to/revised.key"
}
```

## Check the result

The reader recognizes native source in IWA type 3005, field 103. A picture of a formula has no editable source. Writes use the local EquationKit renderer and verify the stored source. Check the rendered slide for reflow. After a warning or timeout, inspect again before repeating an insertion. See [write limits](CEILING.md).
