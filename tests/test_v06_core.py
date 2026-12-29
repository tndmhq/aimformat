from pathlib import Path

import pytest

from aimformat.v06 import Broken, dumps, loads

FIXTURES = Path(__file__).parent / "fixtures" / "v06"


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.aim")), ids=lambda path: path.stem)
def test_tree_round_trip(path: Path) -> None:
    source = path.read_bytes()
    assert dumps(loads(source)) == source


@pytest.mark.parametrize(
    ("source", "code"),
    [
        (b"\xff", "S050"),
        (b"\xef\xbb\xbf<html></html>", "S050"),
        ("<html><head></body></html>", "S000"),
        ("<html><head></head><body>" + "<div>" * 128, "X010"),
        ("<html><head></head><body>" + "<table>" * 21 + "</table>" * 21 + "</body></html>", "X010"),
        ("<html><head></head><body><!-- comment --></body></html>", "S007"),
        ('<html><head></head><body><p id="aaaa" id="bbbb"></p></body></html>', "V003"),
        ("<html><head></head><body>&#" + "1" * 5000 + ";</body></html>", "S000"),
    ],
)
def test_tree_refuses_malformed_or_oversized_input(source: str | bytes, code: str) -> None:
    with pytest.raises(Broken) as error:
        loads(source)
    assert error.value.code == code


@pytest.mark.parametrize("path", sorted(FIXTURES.glob("*.aim")), ids=lambda path: path.stem)
def test_engine_byte_identity(path: Path) -> None:
    from aimformat.v06.engine import engine_css

    doc = loads(path.read_bytes())
    saved = doc.part("style", "aim-engine")
    assert saved is not None
    assert engine_css(doc) == saved.raw


def test_styles_use_absolute_values_and_pass_inherited_text_properties() -> None:
    from aimformat.v06.styles import Styles, computed_style
    from aimformat.v06.tree import parse

    root, _ = parse('<p class="child" style="color:#112233"><i>Text</i></p>')
    word = root.elements()[0].elements()[0]
    styles = Styles("p{font-size:11pt}.parent{font-size:12pt}.child{--based-on:parent}")
    resolved = computed_style(styles, word)
    assert resolved["font-size"] == "11pt"
    assert resolved["color"] == "#112233"
    assert resolved["font-style"] == "italic"


def test_lengths_and_inline_styles_use_the_registry_grammar() -> None:
    from aimformat.v06.styles import StyleError, length, parse_style

    assert length(".5pt") == 0.5
    assert length("-.5pt", signed=True) == -0.5
    assert parse_style('font-family:"A B";font-size:10pt', "para") == {
        "font-family": '"A B"',
        "font-size": "10pt",
    }
    with pytest.raises(StyleError) as error:
        length("10px")
    assert error.value.code == "V008"


def test_address_guards_nodes_overlapping_words_and_sections() -> None:
    from aimformat.v06.address import AddressError, Place, resolve_address, sections

    doc = loads(
        """<html><head></head><body><main>
<p id="aaaa">aaa</p>
<h1 id="bbbb">One</h1><h2 id="cccc">Two</h2>
<table id="dddd"><tr><td colspan="2">Rate</td><td>Value</td></tr></table>
<h1 id="eeee">Three</h1>
</main></body></html>""",
        validate=False,
    )
    assert resolve_address(doc, "aaaa", on="aa") == AddressError("R002", "aa")
    word = resolve_address(doc, "aaaa", on="aa", n="2")
    assert isinstance(word, Place)
    assert (word.start, word.stop) == (1, 3)
    assert resolve_address(doc, "dddd r1 c2", on="Rate", whole=True).code == "R006"
    assert resolve_address(doc, "dddd r1 c1", whole=True).code == "R008"
    cell = resolve_address(doc, "dddd r1 c1", on="Rate", whole=True)
    assert isinstance(cell, Place) and cell.node.tag == "td"
    assert [(section.id, section.blocks) for section in sections(doc)] == [
        ("aaaa", 1),
        ("bbbb", 3),
        ("cccc", 2),
        ("eeee", 1),
    ]


def test_text_stories_include_fixture_notes_numbers_fields_and_threads() -> None:
    from aimformat import text_stories

    contract = text_stories((FIXTURES / "03-contract.aim").read_bytes())
    assert contract[0]["kind"] == "body"
    assert "Each invoice is payable within thirty (30) days of receipt.1" in contract[0]["text"]
    note = next(story for story in contract if story["kind"] == "note")
    assert note["mark"] == "1"
    assert note["text"].startswith("An invoice sent by e-mail")
    footer = next(story for story in contract if story["kind"] == "footer")
    assert footer["text"] == "Page 1 of 2"
    review = text_stories((FIXTURES / "06-review.aim").read_bytes())
    assert "thirty (30) days" in review[0]["text"]
    assert "thirty (30)forty-five (45) days" in review[0]["markup"]
    assert "Interest never exceeds 10%" in review[0]["markup"]
    assert "Interest never exceeds 10%" not in review[0]["text"]
    assert len([story for story in review if story["kind"] == "comment"]) == 6


def test_text_stories_compute_fields_and_chain_word_insertions() -> None:
    from aimformat import text_stories

    doc = loads(
        r"""<html><head><title>Test title</title><meta name="property:Version" content="4">
<style id="styles">
@list numbers{
1{--text:"%1.";--follow:space}
}
p{--list:numbers 1}
</style>
</head><body>
<main>
<p id="aaaa">one ten</p>
<p id="bbbb"><span data-field="TITLE">Old</span>
<span data-field='DOCPROPERTY "Version"'>0</span></p>
<p id="cccc"><span data-field="SEQ Test">9</span> <span data-field="SEQ Test \* ROMAN">9</span>
<span data-field="SEQ Test" data-lock="field">Frozen</span>
<span data-field="XE Words">Hidden</span></p>
</main>
<aim-changes>
<aim-change id="c-1" in="aaaa">one <del>ten</del><ins>twenty</ins></aim-change>
<aim-change id="c-2" in="aaaa" base="c-1">twenty<ins>-five</ins></aim-change>
</aim-changes>
</body></html>""",
        validate=False,
    )
    body = text_stories(doc)[0]
    assert body["text"].startswith("1. one ten\n2. Test title\n4\n3. 1 II")
    assert body["markup"].startswith("1. one tentwenty-five")
    assert "Frozen" in body["text"]
    assert "Hidden" not in body["text"]


def test_strict_reader_refuses_forbidden_content() -> None:
    source = (FIXTURES / "01-letter.aim").read_text()
    source = source.replace("</main>", '<p id="z9qq" onclick="x()">Bad</p>\n</main>')
    with pytest.raises(Broken) as error:
        loads(source)
    assert error.value.code == "X002"


def test_pending_addresses_and_added_table_rows() -> None:
    from aimformat import text_stories
    from aimformat.v06.address import AddressError, Place, resolve_address

    document = loads((FIXTURES / "06-review.aim").read_bytes())
    added = resolve_address(document, "c-3", on="10%")
    assert isinstance(added, Place)
    assert added.stop is not None and added.start is not None and added.stop - added.start == 3
    inserted = resolve_address(document, "c-1", on="forty-five")
    assert isinstance(inserted, Place)
    original = resolve_address(document, "c-1", on="payable within")
    assert isinstance(original, AddressError) and original.code == "R008"
    body = text_stories(document)[0]
    assert "Training\tCHF 1,200" in body["markup"]
    assert "Training\tCHF 1,200" not in body["text"]


def test_text_counts_include_bare_table_cells() -> None:
    from aimformat import text_stories

    document = loads(
        "<html><head></head><body><main><p>Two words</p>"
        "<table><tr><td>and three more</td></tr></table>"
        '<p><span data-field="NUMWORDS"></span></p></main></body></html>',
        validate=False,
    )
    assert text_stories(document)[0]["text"] == "Two words\nand three more\n5"
