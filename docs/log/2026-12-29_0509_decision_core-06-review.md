---
date: 2026-12-29 05:09
type: decision
status: active
related: []
---

# Decision: core 06 review

These grammar decisions were taken while the 0.6 core was built, after a vote of three
reviewing models or on the finding of one. They are proposals until the maintainer has
confirmed them. The entry says what was decided, not that all of it is implemented.

| Decision | Alternative | Effect |
|---|---|---|
| Reopen a retained decision with inverse edits and a reference to its sequence | Remove the original decision | Retains an auditable history |
| Deterministic import ids, excluding reserved ids and growing after exhaustion | Random import ids or fixed length | Stable imports without reserved-id collisions or an exhausted four-character space |
| Independent inherited underline and strike properties | One combined decoration property | Either decoration can change without clearing the other |
| Text stories separate body and side stories | One flattened text stream | Story boundaries and note marks remain explicit |
| Keep side-story SEQ results | Reuse the body's current counter | Preserves the stored result outside the body's sequence |
| Omit an implicit final paragraph after a cell's final table | Store an empty paragraph | Retains a compact spelling; insert the paragraph when more blocks follow |
| Split inserts only the paragraph mark | Consume a separator space | Split and join preserve characters |
| Merge only whole cells within one row group | Cut existing spans or cross row groups | Preserve the first cell's identity and cell properties, omit its width, and take the last cell's lower and trailing borders; concatenate cell flows in grid order |
| Shrink surviving spans on row or column deletion | Delete every intersected cell | Keep surviving cell content and move its origin to the first remaining coordinate |
| Table-addition tweaks preserve recursive structure | Permit arbitrary replacement payloads | Content, formatting and row height may change; grid, widths, groups and cell blocks may not |

The accepted security corrections prohibit style elements below SVG in HTML
blocks, prohibit literal less-than signs in their raw style text, and require
exact serialization of the nested tree. Embedded JSON uses the canonical JSON
spelling, and bitmap image addresses require the data scheme.

Implementation choices requiring review: parser limits are two million elements
per file and four million characters per block. Smaller limits reduce memory;
larger limits admit larger single blocks. These values are provisional choices
within the requested generous limits. Their named refusal is X010.

The table-operation decisions above remain to be implemented and tested in stage 2.
