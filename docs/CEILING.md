# Editing limits

- **Files.** Use local, unencrypted, single-file `.key` archives. Avoid package directories, coauthoring and simultaneous edits. Save before a live operation. Keynote can reset undo or text selection on reload.
- **Equations.** Use native formulas. Screenshots and ordinary PDF images have no editable source. Locked, grouped, rotated or shared-resource equations may be rejected. Floating insertion needs an equation style in the theme.
- **Layout.** Target simple top-level objects. Placeholder text can be formatted, but geometry changes are restricted. Avoid locked objects, groups, rotated frames and complex annotations. Arrows are vector shapes without connector behavior.
- **Validation.** Automatic text heights are estimates. Inspect for clipping, fallback fonts and reflow after rendering. A post-write warning can mean the change already landed.
- **Compatibility.** The archive and renderer are private Keynote interfaces. The [14.5 scripting dictionary](keynote-14.5.sdef) describes only the legacy AppleScript interface. Test a representative file after upgrading Keynote.
