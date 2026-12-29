"""Regression cases for the accepted core review."""

import pytest

from aimformat.v06.decision import _replace, expected_state
from aimformat.v06.lint import Check
from aimformat.v06.tree import Document, inline, parse
from test_v06 import small


def node(text):
    return parse(text)[0].elements()[0]


@pytest.mark.parametrize("tag", ["img", "a", "form", "input", "iframe"])
@pytest.mark.parametrize(
    "wrapper",
    [
        "<svg><style>{}</style></svg>",
        "<svg><g><style>{}</style></g></svg>",
        '<style>a{{content:"{}"}}</style>',
        '<style>a{{font-family:"{}"}}</style>',
    ],
)
def test_f1_raw_style_cannot_hide_markup(tag, wrapper):
    payload = wrapper.format(f"<{tag} onload='alert(1)'></{tag}>")
    markup = (
        '<aim-html id="aaaa" aria-label="test"><div><template shadowrootmode="open">'
        + payload
        + "</template></div></aim-html>"
    )
    assert "X008" in Check(small(markup, "")).codes


@pytest.mark.parametrize("position", range(4))
@pytest.mark.parametrize("start,stop", [(0, 0), (0, 1), (1, 1), (1, 2), (2, 3), (3, 3)])
def test_f2_marker_has_one_owner(position, start, stop):
    marker = '<span id="bbbb" data-name="Mark"></span>'
    block = node("<p>" + "abc"[:position] + marker + "abc"[position:] + "</p>")
    _replace(block, start, stop, ["X"], True)
    # Markers strictly inside deleted words go with those words; boundary markers survive.
    assert inline([block]).count('id="bbbb"') == (not start < position < stop)


def test_f3_split_keeps_space():
    doc = Document(small('<p id="aaaa">One two.</p>', ""))
    change = node('<aim-change kind="split" in="aaaa" on="One"><p id="bbbb"></p></aim-change>')
    result = expected_state(doc.units(), change)
    assert ("main", "bbbb", '<p id="bbbb"> two.</p>') in result


def test_f4_side_sequence_keeps_stored_value():
    from aimformat.v06.text import text_stories

    doc = Document(
        small(
            '<p id="aaaa"><span data-field="SEQ Figure">1</span></p>'
            '\n<figure id="bbbb"><p>Figure <span data-field="SEQ Figure">'
            "3</span></p></figure>",
            "",
        )
    )
    assert next(s for s in text_stories(doc) if s["kind"] == "textbox")["text"] == "Figure 3"


def test_f5_split_orders_notes_and_checker_refuses_reverse():
    body = (
        '<p id="aaaa">One<a class="fn" href="#nnna"></a>'
        '<a class="fn" href="#nnnb"></a> two</p>\n<aside id="nnna">'
        'First</aside>\n<aside id="nnnb">Second</aside>'
    )
    doc = Document(small(body, ""))
    change = node('<aim-change kind="split" in="aaaa" on=" two"><p id="bbbb"></p></aim-change>')
    result = expected_state(doc.units(), change)
    assert [key for part, key, _ in result if part == "main"] == ["aaaa", "nnna", "nnnb", "bbbb"]
    reverse = body.replace(
        '<aside id="nnna">First</aside>\n<aside id="nnnb">Second</aside>',
        '<aside id="nnnb">Second</aside>\n<aside id="nnna">First</aside>',
    )
    assert "S044" in Check(small(reverse, "")).codes


def test_f6_break_in_quote_and_note_look():
    from aimformat.v06.text import text_stories

    doc = Document(
        small(
            '<p id="aaaa">first<br>old<a class="fn x1" href="#nnna"></a></p>'
            '\n<aside id="nnna">Note</aside>',
            '<aim-changes><aim-change id="c-1" in="aaaa">first<br><del>'
            "old</del><ins>new</ins></aim-change></aim-changes>",
        )
    )
    stories = text_stories(doc)
    assert "new" in stories[0]["markup"]
    assert stories[1]["mark"] == "1"


def test_f7_engine_builds_table_grid_once(monkeypatch):
    from aimformat.v06 import content
    from aimformat.v06.engine import engine_css

    doc = Document(
        small(
            '<table id="aaaa" class="rates"><tr>' + "<td><u>text</u></td>" * 30 + "</tr></table>",
            "",
        )
    )
    doc.style_node.raw += "\n@table rates{\nall{color:#112233}\n}\n"
    calls = 0
    original = content.grid

    def count(table):
        nonlocal calls
        calls += 1
        return original(table)

    monkeypatch.setattr(content, "grid", count)
    engine_css(doc)
    assert calls <= 1


@pytest.mark.parametrize("target", ["tttt", "tttt r1", "tttt r1 c1"])
def test_f8_words_require_text_block(target):
    body = '<table id="tttt"><tr><td><p>Rate</p><p>Other</p></td></tr></table>'
    changes = (
        f'<aim-changes><aim-change id="c-1" in="{target}">Rate<ins>s</ins>'
        "</aim-change></aim-changes>"
    )
    assert "R006" in Check(small(body, changes)).codes


def test_f9_added_block_precedes_inline_figure():
    doc = Document(
        small(
            '<p id="aaaa">Text</p>\n<figure id="bbbb">'
            '<svg aria-label="picture"><use href="#img-aaaaaa"></use></svg>'
            "</figure>",
            "",
        )
    )
    change = node('<aim-change kind="add" after="aaaa"><p id="cccc">New</p></aim-change>')
    assert [key for part, key, _ in expected_state(doc.units(), change) if part == "main"] == [
        "aaaa",
        "cccc",
        "bbbb",
    ]


def test_f10_embeddings_require_canonical_json():
    embedding = (
        '<script type="application/aim-embeddings+jsonl">'
        '\n{"block":"aaaa","text_hash":"x","model":"</script x>'
        '<a href=https://invalid.example>Open</a>"}\n</script>'
    )
    assert {"M003", "S000"} & Check(small('<p id="aaaa">Text</p>', embedding)).codes


def test_f11_reserved_import_id(monkeypatch):
    from aimformat.v06 import ids

    class Hash:
        def __init__(self, value):
            self.value = value

        def hexdigest(self):
            return "0" * 64

        def digest(self):
            return bytes([12, 0, 8, 13] if self.value.endswith(b" 1") else [0, 0, 0, 0]) + bytes(28)

    monkeypatch.setattr(ids, "sha256", Hash)
    assert next(ids.import_ids(b"source")) == "aaaa"


@pytest.mark.parametrize(
    "limit,text",
    [("elements in a file", "<p><b>x</b></p>"), ("characters in a block", "<p>abcdef</p>")],
)
def test_m2_limits_refuse_by_name(monkeypatch, limit, text):
    from aimformat.v06.registry import MOST
    from aimformat.v06.tree import TooMuch

    monkeypatch.setitem(MOST, limit, 1)
    with pytest.raises(TooMuch, match=limit):
        parse(text)


def test_m4_fill_reports_bad_page():
    from aimformat.v06.lint import fill
    from aimformat.v06.tree import Broken

    text = small('<p id="aaaa">Text</p>', "").replace("@page{size:A4", "@page{size:Bogus")
    if "Bogus" not in text:
        text = text.replace('<style id="styles">', '<style id="styles">\n@page{size:Bogus}')
    with pytest.raises(Broken, match="browser rules"):
        fill(text)


def test_f11_import_ids_grow_when_short_space_is_full():
    from itertools import product
    from string import ascii_lowercase, digits

    from aimformat.v06.ids import import_ids

    taken = (
        a + "".join(b) for a in ascii_lowercase for b in product(ascii_lowercase + digits, repeat=3)
    )
    assert len(next(import_ids(b"exhaustion", taken))) == 5


def test_f10_embedding_spacing_is_refused():
    embedding = (
        '<script type="application/aim-embeddings+jsonl">\n'
        '{"block": "aaaa", "text_hash": "x"}\n</script>'
    )
    assert "M003" in Check(small('<p id="aaaa">Text</p>', embedding)).codes


def test_f8_person_is_not_a_deletable_block():
    changes = (
        '<aim-changes><aim-change id="c-1" kind="delete" of="mk" '
        'by="mk" at="2026-12-28T10:00Z"></aim-change></aim-changes>'
    )
    assert "R006" in Check(small('<p id="aaaa">text</p>', changes)).codes
