# Shirt Maker

Use `!shirt <text> -k|r` for up to three lines, each ending in `-k` (black)
or `-r` (red). Lines share an automatically fitted size, using bold Lexend
where supported.
For example:

```
!shirt Hello 𝒜 -k 😀 -r
```

The bundled fonts support many scripts, styled mathematical letters, combining
marks such as underlines, and common emoji; emoji use their font's colors.
Not every Unicode character or emoji sequence is covered. Unsupported text is
reported rather than silently replaced. Right-to-left text is supported when
one font covers the entire line; mixing it with emoji or other font fallbacks
on the same line is not supported.

Pillow must include libraqm for text shaping. The `fonts/` directory contains
the bundled fonts and their licenses. Lexend is Copyright 2019 The Lexend
Project Authors and is licensed under the SIL Open Font License 1.1; the full
license text is included in `fonts/NotoEmoji-LICENSE.txt`.
