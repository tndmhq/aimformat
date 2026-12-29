"""Text stories of the 0.6 document and its pending change markup."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal, TypedDict

from .address import AddressError, Place, locate_text, resolve_address
from .content import (
    grid,
    list_numbers,
    render_number,
    rows_of,
    shown_number,
    shown_reference,
    text_of,
    wrap,
)
from .registry import HEADINGS, MARK, PARAGRAPHS
from .styles import list_use
from .tree import UNREADABLE, Broken, Document, Node, ancestors, holds_blocks, loads

StoryKind = Literal["body", "note", "header", "footer", "textbox", "comment"]


class Story(TypedDict):
    kind: StoryKind
    text: str
    markup: str
    mark: str


PARTS: dict[str, StoryKind] = {
    "aside": "note",
    "header": "header",
    "footer": "footer",
    "figure": "textbox",
    "aim-comment": "comment",
}
FIELD_ITEM = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')
NOTE = {"fn": "decimal", "en": "lower-roman"}
CONTAINERS = {
    "main",
    "table",
    "thead",
    "nav",
    "aim-keep",
    "aside",
    "figure",
    "header",
    "footer",
    "aim-comment",
    "aim-change",
}


def text_stories(document: Document | str | bytes) -> list[Story]:
    """Return document-order text and the view that shows all pending words."""
    try:
        doc = document if isinstance(document, Document) else loads(document)
        return _Stories(doc).read()
    except Broken:
        raise
    except UNREADABLE as exc:
        raise Broken("cannot read the document's text") from exc


@dataclass(frozen=True)
class _Edit:
    change: Node
    parts: tuple[Node | str, ...]


class _Stories:
    def __init__(self, doc: Document):
        self.doc = doc
        self.main = doc.main
        self.parts: list[tuple[Node, StoryKind, bool]] = [
            (n, PARTS[n.tag], False) for n in self.main.walk() if _separate(n)
        ]
        for carrier in doc.entries("section"):
            for node in carrier.walk():
                if node.tag in ("header", "footer") or _separate(node):
                    self.parts.append((node, PARTS[node.tag], False))
        self.parts += [
            (node, PARTS[node.tag], True)
            for change in doc.entries("aim-changes")
            for node in change.walk()
            if _separate(node)
        ]
        self.parts += [
            (n, "comment", False) for n in doc.entries("aim-comments") if n.tag == "aim-comment"
        ]
        self.notes = self.note_marks()
        self.numbers = list_numbers(doc, self.main)
        for part, _, _ in self.parts:
            self.numbers.update(list_numbers(doc, part))
        self.edits: dict[Node, list[_Edit]] = defaultdict(list)
        self.additions: dict[Node, list[Node]] = defaultdict(list)
        self.prepended: dict[Node, list[Node]] = defaultdict(list)
        self.moved: dict[Node, list[Node]] = defaultdict(list)
        for change in doc.entries("aim-changes"):
            kind = change.get("kind")
            if kind == "":
                block = doc.at(change.get("in"))
                if block is not None:
                    kids = tuple(k for k in change.kids if isinstance(k, str) or k.tag != "aside")
                    self.edits[block].append(_Edit(change, kids))
            if kind == "add":
                self.add(change)
            elif kind == "move" and (anchor := self.anchor(change.get("after"))) is not None:
                moved = resolve_address(doc, change.get("of"), to=change.get("to"), whole=True)
                if isinstance(moved, Place):
                    self.moved[anchor].extend(moved.members)
        self.fields = self.compute_fields()

    def anchor(self, address: str) -> Node | None:
        target = self.doc.at(address)
        if target is not None and target.tag == "aim-change":
            return next(reversed(target.elements()), None)
        return target

    def add(self, change: Node) -> None:
        container = self.doc.at(change.get("in")) or self.main
        after = change.get("after")
        children = change.elements()
        if container.tag in ("table", "tr") and len(children) == 1 and children[0].tag == "table":
            payload = rows_of(children[0])
            if container.tag == "tr":
                if payload:
                    self.insert(
                        container, self.anchor(f"{change.get('in')} {after}"), payload[0].elements()
                    )
            elif after.startswith("c"):
                places = grid(container)[0]
                if not after[1:].isascii() or not after[1:].isdigit() or len(after) > 6:
                    return
                column = int(after[1:])
                by_row: dict[int, Node] = {}
                for (grid_row, col), cell in places.items():
                    if col <= column:
                        by_row[grid_row] = cell
                for index, (row, added) in enumerate(
                    zip(rows_of(container), payload, strict=False), 1
                ):
                    self.insert(row, by_row.get(index), added.elements())
            else:
                anchor = self.anchor(f"{change.get('in')} {after}")
                self.insert(container, anchor, payload)
            return
        self.insert(container, self.anchor(after), children)

    def insert(self, container: Node, anchor: Node | None, children: list[Node]) -> None:
        if anchor is None:
            self.prepended[container].extend(children)
        else:
            self.additions[anchor].extend(children)

    def read(self) -> list[Story]:
        parts: list[tuple[Node, StoryKind, bool]] = [(self.main, "body", False), *self.parts]
        return [
            {
                "kind": kind,
                "text": "" if pending else self.render(node, False),
                "markup": self.render(node, True),
                "mark": self.notes.get(node.get("id"), "") if kind == "note" else "",
            }
            for node, kind, pending in parts
        ]

    def note_marks(self) -> dict[str, str]:
        marks: dict[str, str] = {}
        counters: dict[str, int] = defaultdict(int)
        for root in (self.main, *self.doc.entries("aim-changes")):
            for node in root.walk():
                kind = next(iter(node.classes), "")
                if node.tag != "a" or kind not in NOTE or not node.get("href").startswith("#"):
                    continue
                target = node.get("href")[1:]
                if target not in marks:
                    mark = text_of(node)
                    if not mark:
                        counters[kind] += 1
                        mark = shown_number(counters[kind], NOTE[kind])
                    marks[target] = mark
        return marks

    def compute_fields(self) -> dict[Node, str]:
        title = next((text_of(n) for n in self.doc.head.elements() if n.tag == "title"), "")
        properties = {
            n.get("name"): n.get("content") for n in self.doc.head.elements() if n.tag == "meta"
        }
        properties["title"] = title
        body = list(_story_walk(self.main))
        paragraphs = [node for node in body if node.tag in PARAGRAPHS]
        base = "\n".join(
            text_of(node).replace(MARK, "")
            for node in body
            if node.tag in PARAGRAPHS or node.tag in ("td", "aim-keep") and not holds_blocks(node)
        )
        word_count = len(base.split())
        char_count = sum(not char.isspace() for char in base)
        values: dict[Node, str] = {}
        current_section = 1
        headings = [0] * 7
        sequences: dict[str, int] = defaultdict(int)
        resets: dict[str, int] = {}
        sequence_heads: dict[str, tuple[int, ...]] = {}
        scopes = [(self.main, False), *((node, True) for node, _, _ in self.parts)]
        for root, side in scopes:
            for node in _story_walk(root):
                if node.tag == "hr":
                    current_section += 1
                if node.tag in HEADINGS:
                    headings[int(node.tag[1])] += 1
                code = node.get("data-field")
                if node.tag != "span" or not code or node.get("data-lock") == "field":
                    continue
                tokens = [m[1] if m[1] is not None else m[2] for m in FIELD_ITEM.finditer(code)]
                if not tokens:
                    continue
                name, *args = tokens
                if name.lower() in properties and name in (
                    "TITLE",
                    "AUTHOR",
                    "SUBJECT",
                    "KEYWORDS",
                ):
                    values[node] = _format_field(properties[name.lower()], args)
                elif name in ("AUTHOR", "SUBJECT", "KEYWORDS"):
                    values[node] = ""
                elif name == "DOCPROPERTY" and args:
                    key = "property:" + args[0]
                    if key in properties:
                        values[node] = _format_field(properties[key], args)
                elif name in ("XE", "TA", "TC"):
                    values[node] = ""
                elif name == "SECTION" and not side:
                    values[node] = _format_field(str(current_section), args)
                elif name in ("NUMWORDS", "NUMCHARS"):
                    count = word_count if name == "NUMWORDS" else char_count
                    values[node] = _format_field(str(count), args)
                elif name == "SEQ" and args and not side:
                    key = args[0].casefold()
                    reset = _switch(args, r"\s")
                    if reset in tuple("123456"):
                        resets[key] = int(reset)
                    if key in resets:
                        state = tuple(headings[1 : resets[key] + 1])
                        if sequence_heads.get(key) != state:
                            sequence_heads[key] = state
                            sequences[key] = 0
                    if not side:
                        explicit = _switch(args, r"\r")
                        if re.fullmatch(r"[0-9]{1,9}", explicit):
                            sequences[key] = int(explicit)
                        elif r"\c" not in args:
                            sequences[key] += 1
                    values[node] = (
                        ""
                        if r"\h" in args and r"\*" not in args
                        else _format_field(str(sequences[key]), args)
                    )
                elif name == "STYLEREF" and args:
                    source = self.style_reference(node, paragraphs, args, side)
                    if source is not None:
                        values[node] = source
        return values

    def style_reference(
        self, node: Node, paragraphs: list[Node], args: list[str], side: bool
    ) -> str | None:
        matching = [p for p in paragraphs if args[0] == p.tag or args[0] in p.classes]
        if not matching:
            return None
        if side:
            target = matching[-1] if r"\l" in args else matching[0]
        else:
            target = next((p for p in reversed(matching) if p.line <= node.line), matching[0])
        if not {r"\n", r"\r", r"\w"} & set(args):
            return text_of(target)
        here = next((self.numbers[id(p)] for p in ancestors(node) if id(p) in self.numbers), [])
        show = "number-here" if r"\n" in args else "number-full" if r"\w" in args else ""
        return shown_reference(show, target, self.numbers.get(id(target)), here)

    def items(self, node: Node, markup: bool) -> Iterator[tuple[Node, bool]]:
        if markup:
            for child in self.prepended[node]:
                yield from self.arrivals(child)
        for child in node.elements():
            yield child, markup
            if markup:
                for added in self.additions[child]:
                    yield from self.arrivals(added)
                yield from ((moved, False) for moved in self.moved[child])

    def arrivals(self, root: Node) -> Iterator[tuple[Node, bool]]:
        pending = [root]
        seen: set[Node] = set()
        while pending:
            item = pending.pop()
            if item in seen:
                continue
            seen.add(item)
            yield item, True
            pending.extend(reversed(self.additions[item]))

    def render(self, node: Node, markup: bool) -> str:
        flow = node.tag in CONTAINERS or node.tag == "td"
        if node.tag == "tr" or (
            flow and (holds_blocks(node) or node.tag in ("main", "table", "thead"))
        ):
            separator = "\t" if node.tag == "tr" else "\n"
            return separator.join(
                self.render(child, show)
                for child, show in self.items(node, markup)
                if not _separate(child) and child.tag not in ("colgroup", "hr")
            )
        if node.tag == "aim-html":
            return ""
        parts = tuple(node.kids)
        text = (
            self.marked_text(node, parts) if markup and self.edits.get(node) else self.inline(parts)
        )
        number = self.numbers.get(id(node))
        if number:
            level = self.doc.styles.level(list_use(self.doc.styles, node)) or {}
            follow = {"space": " ", "none": ""}.get(level.get("--follow", ""), "\t")
            text = render_number(number[-1][1]) + follow + text
        return text

    def inline(self, parts: tuple[Node | str, ...]) -> str:
        return "".join(k if isinstance(k, str) else self.inline_node(k) for k in parts)

    def inline_node(self, node: Node) -> str:
        if node in self.fields:
            return self.fields[node]
        if node.tag == "br":
            return "\n"
        if _separate(node) or node.tag in ("svg", "math", "aim-html"):
            return ""
        if node.tag == "a":
            key = node.get("href")[1:]
            if next(iter(node.classes), "") in NOTE:
                return self.notes.get(key, "") if key in self.notes else text_of(node)
            if node.classes[:1] == ["ref"] and (target := self.doc.ids.get(key)) is not None:
                shown = node.get("data-show").split()
                show = shown[0] if shown else ""
                where = "above" if target.line <= node.line else "below"
                if show == "above":
                    return where
                if show == "mark" or (not show and target.tag == "aside"):
                    mark = self.notes.get(key, text_of(node))
                    return f"{mark} {where}" if "above" in shown else mark
                here = next(
                    (self.numbers[id(p)] for p in ancestors(node) if id(p) in self.numbers), []
                )
                value = shown_reference(show, target, self.numbers.get(id(target)), here)
                if value is not None:
                    return f"{value} {where}" if "above" in shown else value
        return self.inline(tuple(node.kids))

    def marked_text(self, node: Node, parts: tuple[Node | str, ...]) -> str:
        source = text_of(node)
        positions = list(range(len(source)))
        all_text = list(source)
        self._before = {}
        variants: dict[str, list[int]] = {"": positions}
        available = {edit.change.get("id"): edit for edit in self.edits[node]}
        while available:
            progress = False
            for key, edit in list(available.items()):
                base = edit.change.get("base")
                if base in available:
                    continue
                variants[key] = self.apply_words(edit, variants.get(base, positions), all_text)
                del available[key]
                progress = True
            if not progress:
                break
        replacements: dict[int, str] = {}
        at = 0
        for part in parts:
            if isinstance(part, str):
                at += len(part)
                continue
            wrapper = Node("span", {})
            wrapper.kids = [part]
            raw, visible = text_of(wrapper), self.inline_node(part)
            if visible != raw:
                if raw:
                    replacements[at] = visible
                    replacements.update(dict.fromkeys(range(at + 1, at + len(raw)), ""))
                elif visible:
                    replacements[at] = visible + replacements.get(at, source[at : at + 1])
            at += len(raw)
        return "".join(replacements.get(i, all_text[i]) for i in self.mark_order(all_text))

    def apply_words(self, edit: _Edit, base: list[int], all_text: list[str]) -> list[int]:
        # Indices are stable across branching proposals, so deletion can remove a
        # character from the accepted view while leaving it in the markup view.
        def piece(part: Node | str) -> str:
            if isinstance(part, str):
                return part
            return text_of(wrap(part))

        quote = "".join(piece(k) for k in edit.parts if isinstance(k, str) or k.tag != "ins")
        text = "".join(all_text[i] for i in base)
        found = locate_text(text, quote, edit.change.get("n"), edit.change.get("pos"))
        if isinstance(found, AddressError):
            return base
        start, stop = found
        cursor = start
        out = base[:start]
        for part in edit.parts:
            if isinstance(part, Node) and part.tag == "ins":
                new = self.inline_node(part)
                made = list(range(len(all_text), len(all_text) + len(new)))
                all_text.extend(new)
                anchor = base[cursor] if cursor < len(base) else None
                self._before.setdefault(anchor, []).extend(made)
                out.extend(made)
            else:
                end = cursor + len(piece(part))
                if isinstance(part, str) or part.tag != "del":
                    out.extend(base[cursor:end])
                cursor = end
        out.extend(base[stop:])
        return out

    def mark_order(self, all_text: list[str]) -> list[int]:
        inserted = {i for indices in self._before.values() for i in indices}
        pending: list[tuple[int, bool]] = [
            (i, False) for i in reversed(range(len(all_text))) if i not in inserted
        ]
        pending[:0] = [(i, False) for i in reversed(self._before.get(None, []))]
        out = []
        while pending:
            at, ready = pending.pop()
            if ready:
                out.append(at)
            else:
                pending.append((at, True))
                pending.extend((i, False) for i in reversed(self._before.get(at, [])))
        self._before.clear()
        return out

    _before: dict[int | None, list[int]]


def _story_walk(root: Node) -> Iterator[Node]:
    yield root
    for node in root.elements():
        if not _separate(node):
            yield from _story_walk(node)


def _separate(node: Node) -> bool:
    return node.tag == "aside" or (
        node.tag == "figure" and holds_blocks(node) and "chart" not in node.classes
    )


def _switch(args: list[str], name: str) -> str:
    if name in args:
        at = args.index(name) + 1
        if at < len(args):
            return args[at]
    return ""


def _format_field(value: str, args: list[str]) -> str:
    form = _switch(args, r"\*")
    if value.isascii() and value.isdecimal() and len(value) <= 9:
        kind = {
            "ROMAN": "upper-roman",
            "roman": "lower-roman",
            "ALPHABETIC": "upper-alpha",
            "alphabetic": "lower-alpha",
        }.get(form)
        if kind is not None and 0 < int(value) <= 9999:
            return shown_number(int(value), kind)
    if form.casefold() == "upper":
        return value.upper()
    if form.casefold() == "lower":
        return value.lower()
    if form.casefold() == "caps":
        return value.title()
    if form.casefold() == "firstcap":
        return value[:1].upper() + value[1:]
    return value
