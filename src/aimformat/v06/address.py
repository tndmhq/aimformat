"""Resolve the positions and ranges named by the 0.6 document."""

from __future__ import annotations

from dataclasses import dataclass

from .content import grid, rows_of, text_of
from .registry import ADDRESS, FITS, FLOW, HEADINGS, LONGEST, MARK, PARAGRAPHS
from .tree import Document, Node, holds_blocks


@dataclass(frozen=True)
class Place:
    """A node or grid selection, optionally with a range of code points."""

    address: str
    node: Node
    row: int = 0
    column: int = 0
    block: int = 0
    start: int | None = None
    stop: int | None = None
    last: Node | None = None
    members: tuple[Node, ...] = ()


@dataclass(frozen=True)
class AddressError:
    code: str
    detail: str


def table_named(document: Document, name: str) -> Node | None:
    node = document.ids.get(name)
    if node is not None and node.tag == "aim-change":
        children = node.elements()
        node = children[0] if len(children) == 1 else None
    return node if node is not None and node.tag == "table" else None


def _lookup(document: Document, address: str) -> Place | AddressError:
    match = ADDRESS.fullmatch(address)
    node = document.ids.get(address.split(" ", 1)[0])
    if node is None:
        return AddressError("R003", address)
    if match is None:
        return AddressError("R006", address)
    row, column, block = (int(value or 0) for value in match.groups()[1:])
    if row or column:
        table = table_named(document, match[1])
        if table is None:
            return AddressError("R006", address)
        cells, widths, columns = grid(table)
        if row > len(widths) or column > columns or (row and column and (row, column) not in cells):
            return AddressError("R006", address)
        node = cells[row, column] if row and column else rows_of(table)[row - 1] if row else table
    if block:
        blocks = [child for child in node.elements() if child.tag in FLOW]
        if block > len(blocks):
            return AddressError("R006", address)
        node = blocks[block - 1]
    return Place(address, node, row, column, block)


def find_node(document: Document, address: str) -> Node | None:
    found = _lookup(document, address)
    return found.node if isinstance(found, Place) else None


def first_text(node: Node) -> str:
    if node.tag in ("tr", "table") or holds_blocks(node):
        return next(filter(None, map(first_text, node.elements())), "")
    return text_of(node)


def first_words(text: str, most: int = 40) -> str:
    if len(text) <= most:
        return text
    cut = text[: most + 1].rfind(" ")
    return text[:cut] if cut > 0 else text[:most]


def first_at(document: Document, address: str) -> str:
    place = _lookup(document, address)
    if isinstance(place, AddressError):
        return ""
    if place.node.tag != "table" or place.row or not place.column or place.block:
        return first_text(place.node)
    cells = (cell for (_, x), cell in grid(place.node)[0].items() if x == place.column)
    return next(filter(None, map(first_text, cells)), "")


def guard_error(address: str, text: str, have: str | None, name: str) -> AddressError | None:
    if (" " in address) != (have is not None):
        missing = "missing" if have is None else "needless"
        return AddressError("R008", f"{address}: {name} {missing}")
    if have is not None and not text.startswith(have):
        return AddressError("R001", f"{address} begins {first_words(text)!r}")
    if (have == "" and text) or len(have or "") > LONGEST:
        return AddressError("R008", f"{address}: {name} should be {first_words(text)!r}")
    return None


def locate_text(text: str, words: str, nth: str, pos: str) -> tuple[int, int] | AddressError:
    """Find a quote or point. Overlapping matches count."""
    if any(value and not FITS[key].fullmatch(value) for key, value in (("n", nth), ("pos", pos))):
        return AddressError("V003", nth or pos)
    if pos:
        at = int(pos)
        return (at, at) if at <= len(text) else AddressError("R004", pos)
    if not words:
        return AddressError("R008", "neither words nor a number")
    target = int(nth or 1)
    at = -1
    for _ in range(target):
        at = text.find(words, at + 1)
        if at == -1:
            return AddressError("R001", words[:60])
    if target == 1 and bool(nth) != (text.find(words, at + 1) != -1):
        return AddressError("R002", words[:60])
    return at, at + len(words)


def whole_range(document: Document, first: Place, last: Place) -> tuple[Node, ...]:
    counts = tuple(bool(n) for n in (first.row, first.column, first.block))
    if counts != tuple(bool(n) for n in (last.row, last.column, last.block)):
        return ()
    first_id, last_id = (p.address.split(" ", 1)[0] for p in (first, last))
    if any(counts) and first_id != last_id:
        return ()
    if (first.row or first.column) and not first.block:
        table = table_named(document, first_id)
        if table is None:
            return ()
        if not first.column:
            return tuple(rows_of(table)[first.row - 1 : last.row])
        return tuple(
            cell
            for (row, col), cell in grid(table)[0].items()
            if (not first.row or first.row <= row <= last.row)
            and first.column <= col <= last.column
        )
    parent = first.node.up
    if parent is None or last.node.up is not parent:
        return ()
    members = parent.elements()
    return tuple(members[members.index(first.node) : members.index(last.node) + 1])


def resolve_address(
    document: Document,
    address: str,
    *,
    on: str | None = None,
    n: str = "",
    pos: str = "",
    to: str = "",
    end: str | None = None,
    end_n: str = "",
    end_pos: str = "",
    whole: bool = False,
) -> Place | AddressError:
    """Resolve a whole thing, a quoted stretch, or a counted text point.

    With no text attributes the address denotes a whole thing. Set whole when
    on and end are guards on whole things rather than quotes within text.
    """
    first = _lookup(document, address)
    if isinstance(first, AddressError):
        return first
    if to == address:
        return AddressError("R008", "`to` repeats the beginning")
    last = _lookup(document, to) if to else first
    if isinstance(last, AddressError):
        return last
    if whole or (on is None and not (n or pos or end is not None or end_pos or end_n)):
        if any(p.node.tag not in (*FLOW, "tr", "td", "hr", "aim-change") for p in (first, last)):
            return AddressError("R006", "choose a block, row, column or cell")
        for p, quote, name in (
            ((first, on, "on"), (last, end, "end")) if to else ((first, on, "on"),)
        ):
            if error := guard_error(p.address, first_at(document, p.address), quote, name):
                return error
        members = whole_range(document, first, last) if to else (first.node,)
        if not members:
            return AddressError("R004", f"{address} to {to}")
        return Place(
            address,
            first.node,
            first.row,
            first.column,
            first.block,
            last=last.node,
            members=members,
        )
    if (pos and n) or (end_pos and end_n) or (end_n and not end) or (n and not on):
        return AddressError("R008", "incompatible place attributes")
    if max(len(on or ""), len(end or "")) > LONGEST:
        return AddressError("R008", "a quote exceeds 80 characters")
    if first.node.tag == "aim-change" and not (first.row or first.column or first.block):
        if to or pos or end_pos or not on:
            return AddressError("R008", "in a pending change words are quoted")
        return _pending_quote(document, first, on, n, end, end_n)
    if (
        holds_blocks(first.node)
        or holds_blocks(last.node)
        or any((p.row or p.column) and p.node.tag in ("table", "tr") for p in (first, last))
    ):
        return AddressError("R006", "the address is not a text block")
    if pos and (error := guard_error(address, first_at(document, address), on, "on")):
        return error
    start = locate_text(text_of(first.node), on or "", n, pos)
    if isinstance(start, AddressError):
        return start
    stop = start
    if end is not None or end_pos:
        if end_pos and (
            error := guard_error(last.address, first_at(document, last.address), end, "end")
        ):
            return error
        found = locate_text(text_of(last.node), end or "", end_n, end_pos)
        if isinstance(found, AddressError):
            return found
        stop = found
        if first.node is last.node:
            if stop[1] < start[0]:
                return AddressError("R004", "the end precedes the start")
            if stop[1] - start[0] <= LONGEST:
                return AddressError("R008", "`on` can quote all of it")
        else:
            for node in document.html.walk():
                if node is last.node:
                    return AddressError("R004", "the end precedes the start")
                if node is first.node:
                    break
    elif to:
        return AddressError("R008", "`to` without the words that end the range")
    return Place(
        address, first.node, first.row, first.column, first.block, start[0], stop[1], last.node
    )


def _pending_quote(
    document: Document, place: Place, on: str, n: str, end: str | None, end_n: str
) -> Place | AddressError:
    change = place.node
    if change.get("kind") == "add":
        text = "\n".join(
            text_of(node)
            for node in change.walk()
            if node.tag in (*PARAGRAPHS, "td", "aside", "figure") and not holds_blocks(node)
        )
        origins = None
    else:
        # The checker builds the same accepted-base projection for comments.
        from .lint import Check

        checked = Check(document.text, document=document)
        if change.get("id") in checked.broken:
            return AddressError(checked.broken[change.get("id")], place.address)
        seen = checked.seen_after(change, change.get("in"))
        text, origins = seen if seen is not None else ("", [])
    first = locate_text(text, on, n, "")
    if isinstance(first, AddressError):
        return first
    last = first
    if end is not None:
        found = locate_text(text, end, end_n, "")
        if isinstance(found, AddressError):
            return found
        if found[1] < first[0]:
            return AddressError("R004", place.address)
        last = found
    if origins is not None and not any(
        origin == change.get("id") for origin, _ in origins[first[0] : last[1]]
    ):
        return AddressError("R008", f"the words stand in {change.get('in')} itself")
    return Place(place.address, change, start=first[0], stop=last[1], last=change)


@dataclass(frozen=True)
class Section:
    id: str
    level: int
    title: str
    blocks: int
    words: int


def _words(node: Node) -> int:
    if holds_blocks(node) or node.tag in ("table", "thead", "tr", "colgroup"):
        return sum(map(_words, node.elements()))
    return len(text_of(node).replace(MARK, " ").split())


def sections(document: Document) -> list[Section]:
    """Return heading sections in document order, including the preamble."""
    blocks = document.main.elements()
    prefix = [0]
    for node in blocks:
        prefix.append(prefix[-1] + _words(node))
    active: list[tuple[int, int]] = []
    first_heading = len(blocks)
    result: list[tuple[int, Section]] = []
    for at in range(len(blocks), -1, -1):
        if at == len(blocks):
            active.append((0, at))
            continue
        node = blocks[at]
        if node.tag not in HEADINGS:
            if at == 0:
                stop = first_heading
                result.append((at, Section(node.get("id"), 1, "", stop, prefix[stop])))
            continue
        level = int(node.tag[1])
        while active[-1][0] > level:
            active.pop()
        stop = active[-1][1]
        result.append(
            (
                at,
                Section(node.get("id"), level, text_of(node), stop - at, prefix[stop] - prefix[at]),
            )
        )
        active.append((level, at))
        first_heading = at
    return [section for _, section in reversed(result)]
