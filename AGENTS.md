# AGENTS.md

Guidance for AI coding agents working in this repository. (Cross-agent standard
file; read by Cursor, Codex, Aider, Gemini CLI, etc. Claude Code reads it via
the pointer in `CLAUDE.md`.)

> **The committed agent memory lives in [`docs/`](docs/README.md), in two tiers:**
> [`docs/knowledge/`](docs/knowledge/) — curated project knowledge — and
> [`docs/log/`](docs/log/) — the timestamped episodic log (used sparingly here;
> see the governance notes). **Read `knowledge/` + skim
> [`docs/log/index.md`](docs/log/index.md) before starting; write back when you
> learn something durable.**

## Repository

`aimformat` — the open `.aim` document format: an AI-native format where AI
proposals and human accept/reject are first-class file primitives. This repo
holds the **spec (v0.6 draft, [`spec.md`](spec.md); the existing editing API implements [`docs/spec-0.5.md`](docs/spec-0.5.md),
while `src/aimformat/v06/` provides the 0.6 reader, checker, text stories and
shared operation kernel; the draft editing API is described in `docs/core-0.6.md`)**, the Python SDK +
verifier + CLI (`src/aimformat/`), the MCP server (`aim mcp`, extra
`[mcp]`), the Agent Skill (`skills/aimformat/`), the conformance suite, and
the developer docs; the reference viewer is planned. Open design questions
(marked **[designed here]** and "fixed in a later step" in the spec) are decided by the maintainer, not inferred — propose,
don't assume. Read
[`docs/knowledge/architecture.md`](docs/knowledge/architecture.md) before
touching code. Overview → [`README.md`](README.md).

This is a public repo. It must contain **no business/strategy material** —
technical content only (see Governance below).

## Layout

- [`README.md`](README.md) — what `.aim` is; quickstart; API tour.
- [`TODO.md`](TODO.md) — known, reproduced and deliberately deferred work;
  read it before working in an area it covers.
- [`spec.md`](spec.md) — the spec of 0.6, a new grammar. Appendix A is made
  from [`registry-0.6.json`](src/aimformat/registry-0.6.json) by
  `scripts/v06.py tables` (never hand-edit), which also checks the examples.
- [`docs/spec-0.5.md`](docs/spec-0.5.md) — what `src/` and `ts/` implement
  today; every ` ```aim ` snippet is linted in CI; its Appendix A is generated
  from `registry.json`. Section numbers in the code refer to it.
- [`src/aimformat/`](src/aimformat/) — SDK, verifier, CLI, css generator,
  ingest/export; [`registry.json`](src/aimformat/registry.json) is the
  single source of truth for the vocabulary.
- [`ts/`](ts/) — `@aimformat/reader`, the official TypeScript **read**
  library (writes stay Python-only); `ts/src/registry.data.ts` is generated
  from the registry (`scripts/gen_ts_registry.py`), and
  [`tests/parity/`](tests/parity/) pins the TS projection to Python goldens
  (`scripts/gen_parity_fixtures.py` + `scripts/dump_projection.py`).
- [`tests/`](tests/) — the suite; [`tests/fixtures/`](tests/fixtures/) is
  the ok/nok conformance kit (regenerate via `scripts/gen_fixtures.py`);
  [`tests/fixtures/v06/`](tests/fixtures/v06/) holds the ten documents and the
  wrong twins of 0.6, checked by `scripts/v06.py`.
- [`examples/`](examples/) — SDK-generated (`scripts/gen_examples.py`).
- [`AGENTS.md`](AGENTS.md) — this file; **canonical home of the shared
  conventions** below.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — how humans and agents produce a
  conforming PR (dev setup, registry workflow).
- [`docs/`](docs/README.md) — two-tier agent memory
  ([`knowledge/`](docs/knowledge/) + [`log/`](docs/log/));
  [`scripts/new_log_entry.py`](scripts/new_log_entry.py) scaffolds entries.
- [`src/aimformat/mcp.py`](src/aimformat/mcp.py) — the MCP server (stdio,
  six tools); [`skills/aimformat/`](skills/aimformat/) — the Agent Skill
  (also exposed as a Claude Code plugin via
  [`.claude-plugin/`](.claude-plugin/));
  [`docs/for-agents.md`](docs/for-agents.md) — the LLM-facing guide;
  [`evals/`](evals/) — id-preservation eval harness.
- Reference viewer — planned, not yet in-repo.

## Conventions (canonical — source of truth for all tndmhq repos)

> **This section is the canonical copy of the generic agent conventions for
> all `tndmhq` repositories.** Other repos vendor a copy under a
> "Source of truth: tndmhq/aimformat AGENTS.md" header. If you improve a
> convention, change it **here** and re-sync the vendored copies.

1. **Package management — search, then pin.** Always web-search a package's
   latest stable version before installing it (PyPI: `https://pypi.org/pypi/<name>/json`;
   npm: `npm view <name> version`), then install and record **that exact
   version** (`pip install <name>==<version>` / `npm install <name>@<version>`,
   pinned in the requirements/lock file). Never install unpinned and never
   trust a version number from memory — training-data versions are stale.
   When touching an existing pin, re-check its **yanked** status too (the
   PyPI JSON's `releases[v][0].yanked`): pip still installs an exact-pinned
   yanked version, silently building on a release its authors pulled.

2. **Plan before implementing.** For any non-trivial task, write the plan as a
   `…_plan_…` entry in `docs/log/` (scaffold with
   `python3 scripts/new_log_entry.py plan <slug> --what "…"`) **before**
   writing code, and get it confirmed when working interactively. Before
   implementing, have the plan reviewed by the other vendor's strongest model
   at xhigh effort, read-only: Codex reviews a Claude agent's plan, Claude
   reviews a Codex agent's plan. If that vendor is out of quota, the same
   vendor's strongest model in a fresh session will do, but say so. Apply or
   rebut every finding and record the outcome in the plan; a REWORK verdict
   means revise and review again. (An agent from neither vendor asks either.)
   When working interactively, show the maintainer the reviewed plan.

3. **Two-tier memory.** Durable, curated facts live in `docs/knowledge/`
   (edit in place, keep current — stale knowledge is worse than none).
   Episodic records — plans, reviews, reports, status, decisions, events —
   are timestamped, append-only files in `docs/log/`
   (`YYYY-MM-DD_HHMM_<type>_<slug>.md`, time of day in **UTC**,
   type ∈ plan|review|report|status|decision|event), each with
   YAML frontmatter (`status: todo|active|done|superseded`) and a one-line row in
   `docs/log/index.md`. Never rewrite a log entry — supersede it and flip the
   old entry's `status`. Full rules → [`docs/README.md`](docs/README.md).
   **Never write to an agent's private memory store** (Claude Code's per-user
   memory, Codex memories and the like): no other agent or human can see it.
   "Remember this" always means these two tiers.

4. **Consolidate on completion** (part of the definition of done): flip the
   log entry's `status`, update its index row, and promote durable,
   non-discoverable lessons into the right `docs/knowledge/` file.

5. **Agent-friendliness.** Proactively look for ways to make the repo easier
   for future agents — missing or stale knowledge entries, pointers worth
   adding to `AGENTS.md`, conventions worth codifying, reusable tooling — and
   suggest them; fold accepted ones into `docs/knowledge/` or `AGENTS.md`.

6. **Prefer the right design over a backward-compatible workaround.** When
   requirements expose a weak design, refactor or replace it rather than add
   shims, parallel paths, or hacks. How far that licence runs is a per-repo
   fact, so establish it before invoking this: **internal** structures and APIs
   are never a constraint, but anything already **published** — a released
   package, a frozen spec, a public endpoint, a persisted file format — is a
   compatibility requirement, and redesigning it is a deliberate, versioned
   step rather than a free hand.

7. **Review your own diff before a reviewer does.** Run [`REVIEW.md`](REVIEW.md)
   over it — same bar, no nits — and fix what you find first; review rounds cost
   real credit. When the diff is itself a fix, ask what it *breaks*, not only whether
   it is correct: that is where repeat rounds come from. Fix everything a round
   raised, then request ONE re-review for the whole batch — never one per fix.
   Never request it at all on a commit whose gates you have not run to a green
   exit code (lint, format, types, tests); a round CI would have failed anyway
   is wasted. Pure prose needs no round; anything specifying behaviour — spec,
   plan, contract — always gets one.

8. **The pre-commit hook is mandatory.** Where the repo ships `.githooks/`,
   enable it once per clone (`git config core.hooksPath .githooks`; worktrees
   share the setting) and let it run on every commit. Never bypass it: no
   `--no-verify` or `-n`, no `core.hooksPath` override. When it fails, fix what
   it reports and commit again; when a tool it needs is missing, install the
   tool rather than skip the check.

9. **Report the decisions you made without the maintainer.** Work that runs
   without the maintainer watching (an autonomous or overnight run, a fan-out
   of agents, a long task where you make calls on your own) keeps a table as it
   goes, decision | why | where (file, PR or commit), in its plan or log entry,
   and the final report repeats it at the top, most review-worthy first,
   without being asked. List the calls the maintainer might reasonably
   disagree with: design choices, scope cuts, departures from a spec,
   workarounds, merges, anything spent. A decision that changes the `.aim`
   format also gets a `decision` entry in aimformat's `docs/log/` and a
   "Decisions for review" section in its PR.

Approval claims in committed text require the exact quotation from the order.
Never infer approval of surrounding proposals from permission to implement a task.

## Governance (public repo)

- **Reviewing a PR (human or bot)?** Follow [`REVIEW.md`](REVIEW.md) — ≤5
  severity-tagged findings, no nits, aimformat-specific checklist.
- **`docs/knowledge/` is maintainer-authoritative.** Changes to it go through
  PR review like code; external PRs may propose knowledge edits but the
  maintainer decides what is recorded as fact.
- **The log stays light and technical.** Durable decisions and major
  plans/reviews only — this is a fast-moving pre-1.0 repo, not a working
  journal. External contributors are **not** required to append log entries
  (see [`CONTRIBUTING.md`](CONTRIBUTING.md)).
- **No strategy in public.** Business reasoning, positioning, pricing, or
  competitive material never lands in this repo — technical rationale only.
