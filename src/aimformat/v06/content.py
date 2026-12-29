"""Shared traversal of text and table grids."""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from .registry import MARK, MARKS, MOST, PARAGRAPHS
from .styles import css_text, level_kind, list_use
from .tree import Document, Node


def text_of(node: Node) -> str:
    """The text of a block as places count it (spec, "Places")."""
    out = []
    for kid in node.kids:
        if isinstance(kid, str):
            out.append(kid)
        elif kid.tag == "br":
            out.append("\n")
        elif kid.tag in ("svg", "math"):
            out.append(MARK)
        else:
            inner = text_of(kid)
            structural = kid.tag == "a" or any(
                a.startswith("data-") and a != "data-name" for a in kid.attrs
            )
            out.append(inner or (MARK if structural else ""))
    return "".join(out)


def rows_of(table: Node) -> list[Node]:
    parts = [k.elements() if k.tag == "thead" else [k] for k in table.elements()]
    return [r for part in parts for r in part if r.tag == "tr"]


Grid = tuple[dict[tuple[int, int], Node], list[int], int]
_GRIDS: ContextVar[dict[Node, Grid] | None] = ContextVar("aim_operation_grids", default=None)


@contextmanager
def cached_grids() -> Iterator[None]:
    token = _GRIDS.set({})
    try:
        yield
    finally:
        _GRIDS.reset(token)


def changed_grids() -> None:
    cache = _GRIDS.get()
    if cache is not None:
        cache.clear()


def grid(table: Node) -> Grid:
    cache = _GRIDS.get()
    if cache is not None and table in cache:
        return cache[table]
    result = _grid(table)
    if cache is not None:
        cache[table] = result
    return result


def _grid(table: Node) -> Grid:
    """Place of every cell, width of every row, number of columns. Made row by
    row from the cells that still reach down, so it needs no more room than a
    row has columns; a row that is wider than a table can be ends there."""
    rows, most = rows_of(table), MOST["columns of a table"]
    cells: dict[tuple[int, int], Node] = {}
    widths: list[int] = []
    down: dict[int, int] = {}  # down: column -> rows that its merged cell still covers
    for y, row in enumerate(rows, 1):
        x = 1 + int(row.look.get("--before", 0))
        mine: dict[int, int] = {}
        over = False
        for cell in row.elements():
            while x in down:
                x += 1
            if x > most:
                over = True
                break
            cells[(y, x)] = cell
            wide, high = cell.number("colspan"), cell.number("rowspan")
            over |= x + wide - 1 > most
            mine.update((col, high) for col in range(x, min(x + wide, most + 1)))
            x += wide
        last = max([*down, *mine], default=x - 1)
        clash = bool(down.keys() & mine.keys())  # a wide cell over one from above
        width = last + int(row.look.get("--after", 0))
        widths.append(max(most + 1, width) if over else -1 if clash else width)
        down = {c: n - 1 for c, n in {**down, **mine}.items() if n > 1}
    cols = sum(len(k.elements()) for k in table.elements() if k.tag == "colgroup")
    return cells, widths, cols or max(widths, default=0)


def wrap(kid: Node | str) -> Node:
    holder = Node("#", {})
    holder.kids = [kid]
    return holder


def marked(node: Node, around: frozenset = frozenset()) -> list[frozenset]:
    """For each character of ``text_of`` the marks that it stands in."""
    out: list[frozenset] = []
    for kid in node.kids:
        if isinstance(kid, str):
            out += [around] * len(kid)
        elif kid.kids and kid.tag not in ("svg", "math"):
            look = [(a, kid.attrs[a]) for a in ("class", "style") if a in kid.attrs]
            mark = () if kid.tag in ("span", "a") and not look else (kid.tag, *look)
            out += marked(kid, around | {mark} if mark else around)
        else:
            out += [around] * len(text_of(wrap(kid)))
    return out


def pieces(node: Node, at: int = 0) -> list[tuple[int, int]]:
    """Where links and elements with an id or data stand in the text of a block."""
    out = []
    for kid in node.kids:
        size = len(text_of(wrap(kid)))
        if isinstance(kid, Node) and kid.tag in (*MARKS, "a"):
            if kid.tag == "a" or "id" in kid.attrs or any(a[:5] == "data-" for a in kid.attrs):
                out.append((at, at + size))
            out += pieces(kid, at)
        at += size
    return out


def shown_number(n: int, kind: str) -> str:
    if kind.endswith("alpha"):
        text = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
    elif kind.endswith("roman"):
        text, pairs = (
            "",
            (
                (1000, "m"),
                (900, "cm"),
                (500, "d"),
                (400, "cd"),
                (100, "c"),
                (90, "xc"),
                (50, "l"),
                (40, "xl"),
                (10, "x"),
                (9, "ix"),
                (5, "v"),
                (4, "iv"),
                (1, "i"),
            ),
        )
        for value, letters in pairs:
            text += letters * (n // value)
            n %= value
    else:
        return f"{n:02d}" if kind == "leading-zero" else str(n)
    return text.upper() if kind.startswith("upper") else text


def list_numbers(doc: Document, root: Node | None = None) -> dict[int, Number]:
    """The number of every numbered paragraph, by ``id()`` of its node: the
    pieces of its full number, each with the count that it stands for. The
    last piece is what the paragraph itself shows."""
    styles = doc.styles
    out: dict[int, Number] = {}
    counts: dict[str, dict[int, int]] = {}
    last: dict[tuple[str, int], Number] = {}
    scope = root if root is not None else doc.main
    apart = {
        id(n)
        for a in scope.walk()
        if a is not scope and a.tag in ("aside", "figure")
        for n in a.walk()
    }
    for node in scope.walk():
        if node.tag not in PARAGRAPHS or id(node) in apart:
            continue
        use = list_use(styles, node)
        level = styles.level(use) if use != "none" else None
        if level is None:
            continue
        name, depth = use.rsplit(" ", 1)
        at, mine = int(depth), counts.setdefault(name, {})
        start = int(level.get("--start", 1))
        mine[at] = mine.get(at, start - 1) + 1
        for deeper in range(at + 1, 10):
            low = styles.level(f"{name} {deeper}")
            stop = (low or {}).get("--restart", str(deeper - 1))
            if low and stop != "none" and at <= int(stop):
                mine.pop(deeper, None)
                last.pop((name, deeper), None)
        text, lowest, shown = css_text(level.get("--text", '""')), at, {}
        for up_to in range(1, 10):
            upper = styles.level(f"{name} {up_to}")
            if f"%{up_to}" in text and upper:
                kind = "decimal" if "--legal" in level else level_kind(upper)
                shown[str(up_to)] = mine.get(up_to, int(upper.get("--start", 1))), kind
                lowest = min(lowest, up_to)
        key = (name, at, *(mine.get(i) for i in range(1, at + 1)))
        last[name, at] = [*last.get((name, lowest - 1), []), (key, (text, shown))]
        out[id(node)] = last[name, at]
    return out


NumberPiece = tuple[str, dict[str, tuple[int, str]]]
Number = list[tuple[tuple, NumberPiece]]


def render_number(piece: NumberPiece) -> str:
    """The text of one piece, including its authored punctuation."""
    text, shown = piece
    made = re.sub("%([1-9])", lambda m: shown_number(*shown[m[1]]) if m[1] in shown else m[0], text)
    return made


def said(piece: NumberPiece) -> str:
    return render_number(piece).rstrip(". ")


def shown_reference(show: str, target: Node, number: list | None, here: list) -> str | None:
    """The text a cross-reference stores, or None when it is not computed
    here. ``number`` is that of the target, ``here`` that of the paragraph
    with the reference (spec, "Links and references")."""
    if show == "text":
        return text_of(target)
    if not number or show not in ("", "number-full", "number-here"):
        return None
    above = {key for key, _ in here}
    if show == "number-here":
        return said(number[-1][1])
    shared = 0
    while not show and shared < len(number) - 1 and number[shared][0] in above:
        shared += 1
    return "".join(said(piece) for _, piece in number[shared:])
