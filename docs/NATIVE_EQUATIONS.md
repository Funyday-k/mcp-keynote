# Native equations in Keynote

## Background editing of an open presentation

The four live tools operate on an open, **saved** single-file presentation.
They use read-only Apple Events to check the document, direct IWA archive edits,
Keynote's local EquationKit renderer and macOS file coordination. No window
activation, screen access, mouse events, keyboard events, clipboard access or
Accessibility permission is required. Tested on local files in Keynote 16.0.

These operations change the original file immediately. Keynote reloads the
coordinated update. Undo history and editing selections may reset. There is no
guaranteed Command-Z rollback. Use the offline tools when you want a separate
output. The tool refuses unsaved edits. Finish typing and save before calling
it. Do not edit the same presentation concurrently. Cloud collaboration,
package directories and encrypted files are unverified or unsupported.

Use the fork's stdio entry point on macOS with Apple Events access to Keynote
and Xcode command line tools. Keynote must already be running with the file open.
Keep working in another application. There is no need to bring Keynote forward,
change slides or adjust zoom.

1. Call `inspect_live_equations` with `file_path` and a 1-based `slide_number`.
   Each inline attachment appears as U+FFFC in the text. The separate equation
   entries contain the actual source in `value`.
2. Use the returned targets. `box:4` is the fourth top-level text shape in slide
   archive order, `inline:4:2` its second attachment, and `floating:1` the first
   floating equation. Slide-local ordinals can shift. Reinspect after insertion.
3. Call `get_live_equation` for the exact source or use the operations below.
   If an anchor is ambiguous, crosses a style boundary, contains a line break or
   an attachment, or the local style cannot be resolved, choose a simpler anchor.
   Inline insertion inherits local font, size and color.

### Inline insertion

Call `add_live_equation` with a box target and a unique literal anchor. The
default `replace` mode replaces only that exact text. Use `before` or `after`
to retain the anchor. Spaces around a formula come from the surrounding text.

```json
{
  "file_path": "/path/to/talk.key",
  "slide_number": 3,
  "target": "box:4",
  "anchor": "[velocity]",
  "mode": "replace",
  "source": "v_0"
}
```

### Floating insertion

Use the same `add_live_equation` tool with `target` set to `floating`. Omit the
anchor. Optional paired coordinates are in slide points, measured from the top
left. Floating equations default to 36 pt black at (0, 0). Provide both x and y
to position the object and check layout after insertion.

```json
{
  "file_path": "/path/to/talk.key",
  "slide_number": 3,
  "target": "floating",
  "source": "\\Gamma_A=\\frac{C_\\odot}{2}",
  "x": 300,
  "y": 400
}
```

### Reading and updating

Call `get_live_equation` with `file_path`, `slide_number` and the target ID.
It reads the archived source without opening the editor. To update, pass the
returned source as `expected_source` to `edit_live_equation`. Floating and inline
targets use the same operation. The example assumes a first attachment in box 4.

```json
{
  "file_path": "/path/to/talk.key",
  "slide_number": 3,
  "target": "inline:4:1",
  "expected_source": "v_0",
  "source": "\\frac{v_0}{2}"
}
```

### Verification and failure handling

The writer builds a temporary candidate, checks its object references and reads
back the source. It checks Keynote's modified flag and document ID again before
commit. The Foundation helper checks both SHA-256 digests under ordinary
`NSFileCoordinator` write access, then replaces the file and verifies the new
digest. Temporary staging is removed after the operation.

Use ordinary writing options. The
[forReplacing option](https://developer.apple.com/documentation/foundation/nsfilecoordinator/writingoptions/forreplacing)
can act like deletion and caused Keynote to close the document during testing.

`verified` confirms saved source and continued presence of the same open document.
`live_check` identifies additional evidence such as an image count, geometry
change or updated text attachment. For other slides the live check covers only
the document ID. Reading objects on an inactive slide via Apple Events may
navigate the presentation, so the bridge reads those objects from the archive.
This check alone cannot certify visual layout. If the result contains a warning,
inspect before retrying. Never repeat an insertion automatically after a timeout.

## Offline editing of saved files

The four offline tools are separate from the live editor. They work with a saved, unencrypted,
single-file `.key` presentation. Save the document first. Unsaved changes in an
open window are invisible to these tools. No command activates Keynote, selects a
window, uses the clipboard or sends keystrokes.

The reader uses Python alone. Writes require macOS with Keynote installed in
`/Applications` and the Xcode command line tools. Tested with Keynote Creator
Studio 16.0. Keynote's private archive format and frameworks can change. Use
trusted local decks. Keep the original until you have checked the copy.

### Calling the offline tools

1. Call `list_equations` with `file_path` and optionally `slide_number`. The returned
   `equations` array includes the source, placement, object ID, font, size, color
   and geometry. Slide numbers start at one and include skipped slides. Inline
   equations have no absolute x or y.
2. Call `get_equation` with `file_path`, `slide_number` and `object_id` to refresh
   one match. Use the native object ID from this file, never an image index.
3. To change an equation, pass the exact current source as `expected_source`.
   To add a floating equation, specify the top left in slide points and optionally
   `font_size` (default 36 pt, black). Use bare LaTeX without dollar signs or
   self-contained MathML rooted at a math element.
4. Both write tools require a new `output_path`. Use that output as the next input.
   Open the resulting file in Keynote and check the layout. The archive retains
   cached thumbnails, which can show the previous content until Keynote updates
   them. Export the slide for a reliable visual check. Double-click the equation
   to inspect the source and preview in the native editor.

Example arguments for `add_equation` follow.

```json
{
  "file_path": "/path/to/input.key",
  "slide_number": 1,
  "source": "\\Gamma_A=\\frac{C_\\odot}{2}",
  "output_path": "/path/to/added.key",
  "x": 240,
  "y": 180,
  "font_size": 44
}
```

Example arguments for `edit_equation` use a sample ID. Substitute the actual
`object_id` returned by `add_equation` or `list_equations`.

```json
{
  "file_path": "/path/to/added.key",
  "slide_number": 1,
  "object_id": 12345,
  "expected_source": "\\Gamma_A=\\frac{C_\\odot}{2}",
  "source": "\\Gamma_A=\\frac{C_\\odot}{4}",
  "output_path": "/path/to/edited.key"
}
```

### Archive implementation and scope

The reader follows the document slide tree, then inspects type 3005 records in
the slide's IWA archive for source field 103. An ordinary image can carry a PDF
with embedded LaTeX and still lack this native field. There is no OCR fallback.

For writes, a short-lived local helper uses Keynote's EquationKit and TSText
to render a tight PDF. The helper checks the embedded source by reading it
back. The writer updates the equation, dimensions, baseline, resource checksum
and metadata. Adding an equation also adds the slide references and object
IDs. A second read checks the candidate before linking it into place without
overwriting the destination. The helper ships as source. No Apple binaries
or assets are bundled.

Editing supports simple floating and existing inline equations. Resizing can
change line wrapping or overlap adjacent objects. Grouped, rotated, locked,
shared-PDF or inconsistent records are rejected for editing. Adding a floating
equation requires the theme's native equation image style. Inserting an inline
equation into an arbitrary text range and parsing Markdown are outside these
four tools. Package directories, encrypted archives and other Keynote versions
have no compatibility guarantee.

### Offline reproduction

Use the project's normal stdio entry point from this checkout. Run the unit
tests with `uv run pytest tests/unit`. The archive tests use synthetic records
and a stub renderer. For a local smoke test, create a blank deck, apply the
example calls, then confirm the result with Keynote's
[Edit Equation dialog](https://support.apple.com/guide/keynote/add-mathematical-equations-tan72a69d01f/mac).
Move the equation in Keynote, save, close and read the result again. Check the
new position and the original source string independently.
