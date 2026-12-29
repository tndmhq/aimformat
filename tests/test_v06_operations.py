"""Operation examples and seeded sequences, grown alongside the kernel."""

import random

import pytest

from aimformat.v06.content import grid, text_of
from aimformat.v06.decision import apply, expected_state
from aimformat.v06.lint import fill
from aimformat.v06.tables import delete_axis, merge
from aimformat.v06.tree import Document, inline, parse
from test_v06 import small as raw_small


def small(*args, **kwargs):
    return fill(raw_small(*args, **kwargs))


def table(height, width):
    return (
        '<table id="aaaa">'
        + "".join(
            "<tr>" + "".join(f"<td>{y}:{x}</td>" for x in range(width)) + "</tr>"
            for y in range(height)
        )
        + "</table>"
    )


def test_merge_promotes_each_cell_to_paragraph():
    doc = Document(small(table(2, 2)))
    cells = grid(doc.ids["aaaa"])[0]
    merge(doc, cells[1, 1], cells[2, 2])
    assert inline(cells[1, 1].kids) == "<p>0:0</p><p>0:1</p><p>1:0</p><p>1:1</p>"
    assert cells[1, 1].number("rowspan") == cells[1, 1].number("colspan") == 2


@pytest.mark.parametrize("seed", range(100))
def test_seeded_merge_delete_sequences(seed):
    print(f"table seed={seed}")
    rng = random.Random(seed)
    height, width = rng.randint(2, 8), rng.randint(2, 8)
    doc = Document(small(table(height, width)))
    target = doc.ids["aaaa"]
    cells = grid(target)[0]
    merge(doc, cells[1, 1], cells[height, width])
    content = text_of(cells[1, 1])
    trace = []
    while height > 1 or width > 1:
        columns = width > 1 and (height == 1 or bool(rng.randrange(2)))
        size = width if columns else height
        start = rng.randint(1, size)
        trace.append((columns, start))
        delete_axis(target, start, start, columns=columns)
        width -= columns
        height -= not columns
        placed, widths, actual = grid(target)
        assert actual == width and widths == [width] * height, (seed, trace)
        assert text_of(next(iter(placed.values()))) == content, (seed, trace)


def test_kernel_is_used_by_projection():
    doc = Document(small(table(2, 2)))
    change = parse(
        '<aim-change kind="join" of="aaaa r1 c1" on="0:0" to="aaaa r2 c2" end="1:1"></aim-change>'
    )[0].elements()[0]
    before = doc.units()
    apply(doc, change)
    assert doc.units() == expected_state(before, change)


def test_edit_accept_undo_check():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">One two.</p>'), by="mk", at="2026-12-28T10:00Z")
    proposal = '<aim-change in="aaaa">One <del>two</del><ins>three</ins>.</aim-change>'
    name = session.propose(proposal)
    session.accept(name)
    result = session.save()
    assert Check(result.decode()).errors() == []
    session.undo()
    assert session.doc.at("aaaa").kids == ["One two."]
    assert Check(session.save().decode()).errors() == []
    session.redo()
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize("seed", range(100))
def test_seeded_word_operations(seed):
    print(f"words seed={seed}")
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    rng = random.Random(seed)
    session = Edit(small('<p id="aaaa">start</p>'), by="mk", at="2026-12-28T10:00Z")
    previous = "start"
    for step in range(rng.randint(1, 30)):
        new = f"word{step}"
        before = session.doc.units()
        session.run(f'<aim-change in="aaaa"><del>{previous}</del><ins>{new}</ins></aim-change>')
        after = session.doc.units()
        session.undo()
        assert session.doc.units() == before, (seed, step)
        session.redo()
        assert session.doc.units() == after, (seed, step)
        found = Check(session.save().decode()).errors()
        assert found == [], (seed, step, found)
        previous = new


def test_accept_reopen_reject_matches_reject():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old</p>'), by="mk", at="2026-12-28T10:00Z")
    original = session.doc.units()
    name = session.replace("aaaa", "old", "new", propose=True)
    session.accept(name)
    session.reopen(name)
    session.reject(name)
    assert session.doc.units() == original
    assert Check(session.save().decode()).errors() == []


def test_accept_dependent_words_first():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old</p>'), by="mk", at="2026-12-28T10:00Z")
    base = session.replace("aaaa", "old", "new", propose=True)
    child = session.propose(
        f'<aim-change base="{base}" in="aaaa"><del>new</del><ins>latest</ins></aim-change>'
    )
    session.accept(child)
    assert Check(session.save().decode()).errors() == []
    session.accept(base)
    assert session.doc.at("aaaa").kids == ["latest"]
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize(
    "markup,first,last",
    [
        (
            "<thead><tr><td>A</td><td>B</td></tr></thead><tr><td>C</td><td>D</td></tr>",
            (1, 1),
            (2, 2),
        ),
        (
            '<tr><td>A</td><td>B</td><td>C</td></tr><tr><td colspan="2">D</td><td>E</td></tr>',
            (1, 2),
            (2, 3),
        ),
    ],
)
def test_merge_wrong_twins(markup, first, last):
    doc = Document(small('<table id="aaaa">' + markup + "</table>"))
    cells = grid(doc.ids["aaaa"])[0]
    with pytest.raises(ValueError):
        merge(doc, cells[first], cells[last])


def test_cell_tweak_structure_is_recursive():
    from aimformat.v06.tables import structure

    def shape(markup):
        return structure(parse(markup)[0].elements()[0])

    before = "<table><tr><td><p>A</p><table><tr><td>B</td></tr></table></td></tr></table>"
    assert shape(before) == shape(before.replace("B", "<b>C</b>"))
    assert shape(before) != shape(before.replace("<td>B</td>", "<td>B</td><td>C</td>"))


def test_reconcile_and_clean():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old</p>'), by="mk", at="2026-12-28T10:00Z")
    session.doc.ids["aaaa"].kids = ["hand edit"]
    session.reconcile()
    assert Check(session.save().decode()).errors() == []
    clean = session.clean()
    assert b"aim-history+jsonl" not in clean
    assert Check(clean.decode()).errors() == []


def test_cached_projection_hash_matches_definition():
    from aimformat.v06.history import ProjectionHash, doc_hash

    cache = ProjectionHash()
    doc = Document(small(table(3, 4)))
    state = doc.units()
    rng = random.Random(982451653)
    print("hash seed=982451653")
    for _i in range(100):
        part, key, text = state[-1]
        state[-1] = part, key, text.replace(str(rng.randrange(4)), str(rng.randrange(4)))
        assert cache.digest(state, {}) == doc_hash(state, {})


def test_notes_and_properties_and_comments():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">Text.</p>'), by="mk", at="2026-12-28T10:00Z")
    session.set_property("title", "Changed title")
    session.set_property("subject", "Example")
    session.note("aaaa", "Text.", "nnnn", "A note")
    session.comment(
        '<aim-comment id="m-1" of="aaaa" by="mk" at="2026-12-28T10:00Z">Check.</aim-comment>'
    )
    assert Check(session.save().decode()).errors() == []


def test_merge_session_checks():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small(table(2, 2)), by="mk", at="2026-12-28T10:00Z")
    session.join("aaaa r1 c1", to="aaaa r2 c2", on="0:0", end="1:1")
    assert Check(session.save().decode()).errors() == []


def test_live_index_retains_untouched_nodes():
    from aimformat.v06.edit import Edit

    session = Edit(
        small('<p id="aaaa">old</p>\n<p id="bbbb">other</p>'), by="mk", at="2026-12-28T10:00Z"
    )
    index = session.doc.ids
    untouched = index["bbbb"]
    session.replace("aaaa", "old", "new")
    assert session.doc.ids is index
    assert index["bbbb"] is untouched
    assert index["aaaa"].up is session.doc.main


def test_undo_after_loading_retained_history():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    original = Edit(small('<p id="aaaa">old</p>'), by="mk", at="2026-12-28T10:00Z")
    original.replace("aaaa", "old", "new")
    loaded = Edit(original.save(), by="mk", at="2026-12-28T10:00Z")
    loaded.undo()
    assert text_of(loaded.doc.ids["aaaa"]) == "old"
    loaded.redo()
    assert text_of(loaded.doc.ids["aaaa"]) == "new"
    assert Check(loaded.save().decode()).errors() == []


def test_accept_words_in_proposed_row_first():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small(table(2, 2)), by="mk", at="2026-12-28T10:00Z")
    base = session.add(
        "<table><tr><td>newA</td><td>newB</td></tr></table>",
        inside="aaaa",
        after="r2",
        on="1:0",
        propose=True,
    )
    child = session.propose(
        f'<aim-change base="{base}" in="{base} r1 c2">'
        "<del>newB</del><ins>changed</ins></aim-change>"
    )
    session.accept(child)
    assert Check(session.save().decode()).errors() == []
    session.accept(base)
    assert text_of(session.doc.at("aaaa r3 c2")) == "changed"
    assert Check(session.save().decode()).errors() == []


def test_replace_preserves_line_break_spelling():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">One<br>Two</p>'), by="mk", at="2026-12-28T10:00Z")
    session.replace("aaaa", "One\nTwo", "One\nThree")
    assert text_of(session.doc.ids["aaaa"]) == "One\nThree"
    assert Check(session.save().decode()).errors() == []


def test_merge_empty_cells_has_bare_empty_result():
    from aimformat.v06.edit import Edit

    session = Edit(small('<table id="aaaa"><tr><td></td><td></td></tr></table>'), by="mk")
    session.join("aaaa r1 c1", to="aaaa r1 c2", on="", end="")
    assert grid(session.doc.ids["aaaa"])[0][1, 1].kids == []


def test_merge_empty_cell_does_not_force_single_paragraph():
    from aimformat.v06.edit import Edit

    session = Edit(small('<table id="aaaa"><tr><td>one</td><td></td></tr></table>'), by="mk")
    session.join("aaaa r1 c1", to="aaaa r1 c2", on="one", end="")
    assert grid(session.doc.ids["aaaa"])[0][1, 1].kids == ["one"]


def test_column_delete_updates_row_gaps():
    doc = Document(
        small(
            '<table id="aaaa"><tr><td>a</td><td>b</td><td>c</td></tr>'
            '<tr style="--before:1"><td>d</td><td>e</td></tr></table>'
        )
    )
    delete_axis(doc.ids["aaaa"], 1, 1, columns=True)
    assert grid(doc.ids["aaaa"])[1] == [2, 2]


def test_set_style_preserves_grouped_peer():
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">text</p>', styles="p,h1{color:#000000}\n"), by="mk")
    session.set_style("p", "color:#111111")
    assert session.doc.styles.of("h1")["color"] == "#000000"


def test_undo_reject_and_redo_after_reopening_file():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old</p>'), by="mk")
    proposal = session.replace("aaaa", "old", "new", propose=True)
    session.reject(proposal)
    session = Edit(session.save(), by="mk")
    session.undo()
    assert session.select() == [proposal]
    session = Edit(session.save(), by="mk")
    session.redo()
    assert session.select() == []
    assert Check(session.save().decode()).errors() == []


def test_direct_redo_after_reopening_file():
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">old</p>'), by="mk")
    session.replace("aaaa", "old", "new")
    session.undo()
    session = Edit(session.save(), by="mk")
    session.redo()
    assert text_of(session.doc.ids["aaaa"]) == "new"


def test_forward_line_event_and_inverse():
    from aimformat.v06.edit import apply_event
    from aimformat.v06.history import _inverse

    state = [("main", "aaaa", "first\nsecond\nthird")]
    event = dict(action="modify", target="aaaa", line=2, before="second", after="new\nextra")
    result = apply_event(state, event)
    assert result == [("main", "aaaa", "first\nnew\nextra\nthird")]
    assert apply_event(result, _inverse(event)) == state


def test_accept_table_tweak_and_refuse_shape_tweak():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old</p>'), by="mk")
    name = session.add('<table id="bbbb"><tr><td>A</td></tr></table>', after="aaaa", propose=True)
    with pytest.raises(ValueError, match="grid|blocks"):
        session.accept(
            name,
            tweak=(
                '<aim-change kind="add" after="aaaa"><table id="bbbb">'
                "<tr><td>A</td><td>B</td></tr></table></aim-change>"
            ),
        )
    session.accept(
        name,
        tweak=(
            '<aim-change kind="add" after="aaaa"><table id="bbbb">'
            "<tr><td><b>B</b></td></tr></table></aim-change>"
        ),
    )
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize("proposed", [False, True])
def test_comments_follow_replaced_words(proposed):
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">old words</p>'), by="mk", at="2026-12-29T12:00Z")
    session.comment('<aim-comment id="m-1" in="aaaa" on="words" by="mk">Comment</aim-comment>')
    name = session.replace("aaaa", "old", "long new", propose=proposed)
    if proposed:
        session.accept(name)
    assert session.doc.ids["m-1"].get("on") == "words"
    session.replace("aaaa", "words", "")
    comment = session.doc.ids["m-1"]
    assert comment.get("pos") == "9" and comment.get("was") == "words"
    assert Check(session.save().decode()).errors() == []


def test_comment_follows_split_and_join_and_undo():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">one two</p>'), by="mk")
    session.comment('<aim-comment id="m-1" in="aaaa" on="two" by="mk">Comment</aim-comment>')
    session.split("aaaa", "one ", '<p id="bbbb"></p>')
    assert session.doc.ids["m-1"].get("in") == "bbbb"
    session.join("aaaa")
    assert session.doc.ids["m-1"].get("in") == "aaaa"
    session.undo()
    assert session.doc.ids["m-1"].get("in") == "bbbb"
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize("seed", range(20))
def test_independent_acceptance_order(seed):
    from aimformat.v06.edit import Edit

    print(f"independence seed={seed}")
    rng = random.Random(seed)
    order = list(range(4))
    rng.shuffle(order)
    initial = small("".join(f'<p id="para{i}">old{i}</p>' for i in range(4)))
    results = []
    for sequence in (order, list(reversed(order))):
        session = Edit(initial, by="mk", at="2026-12-29T12:00Z")
        names = [session.replace(f"para{i}", f"old{i}", f"new{i}", propose=True) for i in range(4)]
        session.accept([names[i] for i in sequence])
        results.append(session.doc.units())
    assert results[0] == results[1]


@pytest.mark.parametrize(
    "markup",
    [
        '<aim-change in="aaaa"><del>one</del><ins>new</ins></aim-change>',
        '<aim-change kind="format" of="aaaa" style="color:#112233"></aim-change>',
        '<aim-change kind="add" after="aaaa"><p id="cccc">new</p></aim-change>',
        '<aim-change kind="delete" of="bbbb"></aim-change>',
        '<aim-change kind="move" of="aaaa" after="bbbb"></aim-change>',
        '<aim-change kind="join" of="aaaa"></aim-change>',
        '<aim-change kind="split" in="aaaa" on="one"><p id="cccc"></p></aim-change>',
    ],
)
def test_kernel_results_and_single_changed_result(markup):
    from aimformat.v06.decision import verify_decision
    from aimformat.v06.edit import Edit, changes

    session = Edit(small('<p id="aaaa">one</p><p id="bbbb">two</p>'), by="mk")
    operation = parse(markup)[0].elements()[0]
    before = session.doc.units()
    session.run(operation)
    after = session.doc.units()
    events = changes(before, after)
    verify_decision(before, after, operation, events)
    wrong = [
        (part, key, text.replace("</p>", "wrong</p>", 1) if key == "aaaa" else text)
        for part, key, text in after
    ]
    with pytest.raises(ValueError):
        verify_decision(before, wrong, operation, events)


def test_same_anchor_additions_keep_file_order():
    from aimformat.v06.edit import Edit

    results = []
    for order in ((0, 1), (1, 0)):
        session = Edit(small('<p id="aaaa">A</p>'), by="mk")
        names = [
            session.add(f'<p id="item{i}">{i}</p>', after="aaaa", propose=True) for i in range(2)
        ]
        for i in order:
            session.accept(names[i])
        results.append(session.doc.units())
    assert results[0] == results[1]


def test_reconcile_from_kept_first_version():
    from pathlib import Path

    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    data = (Path(__file__).parent / "fixtures/v06/10-import.aim").read_text()
    session = Edit(data, by="mk", at="2026-12-29T12:00Z")
    paragraph = next(n for n in session.doc.main.elements() if n.tag == "p")
    paragraph.kids.append(" Hand edit.")
    session.reconcile()
    assert Check(session.save().decode()).errors() == []


def test_header_footer_and_page_setup():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">Text.</p>'), by="mk")
    session.header('<header id="hd1"><p>Heading</p></header>')
    session.footer('<footer id="ft1"><p>Page</p></footer>')
    assert session.doc.styles.named("page")[""].get("--header") == "hd1"
    assert session.doc.styles.named("page")[""].get("--footer") == "ft1"
    assert Check(session.save().decode()).errors() == []


def test_deleting_first_section_break_preserves_other_page_setups():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(
        small(
            '<p id="aaaa">One</p><hr id="bbbb" class="section wide">'
            '<p id="cccc">Two</p><hr id="dddd" class="section last">'
            '<p id="eeee">Three</p>',
            styles=(
                "@page{size:A4;margin:72pt}\n"
                "@page wide{size:A4 landscape}\n@page last{margin:50pt}\n"
            ),
        ),
        by="mk",
    )
    session.delete("bbbb")
    assert session.doc.styles.named("page")[""].get("size") == "A4 landscape"
    assert session.doc.styles.named("page")["last"].get("size") == "A4"
    assert Check(session.save().decode()).errors() == []


def test_header_creation_is_one_undo_after_reload():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">Text.</p>'), by="mk")
    before = session.doc.units()
    session.header('<header id="hd1"><p>Heading</p></header>')
    session = Edit(session.save(), by="mk")
    session.undo()
    assert session.doc.units() == before
    assert Check(session.save().decode()).errors() == []


def test_clean_keeps_pending_comments():
    from pathlib import Path

    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit((Path(__file__).parent / "fixtures/v06/06-review.aim").read_bytes(), by="mk")
    names = session.select()
    clean = session.clean()
    assert b"aim-history+jsonl" not in clean
    assert Check(clean.decode()).errors() == []
    assert Edit(clean, by="mk").select() == names


def test_merge_moves_numeric_look_to_paragraphs():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(
        small(
            '<table id="aaaa"><tr><td class="num">1</td><td class="num">2</td></tr></table>',
            styles=".num{--look:1;text-align:right}\n",
        ),
        by="mk",
    )
    session.join("aaaa r1 c1", to="aaaa r1 c2", on="1", end="2")
    cell = grid(session.doc.ids["aaaa"])[0][1, 1]
    assert not cell.classes
    assert [p.classes for p in cell.elements()] == [["num"], ["num"]]
    assert Check(session.save().decode()).errors() == []


def test_comment_follows_its_cell_content_through_merge():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small(table(1, 2)), by="mk")
    session.comment('<aim-comment id="m-1" in="aaaa r1 c2" on="0:1" by="mk">Cell</aim-comment>')
    session.join("aaaa r1 c1", to="aaaa r1 c2", on="0:0", end="0:1")
    assert session.doc.ids["m-1"].get("in") == "aaaa r1 c1 b2"
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize("direction,edge", [("ltr", "border-right"), ("rtl", "border-left")])
def test_merge_takes_last_cell_border_shorthand(direction, edge):
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check
    from aimformat.v06.styles import side

    session = Edit(
        small(
            f'<table id="aaaa" dir="{direction}"><tr>'
            '<td style="border:1pt solid #112233">A</td>'
            '<td style="border:2pt solid #112233">B</td></tr></table>'
        ),
        by="mk",
    )
    session.join("aaaa r1 c1", to="aaaa r1 c2", on="A", end="B")
    cell = grid(session.doc.ids["aaaa"])[0][1, 1]
    assert side(cell.look, "border", "bottom") == "2pt solid #112233"
    assert side(cell.look, "border", edge.removeprefix("border-")) == "2pt solid #112233"
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize("kind", ["join", "delete"])
def test_first_resolution_event_can_be_a_removed_range_member(kind):
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">A</p><p id="bbbb">B</p><p id="cccc">C</p>'), by="mk")
    name = (
        session.join("aaaa", propose=True)
        if kind == "join"
        else session.delete("aaaa", to="bbbb", propose=True)
    )
    session.accept(name)
    assert Check(session.save().decode()).errors() == []
    session.undo()
    assert Check(session.save().decode()).errors() == []


def test_comment_thread_deletion_and_undo():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">A</p>'), by="mk")
    session.comment(
        '<aim-comment id="m-1" of="aaaa" by="mk">Root</aim-comment>'
        '<aim-comment id="m-2" re="m-1" by="mk">Reply</aim-comment>'
    )
    before = session.doc.units()
    session.comment("", replace="m-1")
    assert not session.doc.entries("aim-comments")
    session.undo()
    assert session.doc.units() == before
    assert Check(session.save().decode()).errors() == []


def test_deleted_comment_id_cannot_be_reused():
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">A</p>'), by="mk")
    markup = '<aim-comment id="m-1" of="aaaa" by="mk">Root</aim-comment>'
    session.comment(markup)
    session.comment("", replace="m-1")
    with pytest.raises(ValueError, match="already used"):
        session.comment(markup)


def test_paragraph_format_infers_its_paragraph_style():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(
        small('<p id="aaaa" class="clause">A</p>', styles=".clause{color:#112233}\n"), by="mk"
    )
    name = session.format("aaaa", style="text-align:right", propose=True)
    session.accept(name)
    assert session.doc.ids["aaaa"].classes == ["clause"]
    assert Check(session.save().decode()).errors() == []


@pytest.mark.parametrize(
    "attribute,before,after",
    [
        ("colspan", "2", "3"),
        ("style", "width:50pt", "width:60pt"),
    ],
)
def test_table_tweak_cannot_change_cell_span_or_width(attribute, before, after):
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">A</p>'), by="mk")
    table = f'<table id="bbbb"><tr><td {attribute}="{before}">B</td></tr></table>'
    name = session.add(table, after="aaaa", propose=True)
    revised = table.replace(before, after)
    with pytest.raises(ValueError, match="grid|blocks"):
        session.accept(name, tweak=f'<aim-change kind="add" after="aaaa">{revised}</aim-change>')


def test_split_can_give_both_paragraph_marks_new_formatting():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">one two</p>'), by="mk")
    session.split(
        "aaaa", "one", '<h1 style="color:#112233"></h1><p id="bbbb" style="color:#223344"></p>'
    )
    assert session.doc.ids["aaaa"].tag == "h1"
    assert session.doc.ids["aaaa"].look["color"] == "#112233"
    assert text_of(session.doc.ids["bbbb"]) == " two"
    assert Check(session.save().decode()).errors() == []


def test_word_tweak_changes_only_the_replaced_words():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">one two three</p>'), by="mk")
    name = session.replace("aaaa", "two", "new", propose=True)
    session.accept(
        name, tweak='<aim-change in="aaaa">one <del>two</del><ins>better</ins> three</aim-change>'
    )
    assert text_of(session.doc.ids["aaaa"]) == "one better three"
    assert Check(session.save().decode()).errors() == []


def test_automatic_time_omits_zero_seconds(monkeypatch):
    import datetime

    import aimformat.v06.edit as editing
    from aimformat.v06.lint import Check

    class Clock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 29, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(editing.datetime, "datetime", Clock)
    session = editing.Edit(small('<p id="aaaa">A</p>'), by="mk")
    session.replace("aaaa", "A", "B")
    assert session.log[-1]["t"] == "2026-12-29T12:00Z"
    assert Check(session.save().decode()).errors() == []


def test_insert_first_row_after_colgroup():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(
        small(
            '<table id="aaaa"><colgroup><col style="width:50%"/>'
            '<col style="width:50%"/></colgroup>'
            "<tr><td>A</td><td>B</td></tr></table>"
        ),
        by="mk",
    )
    session.add("<table><tr><td>C</td><td>D</td></tr></table>", inside="aaaa", after="r0")
    assert [n.tag for n in session.doc.ids["aaaa"].elements()] == ["colgroup", "tr", "tr"]
    assert text_of(session.doc.at("aaaa r1 c1")) == "C"
    assert Check(session.save().decode()).errors() == []


def test_actor_cannot_name_a_header():
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">A</p>'), by="mk")
    session.header('<header id="hd1"><p>Page</p></header>')
    with pytest.raises(ValueError, match="person"):
        Edit(session.save(), by="hd1")


def test_reconcile_reserves_removed_ids():
    from aimformat.v06.edit import Edit

    session = Edit(small('<p id="aaaa">A</p><p id="bbbb">B</p>'), by="mk")
    saved = session.save().decode().replace('<p id="aaaa">A</p>\n', "")
    manual = Edit(saved, by="mk", validate=False)
    manual.reconcile()
    with pytest.raises(ValueError, match="already used"):
        manual.add('<p id="aaaa">New</p>', after="bbbb")


def test_merge_none_overrides_first_cell_look_border():
    from aimformat.v06.styles import computed_style, side

    doc = Document(
        small(
            '<table id="aaaa"><tr><td class="l1">A</td><td>B</td></tr></table>',
            styles="p{font-family:Calibri}\n.l1{--look:1;border:1pt solid #112233}",
        )
    )
    cells = grid(doc.ids["aaaa"])[0]
    merge(doc, cells[1, 1], cells[1, 2])
    look = computed_style(doc.styles, cells[1, 1])
    assert side(look, "border", "bottom") == "none"
    assert side(look, "border", "right") == "none"
    assert side(look, "border", "top") == "1pt solid #112233"


@pytest.mark.parametrize("propose", [False, True])
def test_insert_words_by_quote_and_position(propose):
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">one two</p>'), by="mk")
    name = session.insert("aaaa", "three ", before="two", propose=propose)
    if name:
        session.accept(name)
    assert text_of(session.doc.ids["aaaa"]) == "one three two"
    session.insert("aaaa", "!", pos=13)
    assert text_of(session.doc.ids["aaaa"]) == "one three two!"
    assert Check(session.save().decode()).errors() == []
    with pytest.raises(ValueError, match="choose"):
        session.insert("aaaa", "?", before="two", after="one")


def test_accept_nested_word_dependency_before_ancestors():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small('<p id="aaaa">one</p>'), by="mk")
    first = session.replace("aaaa", "one", "two", propose=True)
    second = session.propose(
        f'<aim-change base="{first}" in="aaaa"><del>two</del><ins>three</ins></aim-change>'
    )
    third = session.propose(
        f'<aim-change base="{second}" in="aaaa"><del>three</del><ins>four</ins></aim-change>'
    )
    session.accept(third)
    assert Check(session.save().decode()).errors() == []
    session.accept(second)
    session.accept(first)
    assert text_of(session.doc.ids["aaaa"]) == "four"
    assert Check(session.save().decode()).errors() == []


def test_nested_dependency_in_added_table_fragment():
    from aimformat.v06.edit import Edit
    from aimformat.v06.lint import Check

    session = Edit(small(table(2, 2)), by="mk")
    first = session.add(
        "<table><tr><td>one</td><td>B</td></tr></table>",
        inside="aaaa",
        after="r2",
        on="1:0",
        propose=True,
    )
    second = session.propose(
        f'<aim-change base="{first}" in="{first} r1 c1"><del>one</del><ins>two</ins></aim-change>'
    )
    third = session.propose(
        f'<aim-change base="{second}" in="{first} r1 c1">'
        "<del>two</del><ins>three</ins></aim-change>"
    )
    session.accept(third)
    assert Check(session.save().decode()).errors() == []
    session.accept(second)
    session.accept(first)
    assert text_of(session.doc.at("aaaa r3 c1")) == "three"
    assert Check(session.save().decode()).errors() == []
