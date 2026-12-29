"""Seeded operation sequences on every conformance document."""

import random
from pathlib import Path

import pytest

from aimformat.v06.content import grid, text_of
from aimformat.v06.decision import verify_decision
from aimformat.v06.edit import Edit, changes
from aimformat.v06.history import read_change
from aimformat.v06.lint import Check
from aimformat.v06.tree import clone, holds_blocks

FIXTURES = sorted((Path(__file__).parent / "fixtures" / "v06").glob("*.aim"))


class ObservedEdit(Edit):
    def run(self, change, *, propose=False):
        operation = read_change(change) if isinstance(change, str) else clone(change)
        result = super().run(change, propose=propose)
        self.operation = operation
        return result


def exercise(seed, steps):
    session = ObservedEdit(FIXTURES[seed % 10].read_bytes(), by="qa", at="2026-12-29T12:00Z")
    session.baseline("sequence")
    name = f"probe{seed}"
    session.add(f'<p id="{name}">start</p>')
    rng = random.Random(seed)
    height, width = rng.randint(2, 8), rng.randint(2, 8)
    table = f"grid{seed}"
    session.add(
        f'<table id="{table}">'
        + "".join(
            "<tr>" + "".join(f"<td>{y}:{x}</td>" for x in range(width)) + "</tr>"
            for y in range(height)
        )
        + "</table>",
        after=name,
    )
    if seed % 2:
        bottom, right = rng.randint(1, height), rng.randint(1, width)
        if bottom * right > 1:
            session.join(
                f"{table} r1 c1",
                to=f"{table} r{bottom} c{right}",
                on="0:0",
                end=f"{bottom - 1}:{right - 1}",
            )
    trace = []
    for operation, value in steps:
        trace.append((operation, value))
        before = session.doc.units()
        words = text_of(session.doc.ids[name])
        if operation == "replace":
            session.replace(name, words, value)
        elif operation == "propose":
            proposal = session.replace(name, words, value, propose=True)
            session.accept(proposal)
        elif operation == "format":
            session.format(name, as_="p", style=f"color:{value}")
        elif operation == "cell":
            cells = grid(session.doc.ids[table])[0]
            (y, x), cell = rng.choice(list(cells.items()))
            address = f"{table} r{y} c{x}"
            if holds_blocks(cell):
                cell = cell.elements()[0]
                address += " b1"
            session.replace(address, text_of(cell), value)
        elif operation == "column":
            if width > 1:
                column = rng.randint(1, width)
                address = f"{table} c{column}"
                session.delete(address, on=session.doc.first(address)[:40])
                width -= 1
            else:
                session.replace(name, words, value)
        elif operation == "row":
            if height > 1:
                row = rng.randint(1, height)
                address = f"{table} r{row}"
                session.delete(address, on=session.doc.first(address)[:40])
                height -= 1
            else:
                session.replace(name, words, value)
        elif operation == "property":
            session.set_property("title", value)
        elif operation == "split" and len(words) > 1:
            session.split(name, words[:1], f'<p id="split{seed}x{len(trace)}"></p>')
        elif operation == "mark":
            session.format_words(name, words, f"<b>{words}</b>")
        elif operation == "reject":
            proposal = session.replace(name, words, value, propose=True)
            session.reject(proposal)
            assert session.doc.units() == before, (seed, trace)
            assert Check(session.save().decode()).errors() == [], (seed, trace)
            continue
        else:
            session.replace(name, words, value)
        after = session.doc.units()
        events = changes(before, after)
        verify_decision(before, after, session.operation, events)
        wrong = [
            (part, key, text.replace("</p>", "fault</p>", 1) if key == name else text)
            for part, key, text in after
        ]
        with pytest.raises(ValueError):
            verify_decision(before, wrong, session.operation, events)
        assert Check(session.save().decode()).errors() == [], (seed, trace)
        session.undo()
        assert session.doc.units() == before, (seed, trace, "undo")
        if operation == "propose":
            session.reject(proposal)
            assert session.doc.units() == before, (seed, trace, "reopen then reject")
            session.reopen(proposal)
            session.accept(proposal)
        else:
            session.redo()
        assert session.doc.units() == after, (seed, trace, "redo")
        assert Check(session.save().decode()).errors() == [], (seed, trace)


def shrink(seed, steps, failure=AssertionError):
    """Delete steps while the same invariant still fails; return a minimal trace."""
    from aimformat.v06.tree import Broken

    result = steps.copy()
    index = 0
    while index < len(result):
        trial = result[:index] + result[index + 1 :]
        try:
            exercise(seed, trial)
        except (AssertionError, Broken, ValueError) as exc:
            if isinstance(exc, failure):
                result = trial
                index = 0
            else:
                index += 1
        else:
            index += 1
    return result


@pytest.mark.parametrize("seed", range(2000))
def test_random_operations(seed):
    rng = random.Random(seed)
    steps = []
    for index in range(rng.randint(1, 30)):
        operation = rng.choice(
            ["replace", "propose", "format", "reject", "cell", "column", "row", "property", "split"]
        )
        value = f"word{index}" if operation != "format" else f"#{rng.randrange(0x1000000):06x}"
        steps.append((operation, value))
    print(f"seed={seed} fixture={FIXTURES[seed % 10].name} steps={len(steps)}")
    try:
        exercise(seed, steps)
    except (AssertionError, ValueError) as exc:
        minimal = shrink(seed, steps, type(exc))
        raise AssertionError(f"seed={seed}; minimal trace={minimal!r}") from exc


def test_regression_seed_8_script_order():
    # Shrunk from seed 8: one proposal is sufficient to expose script reordering.
    exercise(8, [("propose", "word7")])


def test_regression_seed_5_pending_comment_survives_unrelated_add():
    # Reduced to the setup: no random steps are required.
    exercise(5, [])
