---
date: 2026-12-29 06:10
type: decision
status: active
related: []
---

# Decision: core 06 operations

Three points on tables were decided after a vote of three reviewing models. They are
proposals until the maintainer has confirmed them. Sections 11.1 and 12.3 spell out the merge rectangle, survivor and content rules,
span-preserving deletion, and the structural boundary of addition tweaks.
The alternatives were refusing every partial-span deletion or discarding a cell
whose origin was deleted, and allowing a table tweak to reshape its grid.
Either loses content or structure that Word keeps.

A file may hold 2 million elements and a block 4 million characters. Import ids that
grow longer continue the source index (section 3); restarting the index at a new
length would produce a different import sequence.

States of the hash are cached and units are parsed once; the definition of the hash
stays. A tree of unit hashes would change the format and is not implemented.

Implementation choices made in this work:

| Choice | Reason | Alternative |
|---|---|---|
| Keep `decision.apply` as the mutation kernel | The checker and editor share exact effects | A new operation module and a second projection implementation |
| Validate changed units and global links during editing | A keystroke need not replay retained history | Run the complete checker on every edit |
| Preserve live nodes outside changed history units | Stable identities and less parsing | Rebuild the document after every operation |
| Compare accepted unit bytes for undo tests | Undo must append events under section 12 | Claim complete file equality, which would contradict that history rule |

These implementation choices are not claims of maintainer approval. The closed
proposal grammar still needs a decision for property and document-part proposals.
The API refuses unsupported proposal forms rather than writing an unknown kind.
