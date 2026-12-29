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
| a fingerprint of the styles on `aim-engine` | the rules themselves could say anything, and most of what they are made from was not in it | a checker makes them again and compares all of them |
| pictures outside the hash, since their ids are hashes | six digits can be hit by trying, and `viewBox` was free | a hashed line for each picture, with the whole hash |
| rows and cells by number | a row added by hand moves the numbers, and the wrong row is deleted | the first words beside the number |
| a format change says what is new | "no style" could not be said | `as` always names the style |
| highlight and shading in one property | shading in a highlight colour came back as highlight | `--highlight` by name, `background` for shading |

## Forms designed while writing

The file: a closed list of `meta`; no HTML comments; what only programs read last,
on one line each.
Styles: escapes in quoted text; classes that begin with a digit or clash; one-off
outline levels; the strength of `p` and of the parts of table styles; the three
steps of counting; `--add-space`, `--page-start`, `--run-in`, `--fit`, `--complex`
and the other properties that CSS lacks; the names of kinds of line.
Text: nesting of marks; `<br class="clear">`; `data-sym`; notes with a mark of
their own; what a cross-reference shows, seen from where it stands; attributes and kinds of form controls;
title and gallery of a contents list; properties of the document in the head.
Tables: what `td` may say when it holds blocks; borders on a table and in parts.
Changes: places as numbers and what happens to them; notes that come with an
insertion; where new words go; words that lose all marks; the second empty block of
a split; what moves with a join; `after` in tables, beside notes and floating
things; added columns; the order of several additions. A base has to do something
at the place that the dependent change names, and what exists only in a pending
change is reached through it alone, rows and cells as `c-10 r1 c2`; two format
changes of the same words; comments on the words of a change; a closed list of the
attributes of each kind of change.
History: `line` in `modify`; `follow`; `base` in the event of a dependent change;
`proposed` on the first event of a decision and on no other; the pending changes
followed backwards, so that each field of a decision is compared with something; a
history that begins again; the event `upgrade`; the manifest of the kept parts; the
version of the browser rules. `superseded` is gone: a change is accepted or
rejected.
Security: the lists for drawings, formulas and HTML blocks; the limits, among them
63 columns and 100 changes that build on each other; a largest value for every
number; one way for text into the rules for browsers, and the list of selectors
against which the finished rules are read back.
All of the table "What became of 0.5".

## Left for a later step

Who undid a rejection, and when, is not recorded: the change is pending again and
nothing says since when. A third decision, `reopened`, would.

Shapes with free outlines, connectors and groups; words for charts; which MathML
stands for which structure of Word; sources of citations; mixed cases of
right-to-left text; slides.

## Size

Counted with o200k over the ten documents, styles and text without what stands
behind it: 9,395 tokens. The same text in the 0.5 form, written by a script that
imitates today's importer (fonts, sizes and colours on every element; no number
formats, table styles, section setups or references), takes 9,159, and 5,705
without any look. The text and tags in `main` alone are 6,402; the
styles, 2,610, are a fixed cost that these one-page documents hardly share out.
Pending changes cost 1,005 against 1,973.

What `cat` prints of the ten files: 25,427 tokens, of which 12,647 stand before the
end of the comments. Before the browser rules were cut to what a document needs and
the pictures, the history and the kept parts were put behind them, it was 40,412
with 13,029 at the front. The browser rules alone went from 21,269 to 6,249.

Shortenings that were measured and left: widths of columns in one attribute saves
1.3 %, lengths without `pt` 1.3 % (and is no CSS), no end tags 4.7 % and no quotes
4.4 % (both make hand edits fragile), no ids where nothing names a block 5.7 % (an
agent then has no address for it). The note for agents was cut from 62 words
to 40, which saves 44 tokens in each file.
