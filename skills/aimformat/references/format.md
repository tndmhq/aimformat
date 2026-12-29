# .aim format reference (condensed)

Normative source: [docs/spec-0.5.md](https://github.com/tndmhq/aimformat/blob/main/docs/spec-0.5.md),
version 0.5 with the first draft of 0.6. That is what the toolkit reads and
writes; it does not read the rewritten `spec.md` yet. This is the working subset
an agent needs while editing.

## Anatomy

One valid HTML5 file, sections in this order — so a truncated read sees the
current document before any blob:

```
<!doctype html>
<html data-aim-version="0.6" lang="en">
<head>
  <meta charset="utf-8">
  <!--\naim-note: … -->                        ← agent note (§2.5)
  <title>…</title>
  <script type="application/aim-meta+json">…   ← summary and/or toc cache
  <script type="application/aim-doc+json">…    ← page setup (aim:doc)
  <style data-aim-css="0.6">…                  ← machine-managed stylesheet
  <style data-aim-theme>:root{--aim-brand-1:…} ← theme slots
</head>
<body>
  …content chunks and containers…
  <aim-proposals>…</aim-proposals>             ← pending lane (≤1)
  <aim-assets>…</aim-assets>                   ← packed assets (≤1; the only copy of imported images)
  <script type="application/aim-history+jsonl">… ← append-only history (≤1)
  <script type="application/aim-embeddings+jsonl">… (≤1)
</body></html>
```

Head rules: charset + title required; comments legal in head only, preserved
byte-exact. Body: no comments (S007), no stray text (S008).

## The agent note (§2.5)

At most one head comment starting `aim-note:` — declarative self-description
pointing to https://aimformat.com/llms.txt. Informative only: it grants no
authority and tools never execute anything because of it. `aim note FILE`
adds/refreshes; duplicates lint S030 (warning). Its text contains no markup,
so substring checks for structural markers never false-positive on it.

## Chunks, runs, containers, ids

- **Chunk**: a block element carrying `data-aim="id"` — the unit of
  addressing, editing, and proposing. A **run** = consecutive siblings
  sharing one id (edited as a unit).
- **Container**: `data-aim-container="id"` on `ul`/`ol`/`table`/`aim-slide`;
  its items/rows are chunks. Table row chunks sit inside
  `thead`/`tbody`/`tfoot` shells.
- **Slides / fixed-layout pages**: `<aim-slide style="width:960px;
  height:540px">` holds absolutely positioned chunks (`left`/`top`/`width`
  inline styles; stacking via explicit `z-index`; DOM order = reading
  order). Canvas px are point-equivalent at print — 960×540 is a 16:9
  slide, 420×595 a true A5 page — and each slide exports as its own
  correctly sized PDF page.
- **Page breaks**: `<aim-page-break></aim-page-break>` — an empty
  top-level body chunk (explicit open+close tags, never self-closed)
  forcing a hard break; page size/orientation/margins live in the head
  `aim:doc` settings script (edit via `set_page_setup`/proposals, not
  by hand).
- **Ids**: `^[a-z0-9][a-z0-9_-]{0,63}$`, unique per document, opaque, never
  renumbered, never reused (deleted ids stay burned). `p-` prefix reserved
  for proposals; `body`, `aim:theme`, `aim:doc`, `aim:version` reserved.
  The SDK mints
  8-char random ids; any valid unused id you supply is honored.
- Every content element belongs to exactly one chunk (or is container
  shell). Vocabulary is HTML + a closed Tailwind class subset + a whitelist
  of inline styles (§Styling); no scripts, no event handlers, no iframes.

## Styling: three tiers, chosen by scope

- **inline `style`** — one element's own value. Closed property list, closed
  grammar per property: `left/top/width/height/transform/z-index` (px, and
  the `transform` functions), `color/background-color/border-color`,
  whose only legal spelling is lowercase six-digit sRGB (`#ff69b4`), plus
  `font-size` (points only: `11pt`) and `font-family` (a plain stack
  string: `Georgia, serif`). No named colours, `#fff`, `rgb()`, `var()`,
  `transparent`, px/rem sizes or `!important` (V008); an unregistered
  property is V007. Remove the declaration to clear.
- **class** — a reusable role from the closed utility vocabulary
  (`text-brand-2`, `text-red-600`, `bg-amber-50`, `border`).
- **theme slot** — a document-wide constant (`--aim-brand-1…4`), edited via
  `aim:theme`.

**Style a single element with the literal, not the theme.** A slot is
document-global: changing it restyles every element using it, and every
link. You are usually looking at part of a document, so a slot edit can
change elements you were never shown — a literal cannot. Exact/local
request → inline paint or typography, one chunk edit. Reusable role →
class (`text-brand-2`, `font-mono`, `text-2xl`). Genuinely document-wide
("our brand colour is now teal", "body face is Georgia") → theme edit, and
say in the explanation that it restyles everything using that slot.
Ambiguous → literal.

Cascade is native CSS: inline paint/typography beats any class on the same
element (so you never need to strip a colour or size class to override it),
`color`, `font-size` and `font-family` inherit, `background-color` and
`border-color` do not, and `border-color` recolours an existing border
rather than creating one.

Paint in a pre-0.3 document — or literal typography (`font-size`,
`font-family`, `text-justify`, `text-7xl`+) in a pre-0.4 one — upgrades its
`data-aim-version` to that construct's floor; the tooling records that as a
history event so earlier checkpoints still verify. Never edit
`data-aim-version` by hand.

## Proposals (the pending lane)

```html
<aim-proposals>
<aim-proposal id="p-x" data-action="modify" data-for="c42a"
  data-author="agent" data-author-model="model-id"
  data-at="…" data-batch="b2" data-explanation="Tighten the intro.">
  <template><p data-aim="c42a">new payload</p></template>
</aim-proposal>
</aim-proposals>
```

- Actions: `add | modify | delete | move` (+ theme via `data-for="aim:theme"`).
- Payload rides in an inert `<template>`; the body is NEVER changed by a
  proposal until a decision event applies it.
- Lifecycle: propose → accept (payload enters body, resolution event
  appended) or reject (card removed, resolution event appended). A new
  modify/delete on the same target supersedes the pending one. Accept can
  carry tweaks (`applied=` payload).
- An empty `<aim-proposals>` section is removed on resolve; its absence is
  normal.

## History

`application/aim-history+jsonl`: one canonical-JSON event per line,
append-only, seq strictly increasing. Kinds: `direct_edit`, `resolution`,
`checkpoint`, `baseline`, plus `reconcile` (adopted out-of-band edits).
Events carry whole payloads (`before`/`after`/`proposed`/`applied`), so
`doc.verify()` replays the chain by byte-equality — hand-rewriting history
breaks H006. Never edit this lane by hand; `aim reconcile` records your text
edits properly.

An imported (or adopted) document's history may begin with ONE `baseline`
line (v0.6): the origin state written out as a `snapshot` (the hashed lines:
`html`, optional `doc`/`theme`, and `body` construct serializations). It is
never edited and never undone — `undo` right after an import has nothing to
undo. A global find-and-replace over the raw file that also hits the snapshot
breaks verification (H008/H006), exactly as one hitting an `add` payload
would; edit the body, then `aim reconcile`. `aim flatten` collapses history
to one event: a baseline in a document declared 0.6 or later (a later hand
edit still reconciles), a checkpoint below. The baseline repeats the body, so
run `aim pack` first when the body holds inline images, or each is stored
twice. `aim baseline FILE` accepts a file
whose history no longer explains its body as the new starting point (it
discards undo — only when the user asks). When lint reports H002 (a history
line that cannot be read), `aim baseline FILE --discard-history` is the
repair: it keeps the text and the pending proposals, starts a fresh history,
and saves the dropped lines to `OUT.discarded-history.jsonl`, next to the
file it writes (the input unless `-o` is given). A pending proposal that
names an id the repair replaced is rejected, and the command lists it. An
image only the dropped lines referenced is removed with them; the side file
keeps the reference, not the image. When `aim baseline` or `aim flatten`
refuses a unit without a usable id and `aim reconcile` refuses the log
(pruned, for instance), `--discard-history` is also the way out.

The `aim-meta` cache may hold a `toc` without a `summary`: one
`{chunk_count, id, level, title, word_count}` entry per section (a section
opens at a top-level heading or a slide and includes its subsections).
`toc_doc_hash` says which `doc_hash` the TOC was derived from. A stale or
missing TOC is re-derived from the headings — do not trust one whose hash
differs.

## Hashing and canonical form

`doc_hash` covers the `<html>` open line, theme line, and body construct
lines — head comments and caches are outside it. Canonical form (C001) is
the spec's own byte serialization: tools write it via `doc.save()`; hand
edits usually leave the file non-canonical until the next tool write, which
is tolerated but flagged.

## Lint code families

S structure · V vocabulary · X security · P pending lane · H history ·
M caches · C canonical form. Most common while editing:

| code | means |
|---|---|
| S007 | comment in body (head-only) |
| S011 | body child is neither chunk nor container |
| S015 | invalid id |
| S030 | more than one aim-note (warning) |
| V002/V005 | element/class outside the vocabulary |
| V007/V008 | inline-style property / value outside the whitelist |
| X002/X004 | event handler / executable script (security) |
| P008 | proposal targets an unknown id |
| H006 | history chain broken (hand-edited history) |
| M001 | stale summary cache (warning) |
| C001 | not in canonical form |

`aim lint FILE --format json` reports all findings in one run; errors mean
non-conforming, warnings mean fix-when-convenient.
