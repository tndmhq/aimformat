# Toolkit architecture

Curated map of how the v0.3 reference toolkit fits together. Read this
before changing code; update it when the shape changes.

## One registry drives everything

`src/aimformat/registry.json` is the machine-readable vocabulary: elements,
attribute allowlists, class tables, inline-style whitelist + grammars,
theme slots, event field schemas, proposal actions, canonical attribute
order, and the lint-rule code table. Three artifacts are derived from it
and MUST NOT be hand-maintained:

1. the linter's tables (`registry.py` exposes typed accessors, `lint.py`
   consumes them),
2. the stylesheet (`css.py::generate_aim_css()` — element base layer +
   every registered utility + `aim-*` chrome),
3. spec Appendix A (`scripts/gen_spec_appendix.py`; `tests/test_spec.py`
   fails when stale).

`tests/test_spec.py::test_lint_rule_codes_match_registry` keeps the rule
codes bidirectionally in sync with what `lint.py` can actually emit.

## Module map (`src/aimformat/`)

| module | job | key invariant |
|---|---|---|
| `dom.py` | mini-DOM + transparent HTML reader | reports the file as written (no tag inference) so canonical round-trips are byte-exact |
| `canonical.py` | serializer, escaping, `doc_hash`, canonical JSON | THE definition of equality; every other module defers to it |
| `document.py` | `AimDocument`: ops, pending lane, verify, time travel, assets; `baseline()` (one snapshot-carrying origin event, §6.9; with `discard_history=True` the repair for an unreadable log: the block is dropped unparsed, seq continues the highest readable one, units without a usable id get fresh ids with every body id passed as `expected_alive`, never adoption's empty set, which would dangle a pending modify's target; a card whose target or anchor names an id that was replaced, an invalid spelling, is rejected after the baseline by `_reject_cards_naming`) and `flatten()` (collapse to ONE event at seq+1, never zero lines: in documents declared 0.6 or later a baseline written by the same `_record_baseline` and refused by the same `_refuse_unsnapshottable`, whose id refusal points at `reconcile()` unless reconcile's `_check_log` refuses the log, and then at `discard_history=True`; below that a checkpoint, a pruned log); `dumps()` builds and refreshes the TOC cache like aim.css, in documents declared 0.6 or later (below that it never touches the meta block) | every state change mutates the tree AND appends the matching event — never one without the other; a lazy per-instance `_HistoryIndex` derives parsed events, id reservations/tombstones, and seq/batch counters from authoritative JSONL + pending state, then the three history writers update it incrementally; replay/verify always run on a deep copy (`DocState` over a clone), never the live tree |
| `events.py` | `Actor`/`Event` over canonical dicts | unknown fields ignored; `x_*` reserved |
| `toc.py` | the compact TOC (§8.1): which construct opens a section, how far it runs, its word and chunk counts, the entry-shape checks, `Section` reads | pure functions over the top-level constructs, shared by `outline()`, `section()`, `dumps()` and lint; the counts are informative, so lint checks the entry shape and `toc_doc_hash` and never recomputes a count |
| `lint.py` | the verifier; stable codes S/V/X/P/H/M/C | collects all findings in one run; `C001` byte-compares the source against the canonical serialization |
| `reconcile.py` | repair out-of-band edits; adoption path for hand-written files | edit script from expected state E (the log's origin — the `baseline` snapshot when the log begins with one, else the empty document — plus forward replay) to actual body A, appended as `origin:"reconcile"` events so `verify()` passes by construction; refuses pruned and damaged logs (a flatten below 0.6 leaves a pruned log; one at 0.6 or later leaves a baseline, which reconciles) and an ambiguous hand-bumped first-paint version; adopts a history-less file declared ≥ 0.6 as ONE baseline, below that as one `add` per construct (never raises a declaration as a side effect); never rewrites body content (only ids) |
| `css.py` | deterministic stylesheet | budget guarded by tests (<40 KB raw) |
| `paint.py` | computed paint (text colour, background, per-side borders) for content trees | runs the real cascade against the GENERATED stylesheet, including supported descendant base rules; resolves each live construct once per export into immutable records keyed by object identity, never treats structural `body` chrome as authored state, and never writes to the tree |
| `pagesetup.py` | `aim:doc` page validation, resolved geometry, and print CSS | the registry defines sizes, margins, and defaults; PDF, DOCX, and editors consume the same `PageSetup` |
| `ingest.py` | DoclingDocument dict → chunks | dict-shaped input only — docling never becomes a dependency; run `formatting`/`hyperlink` and `inline` groups map to strong/em/u/s/sub/sup/a (safe schemes only). **Presentation is lost UPSTREAM, not here:** docling's `formatting` model carries only `bold`/`italic`/`underline`/`strikethrough`/`script`, so colour, paragraph alignment, and font size never reach this mapping at all (measured 2026-07-22 — a centred, red, 24 pt DOCX paragraph arrives as a bare `<p>`). Word's **Quote** style is flattened the same way: docling labels it plain `text`, so it lands as `<p>`, not `<blockquote>`. STRUCTURE otherwise survives well — headings, ordered vs unordered lists, tables, and hard page breaks all round-trip. Recovering any of them needs a python-docx side pass over the original file, the way `convert/_docx_pages.py` already does for pagination — there is nothing to fix in `ingest.py` |
| `convert/` | text/Markdown/DOCX/PDF import and Markdown/HTML/PDF export | stdlib directions stay dependency-free; Markdown, Docling, and Playwright imports remain lazy behind extras; every importer ends in `ingest.finish_import` — ONE `baseline` event (seq 1) instead of an `add` per construct, plus the TOC when the body has a heading or slide. **Images are packed before any history is written** (IMPORT-D15b): the DOCX importer packs both tracked views through one collection before alignment, docling and Markdown pack each block before `add_chunk`, and `finish_import` registers the collected assets after its gc pass — so no event (not even the `add`s kept on the H008 fallback) carries image bytes. An image is packed when `AimDocument._image_dimensions` reads its size from the header (PNG, JPEG, GIF, BMP, WebP, TIFF; standard library only, every offset checked, `None` and never an exception on a malformed header); any other image stays inline and the DOCX import report counts it. `to_pdf` prints exactly `to_print_html` (public, stdlib), so a caller with its own Chromium prints the same pages without Playwright |
| `convert/_docx_revisions.py` + `_docx_tracked.py` | Word tracked changes → pending proposals on the ORIGINAL body | the seam side resolves `document.xml` into a reject view (body) and an accept view (target), stamping every `w:p`/`w:tr`/`w:tbl` with a source key; the converter carries those keys as a private `data-aim-src` (stripped before anything is written). Alignment is by key, never position — both conversions are sorted by key, so merging them interleaves deletes and inserts where the source has them. **No card without a revision**: a difference no revision record inside the chunk explains is converter noise and keeps the original. The lane goes through `AimDocument._propose_lane` (the batch-propose primitive: one projection, same P-rules as `propose_*`) and is validated once (accept-all = adjusted accept view, reject-all = body, proposals lint) before it is returned; fine alignment degrades to whole containers, then refuses with `ParseError` — never drops content |
| `export_docx.py` | .aim → Word incl. `w:ins`/`w:del` tracked changes | packed images (`<svg role="img"><use href="#asset-…">`) export from the registry like inline `<img>` ones (a figure whose image python-docx cannot embed, such as WebP, gets the `[image: label]` placeholder); `accept-all`/`reject-all` resolve a throwaway copy through the real accept/reject machinery; grouping box paint is carried to emitted descendants, tracked block/cell box paint rides revision runs, and generated external-link suffixes use the link's computed paint; the tracked export lands a body anchor's arrivals as `accept_all()` does, replaying the lane only for a pool that a move, a moved or deleted block, a hand-written shell or a backward chain can reorder (`_unsettled_cards`), and a pending move left anchored on its own target (§5.4's reject fallback) writes no move when it lands nothing: no card made before it waits in the target's zone, or the lane's replay sees its accept leave the block where it stood (`_lands_nothing`); cards chained on a move written as no move land after the target, while a card chained on the id of a move it writes still lands at the end of the document (older, tracked); a table or list is not written whole, neither as a moved container's arrival nor as a pending modify's payload, when accepting the lane deletes every member that writing it would bring (`_arrives_empty`: a member's delete counts only when made after the modify that brings the member; a card adding a member changes nothing, since neither writes that member: it lands at the end of the document, older, tracked) |
| `cli.py` | `aim` entry point (also installed as `aimformat`) | exit codes 0/1/2; `--format json` for tooling; every verb writes with `save()` except `aim baseline --discard-history`, which runs on a file already damaged: it writes the dropped block to an owner-only side file created exclusively, fsyncs it, then replaces the document through a temporary file and `os.replace()` |
| `note.py` | canonical agent-note template + helpers (spec §2.5) | the note text contains no markup — structural substring checks must never false-positive on it |
| `mcp.py` | MCP server (FastMCP, stdio); extra `[mcp]` | six workflow tools, not a 1:1 SDK mirror; lazy-imported by the CLI so core stays stdlib-only |

## Hard rules

- **Zero runtime dependencies.** Anything heavy goes behind an extra
  (`[docx]` pattern) with a lazy import and an actionable error message.
- **The file is canonical on disk.** `dumps()` refreshes only the
  machine-managed caches (the stylesheet, and the TOC in 0.6 documents);
  everything else must already be canonical —
  if a test fails with C001, fix the producer, don't post-process.
- **Ids are never reused.** Deleted and recorded payload ids stay burned in
  `_HistoryIndex`; its sole instance-lifetime ledger survives prune/flatten
  without being persisted. `baseline(discard_history=True)` keeps the
  tombstones the instance already holds but burns nothing from the text it
  drops: that text is never parsed. `_taken_ids()` combines that history/pending cache
  with a fresh body-tree scan. There is deliberately no mutable id→node tree
  index. Every in-place pending-card mutation must update that document
  instance's `_HistoryIndex` before the next id/history read; this includes
  validation clones, whose indexes are populated when `_clone()` creates them.
- **Pending lanes are creation-order programs.** Every SDK proposal is
  validated against a clone containing all earlier pending cards applied in
  creation order. The projection answers *structural* legality only: no-op
  guards (identical content, no-op move) judge against the current document,
  cards the new proposal supersedes (§5.4) are excluded from structural replay
  while their payload ids stay reserved for replacement normalization, and
  proposal targets plus add/move destination containers must exist in the
  current body. Recorded add/move anchors must also resolve there; the one
  sanctioned exception is a position on a pending add's payload root, which is
  written as the proposal-id chain so accepting or rejecting that add rebinds
  every dependent position (lint P008/P011 parity for the linted target/add
  cases). Amending a payload replays the whole lane on a clone first and fails
  closed if the amendment would break a later card.
  `resolution_order()` preserves creation order one ready card at a time; its
  only exception is moving a foreign-reordered chained add behind the pending
  add it names, without letting later cards overtake either one. A lane whose
  cards passed projected validation applies cleanly in creation order.
  Accept-all first replays the whole lane on a clone and refuses with zero live
  mutation if a foreign-authored card, out-of-band edit, or partial manual
  resolution broke the projection. Reconcile uses the same replay as a
  fail-closed fixpoint and records rejections for cards that no longer apply;
  it never searches for a rescuing order. An unorderable foreign chained-add
  cycle surfaces its actual cycle members so reconcile rejects only cycle
  participants, never unrelated valid cards earlier in the lane. The property
  oracle in `tests/test_resolution_order_properties.py` is exactly this
  creation-order clone replay.
- **Payload equality is the verification primitive.** If you change
  canonical form in any way, every stored payload in every fixture/example
  changes meaning — regenerate fixtures and examples, and expect checkpoint
  hashes to move.
- **The agent note is informative-only by spec (§2.5).** Tooling must never
  execute, install, or fetch anything based on header content — the
  vim-modeline lesson, written into the format.
- **Styling is a three-tier system, and the tier follows SCOPE.** One
  element's own value → inline `style` (closed properties, closed grammar per
  property); a reusable role → a class; a document-wide constant → a theme
  slot. The reason literal paint exists at all is that an editing agent sees
  part of a document: a theme slot is global, so satisfying a local request
  through one repaints elements nobody looked at. Any agent-facing text here
  must carry that reason, not just the rule — a rule survives paraphrase into
  someone else's prompt only when it explains itself.
- **A colour question is always "what does the browser compute?"** Never
  "which declaration mentions this property". `generate_aim_css()` emits
  class rules sorted by NAME and CSS is last-wins, so `.border-t{border-top:
  1px solid #e5e7eb}` lands after `.border-red-600{border-color:#dc2626}` and
  `class="border-t border-red-600"` renders GREY. Shorthands reset the
  longhands they omit; matching `border-color` declarations alone produces
  red and disagrees with every renderer. `paint.py` exists so exactly one
  place has to get this right. Element base selectors and supported
  descendants such as `thead th` participate in stylesheet order too: a
  descendant's own base background stops an ancestor background from crossing
  into it even though that default paint is not exported.
- **Only paint the author selected crosses into another format.** A value the
  base element layer supplies (`a{color:…}`, `blockquote{color:…}`,
  `code{background:…}`, a border's default ink inside `border:1px solid …`)
  participates in the cascade — it is what STOPS inheritance — but it is
  never emitted: the recipient's Word template owns those defaults, and an
  unpainted document must gain no explicit colour, shading or border. A bare
  border shorthand therefore exports no default ink. Once an explicit colour
  declaration participates, however, export the final computed value even if
  a later shorthand resets it: the author selected colour, and reporting the
  losing declaration would disagree with the browser.
- **Structural body chrome is not authored rendering state.** `<body>` has no
  aim id and is outside the hashed, addressable body projection. Lint rejects
  `class` or `style` there (V003), paint resolution starts at each live
  construct, and exporters never let body attributes affect output. Pending
  payloads still resolve against their exact future content parent so legal
  ancestor inheritance is preserved. Detached payload resolution also carries
  the future ancestor tag chain. A pending row uses its recorded table shell,
  which lets selectors such as `thead th` match before the row exists in the
  live tree.
- **Grouping borders degrade onto emitted units.** DOCX has no wrapper box for
  a flattened `section`, `div`, `blockquote`, or slide. Its border is copied to
  each emitted block, list item, or table cell; an explicit border on that
  descendant wins side by side. Group backgrounds use the same flattened-box
  approximation. Paragraph and cell shading cannot express a descendant base
  background such as `code { background: ... }` that masks the surrounding
  authored background. In that mixed case, clean DOCX export places authored
  shading on the visible runs instead of the whole paragraph or cell.
- **The declared version is authored state.** `dumps()` never rewrites
  `data-aim-version`, S002/S006 warn only for a version the tool does NOT
  implement, and introducing markup an older version lacks records an
  `aim:version` modify event in the same batch as the first painted edit (spec
  §3.7) so earlier checkpoints keep verifying and replay restores the declared
  version. A paint-bearing amendment moves its card into the upgrade batch.
  Resolution paths inspect both `proposed` and `applied`, including rejection,
  supersession, and an unpainted accept-with-tweaks payload, because history
  retains the original proposal. Registry metadata (`paint_since`) drives S032
  across live, pending, and retained history payloads, and undo refuses to
  downgrade while any of those payloads still carries paint. A time-travel
  copy can be older because it trims the later events too. The `<html>` open
  tag is inside `doc_hash`; anything that touches it needs an event, exactly
  like the body. An out-of-band editor leaves the old marker in place so
  reconcile can record its change. If it also hand-bumps the marker and
  checkpoints prove the missing `before` value matters, reconcile refuses
  before mutating the file. Malformed history stays the history pass's
  responsibility: the S032 precheck defers malformed JSONL to H002 and
  malformed retained payloads to H006 instead of collapsing lint into S000.

## The TypeScript reader (`ts/`)

`@aimformat/reader` is the official TypeScript **read** library — a
read-only projection of a canonical document (ordered node tree, chunks
with first-class runs, proposals, theme/page setup, `docHash`). Writes are
Python-only by design; the TS side must never grow write paths. Structure
mirrors the Python modules (`dom.ts`/`parser.ts`/`canonical.ts`/
`document.ts`), and three invariants hold:

1. **`ts/src/registry.data.ts` is generated** from `registry.json` (+ the
   aim-note template) by `scripts/gen_ts_registry.py`;
   `tests/test_ts_registry.py` fails when stale.
2. **Parity is pinned by goldens.** `scripts/dump_projection.py` dumps the
   Python projection of `examples/*.aim` + `tests/parity/fixtures/*.aim`
   (edge fixtures from `scripts/gen_parity_fixtures.py`) to
   `tests/parity/goldens/`; `tests/test_parity_goldens.py` asserts
   regeneration is byte-stable, and the vitest suite asserts the TS
   projection equals the goldens field-for-field (plus `docHash` parity
   over the ok_* conformance kit). Any behavior change on either side
   surfaces as a reviewed golden diff. On divergence, `docs/spec-0.5.md` decides
   which implementation is wrong. The `noncanonical-*` fixture tier
   (SDK-built + deterministic string edits) pins agreement on *malformed
   hand-edited* input too — those are exempt from the lint-clean check
   and asserted to keep lint findings.
3. **One parser code path.** The TS parser is a strict scanner for the
   canonical subset (no DOMParser, no Node APIs) — trade-offs documented
   in `ts/README.md`.
4. **Port Python semantics, not JS defaults** (each of these shipped as a
   real divergence, caught in the 2026-07-17 Codex review): string
   ordering is *code point* (Python `sorted`), never JS's UTF-16
   code-unit `sort()` — they differ when BMP chars above U+D7FF meet
   astral chars (`compareCodePoints` in `canonical.ts`; pinned by the
   `unicode-attrs` parity fixture); JSON field fallback is `dict.get` —
   default only when *missing*, never on explicit `null` (so no `??`);
   numeric character references go through HTML's replacement table
   (`html._replace_charref`), not raw `fromCodePoint`. The 2026-07-18
   PR #17 rounds added the same class on malformed input: duplicate
   attributes are FIRST-wins (`setdefault`, matching `Element.get`);
   self-closed non-void elements serialize open+close (the serializer
   never echoes the slash); semicolonless character references decode
   with full `html.unescape` semantics in BODY TEXT (legacy no-semicolon
   table + longest-prefix fallback) but in ATTRIBUTE values follow
   Python 3.13+'s `_unescape_attrvalue` (exact-entity match only, never
   before `=`); raw `<script>`/`<style>` end-tag scanning is
   case-insensitive with a tag-boundary lookahead (`</SCRIPT>` closes,
   `</scriptx>` is data); a duplicate chunk id reads LOCALLY per
   container, never as the global first hit, while the public chunk of a
   nested id shadowed by a top-level construct reports container "body"
   (`container_of_chunk` consults `top_index` first).
5. **Python `html.parser` behavior is VERSION-dependent; goldens must be
   byte-identical across the CPython 3.10–3.13 CI matrix.** 3.13 changed
   both attribute unescaping (`_unescape_attrvalue`) and the CDATA
   end-tag regex (`</tag(?=[\t\n\r\f />])` vs `</\s*tag\s*>`). Before
   pinning malformed-input behavior, verify it on the oldest AND newest
   supported interpreters (`python3.X` + `sys.path` to `src/`). Where
   versions agree, pin with a parity fixture + golden (and diff the
   regenerated golden under every interpreter); where they disagree,
   match the spec-correct (HTML5 / newer-Python) side and pin with a TS
   unit test only — never a Python-generated golden.

Fixture regeneration re-mints proposal ids (tool-assigned, like
`gen_examples.py`): always regenerate fixtures and goldens together.

## Regeneration commands

```sh
python3 scripts/gen_spec_appendix.py     # after registry changes
python3 scripts/gen_fixtures.py          # after lint/canonical changes
python3 scripts/gen_examples.py          # after SDK-visible changes
python3 scripts/gen_ts_registry.py       # after registry changes (TS tables)
python3 scripts/gen_parity_fixtures.py   # after SDK-visible changes…
python3 scripts/dump_projection.py       # …then always refresh the goldens
python3 -m pytest                        # 680+ tests, a few seconds
cd ts && npm test                        # TS reader + parity suite
```

To add one parity fixture, don't run `gen_parity_fixtures.py` as a whole: its
proposal ids are random, so a full run rewrites every committed fixture. Import
the module (`importlib`) and call only the new builder, then refresh the
goldens.

## Dependency pins (search-then-pin convention)

Runtime: none. Extras/dev: `python-docx==1.2.0`, `docling-core==2.86.0`
(tests only), `pytest==9.1.1`, `mcp==1.28.1` (searched 2026-07-10; latest
stable 1.x — upstream advises `<2`, v2 is in alpha with renames; revisit
after the 2026-07-28 MCP spec finalizes). docling-core is used solely to
build fixture DoclingDocuments in `tests/test_ingest_export.py` and
`tests/test_ingest_inline.py`.

## Lessons from the v0.1 post-ship review (2026-07-07)

Full findings: `docs/log/2026-07-07_1921_review_v01-deep-self-review.md`.
The two rules below exist because breaking them produced five criticals:

1. **Anchor/target resolution goes through validated primitives only**
   (`DocState.resolve_insert_point`, `_resolve_end_anchor`,
   `_direct_members`) — container-scoped, shell-aware, target-excluded, and
   ALL lookups happen before the FIRST mutation. Never resolve an id
   globally when an operation names its context.
2. **The serializer is a normal form, not an echo.** If two spellings of
   the same logical construct can round-trip, `doc_hash` forks and chain
   verification diverges across tools. Any change here ⇒ regenerate
   fixtures/examples and expect checkpoint hashes to move.

Also load-bearing: `lint_text` never raises (hostile input becomes
findings); nok fixtures trip exactly their named code (the generator's
sanity check enforces it); when adding a public operation, end its test
with `lint(dumps()) == []` — three review findings would have been caught
mechanically by that one assertion.

## What the 2026-07 deep review said NOT to refactor

Two independent design panels (Fable 5 and GPT-5.6), reviewing this repo
without seeing each other's output, agreed **verbatim** on a leave-alone list.
It is recorded here because an anti-recommendation is the thing most likely to
be re-litigated by the next agent that reads a large module and assumes it is
technical debt:

`dom.py` · `canonical.py` · `pagesetup.py` (named the exemplar) · `css.py` ·
`registry.py` · the linter's **multi-pass** structure · `reconcile`'s E→A diff.

Both panels flagged these independently as compact, cohesive and heavily
test-pinned. On the parser specifically: *"do not split or replace the
transparent parser."*

This is not "never touch these" — it is "a refactor here needs a reason
stronger than size, and two reviewers already looked for one and did not find
it."

### Pre-0.2 uploads are expected to fail (owner decision, 2026-07-17)

A file carrying a stale `data-aim-css="0.1"` marker is **rejected** on upload
since the AF-21 fix, and that is intended: breaking the format is acceptable
pre-release, so the 422 stands. **Do not add normalize-on-ingest** — it was
considered and declined. Revisit only if real user files start hitting it
after 1.0.
