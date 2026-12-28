---
date: 2026-12-28 22:00
type: decision
status: active
related: []
---

# Decision: 0.6 is a new grammar; the forms its first draft adds

**Proposed.** Written in an unattended run. The maintainer has not confirmed the
points below; until he does, they are the draft's answers, each marked
**[designed here]** in [`spec.md`](../../spec.md).

## What changes

- 0.6 is a new grammar. The promise of the first 0.6 draft, that 0.5 documents
  stay valid as they are, is withdrawn: `aim upgrade` converts them once.
- [`docs/spec-0.5.md`](../spec-0.5.md) keeps the text that `src/` and `ts/`
  implement, until they move.
- The closed tables are in `src/aimformat/registry-0.6.json`. `scripts/v06.py`
  makes Appendix A from them and checks the examples, the ten documents and
  the wrong twins in `tests/fixtures/v06/`.

## Repairs: forms that did not work as first planned

| Planned | Tried | Now |
|---|---|---|
| a stretched picture with `preserveAspectRatio="none"` alone; a cropped one with `viewBox` alone | Chromium 149 does not stretch the first and shows the wrong part of the second | `viewBox`, and the size of the picture on `use` |
| symbols directly in `aim-assets` | not drawn | one `svg` of size 0 around them |
| `odd-rows` in `data-look` | Word has one switch for both bands | six switches, `banded-rows` among them; `odd-rows` and `even-rows` stay the parts of the style |
| indents by `padding` alone | CSS has no negative padding | negative `margin-left`, `margin-right` |
| `td` as a selector in the styles | a second place for the look of plain text | bare text of a cell is a paragraph of the style `p` |
| the start number of pages falls back to `@page` | every section would begin again | `--page-start` never falls back |
| line grid as a setting of the document | Word has it per section | `--grid` in `@page` |
| `--based-on:p` on each style | the common case costs tokens | left out when it is the default |

## Forms designed while writing

Styles: escapes in quoted text; classes that begin with a digit or clash; one-off
outline levels; the strength of `p` and of the parts of table styles; the three
steps of counting; `--add-space`, `--page-start`, `--run-in`, `--fit`, `--complex`
and the other properties that CSS lacks; the names of kinds of line.
Text: nesting of marks; `<br class="clear">`; `data-sym`; notes with a mark of
their own; what a cross-reference shows; attributes and kinds of form controls;
title and gallery of a contents list; properties of the document in the head.
Tables: what `td` may say when it holds blocks; borders on a table and in parts.
Changes: places as numbers and what happens to them; notes that come with an
insertion; words that lose all marks; the second empty block of a split; `after`
in tables; the order of several additions.
History: `line` in `modify`; `follow`; a history that begins again; the event
`upgrade`; the manifest of the kept parts; the fingerprint of the browser rules.
Security: the lists for drawings and HTML blocks; the limits.
All of the table "What became of 0.5".

## Left for a later step

Shapes with free outlines, connectors and groups; words for charts; which MathML
stands for which structure of Word; sources of citations; mixed cases of
right-to-left text; slides.

## Size

Counted with o200k over the ten documents, styles and text without what stands
behind it: 9,414 tokens. The same text in the 0.5 form, written by a script that
imitates today's importer (fonts, sizes and colours on every element; no number
formats, table styles, section setups or references), takes 9,169, and 5,702
without any look. The text and tags in `main` alone are 6,399; the
styles, 2,632, are a fixed cost that these one-page documents hardly share out.
Pending changes cost 997 against 1,973.
