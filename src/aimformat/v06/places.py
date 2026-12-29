"""Move quoted comment and range endpoints with kernel edits."""

from __future__ import annotations

from dataclasses import dataclass

from .address import Place, first_words, resolve_address
from .content import grid, text_of
from .registry import FLOW
from .tree import Document, Node, holds_blocks


@dataclass
class End:
    node: Node
    offset: int


@dataclass
class Bound:
    entry: Node
    first: End
    last: End
    whole: bool
    words: str


def addresses(doc: Document) -> dict[Node, str]:
    result: dict[Node, str] = {}
    for node in doc.body.walk():
        if node.get("id"):
            result[node] = node.get("id")
        if node.tag == "table" and node in result:
            name = result[node]
            for (y, x), cell in grid(node)[0].items():
                result.setdefault(cell, f"{name} r{y} c{x}")
                if cell.up is not None:
                    result.setdefault(cell.up, f"{name} r{y}")
        if node in result and holds_blocks(node):
            for i, child in enumerate((n for n in node.elements() if n.tag in FLOW), 1):
                result.setdefault(child, f"{result[node]} b{i}")
    return result


class Places:
    def __init__(self, doc: Document):
        self.bounds: list[Bound] = []
        self.before = list(addresses(doc))
        for entry in [*doc.entries("aim-comments"), *doc.entries("aim-ranges")]:
            if entry.get("re") or entry.get("in").startswith("c-"):
                # Pending-only words are outside the accepted projection.
                continue
            whole = bool(entry.get("of"))
            found = resolve_address(
                doc,
                entry.get("of") or entry.get("in"),
                on=entry.attrs.get("on"),
                n=entry.get("n"),
                pos=entry.get("pos"),
                to=entry.get("to"),
                end=entry.attrs.get("end"),
                end_n=entry.get("end-n"),
                end_pos=entry.get("end-pos"),
                whole=whole,
            )
            if not isinstance(found, Place):
                raise ValueError(f"{entry.get('id')}: {found.detail}; repair its place first")
            first, last = found.node, found.last or found.node
            self.bounds.append(
                Bound(
                    entry,
                    End(first, found.start or 0),
                    End(last, found.stop if found.stop is not None else len(text_of(last))),
                    whole,
                    entry.get("on"),
                )
            )

    def words(self, node: Node, edits: list[tuple[int, int, int]]) -> None:
        for bound in self.bounds:
            if bound.whole:
                continue
            point = bound.first.node is bound.last.node and bound.first.offset == bound.last.offset
            for later, end in enumerate((bound.first, bound.last)):
                if end.node is not node:
                    continue
                delta, original = 0, end.offset
                for start, stop, length in edits:
                    if original < start:
                        break
                    if original >= stop:
                        delta += length - (stop - start)
                    else:
                        end.offset = start + delta + (length if later and not point else 0)
                        break
                else:
                    end.offset = original + delta
                    continue
                if original < start:
                    end.offset = original + delta

    def split(self, first: Node, second: Node, cut: int) -> None:
        for bound in self.bounds:
            for later, end in enumerate((bound.first, bound.last)):
                if end.node is first and (end.offset > cut or end.offset == cut and not later):
                    end.node, end.offset = second, end.offset - cut

    def join(self, first: Node, second: Node, length: int) -> None:
        for bound in self.bounds:
            for end in (bound.first, bound.last):
                if end.node is second:
                    end.node, end.offset = first, end.offset + length

    def merge(self, mapped: dict[Node, Node], survivor: Node) -> None:
        for bound in self.bounds:
            for end in (bound.first, bound.last):
                if end.node in mapped:
                    end.node = survivor if bound.whole else mapped[end.node]

    def write(self, doc: Document) -> None:
        names = addresses(doc)
        text_nodes = {
            node
            for node in names
            if node.tag in FLOW and not holds_blocks(node) and node.tag != "table"
        }
        for bound in self.bounds:
            entry = bound.entry
            for end in (bound.first, bound.last):
                if end.node in names:
                    continue
                index = self.before.index(end.node)
                previous = next((n for n in reversed(self.before[:index]) if n in text_nodes), None)
                following = next((n for n in self.before[index + 1 :] if n in text_nodes), None)
                target = previous or following
                if target is None:
                    raise ValueError(
                        f"{entry.get('id')} needs a text block to keep its place; add one first"
                    )
                end.node = target
                end.offset = len(text_of(target)) if previous else 0
                bound.whole = False
            a, b = bound.first, bound.last
            for attr in ("in", "of", "on", "end", "to", "n", "end-n", "pos", "end-pos"):
                entry.attrs.pop(attr, None)
            entry.attrs["of" if bound.whole else "in"] = names[a.node]
            if b.node is not a.node:
                entry.attrs["to"] = names[b.node]
            if bound.whole:
                if " " in names[a.node]:
                    entry.attrs["on"] = first_words(text_of(a.node))
                if b.node is not a.node and " " in names[b.node]:
                    entry.attrs["end"] = first_words(text_of(b.node))
                continue
            if a.node is b.node and a.offset == b.offset:
                entry.attrs["pos"] = str(a.offset)
                if " " in names[a.node]:
                    entry.attrs["on"] = first_words(text_of(a.node))
                if bound.words:
                    entry.attrs["was"] = bound.words
                continue
            if a.node is b.node and b.offset - a.offset <= 80:
                self.quote(entry, a.node, a.offset, b.offset, False)
            else:
                self.quote(entry, a.node, a.offset, min(a.offset + 80, len(text_of(a.node))), False)
                self.quote(entry, b.node, max(0, b.offset - 80), b.offset, True)

    @staticmethod
    def quote(entry: Node, node: Node, start: int, stop: int, later: bool) -> None:
        text = text_of(node)
        quote = text[start:stop]
        key, nth = ("end", "end-n") if later else ("on", "n")
        if not quote:
            entry.attrs["end-pos" if later else "pos"] = str(start)
            return
        entry.attrs[key] = quote
        matches, at = [], -1
        while (at := text.find(quote, at + 1)) >= 0:
            matches.append(at)
        if len(matches) > 1:
            entry.attrs[nth] = str(matches.index(start) + 1)
