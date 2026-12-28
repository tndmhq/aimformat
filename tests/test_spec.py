"""The spec the toolkit implements is executable: every ```aim snippet lints clean, the generated
appendix is fresh, and the rule-code table stays in sync with the verifier."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

import aimformat as aim

ROOT = Path(__file__).parent.parent
SPEC = ROOT / "docs" / "spec-0.5.md"  # 0.6 is in spec.md: test_v06.py
SNIPPETS = re.findall(r"```aim\n(.*?)```", SPEC.read_text("utf-8"), re.S)


def test_spec_exists_with_snippets():
    assert SPEC.exists() and len(SNIPPETS) >= 3


@pytest.mark.parametrize(
    "idx", range(len(SNIPPETS)), ids=[f"snippet{i}" for i in range(len(SNIPPETS))]
)
def test_spec_snippet_lints_clean(idx):
    errors = [f for f in aim.lint_text(SNIPPETS[idx]) if f.level == "error"]
    assert not errors, "\n".join(str(e) for e in errors)


@pytest.mark.parametrize(
    "idx", range(len(SNIPPETS)), ids=[f"snippet{i}" for i in range(len(SNIPPETS))]
)
def test_spec_snippets_verify_their_history(idx):
    doc = aim.loads(SNIPPETS[idx])
    assert doc.verify() == []


def test_some_spec_snippet_has_a_nonempty_history():
    """An editorial reorder must not quietly retarget the verify coverage
    onto history-less snippets where verify()==[] is vacuous (AF-31)."""
    assert any(aim.loads(s).history for s in SNIPPETS)


def test_skill_format_reference_tracks_the_spec_version():
    """The Agent Skill's condensed format reference must carry the current
    version markers — it drifted to v0.1 while shipping v0.2-era content,
    so agents authoring from the skeleton emitted stale markup (AF-57)."""
    ref = (ROOT / "skills" / "aimformat" / "references" / "format.md").read_text("utf-8")
    v = aim.SPEC_VERSION
    assert f"(v{v})" in ref
    assert f'data-aim-version="{v}"' in ref
    assert f'data-aim-css="{v}"' in ref
    assert "aim-doc+json" in ref and "aim-page-break" in ref


def test_skill_frontmatter_scalars_parse_as_strict_yaml():
    """Unquoted top-level frontmatter values must be valid YAML plain
    scalars. The description once carried a bare ": " ("in any way: reading"),
    which lenient loaders accept but strict ones reject, so
    `npx skills add tndmhq/aimformat` found no skill at all. Stdlib check of
    the two plain-scalar breakers: ": " and " #"."""
    text = (ROOT / "skills" / "aimformat" / "SKILL.md").read_text("utf-8")
    front = text.split("---\n")[1]
    for line in front.splitlines():
        m = re.match(r"([a-z_-]+): (.+)$", line)
        if not m or m.group(2)[0] in "\"'>|":
            continue
        assert ": " not in m.group(2) and " #" not in m.group(2), (
            f"frontmatter key {m.group(1)!r} needs quoting"
        )


def test_spec_prints_the_canonical_note():
    """§2.5's printed note must BE the canonical note for the current spec
    version — the printed v0.1 text failed `aim note --check` when copied,
    and the html fence sits outside the executable-aim-snippet net (AF-55)."""
    from aimformat.note import render_note

    m = re.search(r"```html\n<!--(.*?)-->\n```", SPEC.read_text("utf-8"), re.S)
    assert m, "spec §2.5 canonical-note block not found"
    assert m.group(1) == render_note()


def test_generated_appendix_is_fresh(tmp_path):
    """Running the generator must be a no-op on the committed spec."""
    before = SPEC.read_text("utf-8")
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_spec_appendix.py")],
        check=True,
        capture_output=True,
    )
    after = SPEC.read_text("utf-8")
    assert before == after, "spec appendix is stale — run gen_spec_appendix.py"


def test_lint_rule_codes_match_registry():
    """Every code the verifier can emit is documented, and vice versa."""
    source = (ROOT / "src" / "aimformat" / "lint.py").read_text("utf-8")
    emitted = set(re.findall(r'"([A-Z]\d{3})"', source))
    documented = set(aim.REGISTRY.raw["lint_rules"])
    assert emitted <= documented, f"undocumented: {emitted - documented}"
    assert documented <= emitted, f"never emitted: {documented - emitted}"


def test_registry_levels_match_linter_behavior():
    for _code, (level, _) in aim.REGISTRY.raw["lint_rules"].items():
        assert level in ("error", "warning")


def test_spec_declares_current_version():
    text = SPEC.read_text("utf-8")
    assert f'data-aim-version="{aim.SPEC_VERSION}"' in text
    assert aim.__version__.startswith(aim.SPEC_VERSION)
