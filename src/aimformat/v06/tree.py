"""Typed element tree and canonical HTML serialization for 0.6."""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable, Iterator, Sequence
from functools import cached_property, lru_cache
from html.parser import HTMLParser
from typing import TYPE_CHECKING

from .registry import (
    FITS,
    FLOW,
    INVISIBLE,
    LISTS,
    MOST,
    NOT_ALLOWED,
    REG,
    SVG_ATTRS,
    SVG_NAMES,
    VOID,
)

if TYPE_CHECKING:
    from .styles import Styles

SURROGATE = re.compile(r"[\ud800-\udfff]")


class Node:
    """An element: tag, attributes in file order, children (Node or str)."""

    def __init__(self, tag: str, attrs: dict[str, str | None], line: int = 0):
        self.tag, self.attrs, self.line = tag, attrs, line
        self.kids: list[Node | str] = []
        self.raw = ""  # content that is not parsed (scripts, HTML blocks)
        self.up: Node | None = None

    def get(self, name: str) -> str:
        return self.attrs.get(name) or ""

    def elements(self) -> list[Node]:
        return [k for k in self.kids if isinstance(k, Node)]

    def walk(self) -> Iterator[Node]:
        pending: list[Node | str] = [self]
        while pending:
            node = pending.pop()
            if isinstance(node, Node):
                yield node
                pending.extend(reversed(node.kids))

    @property
    def classes(self) -> list[str]:
        return self.get("class").split()

    @property
    def style(self) -> list[tuple[str, str]]:
        if not (value := self.get("style")):
            return []
        from .styles import split_declarations

        return split_declarations(value)

    @property
    def look(self) -> dict[str, str]:
        if not (value := self.get("style")):
            return {}
        from .styles import sound

        return dict(sound(value))

    def number(self, name: str, other: int = 1) -> int:
        """An attribute that counts, when it fits its pattern."""
        value = self.get(name)
        return int(value) if FITS[name].fullmatch(value) else other


class Broken(ValueError):
    """The file cannot be read as a tree."""

    code = "S000"


# What damaged data can raise while it is read.
UNREADABLE = (
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
    RuntimeError,
    MemoryError,
    EOFError,
    zlib.error,
)


class TooMuch(Broken):
    """A limit of the spec is exceeded."""

    code = "X010"


class BadEncoding(Broken):
    """Input is outside the character repertoire of the format."""

    code = "S050"


class _Builder(HTMLParser):
    """Strict: every element is closed, in order. The canonical form never
    relies on what an HTML parser would repair."""

    CDATA_CONTENT_ELEMENTS = ("script", "style", "aim-html")  # type: ignore[misc]

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#file", {}, 1)
        self.open = [self.root]
        self.notes: list[tuple[str, int, str]] = []
        self.element_count = 0
        self.characters: dict[Node, int] = {}

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]], closed: bool = False
    ) -> None:
        line = self.getpos()[0]
        self.element_count += 1
        if self.element_count > MOST["elements in a file"]:
            raise TooMuch("elements in a file: reduce the document element count")
        if len(self.open) > MOST["elements inside each other"]:
            raise TooMuch(f"line {line}: <{tag}> is nested too deep")
        foreign = any(n.tag in ("svg", "math") for n in self.open) or tag == "svg"
        names = [SVG_ATTRS.get(k, k) if foreign else k for k, _ in attrs]
        if len(set(names)) != len(names):
            self.notes.append(("V003", line, f"attribute twice on <{tag}>"))
        node = Node(
            SVG_NAMES.get(tag, tag) if foreign else tag,
            dict(zip(names, (v for _, v in attrs), strict=True)),
            line,
        )
        node.up = self.open[-1]
        self.open[-1].kids.append(node)
        if closed and not foreign:
            self.notes.append(("C002", line, f"<{tag}/>"))
        if not closed and tag not in VOID:
            self.open.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs, closed=True)

    def handle_endtag(self, tag: str) -> None:
        want = self.open[-1].tag.lower()
        if want != tag:
            raise Broken(f"line {self.getpos()[0]}: </{tag}> closes <{want}>")
        self.open.pop()

    def handle_data(self, data: str) -> None:
        for block in self.open:
            if block.tag in ("p", "h1", "h2", "h3", "h4", "h5", "h6", "td", "aside"):
                size = self.characters.get(block, 0) + len(data)
                if size > MOST["characters in a block"]:
                    raise TooMuch("characters in a block: split this block")
                self.characters[block] = size
        self.open[-1].kids.append(data)

    def handle_comment(self, data: str) -> None:
        self.notes.append(("S007", self.getpos()[0], data[:40]))


def parse(text: str) -> tuple[Node, list[tuple[str, int, str]]]:
    if len(text) > MOST["file"] or (
        not text.isascii() and len(text.encode("utf-8", errors="surrogatepass")) > MOST["file"]
    ):
        raise TooMuch("file too large")
    builder = _Builder()
    try:
        builder.feed(text)
        builder.close()
    except Broken:
        raise
    except MemoryError as exc:
        raise TooMuch("memory: reduce the document size") from exc
    except (AssertionError, ValueError) as exc:
        raise Broken(str(exc)) from exc
    if len(builder.open) > 1:
        raise Broken(f"<{builder.open[-1].tag}> is not closed")
    for node in builder.root.walk():
        if node.tag in builder.CDATA_CONTENT_ELEMENTS:
            node.raw = "".join(k for k in node.kids if isinstance(k, str))
            node.kids = []
    return builder.root, builder.notes


# ----------------------------------------------------------- canonical form
def escape_text(text: str) -> str:
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = text.replace("\u00a0", "&nbsp;").replace("\u00ad", "&shy;")
    return INVISIBLE.sub(lambda m: f"&#x{ord(m[0]):x};", text)


def attribute(name: str, value: str | None) -> str:
    if value is None or (name in ("done", "data-empty") and not value):
        return name
    text = value.replace("&", "&amp;").replace("<", "&lt;")
    text = text.replace("\u00a0", "&nbsp;").replace("\u00ad", "&shy;")
    text = text.replace("\n", "&#10;").replace("\t", "&#9;")
    text = INVISIBLE.sub(lambda m: f"&#x{ord(m[0]):x};", text)
    if '"' in text and "'" not in text:
        return f"{name}='{text}'"
    return f'{name}="{text.replace(chr(34), "&quot;")}"'


def attribute_order(node: Node) -> tuple[str, ...]:
    names = tuple(node.attrs)
    if len(node.tag) <= 32 and len(names) <= 24 and all(len(name) <= 32 for name in names):
        return _cached_order(node.tag, names)
    return _attribute_order(node.tag, names)


@lru_cache(maxsize=512)
def _cached_order(tag: str, names: tuple[str, ...]) -> tuple[str, ...]:
    return _attribute_order(tag, names)


def _attribute_order(tag: str, names: tuple[str, ...]) -> tuple[str, ...]:
    orders = REG["attribute_order"]
    if tag.startswith("aim-") and tag not in ("aim-html", "aim-keep"):
        fixed = orders["aim"]
    elif tag in ("svg", "use", "symbol", "image") or tag in SVG_NAMES.values():
        fixed = ["id", *orders["svg"]]
    else:
        fixed = orders.get(tag, orders["first"])
    known = [n for n in fixed if n in names]
    controls = [n for n in REG["control_attributes"] if n in names and n not in known]
    return (*known, *sorted(n for n in names if n not in known + controls), *controls)


def open_tag(node: Node, end: str = ">") -> str:
    if not node.attrs:
        return f"<{node.tag}{end}"
    if len(node.attrs) == 1:
        name, value = next(iter(node.attrs.items()))
        return f"<{node.tag} {attribute(name, value)}{end}"
    values = " ".join(attribute(name, node.attrs[name]) for name in attribute_order(node))
    return f"<{node.tag} {values}{end}"


def inline(kids: Sequence[Node | str], foreign: bool = False) -> str:
    out = []
    for kid in kids:
        if isinstance(kid, str):
            out.append(escape_text(kid))
        elif kid.tag in ("aim-html", "style", "script"):
            out.append(open_tag(kid) + kid.raw + f"</{kid.tag}>")
        elif kid.tag in VOID:
            out.append(open_tag(kid))
        elif (foreign or kid.tag == "svg") and not kid.kids:
            out.append(open_tag(kid, "/>"))
        else:
            inner = inline(kid.kids, foreign or kid.tag in ("svg", "math"))
            out.append(f"{open_tag(kid)}{inner}</{kid.tag}>")
    return "".join(out)


def holds_blocks(node: Node) -> bool:
    return any(k.tag in FLOW for k in node.elements())


def block_lines(node: Node) -> list[str]:
    """The lines of a direct member of a flow that is not in a cell."""
    if node.tag == "table":
        lines, first = [], open_tag(node)
        for kid in node.elements():
            if kid.tag == "colgroup":
                first += inline([kid])
        lines.append(first)
        for kid in node.elements():
            if kid.tag == "thead":
                rows = [inline([r]) for r in kid.elements()]
                if rows:
                    rows[0] = "<thead>" + rows[0]
                    rows[-1] += "</thead>"
                lines += rows
            elif kid.tag == "tr":
                lines.append(inline([kid]))
        return [*lines, "</table>"]
    if node.tag in ("aside", "nav", "figure", "header", "footer", "aim-keep") and holds_blocks(
        node
    ):
        inner = [line for kid in node.elements() for line in block_lines(kid)]
        return [open_tag(node), *inner, f"</{node.tag}>"]
    return inline([node]).split("\n") if node.tag == "aim-html" else [inline([node])]


def flow_lines(node: Node) -> list[str]:
    return [line for kid in node.elements() for line in block_lines(kid)]


def _raw_lines(raw: str) -> list[str]:
    text = raw.strip("\n")
    return text.split("\n") if text else []


def body_part(node: Node) -> list[str]:
    """The lines of one part of the body. What only programs read, the event
    lists aside, is one line, however long."""
    end = f"</{node.tag}>"
    if node.tag in ("main", "section"):
        return [open_tag(node), *flow_lines(node), end]
    if node.tag in LISTS or node.tag == "datalist":
        return [open_tag(node), *(inline([k]) for k in node.elements()), end]
    if node.tag == "aim-assets":
        return [inline([node])]
    if node.get("type").endswith("+jsonl"):
        return [open_tag(node), *_raw_lines(node.raw), end]
    return [open_tag(node) + node.raw.strip("\n") + end]


def serialize(root: Node, style_text: Callable[[str], str] = str) -> str:
    page = root.elements()[0]
    head, body = page.elements()
    out = ["<!doctype html>", open_tag(page), "<head>"]
    for node in head.elements():
        if node.tag == "style":
            rules = _raw_lines(style_text(node.raw))
            out += [open_tag(node), *rules, "</style>"]
        else:
            out.append(inline([node]))
    out += ["</head>", "<body>"]
    for node in body.elements():
        out += body_part(node)
    return "\n".join([*out, "</body>", "</html>", ""])


def head_rank(node: Node) -> tuple[int, str]:
    """Place of an element in the head (Appendix A.1)."""
    if node.tag != "meta":
        return ({"title": 1, "style": 99}.get(node.tag, 98), "")
    name = node.get("name")
    if "charset" in node.attrs:
        return 0, ""
    if "http-equiv" in node.attrs:
        return 3, ""
    known = ["", "", "aim-note", "", "author", "subject", "keywords", "description"]
    return (known.index(name) if name and name in known else 50, name)


class Document:
    def __init__(self, text: str):
        self.text = text
        self.root, self.notes = parse(text)
        page = self.root.elements()
        if [n.tag for n in page] != ["html"]:
            raise Broken("one html element is expected")
        self.html = page[0]
        parts = self.html.elements()
        if [n.tag for n in parts] != ["head", "body"]:
            raise Broken("html holds a head and a body")
        self.head, self.body = parts

    @cached_property
    def ids(self) -> dict[str, Node]:
        ids: dict[str, Node] = {}
        for node in self.html.walk():
            if "id" in node.attrs:
                ids.setdefault(node.get("id"), node)
        return ids

    def table(self, name: str) -> Node | None:
        from .address import table_named

        return table_named(self, name)

    def at(self, address: str) -> Node | None:
        from .address import find_node

        return find_node(self, address)

    def first(self, address: str) -> str:
        from .address import first_at

        return first_at(self, address)

    @cached_property
    def style_node(self) -> Node | None:
        return next((node for node in self.head.elements() if node.get("id") == "styles"), None)

    @cached_property
    def styles(self) -> Styles:
        from .styles import Styles

        return Styles(self.style_node.raw if self.style_node else "")

    def part(self, tag: str, key: str = "") -> Node | None:
        for n in self.body.elements():
            if n.tag == tag and (not key or key in (n.get("id"), n.get("type"))):
                return n
        return None

    @property
    def main(self) -> Node:
        return self.part("main") or Node("main", {})

    def entries(self, tag: str) -> list[Node]:
        part = self.part(tag)
        return part.elements() if part else []

    def script(self, name: str) -> str:
        part = self.part("script", f"application/{name}")
        return part.raw.strip("\n") if part else ""

    # ------------------------------------------------------------- hashes
    def units(self) -> list[tuple[str, str, str]]:
        """What the history can name: (part, target, lines), in file order."""
        about = [k for k in self.head.elements() if k.tag == "title" or 3 < head_rank(k)[0] < 90]
        out = [
            ("", "aim:html", open_tag(self.html)),
            ("", "aim:head", "\n".join(inline([k]) for k in about)),
            ("", "aim:styles", self.styles.text()[:-1]),
        ]
        for node in self.body.elements():
            if node.tag == "main" or node.get("id") == "page-parts":
                out += [
                    (node.get("id") or "main", k.get("id"), "\n".join(block_lines(k)))
                    for k in node.elements()
                ]
            elif node.tag in ("aim-comments", "aim-ranges"):
                out += [(node.tag, k.get("id"), inline([k])) for k in node.elements()]
            elif node.tag == "datalist":
                out.append(("datalist", node.get("id"), "\n".join(body_part(node))))
        source = self.part("script", "application/aim-source")
        if source:
            out.append(("", "aim:source", source.get("data-hash")))
        return out

    @property
    def pictures(self) -> dict[str, str]:
        """The hashed line of every picture, by id."""
        from .history import picture_hash

        part, out = self.part("aim-assets"), {}
        for n in part.walk() if part else ():
            if n.tag == "symbol":
                out[n.get("id")] = f"{n.get('id')} sha256:{picture_hash(n)} {n.get('viewBox')}"
        return out

    def changes_hash(self, until: str = "~") -> str:
        """Hash of the pending changes made up to a time, and of their authors."""
        from .history import sha

        changes = [n for n in self.entries("aim-changes") if n.get("at") <= until]
        authors = {n.get("by") for n in changes}
        people = [n for n in self.entries("aim-people") if n.get("id") in authors]
        return "sha256:" + sha("".join(inline([n]) + "\n" for n in [*people, *changes]))


def copy_document(document: Document) -> Document:
    """Copy an already parsed tree without parsing its text a second time."""
    result = Document.__new__(Document)
    result.text = document.text
    result.notes = document.notes.copy()
    result.root = clone(document.root)
    result.html = result.root.elements()[0]
    result.head, result.body = result.html.elements()
    return result


def loads(data: str | bytes, *, validate: bool = True) -> Document:
    """Read a complete 0.6 file, refusing errors and keeping warnings.

    Pass validate=False to inspect an inert tree before calling the checker.
    Encoding, nesting and raw block limits apply in both modes.
    """
    if isinstance(data, bytes):
        if len(data) > MOST["file"]:
            raise TooMuch("file too large")
        try:
            data = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BadEncoding("file is not UTF-8") from exc
    if data.startswith("\ufeff") or NOT_ALLOWED.search(data) or SURROGATE.search(data):
        raise BadEncoding("file contains a prohibited character")
    document = Document(data)
    for node in document.html.walk():
        if node.tag == "table":
            depth = sum(parent.tag == "table" for parent in ancestors(node))
            if depth >= MOST["tables inside each other"]:
                raise TooMuch(f"line {node.line}: a table is nested too deep")
        elif node.tag == "aim-html" and len(node.raw.encode()) > MOST["HTML block"]:
            raise TooMuch(f"line {node.line}: HTML block is too large")
        elif node.tag == "script" and node.get("type") == "application/aim-history+jsonl":
            if any(len(line.encode()) > MOST["history line"] for line in node.raw.split("\n")):
                raise TooMuch(f"line {node.line}: history line is too large")
    if document.notes:
        _refuse(*document.notes[0])
    if validate:
        from .lint import Check

        errors = Check(data, document=document).errors()
        if errors:
            # Report a security refusal before incidental canonical differences.
            _refuse(*next((finding for finding in errors if finding[0].startswith("X")), errors[0]))
    return document


def _refuse(code: str, line: int, detail: str) -> None:
    error = Broken(f"line {line}: {detail}")
    error.code = code
    raise error


def dumps(document: Document) -> bytes:
    """Write the tree as UTF-8 in canonical line and attribute order."""
    return serialize(document.root).encode("utf-8")


def ancestors(node: Node) -> Iterator[Node]:
    parent = node.up
    while parent is not None:
        yield parent
        parent = parent.up


def clone(root: Node) -> Node:
    """Copy the tree with new parent links, without following links recursively."""
    result = Node(root.tag, root.attrs.copy(), root.line)
    pending = [(root, result)]
    while pending:
        source, target = pending.pop()
        target.raw = source.raw
        for child in source.kids:
            if isinstance(child, Node):
                made = Node(child.tag, child.attrs.copy(), child.line)
                made.up = target
                target.kids.append(made)
                pending.append((child, made))
            else:
                target.kids.append(child)
    return result
