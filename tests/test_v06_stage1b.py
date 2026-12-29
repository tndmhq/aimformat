import pytest

from aimformat.v06.history import doc_hash_of, json_line, projection
from aimformat.v06.lint import Check, canonical
from aimformat.v06.tree import Document
from test_v06 import ONE, TWO, WHO, add, delete, modify, rest_open, small

NOW = "2026-11-03T10:00Z"


def history_file(before, after, change, actions, decision="accepted", extra=()):
    source = Document(small("\n".join(before), ""))
    snapshot = projection(source.units(), source.pictures)
    log = [
        {
            "kind": "baseline",
            "label": "begin",
            "seq": 1,
            "t": NOW,
            "doc_hash": doc_hash_of(snapshot),
            "snapshot": snapshot.rstrip("\n").split("\n"),
        },
        *(
            {
                "kind": "resolution",
                "batch": "b1",
                "by": "mk",
                "change": "c-1",
                "decision": decision,
                "t": NOW,
                "seq": i,
                **action,
            }
            for i, action in enumerate(actions, 2)
        ),
        *extra,
    ]
    log[1]["proposed"] = f'<aim-change id="c-1" {change}</aim-change>'.replace("@>", WHO + ">")
    return small(
        "\n".join(after), rest_open + "\n" + "\n".join(map(json_line, log)) + "\n</script>"
    )


@pytest.mark.parametrize(
    ("before", "after", "change", "actions"),
    [
        (
            [ONE, TWO],
            [ONE.replace("One two three.", "Gone.")],
            'kind="join" of="aaaa" @>',
            [modify(ONE, ONE.replace("One two three.", "Gone.")), delete(TWO, "aaaa")],
        ),
        (
            [ONE],
            ['<p id="aaaa">One</p>', '<p id="nnnn">two three.</p>'],
            'kind="split" in="aaaa" on="three." @><p id="nnnn"></p>',
            [modify(ONE, '<p id="aaaa">One</p>'), add('<p id="nnnn">two three.</p>', "aaaa")],
        ),
        (
            [ONE],
            [ONE.replace("two", "<i>two</i>")],
            'kind="format" in="aaaa" @>One <b>two</b>',
            [modify(ONE, ONE.replace("two", "<i>two</i>"))],
        ),
        (
            [ONE, TWO],
            [ONE.replace("two", "2")],
            'in="aaaa" @>One <del>two</del><ins>2</ins> three',
            [modify(ONE, ONE.replace("two", "2")), delete(TWO, "aaaa")],
        ),
    ],
)
def test_complete_decision_must_explain_every_delta(before, after, change, actions):
    assert "H006" in Check(history_file(before, after, change, actions)).codes


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ('<p id="nnnn" onclick="alert(1)">New.</p>', "X002"),
        ('<p id="nnnn"><a href="javascript:alert(1)">New.</a></p>', "X003"),
    ],
)
def test_history_proposal_content_runs_through_closed_lists(payload, code):
    text = history_file([ONE], [ONE], f'kind="add" @>{payload}', [{}], "rejected")
    assert code in Check(text).codes


@pytest.mark.parametrize(
    ("cells", "colgroup", "span"),
    [
        (63, False, False),
        (64, False, False),
        (63, True, False),
        (64, True, False),
        (63, False, True),
        (63, True, True),
        (64, False, True),
        (64, True, True),
    ],
)
def test_real_cells_cannot_be_silently_discarded(cells, colgroup, span):
    cols = "<colgroup>" + '<col style="width:10pt">' * 63 + "</colgroup>" if colgroup else ""
    row = ('<td colspan="2">X</td>' if span else "<td>X</td>") + "<td>X</td>" * (cells - 1)
    text = small(f'<table id="tttt">{cols}\n<tr>{row}</tr>\n</table>', "")
    assert ("X010" in Check(text).codes) is (cells + span > 63)


@pytest.mark.parametrize("escape", ["0", "d800", "dfff", "110000", "ffffff", "1000000"])
def test_bad_css_escape_comes_back_as_finding(escape):
    text = small(ONE, "")
    doc = Document(text)
    engine = doc.part("style", "aim-engine")
    assert engine is not None
    source = text.replace(
        'data-of="0.6"></style>',
        'data-of="0.6">' + f'aim-comment::before{{content:"\\{escape} "}}</style>',
    )
    assert "X006" in Check(source).codes


@pytest.mark.parametrize(
    ("target", "style", "code"),
    [
        (".absent", "font-weight:bold", "V005"),
        ("@page absent", "margin:36pt", "V005"),
        ("@page", "color:#123456", "V023"),
    ],
)
def test_format_change_resolves_rule(target, style, code):
    change = f'<aim-change id="c-1" kind="format" of="{target}" style="{style}" {WHO}></aim-change>'
    text = small(ONE, f"<aim-changes>\n{change}\n</aim-changes>", "@page{size:A4}")
    assert any(
        c == code and msg.startswith(("format", "color on")) for c, _, msg in Check(text).found
    )


def test_empty_styles_have_no_blank_line():
    source = small(ONE, "").replace('<style id="styles">\n', '<style id="styles">\n')
    doc = Document(source)
    assert doc.style_node is not None
    doc.style_node.raw = ""
    assert '<style id="styles">\n</style>' in canonical(doc)


def test_tweak_does_not_rewrite_text_outside_the_quoted_edit():
    after = ONE.replace("One two", "Gone 2")
    change = 'in="aaaa" @>One <del>two</del><ins>II</ins> three'
    text = history_file([ONE], [after], change, [modify(ONE, after, tweaked=True)])
    assert "H006" in Check(text).codes


def test_history_base_snapshots_are_checked_for_content():
    bad = (
        '<aim-change id="c-2" kind="add" after="aaaa" by="mk">'
        '<p id="nnnn" onclick="x()">Bad</p></aim-change>'
    )
    after = bad.replace(">Bad", ">More")
    text = history_file(
        [ONE],
        [ONE],
        'base="c-2" in="nnnn" @><del>Bad</del><ins>More</ins>',
        [{"base": {"before": bad, "after": after}}],
    )
    assert "X002" in Check(text).codes


def test_historic_baseline_contains_no_forbidden_content():
    evil = ONE.replace('id="aaaa"', 'id="aaaa" onclick="x()"')
    body = history_file([evil], [ONE], 'kind="delete" of="aaaa" @>', [{}], "rejected")
    body = body.replace(
        "</script>",
        json_line(
            {
                "kind": "direct_edit",
                "action": "modify",
                "before": evil,
                "after": ONE,
                "target": "aaaa",
                "batch": "b2",
                "by": "mk",
                "seq": 3,
                "t": NOW,
            }
        )
        + "\n</script>",
    )
    assert "X002" in Check(body).codes


def test_style_definitions_headings_and_independent_decorations():
    from aimformat.v06.engine import engine_css
    from aimformat.v06.styles import computed_style

    styles = "p{font-size:21pt}\nh1{}\n.base{}\n.clause{--based-on:base;--strike:double}\n"
    text = small(
        '<h1 id="aaaa">Heading</h1>\n<p id="bbbb" class="clause"><u>Both</u></p>', "", styles
    )
    doc = Document(text)
    heading, paragraph = doc.main.elements()
    assert computed_style(doc.styles, heading)["font-size"] == "10pt"
    look = computed_style(doc.styles, paragraph.elements()[0])
    assert (look["--underline"], look["--strike"]) == ("single", "double")
    assert "text-decoration:underline line-through" in engine_css(doc)
    assert not Check(text).codes & {"V005", "V027"}
    assert "V005" in Check(text.replace(".base{}\n", "")).codes


def test_table_part_list_reports_where_to_put_it():
    text = small(ONE, "", "@table example{\nall{--list:none}\n}")
    assert any(
        c == "V023" and msg == "--list: write it on the paragraphs"
        for c, _, msg in Check(text).found
    )


def test_final_table_in_cell_gets_exactly_one_line():
    from aimformat.v06.engine import css_string, engine_css

    table = "<table><tr><td>Nested</td></tr></table>"
    for final in ("", "<p></p>"):
        doc = Document(small(f'<table id="aaaa">\n<tr><td>{table}{final}</td></tr>\n</table>', ""))
        css = engine_css(doc)
        assert (css.count(":has(>table:last-child)::after") == 1) is (not final)
        assert css_string("😀") == '"😀"'


def test_import_id_vectors_and_collision():
    from itertools import islice

    from aimformat.v06.ids import import_ids

    assert list(islice(import_ids(b""), 3)) == ["oemy", "o0cc", "iyye"]
    assert list(islice(import_ids(b"", ["oemy", "iyye"]), 2)) == ["o0cc", "dcf5"]


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        (r"\000001 ", "\x01"),
        (r"\d7ff ", "\ud7ff"),
        (r"\e000 ", "\ue000"),
        (r"\10ffff ", "\U0010ffff"),
        (r"\3c ", "<"),
        (r"\"", '"'),
        (r"\\", "\\"),
    ],
)
def test_css_escape_values_at_the_scalar_boundaries(raw, value):
    from aimformat.v06.styles import css_text

    assert css_text(f'"{raw}"') == value


def test_html_depth_excludes_synthetic_root_and_story_errors_are_typed():
    from aimformat import text_stories
    from aimformat.v06.tree import Broken, TooMuch, parse

    parse("<span>" * 128 + "</span>" * 128)
    with pytest.raises(TooMuch):
        parse("<span>" * 129 + "</span>" * 129)
    with pytest.raises(Broken) as error:
        text_stories(b"\xff")
    assert error.value.code == "S050"


def test_an_acceptance_can_be_reopened_with_its_inverse():
    result = ONE.replace("two", "2")
    proposal = 'in="aaaa" @>One <del>two</del><ins>2</ins> three'
    pending = f'<aim-change id="c-1" {proposal}</aim-change>'.replace("@>", WHO + ">")
    undo = {
        "kind": "direct_edit",
        "seq": 3,
        "t": NOW,
        "batch": "b2",
        "by": "mk",
        "origin": "undo",
        **modify(result, ONE),
    }
    reopen = {
        "kind": "resolution",
        "decision": "reopened",
        "reopens": 2,
        "change": "c-1",
        "seq": 4,
        "t": NOW,
        "batch": "b2",
        "by": "mk",
    }
    text = history_file([ONE], [ONE], proposal, [modify(ONE, result)], extra=[undo, reopen])
    text = text.replace(rest_open, f"<aim-changes>\n{pending}\n</aim-changes>\n{rest_open}")
    assert not Check(text).codes & {"H003", "H006"}
    bad = text.replace('"origin":"undo"', '"origin":"user"')
    assert "H006" in Check(bad).codes


def test_rejection_cannot_return_without_reopening():
    proposal = 'kind="delete" of="aaaa" @>'
    pending = f'<aim-change id="c-1" {proposal}</aim-change>'.replace("@>", WHO + ">")
    text = history_file([ONE], [ONE], proposal, [{}], "rejected")
    text = text.replace(rest_open, f"<aim-changes>\n{pending}\n</aim-changes>\n{rest_open}")
    assert "H006" in Check(text).codes


def test_heading_in_cell_does_not_inherit_p_rule():
    from aimformat.v06.styles import computed_style

    doc = Document(
        small(
            '<table id="aaaa"><tr><td><h1>Title</h1></td></tr></table>',
            "",
            "p{font-size:21pt}\nh1{}",
        )
    )
    heading = next(n for n in doc.main.walk() if n.tag == "h1")
    assert computed_style(doc.styles, heading)["font-size"] == "10pt"


def test_historical_format_declarations_are_checked():
    text = history_file(
        [ONE], [ONE], 'kind="format" of="@page" style="color:#123456" @>', [{}], "rejected"
    )
    assert "V023" in Check(text).codes


def test_blank_blocks_never_write_blank_lines():
    source = small("", "<aim-changes>\n</aim-changes>\n" + rest_open + "\n</script>")
    assert "\n\n" not in canonical(Document(source))


def test_formatting_tweak_keeps_surrounding_marks():
    after = ONE.replace("two", "<i>two</i>")
    text = history_file(
        [ONE],
        [after],
        'kind="format" in="aaaa" @>One <b>two</b>',
        [modify(ONE, after, tweaked=True)],
    )
    assert "H006" not in Check(text).codes


@pytest.mark.parametrize("escape", ["0", "d800", "dfff", "110000", "ffffff"])
def test_authored_css_escape_also_returns_a_finding(escape):
    text = small(ONE, "", f'@list steps{{\n1{{--text:"\\{escape} "}}\n}}')
    assert "V008" in Check(text).codes


def test_word_replacement_inherits_first_character_marks_across_boundary():
    before = '<p id="aaaa"><b>One two</b> three.</p>'
    after = '<p id="aaaa"><b>One new</b>.</p>'
    text = history_file(
        [before], [after], 'in="aaaa" @><del>two three</del><ins>new</ins>', [modify(before, after)]
    )
    assert "H006" not in Check(text).codes


def test_format_of_a_grouped_rule_changes_only_its_selector():
    from aimformat.v06.decision import verify_decision
    from aimformat.v06.history import read_change

    before = Document(small(ONE, "", "p,h1{font-size:12pt}")).units()
    after = Document(small(ONE, "", "p{font-size:14pt}\nh1{font-size:12pt}")).units()
    change = read_change(
        f'<aim-change id="c-1" kind="format" of="p" style="font-size:14pt" {WHO}></aim-change>'
    )
    verify_decision(before, after, change, [{"action": "modify", "target": "aim:styles"}])
    bad = Document(small(ONE, "", "p,h1{font-size:14pt}")).units()
    with pytest.raises(ValueError):
        verify_decision(before, bad, change, [{"action": "modify", "target": "aim:styles"}])


@pytest.mark.parametrize("reference", ["--based-on", "--next", "--link"])
def test_empty_referenced_style_is_defined_and_used(reference):
    marker = "--on:text;" if reference == "--link" else ""
    styles = f".parent{{}}\n.child{{{marker}{reference}:parent}}"
    content = (
        '<p id="aaaa"><span class="child">Words</span></p>'
        if marker
        else '<p id="aaaa" class="child">Words</p>'
    )
    assert not Check(small(content, "", styles)).codes & {"V005", "V027"}
    assert "V005" in Check(small(content, "", styles.replace(".parent{}\n", ""))).codes


def test_parent_metadata_never_changes_the_look():
    from aimformat.v06.styles import computed_style

    for parent in ("parent", "none"):
        doc = Document(
            small(
                '<p id="aaaa" class="child">Words</p>',
                "",
                f"p{{font-size:11pt}}\n.parent{{font-size:21pt}}\n.child{{--based-on:{parent}}}",
            )
        )
        assert computed_style(doc.styles, doc.main.elements()[0])["font-size"] == "11pt"


def test_overflow_grid_remains_bounded_with_rowspans():
    from aimformat.v06.content import grid

    row = '<td rowspan="2">X</td>' * 63
    doc = Document(
        small(f'<table id="aaaa">\n<tr>{row}</tr>\n<tr><td>Overflow</td></tr>\n</table>', "")
    )
    cells, widths, _ = grid(doc.main.elements()[0])
    assert len(cells) == 63
    assert widths == [63, 64]
    assert "X010" in Check(doc.text).codes
