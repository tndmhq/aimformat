# Editing 0.6 documents

The draft 0.6 core is in `aimformat.v06`. The existing top-level API still uses
the previous grammar. Command-line and server integration are separate work.

```python
from aimformat.v06 import Edit

edit = Edit(document_bytes, by="ab")
edit.replace("k2ma", "thirty days", "forty days")
proposal = edit.replace("w9re", "one year", "two years", propose=True)
edit.accept(proposal)
result = edit.save()
```

`Edit` validates bytes or text on opening. `validate=False` is for inspecting and
reconciling a hand-edited document. `by` is a person id; a missing person is added
with that id as its display name. Set `at` to a UTC timestamp for reproducible
records. Each refused edit leaves the document and its event log unchanged.

| Method | Input |
|---|---|
| `add` | Block markup, `after` and optionally `inside`; table fragments use `r0` or `c0` before the first row or column |
| `insert` | Address and text, with `before` or `after` quoted words, or an explicit `pos` |
| `replace`, `replace_markup` | Address, old words, replacement text or inline markup |
| `format_words` | Address, unchanged words, markup with the new marks |
| `delete`, `move`, `join` | Address; `to` for a range; `on` and `end` guard table coordinates |
| `split` | Address, words before the break, empty markup for the second paragraph |
| `format` | Address or style selector, `style`, `as_`, `classes` |
| `set_style`, `set_property` | Rule selector or property name and its value; `None` removes it |
| `note`, `link`, `picture` | A note and its mark, linked words, or a picture symbol and its block |
| `comment`, `bookmark` | Complete entry markup; `replace` names an existing entry |
| `header`, `footer` | A part with its `hdN` or `ftN` id; `page` selects the page rule that names it |
| `propose` | An `aim-change` element; `base` can name another pending proposal |
| `accept`, `reject` | One id, an iterable of ids, or selection by `group` or `author`; no selection means all |
| `reopen` | The id of a settled change |
| `undo`, `redo` | The preceding retained edit or decision |
| `baseline`, `checkpoint` | A label for a new baseline or a retained checkpoint |
| `reconcile`, `clean`, `save` | Record hand edits, return a current copy without history, or write the session |

Operations represented by `aim-change` accept `propose=True`. `accept(...,
tweak=...)` accepts a revised operation only when the checker's comparison permits
that change. A stale quote or ambiguous occurrence is refused with the current
content. `replace(..., nth="2")` disambiguates a repeated quote.

Document-property edits, new style definitions, comment-thread edits and new page
parts currently use direct events. The closed proposal grammar has no payload
for these operations. Adding such a payload requires a format decision. Child-first acceptance also
requires a representable base: word edits and added blocks can retain rewritten
payloads, but an empty split payload cannot retain new words. Accept that base
first until the grammar defines a composed proposal.

The mutation kernel is `v06.decision.apply`; retained-decision verification calls
the same kernel through `expected_state`. Table rules live in `v06.tables`.
`v06.edit` records the differences as reversible events and updates live units.
The hash definition is unchanged: replay caches parsed units and prefix hash states.

Undo restores accepted units byte for byte and appends events. It cannot restore
the complete file bytes because section 12 requires those additional events.
`tests/test_v06_sequences.py` prints seeds and checks those units, serialized
validity and redo after every generated step. It reduces failing traces; retained
regressions live beside the generator. This is a test boundary, not a new format rule.

The [verification record](core-0.6-proof.md) gives the commands, counts, timing
workloads and limits of the evidence.
