"""Spec 0.6 agrees with itself: the generated tables of spec.md are fresh, its
examples keep its rules, the example documents conform, and every wrong twin
is reported. The toolkit in src/ does not implement 0.6 yet (test_spec.py
covers what it does implement)."""

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import v06  # noqa: E402

SPEC = (ROOT / "spec.md").read_text("utf-8")
DOCUMENTS = sorted(v06.FIXTURES.glob("*.aim"))
WRONG = json.loads((v06.FIXTURES / "wrong.json").read_text("utf-8"))


def test_generated_parts_of_the_spec_are_fresh():
    assert v06.fresh_spec(SPEC) == SPEC, "run python3 scripts/v06.py tables"


def test_links_inside_the_spec_lead_somewhere():
    assert v06.broken_links(SPEC) == []


def test_every_code_named_in_the_text_exists():
    text = SPEC.partition("## Appendix A")[0]
    named = set(re.findall(r"`([SVRXPHKMC]\d{3})`", text))
    assert named <= v06.REG["lint_rules"].keys()


def test_appendix_b_has_every_row_once():
    numbers = [n for n, _ in v06.spec_examples(SPEC)]
    assert len(numbers) == len(set(numbers)) == 107


@pytest.mark.parametrize("number,example", v06.spec_examples(SPEC))
def test_example_in_the_spec_keeps_the_rules(number, example):
    assert v06.example_errors(example) == []


def test_ten_documents():
    assert len(DOCUMENTS) == 10


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_document_conforms(path):
    found = v06.Check(path.read_text("utf-8")).found
    # Only two of the ten carry a history; the others say so with H001.
    assert [f for f in found if f[0] != "H001"] == []


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_generated_parts_of_a_document_are_fresh(path):
    text = path.read_text("utf-8")
    assert v06.fill(text) == text, "run python3 scripts/v06.py fill FILE"


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_loose_parser_sees_the_same_text(path):
    """The strict parser of the script drops nothing that a plain one reads."""

    class Words(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out = []

        def handle_data(self, data):
            self.out.append(data)

    main = path.read_text("utf-8").split("<main>")[1].split("</main>")[0]
    main = v06.HTML_BLOCK.sub("", main)
    plain = Words()
    plain.feed(main)
    ours = [k for n in v06.Doc(path.read_text("utf-8")).main.walk() for k in n.kids]
    count = sum(len(k.replace("\n", "")) for k in ours if isinstance(k, str))
    assert count == len("".join(plain.out).replace("\n", ""))


@pytest.mark.parametrize("entry", WRONG, ids=lambda e: f"{e['code']}-{e['file'][:2]}")
def test_wrong_twin_is_reported(entry):
    text = (v06.FIXTURES / entry["file"]).read_text("utf-8")
    assert entry["find"] in text
    twin = text.replace(entry["find"], entry["put"], 1)
    assert entry["code"] in v06.Check(twin).codes, entry["why"]


def history_of(name):
    text = (v06.FIXTURES / name).read_text("utf-8")
    head, _, rest = text.partition('<script type="application/aim-history+jsonl">\n')
    lines, _, tail = rest.partition("\n</script>")
    return lines.split("\n"), lambda new: "\n".join([head + rest_open, *new]) + "\n</script>" + tail


rest_open = '<script type="application/aim-history+jsonl">'


def test_a_shortened_history_is_reported():
    lines, put = history_of("09-history.aim")
    codes = v06.Check(put(lines[1:])).codes
    assert "H004" in codes and "H006" not in codes


def test_a_history_can_begin_again():
    lines, put = history_of("09-history.aim")
    text = put(lines)
    state = v06.projection(v06.Doc(text).units())
    again = {
        "doc_hash": v06.doc_hash_of(state),
        "kind": "baseline",
        "label": "taken in by hand",
        "seq": len(lines) + 1,
        "snapshot": state.rstrip("\n").split("\n"),
        "t": "2026-11-09T09:00Z",
    }
    assert v06.Check(put([*lines, v06.json_line(again)])).codes == {"H007"}


def test_a_history_that_does_not_explain_the_document():
    lines, put = history_of("09-history.aim")
    only = json.loads(lines[-1])
    only["seq"] = 1
    assert "H009" in v06.Check(put([v06.json_line(only)])).codes


def test_limits():
    text = DOCUMENTS[0].read_text("utf-8")
    deep = text.replace("Dear Ms Brunner", "<b>" * 130 + "x" + "</b>" * 130)
    assert "X010" in v06.Check(deep).codes


def test_text_cannot_leave_a_style_or_a_script():
    assert v06.css_string("</style>") == '"\\3c /style>"'
    assert v06.css_text('"\\3c /style>"') == "</style>"
    line = v06.json_line({"a": "</script><!--"})
    assert "</" not in line and "<!--" not in line and json.loads(line) == {"a": "</script><!--"}


def test_registry_is_one_consistent_set():
    reg = v06.REG
    groups = [n for names in reg["property_groups"].values() for n in names]
    assert groups == list(reg["properties"])
    for name, prop in reg["properties"].items():
        assert set(prop["on"]) <= reg["carriers"].keys(), name
        if prop["initial"] and "`" not in prop["initial"]:
            assert v06.VALUES[name].fullmatch(prop["initial"]), name
    for element, entry in reg["elements"].items():
        for a in entry["attributes"]:
            known = reg["attributes"].keys() | reg["control_attributes"].keys()
            assert a.rstrip("*") in known, (element, a)
    assert not reg["lint_rules"].keys() & reg["retired_rules"].keys()


def test_numbers_of_lists():
    """The three rules of "How a number is made", with an instance."""
    text = (v06.FIXTURES / "03-contract.aim").read_text("utf-8")
    numbers = v06.list_numbers(v06.Doc(text))
    shown = {k: v[0] for k, v in numbers.items()}
    assert shown["h4x2"] == "2" and shown["k2ma"] == "2.1" and shown["s2hr"] == "1.2(b)"
    assert shown["p2kw"] == "(2)" and shown["g4aa"] == "(3)"
    assert numbers["s2hr"][1] == "(b)"
