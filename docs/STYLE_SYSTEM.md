# Text and shape styles

For an open file, inspect resolved styles on the slide. Use [layout operations](NATIVE_LAYOUT.md) to derive local overrides and preserve shared theme styles. Use `match` for a unique substring and omit it to format the full target. Check for substituted fonts and line wrapping.

## Legacy deck builder

`build_deck` accepts a built-in style or a `.keynote-mcp.toml` style. Roles, palette entries, connectors, zones and modules belong to the builder. A compact example follows.

```toml
[style]
name = "talk"
keynote_theme = "Basic White"
width = 1920
height = 1080

[style.type.caption]
font = "HelveticaNeue"
size = 22
color = "#17496F"

[style.palette]
accent = "#17496F"
```

A builder element can use `role` set to `caption`. Background operations take explicit properties such as `font_size` and `color`.
