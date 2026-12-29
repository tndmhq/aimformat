# Core 0.6 verification

Results from the stage 2 working copy, measured on 2026-12-29. These commands
use the repository's development environment. The complete suite ran once,
partitioned into four concurrent processes by `scripts/test_four_parts.py`.

| Command | Observed result |
|---|---|
| `python -m pytest tests/test_v06_operations.py -q -o addopts=` | 282 passed in 4.80 s |
| `python scripts/test_four_parts.py` | 5,537 passed, 7 skipped, 2 expected failures |
| `python scripts/mutate_v06.py` | 30 of 30 planted faults caught; unmodified baseline: 282 passed |
| `ruff check src tests scripts` | Passed |
| `ruff format --check src tests scripts` | 107 files already formatted |
| `mypy src` | No issues in 46 source files |

The four suite parts passed 1,386, 1,385, 1,381 and 1,385 tests respectively.
Their elapsed times were 256.56, 287.74, 266.02 and 270.39 seconds. Each emitted
one dependency warning about an unresolved settings-model annotation. Skipped
and expected-failure tests are not counted as passing checks.

`tests/test_v06_sequences.py` printed all 2,000 unique seeds from 0 through 1,999,
with 1–30 generated steps per sequence, over all ten conformance documents and
rectangular tables with partial merges and row/column deletions. After each
applied step it checks serialized validity, kernel agreement with the retained
comparison, rejection of a one-place alteration, undo and redo. Proposal steps
also check accept, reopen and reject. Independent acceptance orders have separate
seeded tests. The generator reduces failing traces; the retained seed-8 and
seed-5 regressions exercise script ordering and a comment on a pending proposal.
This generated coverage is not an exhaustive proof over every operation input.

Undo equality covers the accepted history units byte for byte. It does not
claim whole-file byte equality: undo appends history events under section 12.

The fault catalog is `tests/fixtures/v06/operation-faults.json`. The runner changes
one comparison in copied operation code per fault and counts a catch only when
an operation test fails. The first run caught 26 of 30; regressions for the four
survivors were added, and the second run caught all 30. Collection failures do
not count as catches.

`python scripts/benchmark_v06.py` measured:

| Workload | Observed time | Required limit |
|---|---|---|
| Check 10,000 cells with 2,000 links | 0.274 s | 3 s |
| Check 500 decisions on 1,013,939 projection bytes | 0.705 s | 3 s |
| Open, change a paragraph, save 200 pages (253,706 input bytes), five runs | 189.7 ms minimum, 192.2 ms median, 217.0 ms maximum | 300 ms |

The table workload reports H001 because it deliberately has no history. The
history workload has no findings, and the saved 200-page result has no errors.
The benchmark asserts the limits and the final saved document's validity.
The 200 pages repeat the letter fixture with distinct ids and explicit page breaks.

The [editing guide](core-0.6.md) describes the API and proposal-grammar limits.
Other refused cases needing a canonical format result are mixed cell/paragraph
look classes during merge and a referenced removed cell whose survivor has no id.
A first-row insertion, inherited border removal, reconciliation id reservation,
actor-id collisions and nested proposal ancestors have focused regressions.
Browser execution of the hostile HTML cases is assigned separately and is not
part of these results. Command-line, server and upgrade integration remain for
the next stage.
