#!/usr/bin/env python3
"""Checks and generated parts for spec 0.6, before the toolkit implements it.

The toolkit in ``src/`` still reads and writes the format of
``docs/spec-0.5.md``. Until it moves, this file is what keeps ``spec.md``,
``src/aimformat/registry-0.6.json`` and ``tests/fixtures/v06/`` in agreement:

    python3 scripts/v06.py tables           rewrite the generated tables of spec.md
    python3 scripts/v06.py check [FILE …]   the rules of the spec over the documents
    python3 scripts/v06.py wrong            every wrong twin reports its rule
    python3 scripts/v06.py fill FILE …      canonical form, aim-engine and hashes

It reads the canonical form and nothing looser: a reader for hand-made edits
is the toolkit's job. The browser rules it generates are an example of a
generator, good enough for the documents here. Standard library only.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import re
import sys
import textwrap
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = json.loads((ROOT / "src/aimformat/registry-0.6.json").read_text("utf-8"))
FIXTURES = ROOT / "tests" / "fixtures" / "v06"
PROPS = REG["properties"]
ORDER = {name: i for i, name in enumerate(PROPS)}
VOID = {"meta", "br", "hr", "col"}
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
PARAGRAPHS = ("p", *HEADINGS)
FLOW = (*PARAGRAPHS, "table", "figure", "aside", "nav", "aim-html", "aim-keep")
MARKS = ("span", "b", "i", "u", "s", "sup", "sub")
INLINE = (*MARKS, "a", "br", "svg", "math")
LISTS = ("aim-people", "aim-changes", "aim-comments", "aim-ranges")
SVG_NAMES = {n.lower(): n for n in REG["security"]["svg_elements"]}
SVG_ATTRS = {n.lower(): n for n in REG["security"]["svg_attributes"]}
ADDRESS = re.compile(r"([a-z][a-z0-9-]*)(?: r(\d+))?(?: c(\d+))?(?: b(\d+))?")
INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufffc]")
MOST_DEEP, MOST_TABLES, MOST_BYTES = 128, 20, 256 * 1024**2
MARK = "\ufffc"  # stands for a picture or a mark without text


def _value_pattern(pattern: str) -> re.Pattern[str]:
    while m := re.search(r"<([a-z]+)>", pattern):
        pattern = pattern.replace(m[0], f"(?:{REG['values'][m[1]]['pattern']})")
    return re.compile(pattern)


VALUES = {name: _value_pattern(p["pattern"]) for name, p in PROPS.items()}
PAGE_MARGIN = _value_pattern(PROPS["margin"]["page"]["pattern"])
NAME = _value_pattern("<name>")
OTHER_SPELLING = {
    "line-height": "--line", "font": "font-family, font-size", "background-color": "background",
    "list-style": "--list", "list-style-type": "--list", "float": "--wrap", "position": "--at",
    "page-break-before": "break-before", "page-break-after": "break-after",
    "page-break-inside": "break-inside", "tab-size": "--tab", "transform": "--turn, --flip",
    "border-color": "border", "border-width": "border", "border-style": "border",
    "orphans": "--widow-control", "widows": "--widow-control", "columns": "--columns",
    "column-count": "--columns", "opacity": "nothing in Word", "font-size-adjust": "--scale",
}  # fmt: skip


AS_MARK = {
    ("font-weight", "bold"): "b",
    ("font-style", "italic"): "i",
    ("text-decoration", "underline"): "u",
    ("text-decoration", "line-through"): "s",
    ("vertical-align", "super"): "sup",
    ("vertical-align", "sub"): "sub",
}


# --------------------------------------------------------------------- tree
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

    def walk(self):
        yield self
        for kid in self.elements():
            yield from kid.walk()

    @property
    def classes(self) -> list[str]:
        return self.get("class").split()

    @property
    def style(self) -> list[tuple[str, str]]:
        return split_declarations(self.get("style"))


class Broken(Exception):
    """The file cannot be read at all (S000)."""


class TooMuch(ValueError):
    """A limit of the spec is exceeded (X010)."""


class _Builder(HTMLParser):
    """Strict: every element is closed, in order. The canonical form never
    relies on what an HTML parser would repair."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#file", {}, 1)
        self.open = [self.root]
        self.notes: list[tuple[str, int, str]] = []

    def handle_starttag(self, tag, attrs, closed=False):
        line = self.getpos()[0]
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

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs, closed=True)

    def handle_endtag(self, tag):
        want = self.open[-1].tag.lower()
        if want != tag:
            raise Broken(f"line {self.getpos()[0]}: </{tag}> closes <{want}>")
        self.open.pop()

    def handle_data(self, data):
        self.open[-1].kids.append(data)

    def handle_comment(self, data):
        if self.open[-1].tag == "head":
            self.open[-1].kids.append(Node("#comment", {"text": data}, self.getpos()[0]))
        else:
            self.notes.append(("S007", self.getpos()[0], "comment outside the head"))


HTML_BLOCK = re.compile(r"(<aim-html[^>]*>)(.*?)(</aim-html>)", re.S)


def parse(text: str) -> tuple[Node, list[tuple[str, int, str]]]:
    blocks: list[str] = []

    def cut(m: re.Match[str]) -> str:
        blocks.append(m[2])
        return m[1] + "\n" * m[2].count("\n") + m[3]

    builder = _Builder()
    builder.feed(HTML_BLOCK.sub(cut, text))
    builder.close()
    if len(builder.open) > 1:
        raise Broken(f"<{builder.open[-1].tag}> is not closed")
    for node in builder.root.walk():
        if node.tag == "aim-html":
            node.raw, node.kids = blocks.pop(0), []
        elif node.tag in ("script", "style"):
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


def attribute_order(node: Node) -> list[str]:
    orders = REG["attribute_order"]
    if node.tag.startswith("aim-") and node.tag not in ("aim-html", "aim-keep"):
        fixed = orders["aim"]
    elif node.tag in ("svg", "use", "symbol", "image") or node.tag in SVG_NAMES.values():
        fixed = ["id", *orders["svg"]]
    else:
        fixed = orders.get(node.tag, orders["first"])
    known = [n for n in fixed if n in node.attrs]
    controls = [n for n in REG["control_attributes"] if n in node.attrs and n not in known]
    return known + sorted(n for n in node.attrs if n not in known + controls) + controls


def open_tag(node: Node, end: str = ">") -> str:
    out = [node.tag]
    for name in attribute_order(node):
        value = node.attrs[name]
        if name == "style":
            value = join_declarations(split_declarations(value or ""))
        out.append(attribute(name, value))
    return "<" + " ".join(out) + end


def inline(kids: list[Node | str], foreign: bool = False) -> str:
    out = []
    for kid in kids:
        if isinstance(kid, str):
            out.append(escape_text(kid))
        elif kid.tag == "aim-html":
            out.append(open_tag(kid) + kid.raw + "</aim-html>")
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


def body_part(node: Node) -> list[str]:
    if node.tag in ("main", "section"):
        return [open_tag(node), *flow_lines(node), f"</{node.tag}>"]
    if node.tag in LISTS or node.tag == "datalist":
        return [open_tag(node), *(inline([k]) for k in node.elements()), f"</{node.tag}>"]
    if node.tag == "aim-assets":
        svg = node.elements()[0]
        rows = [inline([k], True) for k in svg.elements()]
        return [open_tag(node), open_tag(svg), *rows, "</svg>", "</aim-assets>"]
    return [*open_tag(node).split("\n"), *node.raw.strip("\n").split("\n"), f"</{node.tag}>"]


def serialize(root: Node) -> str:
    page = root.elements()[0]
    head, body = page.elements()
    out = ["<!doctype html>", open_tag(page), "<head>"]
    for node in head.elements():
        if node.tag == "#comment":
            out.append(f"<!--{node.get('text')}-->")
        elif node.tag == "style":
            rules = Styles(node.raw).text().rstrip("\n").split("\n")
            out += [open_tag(node), *rules, "</style>"]
        else:
            out.append(inline([node]))
    out += ["</head>", "<body>"]
    for node in body.elements():
        out += body_part(node)
    return "\n".join([*out, "</body>", "</html>", ""])


# ------------------------------------------------------------------- styles
def split_outside(text: str, mark: str) -> list[str]:
    """Split at ``mark`` outside double-quoted strings."""
    return [p.strip() for p in re.findall(rf'(?:"(?:[^"\\]|\\.)*"|[^{mark}"])+', text) if p.strip()]


def split_declarations(text: str) -> list[tuple[str, str]]:
    out = []
    for part in split_outside(text, ";"):
        name, colon, value = part.partition(":")
        out.append((name.strip(), value.strip() if colon else "\0"))
    return out


def join_declarations(items: list[tuple[str, str]]) -> str:
    ordered = sorted(items, key=lambda d: ORDER.get(d[0], len(ORDER)))
    return ";".join(f"{n}:{v}" for n, v in ordered)


class Rule:
    def __init__(self, head: str, body: str, line: int):
        self.head, self.line = head, line
        self.inner: list[Rule] = []
        self.decls: list[tuple[str, str]] = []
        if head.startswith(("@list ", "@table ")):
            self.kind, self.name = head[1:].split(" ", 1)
            self.selectors: list[str] = []
            for m in re.finditer(r'([^{}"]+)\{((?:"(?:[^"\\]|\\.)*"|[^{}"])*)\}', body):
                self.inner.append(Rule(m[1].strip(), m[2], line))
        else:
            self.kind = "page" if head.startswith("@page") else "rule"
            self.name = head[5:].strip() if self.kind == "page" else ""
            self.selectors = [] if head.startswith("@") else split_outside(head, ",")
            self.decls = split_declarations(body)

    def get(self, name: str) -> str:
        return dict(self.decls).get(name, "")

    def text(self) -> str:
        if self.inner:
            return "\n".join([f"{self.head}{{", *(r.text() for r in self.inner), "}"])
        head = ",".join(self.selectors) or self.head
        return f"{head}{{{join_declarations(self.decls)}}}"


class Styles:
    """The style block, read rule by rule."""

    RULE = re.compile(
        r'\s*([^{}"]+)\{((?:"(?:[^"\\]|\\.)*"|[^{}"]|\{(?:"(?:[^"\\]|\\.)*"|[^{}"])*\})*)\}\s*'
    )

    def __init__(self, text: str):
        self.rules: list[Rule] = []
        self.rest = ""
        at = 0
        while at < len(text):
            m = self.RULE.match(text, at)
            if not m:
                self.rest = text[at:].strip()
                break
            lead = len(m[0]) - len(m[0].lstrip())
            self.rules.append(Rule(m[1].strip(), m[2], text.count("\n", 0, at + lead)))
            at = m.end()

    def text(self) -> str:
        return "".join(r.text() + "\n" for r in self.rules) + self.rest

    def of(self, selector: str) -> dict[str, str]:
        """What the rules with this selector say together."""
        out: dict[str, str] = {}
        for r in self.rules:
            if selector in r.selectors:
                for name, value in r.decls:
                    put(out, name, value)
        return out

    def named(self, kind: str) -> dict[str, Rule]:
        return {r.name: r for r in self.rules if r.kind == kind}

    def sort_of(self, selector: str) -> str:
        """p, pstyle, tstyle or look."""
        if not selector.startswith("."):
            return "p"
        own = self.of(selector)
        return "look" if "--look" in own else "tstyle" if "--on" in own else "pstyle"

    def element(self, style: str) -> str:
        """The element a paragraph style is written on."""
        level = self.of("." + style).get("--outline", "")
        return f"h{level}" if level in tuple("123456") else "p"

    def level(self, use: str) -> dict[str, str] | None:
        """``legal/b 2``: the declarations of that level, or None."""
        m = re.fullmatch(r"([^ /]+)(/[^ ]+)? (\d)", use)
        lists = self.named("list")
        if not m or m[1] not in lists:
            return None
        found = [r for r in lists[m[1]].inner if r.head == m[3]]
        if not found:
            return None
        out = dict(found[0].decls)
        for r in lists[m[1] + m[2]].inner if m[2] and m[1] + m[2] in lists else []:
            if r.head == m[3]:
                out.update(r.decls)
        return out


SIDES = ("top", "right", "bottom", "left")


def four(value: str) -> list[str]:
    v = value.split(" ")
    return [
        v[0],
        v[1 % len(v)],
        v[2 % len(v)] if len(v) > 2 else v[0],
        v[3] if len(v) > 3 else v[1 % len(v)],
    ]


def put(out: dict[str, str], name: str, value: str) -> None:
    """A later declaration over earlier ones; shorthands reset their parts."""
    if name in ("border", "padding", "margin"):
        for key in [
            k
            for k in out
            if k.startswith((name + "-", "--inside" if name == "border" else name + "-"))
        ]:
            del out[key]
    out[name] = value


def side(d: dict[str, str], name: str, which: str) -> str:
    if f"{name}-{which}" in d:
        return d[f"{name}-{which}"]
    if name not in d:
        return ""
    return d[name] if name == "border" else four(d[name])[SIDES.index(which)]


def class_for(name: str) -> str:
    """The class of a style from its name in Word."""
    for cls, word in REG["built_in_styles"].items():
        if word.lower() == name.lower():
            return cls
    return re.sub(r"[\W_]+", "-", name.lower()).strip("-")


def name_for(cls: str) -> str:
    built_in = REG["built_in_styles"].get(cls)
    return built_in or " ".join(w[:1].upper() + w[1:] for w in cls.split("-"))


# ------------------------------------------------------- text and addresses
def text_of(node: Node) -> str:
    """The text of a block as places count it (spec, "The text of a block")."""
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
            structural = kid.tag == "a" or any(a.startswith("data-") for a in kid.attrs)
            out.append(inner or (MARK if structural else ""))
    return "".join(out)


def grid(table: Node) -> tuple[dict[tuple[int, int], Node], list[int], int]:
    """Place of every cell, width of every row, number of columns."""
    rows = [
        r
        for k in table.elements()
        for r in (k.elements() if k.tag == "thead" else [k])
        if r.tag == "tr"
    ]
    taken: set[tuple[int, int]] = set()
    cells, widths = {}, []
    for y, row in enumerate(rows, 1):
        style = dict(row.style)
        x = 1 + int(style.get("--before", 0))
        for cell in row.elements():
            while (y, x) in taken:
                x += 1
            cells[(y, x)] = cell
            wide, high = int(cell.get("colspan") or 1), int(cell.get("rowspan") or 1)
            taken |= {(y + dy, x + dx) for dy in range(high) for dx in range(wide)}
            x += wide
        last = max([px for py, px in taken if py == y], default=x - 1)
        widths.append(last + int(style.get("--after", 0)))
    cols = [c for k in table.elements() if k.tag == "colgroup" for c in k.elements()]
    return cells, widths, len(cols) or max(widths, default=0)


def rows_of(table: Node) -> list[Node]:
    return [
        r
        for k in table.elements()
        for r in (k.elements() if k.tag == "thead" else [k])
        if r.tag == "tr"
    ]


def sha(text: str | bytes) -> str:
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


class Doc:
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
        self.style_node = next((n for n in self.head.elements() if n.get("id") == "styles"), None)
        self.styles = Styles(self.style_node.raw if self.style_node else "")
        self.ids: dict[str, Node] = {}
        for node in self.html.walk():
            if "id" in node.attrs:
                self.ids.setdefault(node.get("id"), node)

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

    def at(self, address: str) -> Node | None:
        """The element an address names; None when there is none."""
        m = ADDRESS.fullmatch(address)
        node = self.ids.get(m[1]) if m else None
        if not m or node is None:
            return None
        if m[2] or m[3]:
            if node.tag != "table":
                return None
            cells, _, columns = grid(node)
            rows = rows_of(node)
            r, c = int(m[2] or 0), int(m[3] or 0)
            if (m[2] and not 1 <= r <= len(rows)) or (m[3] and not 1 <= c <= columns):
                return None
            node = cells.get((r, c)) if r and c else rows[r - 1] if r else node
        if m[4] and node is not None:
            inner = [k for k in node.elements() if k.tag in FLOW]
            node = inner[int(m[4]) - 1] if 1 <= int(m[4]) <= len(inner) else None
        return node

    # ------------------------------------------------------------- hashes
    def units(self) -> list[tuple[str, str, str]]:
        """What the history can name: (part, target, lines), in file order."""
        out = [("", "aim:html", open_tag(self.html)), ("", "aim:styles", self.styles.text()[:-1])]
        for node in self.body.elements():
            if node.tag == "main" or node.get("id") == "page-parts":
                out += [
                    (node.get("id") or "main", k.get("id"), "\n".join(block_lines(k)))
                    for k in node.elements()
                ]
            elif node.tag in LISTS and node.tag != "aim-changes":
                out += [(node.tag, k.get("id"), inline([k])) for k in node.elements()]
            elif node.tag == "datalist":
                out.append(("datalist", node.get("id"), "\n".join(body_part(node))))
        source = self.part("script", "application/aim-source")
        if source:
            out.append(("", "aim:source", source.get("data-hash")))
        return out

    def changes_hash(self) -> str:
        part = self.part("aim-changes")
        return "sha256:" + sha("\n".join([*body_part(part), ""]) if part else "")


PART_TAGS = {"main": "<main>", "page-parts": '<section id="page-parts">'}


def projection(units: list[tuple[str, str, str]]) -> str:
    """The text whose SHA-256 is the document hash."""
    out, open_part = [], ""
    for part, target, lines in units:
        if part != open_part or part == "datalist":
            if open_part and open_part != "datalist":
                out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
            if part and part != "datalist":
                out.append(PART_TAGS.get(part, f"<{part}>"))
            open_part = part
        if target == "aim:styles":
            lines = f'<style id="styles">\n{lines}\n</style>'
        out.append(lines)
    if open_part and open_part != "datalist":
        out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
    return "\n".join(out) + "\n"


def doc_hash(units: list[tuple[str, str, str]]) -> str:
    return "sha256:" + sha(projection(units))


def engine_source(doc: Doc) -> str:
    """What the generated browser rules are made from."""
    own = {n.get("style") for n in doc.body.walk() if "--" in n.get("style")}
    return doc.styles.text() + "\n".join(sorted(own)) + "\n"


# --------------------------------------------------------------- field code
def field_error(code: str) -> str:
    """Rule a field code breaks, or an empty string (grammar: spec, "Fields")."""
    inside, i = [], 0  # open quotes and braces, innermost last
    while i < len(code):
        c = code[i]
        if c == "\\":
            i += 1
        elif c == '"':
            inside.pop() if inside[-1:] == ['"'] else inside.append('"')
        elif c == "{":
            inside.append("{")
        elif c == "}":
            if inside[-1:] != ["{"]:
                return "V031"
            inside.pop()
        i += 1
    word = code.split(" ")[0]
    if inside or not re.fullmatch(r"[A-Z]+|=", word):
        return "V031"
    if word in REG["refused_fields"]:
        return "V030"
    return "" if word in REG["fields"] else "V032"


# -------------------------------------------------------------------- rules
class Check:
    """All rules over one document. ``found`` holds (code, line, message)."""

    def __init__(self, text: str):
        self.found: list[tuple[str, int, str]] = []
        self.text = text
        try:
            self.doc = doc = Doc(text)
        except Broken as e:
            self.say("S000", 0, str(e))
            return
        self.found += doc.notes
        for n in doc.html.walk():
            above = [u.tag for u in up(n)]
            if len(above) == MOST_DEEP or above.count("table") == MOST_TABLES:
                self.say("X010", n.line, f"<{n.tag}> is nested too deep")
        if len(text.encode()) > MOST_BYTES:
            self.say("X010", 0, "file too large")
        self.used: set[str] = set()
        self.quoted: dict[str, list[tuple[int, int, str, str]]] = {}
        self.shell()
        self.check_styles()
        self.vocabulary()
        self.check_flow(doc.main, "main")
        for node in doc.entries("section"):
            self.check_flow(node, "part")
        self.identifiers()
        self.notes_and_parts()
        self.references()
        self.people()
        self.changes()
        self.remarks()
        self.pictures()
        self.kept()
        self.history()
        self.caches()
        self.engine()
        tags = {n.tag for n in doc.body.walk() if n.tag != "a" or not n.classes}
        self.used |= {"hyperlink"} if "a" in tags else set()
        self.used |= {"footnote-text", "endnote-text"} if "aside" in tags else set()
        for rule in doc.styles.rules:
            for s in rule.selectors:
                if s.startswith(".") and s[1:] not in self.used:
                    self.say("V027", rule.line, s)
        if not any(c in ("S040", "V026") for c, _, _ in self.found):
            try:
                want = canonical(doc)
            except (IndexError, ValueError) as e:
                want = f"cannot be written: {e}"
            if want != text:
                pairs = zip(want.split("\n"), text.split("\n"), strict=False)
                bad = next((i for i, (a, b) in enumerate(pairs, 1) if a != b), 0)
                self.say("C001", bad, want.split("\n")[bad - 1][:160] if bad else "length")

    def say(self, code: str, line: int, message: str = "") -> None:
        assert code in REG["lint_rules"], code
        self.found.append((code, line, message))

    @property
    def codes(self) -> set[str]:
        return {c for c, _, _ in self.found}

    def errors(self) -> list[tuple[str, int, str]]:
        return [f for f in self.found if REG["lint_rules"][f[0]][0] == "error"]

    # -------------------------------------------------------------- parts
    def shell(self) -> None:
        doc = self.doc
        if "data-aim" not in doc.html.attrs:
            self.say("S001", doc.html.line)
        elif doc.html.get("data-aim") != REG["spec_version"]:
            self.say("S002", doc.html.line)
        head = doc.head.elements()
        metas = {
            n.get("name") or n.get("http-equiv") or "charset": n for n in head if n.tag == "meta"
        }
        if metas.get("charset", Node("", {})).get("charset") != "utf-8":
            self.say("S003", doc.head.line)
        if not any(n.tag == "title" for n in head):
            self.say("S004", doc.head.line)
        policy = metas.get("Content-Security-Policy")
        if policy is None or policy.get("content") != REG["security"]["content_policy"]:
            self.say("X007", policy.line if policy else doc.head.line)
        if sum(n.get("name") == "aim-note" for n in head) > 1:
            self.say("S030", doc.head.line)
        for n in head:
            if n.tag == "style" and n.get("id") != "styles":
                self.say("X005", n.line)
            elif n.tag == "script":
                self.say("X004", n.line)
            elif n.tag not in ("meta", "title", "style", "#comment"):
                self.say("S029", n.line, n.tag)
        order = [row[0] for row in REG["file_order"]]
        last, seen = -1, set()
        for n in doc.body.elements():
            key = {"section": "section#page-parts", "style": "style#aim-engine"}.get(n.tag, n.tag)
            if n.tag == "script":
                key = f"script {n.get('type')}"
                if n.get("type") not in REG["security"]["script_types"]:
                    executable = not n.get("type") or "javascript" in n.get("type")
                    self.say("X004" if executable or n.get("type") == "module" else "S010", n.line)
                    continue
            if n.tag == "style" and n.get("id") != "aim-engine":
                self.say("X005", n.line)
                continue
            if key not in order:
                code = "S042" if n.tag in FLOW or n.tag == "hr" else "S011"
                self.say("X001" if n.tag in FORBIDDEN else code, n.line, n.tag)
                continue
            if key in seen and key != "datalist":
                self.say("S013", n.line, key)
            elif order.index(key) < last:
                self.say("S014", n.line, key)
            seen.add(key)
            last = max(last, order.index(key))
            if n.tag in LISTS and not n.elements():
                self.say("P014", n.line, n.tag)
        for n in (doc.root, doc.html, doc.head, doc.body, *doc.body.elements()):
            if any(isinstance(k, str) and k.strip() for k in n.kids) and not n.raw:
                self.say("S028" if n is doc.root else "S008", n.line, n.tag)
        if any(REG["lint_rules"][c][0] == "error" and c == "S013" for c in self.codes):
            return

    # ------------------------------------------------------------- styles
    def check_styles(self) -> None:
        styles = self.doc.styles
        if styles.rest:
            self.say("V020", 0, styles.rest[:80])
        rank, seen_rank, names = 0, 0, {}
        for rule in styles.rules:
            if rule.kind in ("list", "table"):
                self.rule_block(rule)
                rank = 3 if rule.kind == "list" else 9
            elif rule.kind == "page":
                rank = 2 if rule.name else 1
                self.declarations(rule.decls, "page", rule.line)
                if rule.name and not NAME.fullmatch(rule.name):
                    self.say("V020", rule.line, rule.head)
            elif rule.head.startswith("@"):
                self.say("V020", rule.line, rule.head)
                continue
            elif rule.head == "main":
                rank = 0
                self.declarations(rule.decls, "main", rule.line)
            else:
                rank = self.selectors(rule, names)
            if rank < seen_rank:
                self.say("V022", rule.line, rule.head)
            seen_rank = max(rank, seen_rank)

    def selectors(self, rule: Rule, names: dict[str, str]) -> int:
        styles, ranks = self.doc.styles, []
        for s in rule.selectors:
            if s not in PARAGRAPHS and not (s.startswith(".") and NAME.fullmatch(s[1:])):
                self.say("V021", rule.line, s)
                return 4
            sort = styles.sort_of(s)
            ranks.append({"p": 4, "pstyle": 5, "tstyle": 6, "look": 7}[sort])
            self.declarations(rule.decls, sort, rule.line)
            if s.startswith(".") and sort != "look" and len(rule.selectors) == 1:
                name = rule.get("--name").strip('"') or name_for(s[1:])
                base = class_for(name) or "s"
                fits = re.fullmatch(rf"(?:s-)?{re.escape(base)}(?:-\d+)?", s[1:])
                needless = rule.get("--name") and name_for(s[1:]) == name
                if s[1:] in REG["reserved_classes"] or not fits or needless or name in names:
                    self.say("V028", rule.line, f"{s} for {name!r}")
                names[name] = s
            use = rule.get("--list")
            if use and use != "none" and styles.level(use) is None:
                self.say("V024", rule.line, use)
        if len(set(ranks) - {4, 5}) > 1 or (6 in ranks or 7 in ranks) and len(set(ranks)) > 1:
            self.say("V022", rule.line, "a group mixes kinds of rules")
        return (4 if ranks[0] == 5 else ranks[0]) if len(ranks) > 1 else ranks[0]

    def rule_block(self, rule: Rule) -> None:
        name = rule.name if rule.kind == "table" else rule.name.partition("/")[0]
        lists = self.doc.styles.named("list")
        if not NAME.fullmatch(name) or (name != rule.name and name not in lists):
            self.say("V020", rule.line, rule.head)
        for inner in rule.inner:
            ok = (
                re.fullmatch("[1-9]", inner.head)
                if rule.kind == "list"
                else inner.head in REG["table_parts"]
            )
            if not ok:
                self.say("V020", rule.line, f"{rule.head} {inner.head}")
            carrier = "level" if rule.kind == "list" else "part"
            names = [
                d
                for d in inner.decls
                if not (rule.kind == "table" and d[0] in ("--name", "--based-on"))
            ]
            self.declarations(names, carrier, rule.line)

    def declarations(self, decls: list[tuple[str, str]], carrier: str, line: int) -> None:
        for name, value in decls:
            if value == "\0" or not name:
                self.say("V006", line, name)
            elif name in OTHER_SPELLING and name not in PROPS:
                self.say("V026", line, f"{name}: use {OTHER_SPELLING[name]}")
            elif name not in PROPS:
                self.say("V007", line, name)
            elif carrier not in PROPS[name]["on"]:
                self.say("V023", line, f"{name} on {REG['carriers'].get(carrier, carrier)}")
            else:
                wanted = PAGE_MARGIN if (name, carrier) == ("margin", "page") else VALUES[name]
                if not wanted.fullmatch(value):
                    self.say("V008", line, f"{name}:{value}")
        names = [n for n, _ in decls]
        if len(names) != len(set(names)):
            self.say("V006", line, "a property twice in one rule")

    # --------------------------------------------------------- vocabulary
    def vocabulary(self) -> None:
        skip = ("style", "script", "head", "body", "section", "main", "aim-assets", *LISTS)
        assets = self.doc.part("aim-assets")
        inside = set(map(id, assets.walk())) if assets else set()
        for n in self.doc.body.walk():
            for a, v in n.attrs.items():
                if a.startswith("on") and len(a) > 2:
                    self.say("X002", n.line, a)
                if a in ("href", "src") and re.match(
                    r"\s*(javascript|vbscript|data:text)", v or "", re.I
                ):
                    self.say("X003", n.line, (v or "")[:40])
            if id(n) in inside or n.tag in skip:
                continue
            if n.tag in FORBIDDEN:
                self.say("X001", n.line, n.tag)
                continue
            if n.tag in OTHER_ELEMENTS or (n.tag == "hr" and "class" not in n.attrs):
                self.say("V026", n.line, f"<{n.tag}>")
                continue
            known = REG["elements"].get(n.tag)
            if n.tag in ("ins", "del"):
                if not any(u.tag == "aim-change" for u in up(n)):
                    self.say("V026", n.line, f"<{n.tag}> outside a change")
                continue
            if known is None:
                if not any(u.tag == "math" for u in up(n)):
                    self.say("V002", n.line, n.tag)
                continue
            allowed = set(known["attributes"])
            if "data-control*" in allowed:
                allowed |= set(REG["control_attributes"])
            for a in n.attrs:
                if a not in allowed:
                    self.say("V003", n.line, f"{a} on <{n.tag}>")
            self.values(n)

    def values(self, n: Node) -> None:
        """Attribute values, classes, style and field code of one element."""
        carrier = {
            **dict.fromkeys(PARAGRAPHS, "para"),
            "hr": "section",
            "a": "text",
            "span": "text",
            "aim-keep": "figure",
        }.get(n.tag, n.tag)
        if n.tag != "aim-change":
            self.declarations(n.style, carrier, n.line)
            for name, value in n.style if carrier == "text" else ():
                if mark := AS_MARK.get((name, value)):
                    self.say("V026", n.line, f"{name}:{value} is written <{mark}>")
        use = dict(n.style).get("--list", "none")
        if use != "none" and self.doc.styles.level(use) is None:
            self.say("V024", n.line, use)
        for a, pattern in ATTRIBUTE_VALUES.items():
            if a in n.attrs and n.tag not in ("svg", "use") and not re.fullmatch(pattern, n.get(a)):
                self.say("V003", n.line, f"{a}={n.get(a)!r}")
        if n.tag != "aim-change":
            self.class_names(n, carrier)
        if "data-field" in n.attrs:
            if code := field_error(n.get("data-field")):
                self.say(code, n.line, n.get("data-field"))
        for word in n.get("data-look").split():
            if word not in REG["table_looks"]:
                self.say("V029", n.line, word)
        control = n.get("data-control")
        extras = [a for a in REG["control_attributes"] if a in n.attrs and a != "data-control"]
        if (control and control not in REG["controls"]) or (extras and not control):
            self.say("V033", n.line, control or extras[0])
        if ("data-options" in n.attrs) != (control in ("list", "combo", "form-list")):
            self.say("V033", n.line, f"options of {control or 'nothing'}")
        if (
            control == "check"
            and text_of(n) not in (n.get("data-check") or "\u2612 \u2610").split()
        ):
            self.say("V033", n.line, "a check box shows one of its two marks")
        if n.tag == "a" and "href" in n.attrs:
            if not n.get("href").startswith(tuple(REG["security"]["link_schemes"])):
                self.say(
                    "X003" if "javascript" in n.get("href").lower() else "V009",
                    n.line,
                    n.get("href"),
                )

    def class_names(self, n: Node, carrier: str) -> None:
        styles, sorts, set_by = self.doc.styles, [], {}
        words = {
            "a": ("ref", "fn", "en", "plain"),
            "aside": ("en",),
            "br": ("page", "column", "clear"),
            "figure": ("chart",),
            "hr": ("section",),
        }.get(n.tag, ())
        for i, cls in enumerate(n.classes):
            self.used.add(cls)
            if cls in words:
                continue
            if n.tag == "hr":
                if cls not in styles.named("page"):
                    self.say("S049", n.line, cls)
                continue
            if n.tag == "table" and cls in styles.named("table"):
                sorts.append("table")
                continue
            own = styles.of("." + cls)
            if not own:
                self.say("V005", n.line, cls)
                continue
            sort = styles.sort_of("." + cls)
            fits = {"pstyle": carrier == "para", "tstyle": carrier == "text"}.get(sort, True)
            if not fits or (sort != "look" and i):
                self.say("V013", n.line, f"{cls} on <{n.tag}>")
            if sort == "pstyle" and carrier == "para" and styles.element(cls) != n.tag:
                self.say("V034", n.line, f"{cls} belongs on <{styles.element(cls)}>")
            if sort == "look":
                for name in own:
                    if name != "--look" and name in set_by:
                        self.say("V025", n.line, f"{set_by[name]} and {cls}: {name}")
                    set_by[name] = cls
                    if name != "--look" and carrier not in PROPS[name]["on"]:
                        self.say("V013", n.line, f"{cls} sets {name} on <{n.tag}>")
        if n.tag == "hr" and n.classes[:1] != ["section"]:
            self.say("S049", n.line, n.get("class"))

    # -------------------------------------------------------------- flows
    def check_flow(self, node: Node, where: str) -> None:
        """The members of a flow and what they hold, recursively."""
        for kid in node.elements():
            if where == "main" and "id" not in kid.attrs:
                self.say("S043", kid.line, f"<{kid.tag}>")
            if kid.tag in ("header", "footer") and where == "part":
                self.check_flow(kid, "header")
            elif kid.tag == "hr":
                if where != "main":
                    self.say("S049", kid.line, "section break inside something")
            elif kid.tag in PARAGRAPHS:
                self.check_text(kid)
            elif kid.tag == "table":
                self.check_table(kid)
            elif kid.tag in ("figure", "aside", "nav", "aim-keep"):
                if kid.tag == "aside" and where != "main":
                    self.say("S044", kid.line, "a note stands in main")
                self.either(kid)
            elif kid.tag == "aim-html":
                self.html_block(kid)
            elif kid.tag not in OTHER_ELEMENTS and kid.tag not in FORBIDDEN:
                self.say("S042", kid.line, f"<{kid.tag}> in {where}")
            if where in ("main", "part") and kid.tag != "aim-html" and self.lines_differ(kid):
                self.say("S040", kid.line, f"<{kid.tag}>")
        if any(isinstance(k, str) and k.strip() for k in node.kids):
            self.say("S041" if holds_blocks(node) else "S008", node.line, node.tag)

    def lines_differ(self, block: Node) -> bool:
        """A block takes as many lines as the canonical form gives it."""
        want = block_lines(block)
        have = self.text.split("\n")[block.line - 1 : block.line - 1 + len(want)]
        return bool(have) and (
            not have[-1].endswith(want[-1][-6:]) or any(h[:1] in " \t" for h in have)
        )

    def either(self, node: Node) -> None:
        """A flow, or text; never both."""
        if holds_blocks(node):
            self.check_flow(node, node.tag)
        elif node.tag == "nav" and node.elements():
            self.say("S042", node.line, "contents hold paragraphs")
        else:
            self.check_text(node)

    def check_text(self, node: Node) -> None:
        for kid in node.elements():
            if kid.tag in FLOW or kid.tag in ("tr", "td", "hr"):
                self.say(
                    "S041" if node.tag in ("td", "aside") else "S042",
                    kid.line,
                    f"<{kid.tag}> in the text of <{node.tag}>",
                )
            elif kid.tag in (*MARKS, "a"):
                self.check_text(kid)
        if any(isinstance(k, str) and "\n" in k for k in node.kids):
            self.say("S040", node.line, f"line break inside <{node.tag}>")

    def check_table(self, table: Node) -> None:
        tags = [k.tag for k in table.elements()]
        if tags != sorted(
            tags,
            key=("colgroup", "thead", "tr").index
            if set(tags) <= {"colgroup", "thead", "tr"}
            else str,
        ):
            self.say("S042", table.line, "order inside a table")
        cells, widths, columns = grid(table)
        for y, w in enumerate(widths, 1):
            if w != columns:
                self.say("S047", table.line + y, f"row {y} fills {w} of {columns} columns")
        for cell in cells.values():
            if cell.tag != "td":
                self.say("V026" if cell.tag == "th" else "S042", cell.line, cell.tag)
            self.either(cell)
            if not holds_blocks(cell):
                continue
            own = [name for name, _ in cell.style]
            own += [name for c in cell.classes for name in self.doc.styles.of("." + c)]
            for name in own:
                if name not in REG["cell_properties"]["cell"] and name != "--look":
                    self.say("V023", cell.line, f"{name} belongs to the blocks of the cell")
            only = cell.elements()
            if len(only) == 1 and only[0].tag == "p" and not only[0].attrs:
                self.say(
                    "C001", cell.line, "a cell with one plain paragraph holds its text directly"
                )

    def html_block(self, node: Node) -> None:
        sec, raw = REG["security"], node.raw
        body = re.fullmatch(
            r'<div><template shadowrootmode="open">(.*)</template></div>', raw, re.S
        )
        if not body or not node.get("aria-label"):
            self.say("X008", node.line, "one div with a shadow root, and a description")
            return
        try:
            tree, _ = parse(body[1])
        except Broken as e:
            self.say("X008", node.line, str(e))
            return
        for n in list(tree.walk())[1:]:
            drawing = n.tag in sec["svg_elements"]
            if n.tag not in sec["html_block_elements"] and not drawing:
                self.say("X008", node.line, f"<{n.tag}>")
            for a, v in n.attrs.items():
                if a not in sec["html_block_attributes"] and a not in sec["svg_attributes"]:
                    self.say("X008", node.line, f"{a} on <{n.tag}>")
                if a in ("href", "src") and not (v or "").startswith(("data:image/", "#")):
                    self.say("X008", node.line, f"{a}={v}")
            css = n.raw if n.tag == "style" else n.get("style")
            if bad := refused_css(css):
                self.say("X008", node.line, bad)

    # ---------------------------------------------------- ids, references
    def identifiers(self) -> None:
        kinds = {
            "aim-person": "person",
            "aim-change": "change",
            "aim-comment": "comment",
            "aim-range": "range",
            "header": "part",
            "footer": "part",
            "symbol": "asset",
        }
        seen: set[str] = set()
        for n in self.doc.html.walk():
            if "id" not in n.attrs or n.tag in ("section", "style"):
                continue
            key = n.get("id")
            if key in seen:
                self.say("S018", n.line, key)
            seen.add(key)
            inside = any(u.tag == "aim-assets" for u in up(n)) and n.tag != "symbol"
            kind = kinds.get(n.tag, "block")
            pattern = NAME.pattern if n.tag == "datalist" else REG["ids"][kind][0]
            if not inside and (not re.fullmatch(pattern, key) or key in REG["reserved_ids"]):
                self.say("P002" if kind in ("change", "comment", "range") else "S015", n.line, key)

    def notes_and_parts(self) -> None:
        doc, marks, notes = self.doc, {}, {}
        for n in doc.main.walk():
            if n.tag == "a" and n.classes[:1] and n.classes[0] in ("fn", "en"):
                key = n.get("href")[1:]
                if key in marks:
                    self.say("S044", n.line, f"two marks for {key}")
                marks[key] = n
            elif n.tag == "aside":
                notes[n.get("id")] = n
        for key in marks.keys() | notes.keys():
            mark, note = marks.get(key), notes.get(key)
            if mark is None or note is None:
                line = (mark or note or Node("", {})).line
                self.say("S044", line, f"{key} lacks its {'note' if mark else 'mark'}")
                continue
            if (mark.classes[0] == "en") != (note.classes == ["en"]):
                self.say("S044", note.line, f"{key}: footnote and endnote mixed")
            flow = note.up or doc.main
            holder = next((u for u in [mark, *up(mark)] if u.up is flow), None)
            members = flow.elements()
            i = members.index(note)
            while i and members[i - 1].tag == "aside":
                i -= 1
            if holder is None or not i or members[i - 1] is not holder:
                self.say("S044", note.line, f"{key} does not follow the block of its mark")
        page_parts = {n.get("id") for n in doc.entries("section")}
        named = set()
        for rule in [r for r in doc.styles.rules if r.kind == "page"]:
            for name, value in rule.decls:
                if re.match("--(header|footer)(-first|-even)?$", name) and value not in (
                    "none",
                    "inherit",
                ):
                    named.add(value)
                    if value not in page_parts:
                        self.say("S045", rule.line, value)
        for key in sorted(page_parts - named):
            self.say("S046", 0, key)

    def references(self) -> None:
        doc = self.doc
        for n in doc.body.walk():
            if n.tag == "a" and n.get("href").startswith("#") and n.get("href")[1:] not in doc.ids:
                self.say("R003", n.line, n.get("href"))
            if n.get("data-to") and n.get("data-to") not in doc.ids:
                self.say("R003", n.line, n.get("data-to"))
            if n.get("data-options") and doc.part("datalist", n.get("data-options")) is None:
                self.say("R003", n.line, n.get("data-options"))
            show = n.get("data-show").split()
            words = {w for w in REG["ref_shows"] if w[0] != "("}
            if show and (
                set(show) - words or (len(show) == 2 and show[1] != "above") or len(show) > 2
            ):
                self.say("V003", n.line, n.get("data-show"))
        numbers = list_numbers(doc)
        for n in doc.main.walk():
            if n.classes[:1] == ["ref"] and n.get("href")[1:] in doc.ids:
                target = doc.ids[n.get("href")[1:]]
                known = numbers.get(target.get("id"))
                show = n.get("data-show")
                want = {
                    "": known and known[0],
                    "number-full": known and known[0],
                    "number-here": known and known[1],
                    "text": text_of(target),
                }.get(show)
                have = text_of(n)
                if show == "" and known and want.endswith(have) and have.endswith(known[1]):
                    continue  # as far as it is needed from here
                if want is not None and have != want:
                    self.say("R005", n.line, f"{text_of(n)!r} should be {want!r}")

    def people(self) -> None:
        known = {n.get("id") for n in self.doc.entries("aim-people")}
        for tag in ("aim-changes", "aim-comments"):
            for n in self.doc.entries(tag):
                if n.get("by") not in known:
                    self.say("R007", n.line, n.get("by"))
                if "at" in n.attrs and not re.fullmatch(TIME, n.get("at")):
                    self.say("P013", n.line, n.get("at"))

    # -------------------------------------------------- places and changes
    def spot(self, n: Node, address: str, words: str, nth: str, pos: str) -> tuple[int, int] | None:
        """Start and end of a place in the text of a block."""
        block = self.doc.at(address)
        if block is None:
            code = "P008" if n.tag == "aim-change" else "R003"
            self.say("R006" if address.split(" ")[0] in self.doc.ids else code, n.line, address)
            return None
        text = text_of(block)
        if pos:
            a, _, b = pos.partition("-")
            if int(b or a) > len(text) or int(b or a) < int(a):
                self.say("R004", n.line, pos)
            return int(a), int(b or a)
        starts = [m.start() for m in re.finditer(f"(?={re.escape(words)})", text)] if words else [0]
        if not starts or (nth and int(nth) > len(starts)):
            self.say("R001", n.line, words[:60])
            return None
        if (len(starts) > 1) != bool(nth) and words:
            self.say("R002", n.line, words[:60])
        at = starts[int(nth or 1) - 1]
        return at, at + len(words)

    def changes(self) -> None:
        doc, taken = self.doc, {}
        entries = {n.get("id"): n for n in doc.entries("aim-changes")}
        for n in entries.values():
            if n.tag != "aim-change":
                self.say("P001", n.line, n.tag)
                continue
            kind = n.get("kind") or "(words)"
            if kind not in REG["change_kinds"]:
                self.say("P003", n.line, kind)
                continue
            for a in ("base", "from"):
                if n.get(a) and n.get(a) not in entries:
                    self.say("P022", n.line, n.get(a))
            chain, step = [n.get("id")], n.get("base")
            while step in entries and step not in chain:
                chain.append(step)
                step = entries[step].get("base")
            if step in chain:
                self.say("P015", n.line, " ".join(chain))
                continue
            self.one_change(n, kind)
            for thing in (n.get("of"),):
                if thing and kind in ("delete", "format", "move"):
                    if (thing, kind) in taken:
                        self.say("P018" if kind == "move" else "P009", n.line, f"{kind} of {thing}")
                    taken[thing, kind] = n

    def one_change(self, n: Node, kind: str) -> None:
        doc, base = self.doc, self.doc.ids.get(n.get("base"))
        tags = {k.tag for k in n.elements()}
        for a in ("of", "to", "after", "in"):
            value = n.get(a)
            if a == "after" and re.match(r"[rc]\d", value):
                value = f"{n.get('in')} {value}" if value not in ("r0", "c0") else n.get("in")
            in_base = base is not None and value.split(" ")[0] in {k.get("id") for k in base.walk()}
            style = a == "of" and (value.startswith(("@page", ".")) or value in PARAGRAPHS)
            if value and not style and not in_base and doc.at(value) is None:
                missing = value.split(" ")[0] not in doc.ids
                code = "P011" if a == "after" else "P008" if missing else "R006"
                self.say(code, n.line, value)
                return
        if "of" in n.attrs:
            if kind == "format" and not {"as", "class", "style", "dir", "data-look"} & set(n.attrs):
                self.say("P020", n.line, "a format change states the new format")
            if n.kids:
                self.say("P020", n.line, f"{kind} of a thing holds nothing")
            block = doc.at(n.get("of"))
            carrier = {**dict.fromkeys(PARAGRAPHS, "para"), "hr": "section"}.get(
                block.tag if block else "", block.tag if block else ""
            )
            if n.get("style") and carrier in REG["carriers"]:
                self.declarations(n.style, carrier, n.line)
            self.used.update(n.classes)
            return
        if kind == "add":
            rows = tags == {"table"} and "id" not in n.elements()[0].attrs
            if doc.at(n.get("in")) is not None and doc.at(n.get("in")).tag == "table":
                if not rows:
                    self.say("P023", n.line, "rows and cells stand in a table")
            elif not tags or tags - {*FLOW, "hr"}:
                self.say("P020", n.line, "added blocks")
            return
        if kind == "split":
            parts = n.elements()
            empty = all(k.tag in PARAGRAPHS and not k.kids for k in parts)
            if not empty or ["id" in k.attrs for k in parts] not in ([True], [False, True]):
                self.say("P020", n.line, "an empty block with the id of the second part")
            self.spot(n, n.get("in"), n.get("on"), n.get("n"), n.get("pos"))
            return
        changed = {"(words)": {"ins", "del"}, "format": set(MARKS)}.get(kind, set())
        if not changed & {k.tag for k in n.walk()}:
            self.say("P020", n.line, "no change inside")
            return
        old, edits, at = "", [], 0
        marks = {k.get("href")[1:] for k in n.walk() if k.tag == "a" and k.classes[:1] == ["fn"]}
        for note in [k for k in n.elements() if k.tag == "aside"]:
            if note.get("id") not in marks:
                self.say("S044", note.line, f"{note.get('id')} lacks its mark")
        for kid in n.kids:
            if isinstance(kid, Node) and kid.tag == "aside":
                continue
            piece = text_of(wrap(kid))
            if isinstance(kid, Node) and kid.tag == "ins" and kind == "(words)":
                edits.append((at, at))
                continue
            if isinstance(kid, Node) and (kid.tag == "del" or kind == "format"):
                edits.append((at, at + len(piece)))
            old, at = old + piece, at + len(piece)
        if base is not None:
            if not any(old in t for t in self.leads_to(base)):
                self.say("R001", n.line, old[:60])
            return
        place = self.spot(n, n.get("in"), old, n.get("n"), n.get("pos"))
        if place is None or kind == "format":
            return
        for a, b in edits:
            mine = (place[0] + a, place[0] + b)
            for c, d, other, _ in self.quoted.get(n.get("in"), []):
                if other != n.get("id") and (mine[0] < d and c < mine[1] or mine == (c, d)):
                    if (mine[0], c) != (mine[1], d) or mine == (c, d):
                        self.say("P021", n.line, f"{other} touches the same words")
            self.quoted.setdefault(n.get("in"), []).append((*mine, n.get("id"), old))

    def leads_to(self, change: Node) -> list[str]:
        """The texts a pending change leads to."""
        if change.get("kind"):
            return [text_of(k) for k in change.walk() if k.tag in ("td", *PARAGRAPHS)]
        kids = [k for k in change.kids if isinstance(k, str) or k.tag != "aside"]
        texts = [(k.tag if isinstance(k, Node) else "", text_of(wrap(k))) for k in kids]
        old = "".join(t for tag, t in texts if tag != "ins")
        new = "".join(t for tag, t in texts if tag != "del")
        block = self.doc.at(change.get("in"))
        below = self.doc.ids.get(change.get("base"))
        before = self.leads_to(below) if below else [text_of(block)] if block is not None else []
        return [t.replace(old, new, 1) for t in before if old in t]

    def remarks(self) -> None:
        """Comments and ranges."""
        doc = self.doc
        for n in doc.entries("aim-comments") + doc.entries("aim-ranges"):
            if n.tag not in ("aim-comment", "aim-range"):
                self.say("P001", n.line, n.tag)
                continue
            if n.tag == "aim-range":
                kind = n.get("kind")
                need = {"bookmark": "name", "control": "data-control", "field": "data-field"}
                if kind not in need:
                    self.say("P003", n.line, kind)
                elif need[kind] not in n.attrs:
                    self.say("V003", n.line, f"a {kind} needs {need[kind]}")
            if n.get("re"):
                if n.get("re") not in {c.get("id") for c in doc.entries("aim-comments")}:
                    self.say("R003", n.line, n.get("re"))
                continue
            if n.get("of"):
                for a in ("of", "to"):
                    if n.get(a) and doc.at(n.get(a)) is None:
                        self.say("R003", n.line, n.get(a))
                continue
            change = doc.ids.get(n.get("in"))
            if change is not None and change.tag == "aim-change":
                if not any(n.get("on") in t for t in self.leads_to(change)):
                    self.say("R001", n.line, n.get("on"))
                continue
            start = self.spot(n, n.get("in"), n.get("on"), n.get("n"), n.get("pos"))
            if "end" in n.attrs or "end-pos" in n.attrs:
                last = n.get("to") or n.get("in")
                stop = self.spot(n, last, n.get("end"), n.get("end-n"), n.get("end-pos"))
                order = [k for k in doc.main.walk()]
                a, b = doc.at(n.get("in")), doc.at(last)
                if (
                    start
                    and stop
                    and a
                    and b
                    and (order.index(b), stop[1]) < (order.index(a), start[0])
                ):
                    self.say("R004", n.line, n.get("id"))

    # ----------------------------------------------------- pictures, parts
    def pictures(self) -> None:
        doc, sec = self.doc, REG["security"]
        part = doc.part("aim-assets")
        symbols = {n.get("id"): n for n in part.walk() if n.tag == "symbol"} if part else {}
        for n in doc.body.walk():
            if n.tag == "use" and not any(u.tag == "aim-assets" for u in up(n)):
                if n.get("href")[1:] not in symbols:
                    self.say("S036", n.line, n.get("href"))
            if n.tag == "svg" and n.up is not None and n.up.tag != "aim-assets":
                part_shown, stretched = "viewBox" in n.attrs, "preserveAspectRatio" in n.attrs
                use = n.elements()[0] if n.elements() else Node("use", {})
                sized = "width" in use.attrs
                if "aria-label" not in n.attrs or part_shown != sized or stretched > part_shown:
                    self.say(
                        "V003",
                        n.line,
                        "a cropped or stretched picture has a viewBox, and a size on use",
                    )
        for key, symbol in symbols.items():
            for n in list(symbol.walk())[1:]:
                bad = [a for a in n.attrs if a not in sec["svg_attributes"]]
                if n.tag not in sec["svg_elements"] or bad:
                    self.say("X009", n.line, f"<{n.tag}> {' '.join(bad)}")
            image = symbol.elements()[0] if symbol.elements() else Node("", {})
            if image.tag == "image" and len(symbol.elements()) == 1:
                kind, _, data = image.get("href").partition(";base64,")
                if kind.removeprefix("data:") not in sec["image_types"]:
                    self.say("V009", image.line, kind[:40])
                elif not sha(base64.b64decode(data)).startswith(key[4:]):
                    self.say("S037", image.line, key)

    def kept(self) -> None:
        doc = self.doc
        part = doc.part("script", "application/aim-source")
        marks = {n.get("data-keep"): n for n in doc.body.walk() if "data-keep" in n.attrs}
        if part is None:
            return
        try:
            data = base64.b64decode(part.raw, validate=False)
            self.source = read_source(data)
        except (ValueError, KeyError, zipfile.BadZipFile) as e:
            self.say("X010" if isinstance(e, TooMuch) else "K001", part.line, str(e))
            return
        if part.get("data-hash") != "sha256:" + sha(data):
            self.say("K002", part.line)
        kept = self.source["manifest"]["kept"]
        for key in marks.keys() - kept.keys():
            self.say("K003", marks[key].line, key)
        for key in kept.keys() - marks.keys():
            self.say("K004", part.line, key)

    def engine(self) -> None:
        doc = self.doc
        part = doc.part("style", "aim-engine")
        if part is None:
            self.say("S005", 0)
            return
        version, _, mark = part.get("data-of").partition(" ")
        if version != REG["spec_version"]:
            self.say("S006", part.line, version)
        elif mark != sha(engine_source(doc))[:16]:
            self.say("M006", part.line)
        if re.search(r"url\(|@import|expression\(|</", part.raw, re.I):
            self.say("X006", part.line)

    def caches(self) -> None:
        doc, now = self.doc, doc_hash(self.doc.units())
        raw = doc.script("aim-meta+json")
        try:
            meta = json.loads(raw) if raw else {"toc": [], "toc_doc_hash": now}
            fields = {"blocks", "id", "level", "title", "words"}
            if any(set(e) != fields for e in meta.get("toc", [])):
                self.say("M003", 0, "outline entry")
        except ValueError as e:
            self.say("M003", 0, str(e))
            return
        if "toc" not in meta and "summary" not in meta:
            self.say("M004", 0)
        if "toc" in meta and meta.get("toc_doc_hash") != now:
            self.say("M005", 0)
        if "summary" in meta and meta["summary"].get("doc_hash") != now:
            self.say("M001", 0)
        for line in filter(None, doc.script("aim-embeddings+jsonl").split("\n")):
            entry = json.loads(line)
            block = doc.at(entry["block"])
            text = "\n".join(block_lines(block)) + "\n" if block is not None else ""
            if entry["text_hash"] != "sha256:" + sha(text):
                self.say("M002", 0, entry["block"])

    def history(self) -> None:
        raw = self.doc.script("aim-history+jsonl")
        if not raw:
            self.say("H001", 0)
            return
        start = self.doc.part("script", "application/aim-history+jsonl").line
        log, last = [], 0
        for i, line in enumerate(raw.split("\n"), start + 1):
            try:
                event = json.loads(line)
            except ValueError:
                self.say("H002", i)
                return
            if json_line(event) != line:
                self.say("H005", i)
            fields = REG["history"]["events"].get(event.get("kind"))
            if not fields:
                self.say("H003", i, str(event.get("kind")))
                return
            missing = set(fields["required"]) - event.keys()
            extra = event.keys() - {*fields["required"], *fields["optional"]}
            if missing or extra or (last and event["seq"] != last + 1):
                self.say("H003", i, " ".join(sorted(missing | extra)) or "seq")
            last = event.get("seq", 0)
            if event["kind"] == "baseline" and log:
                self.say("H007", i)
                log = []  # the history begins again
            log.append(event)
        if log[0]["seq"] > 1 and log[0]["kind"] != "baseline":
            self.say("H004", start)
        gone: set[str] = set()
        for event in log:
            if event.get("action") == "delete":
                gone.add(event["target"])
            elif event.get("action") == "add" and event["target"] in gone:
                if event.get("origin") not in ("undo", "redo"):
                    self.say("S048", start, event["target"])
        try:
            state = replay(self.doc, log)
        except ValueError as e:
            self.say("H006", start, str(e))
            return
        first = log[0]
        if first["kind"] == "baseline":
            self.origin(first, state, start)
        elif first["seq"] == 1 and any(p for p, _, _ in state):
            self.say("H009", start)

    def origin(self, first: dict, state: list[tuple[str, str, str]], line: int) -> None:
        if "snapshot" in first:
            want = "\n".join([*first["snapshot"], ""])
            if doc_hash_of(want) != first["doc_hash"] or projection(state) != want:
                self.say("H008", line)
            return
        if doc_hash(state) != first["doc_hash"]:
            self.say("H008", line)
        source = getattr(self, "source", None)
        if source is None:
            return
        listed = [[t, sha(text + "\n")[:16]] for _, t, text in state]
        whole = source["first"] + state[-1][2] + "\n"  # the last unit is aim:source itself
        same = doc_hash_of(whole) == first["doc_hash"] and listed == first["units"]
        if not same:
            self.say("H010", line)


FORBIDDEN = set(
    """
    iframe object embed form input button select textarea video audio canvas base frame
    frameset applet link template slot dialog
    """.split()
)
OTHER_ELEMENTS = set(
    """
    strong em ul ol li th tbody tfoot img div article blockquote pre code mark kbd font center
    big small figcaption caption
    """.split()
)
TIME = r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::(?!00)\d\d)?Z"
ATTRIBUTE_VALUES = {
    "lang": r"[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*",
    "dir": "rtl|ltr",
    "spellcheck": "false",
    "colspan": r"[2-9]|[1-5]\d|6[0-3]",
    "rowspan": r"[2-9]|[1-9]\d+",
    "data-keep": r"k\d+",
    "data-sym": r"[^\"]+ [0-9a-f]{4}",
    "data-date": r"\d{4}-\d\d-\d\d",
    "data-lock": "field|content|control|both",
    "n": r"[1-9]\d*",
    "end-n": r"[1-9]\d*",
    "pos": r"\d+(-\d+)?",
    "end-pos": r"\d+",
    "display": "block",
    "group": "[a-z][a-z0-9-]*",
}


def up(node: Node):
    while node.up is not None:
        node = node.up
        yield node


def wrap(kid: Node | str) -> Node:
    holder = Node("#", {})
    holder.kids = [kid]
    return holder


def refused_css(css: str) -> str:
    low = css.lower()
    for word in (
        "@import",
        "@font-face",
        "@namespace",
        "expression(",
        "src(",
        "-moz-binding",
        "behavior",
        ":host-context",
        "image(",
        "image-set(",
        "</",
    ):
        if word in low:
            return word
    if re.search(r"url\(\s*[\"']?(?!data:image/)", low):
        return "url("
    return ":host with !important" if re.search(r":host[^{]*\{[^}]*!important", low) else ""


def canonical(doc: Doc) -> str:
    root = copy.deepcopy(doc.root)
    for node in root.walk():
        if node.tag in (*PARAGRAPHS, "td", "aside") and not holds_blocks(node):
            node.kids = nest(node.kids)
    return serialize(root)


# ---------------------------------------------- nesting of marks, one spelling
def nest(kids: list[Node | str]) -> list[Node | str]:
    """Rebuild the marks of a paragraph: the one that reaches furthest is
    outermost; elements with an id, an address or a data- attribute are never
    cut (spec, "Nesting of marks")."""
    runs: list[tuple[Node | str, list[tuple]]] = []
    nodes: dict[tuple, Node] = {}

    def flatten(items: list[Node | str], around: list[tuple]) -> None:
        for kid in items:
            if isinstance(kid, str):
                runs.append((kid, around))
                continue
            whole = (
                kid.tag == "a" or "id" in kid.attrs or any(a.startswith("data-") for a in kid.attrs)
            )
            if kid.tag not in (*MARKS, "a") or not kid.kids:
                if kid.tag not in MARKS or whole:
                    runs.append((kid, around))
                continue
            key = (len(nodes), "whole") if whole else (kid.tag, *sorted(kid.attrs.items()))
            nodes.setdefault(key, kid)
            flatten(kid.kids, [*around, key] if key not in around else around)

    flatten(kids, [])

    def reach(key: tuple, at: int, last: int, opened: list[tuple]) -> int:
        end = at
        while end < last and key in runs[end + 1][1]:
            end += 1
        if key[-1] == "whole":
            return end
        for other in {k for _, ks in runs[at : last + 1] for k in ks if k[-1] == "whole"}:
            if other in opened:
                continue
            inside = [i for i in range(at, last + 1) if other in runs[i][1]]
            if inside[0] <= end < inside[-1]:
                end = inside[0] - 1
        return end

    def rank(key: tuple) -> int:
        return key[0] - 10_000 if key[-1] == "whole" else MARKS.index(key[0])

    def build(at: int, last: int, opened: list[tuple]) -> list[Node | str]:
        out: list[Node | str] = []
        while at <= last:
            leaf, keys = runs[at]
            free = [(reach(k, at, last, opened), -rank(k), k) for k in keys if k not in opened]
            if not free:
                if isinstance(leaf, str) and out and isinstance(out[-1], str):
                    out[-1] += leaf
                else:
                    out.append(leaf)
                at += 1
                continue
            end, _, key = max(free, key=lambda f: f[:2])
            node = Node(nodes[key].tag, nodes[key].attrs)
            node.kids = build(at, end, [*opened, key])
            out.append(node)
            at = end + 1
        return out

    return build(0, len(runs) - 1, [])


# ------------------------------------------------------------------ numbers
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


def list_use(styles: Styles, node: Node) -> str:
    """The ``--list`` that holds for a paragraph."""
    own = dict(node.style).get("--list")
    for cls in reversed(node.classes):
        own = own or styles.of("." + cls).get("--list")
    return own or styles.of(node.tag).get("--list", "none")


def level_kind(level: dict[str, str]) -> str:
    return level.get("--kind") or ("decimal" if "%" in level["--text"] else "bullet")


def list_numbers(doc: Doc) -> dict[str, tuple[str, str]]:
    """Number of every numbered paragraph with an id: in full, and its own."""
    styles, out, counts, last = doc.styles, {}, {}, {}
    apart = {id(n) for a in doc.main.walk() if a.tag in ("aside", "figure") for n in a.walk()}
    for node in doc.main.walk():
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
        text, lowest = css_text(level["--text"]), at
        for up_to in range(1, 10):
            upper = styles.level(f"{name} {up_to}")
            if f"%{up_to}" in text and upper:
                kind = "decimal" if "--legal" in level else level_kind(upper)
                number = mine.get(up_to, int(upper.get("--start", 1)))
                text = text.replace(f"%{up_to}", shown_number(number, kind))
                lowest = min(lowest, up_to)
        own = text.rstrip(". ")
        full = last.get((name, lowest - 1), "") + own if lowest > 1 else own
        last[name, at] = full
        if node.get("id"):
            out[node.get("id")] = (full, own)
    return out


# ------------------------------------------------------- history, kept parts
def json_line(event: dict) -> str:
    text = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.replace("</", "<\\/").replace("<!--", "<\\u0021--")


def doc_hash_of(text: str) -> str:
    return "sha256:" + sha(text)


PARTS = ["main", "page-parts", "aim-people", "aim-comments", "aim-ranges", "datalist"]


def replay(doc: Doc, log: list[dict]) -> list[tuple[str, str, str]]:
    """Undo the events one by one from the document; ValueError when an event
    does not fit what is there. Returns the first version."""
    state = doc.units()

    def index(target: str) -> int:
        found = [i for i, u in enumerate(state) if u[1] == target]
        if not found:
            raise ValueError(f"{target} is not there")
        return found[0]

    def insert(target: str, lines: str, anchor: dict) -> None:
        part, after = anchor["in"], anchor["after"]
        if after is not None:
            place = index(after) + 1
        else:
            ranks = [
                PARTS.index(u[0]) if u[0] else (99 if u[1] == "aim:source" else -1) for u in state
            ]
            place = sum(r < PARTS.index(part) for r in ranks)
        state.insert(place, (part, target, lines))

    def take(target: str, anchor: dict) -> str:
        i = index(target)
        part, _, lines = state.pop(i)
        before = state[i - 1][1] if i and state[i - 1][0] == part else None
        if {"in": part, "after": before} != anchor:
            raise ValueError(f"{target} stands elsewhere")
        return lines

    for event in reversed(log):
        where = f"event {event['seq']}: "
        if "doc_hash" in event and doc_hash(state) != event["doc_hash"]:
            if event["kind"] != "baseline":
                raise ValueError(where + "the document had another hash")
        action, target = event.get("action"), event.get("target", "")
        if event.get("decision") not in (None, "accepted") or action is None:
            continue
        if action == "modify":
            i = index(target)
            part, _, text = state[i]
            old, new = event.get("before"), event.get("after")
            if "line" in event:
                lines, at = text.split("\n"), event["line"] - 1
                size = len(new.split("\n")) if new is not None else 0
                if lines[at : at + size] != (new.split("\n") if size else []):
                    raise ValueError(where + target)
                lines[at : at + size] = old.split("\n") if old is not None else []
                text = "\n".join(lines)
            elif text != new:
                raise ValueError(where + target)
            else:
                text = old
            state[i] = (part, target, text)
        elif action == "add":
            if take(target, event["anchor"]) != event["after"]:
                raise ValueError(where + target)
        elif action == "delete":
            insert(target, event["before"], event["anchor"])
        elif action == "move":
            insert(target, take(target, event["to"]), event["from"])
    return state


def read_source(data: bytes) -> dict:
    """The kept parts, unpacked within the limits."""
    room, out = 2 * 1024**3, {"parts": {}}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > 20_000:
            raise TooMuch("too many entries")
        for item in z.infolist():
            if item.filename.startswith("/") or ".." in item.filename.split("/"):
                raise ValueError(item.filename)
            with z.open(item) as f:
                content = f.read(min(room, 512 * 1024**2) + 1)
            room -= len(content)
            if room < 0 or len(content) > 512 * 1024**2:
                raise TooMuch("kept parts")
            out["parts"][item.filename] = content
    out["manifest"] = json.loads(out["parts"]["aim/manifest.json"])
    out["first"] = out["parts"]["aim/first.html"].decode()
    return out


# ------------------------------------------------------------ browser rules
METRICS = {
    "Times New Roman": 1.15,
    "Arial": 1.15,
    "Calibri": 1.22,
    "Cambria": 1.17,
    "Courier New": 1.13,
    "Georgia": 1.14,
    "Verdana": 1.22,
}
TEXT = set(REG["property_groups"]["Characters"]) - {"background", "vertical-align"}
CSS_KIND = {
    "decimal": "decimal",
    "lower-alpha": "aim-alpha",
    "upper-alpha": "aim-ALPHA",
    "lower-roman": "lower-roman",
    "upper-roman": "upper-roman",
    "leading-zero": "decimal-leading-zero",
}
FIXED = """
@counter-style aim-alpha{system:symbolic;symbols:a b c d e f g h i j k l m n o p q r s t u v w x y z}
@counter-style aim-ALPHA{system:symbolic;symbols:A B C D E F G H I J K L M N O P Q R S T U V W X Y Z}
:root{color-scheme:light}
body{margin:0;background:#fff}
main,#page-parts,aim-changes,aim-comments{display:block;box-sizing:border-box;margin:0 auto}
:where(p,h1,h2,h3,h4,h5,h6,td,aside){margin:0;font:normal 10pt/1.15 "Times New Roman",serif;color:canvastext}
:where(p,h1,h2,h3,h4,h5,h6,td,aside){white-space:pre-wrap;overflow-wrap:break-word;tab-size:36pt;font-kerning:none}
:where(td:has(>p,>table),aside:has(>p)){white-space:normal}
:where(p,h1,h2,h3,h4,h5,h6,td):empty::after{content:"\\200b"}
b{font-weight:bold}
sup,sub{font-size:65%;line-height:0}
:where(table){border-collapse:collapse}
:where(td){vertical-align:top;padding:0 5.4pt}
:where(figure,nav,aim-html,aim-keep){display:block;margin:0;box-sizing:border-box}
aim-html{position:relative;contain:content;overflow:hidden}
:where(svg,figure)[style*="--turn:"]{rotate:calc(var(--turn)*1deg)}
[style*="--flip:h"]{scale:-1 1}
[style*="--flip:v"]{scale:1 -1}
[style*="--flip:both"]{scale:-1 -1}
body{counter-reset:fn en fnt ent}
a.fn:empty{counter-increment:fn}
a.fn:empty::after{content:counter(fn);font-size:65%;vertical-align:super;line-height:0}
a.en:empty{counter-increment:en}
a.en:empty::after{content:counter(en,lower-roman);font-size:65%;vertical-align:super;line-height:0}
a.ref,a.fn,a.en,nav a{color:inherit;text-decoration:none}
aside{margin:2pt 0 6pt 18pt;padding-left:6pt;border-left:1pt solid #d0d0d0}
aside:not(.en){counter-increment:fnt}
aside.en{counter-increment:ent}
aside:not(.en)::before{content:counter(fnt) "\\a0"}
aside.en::before{content:counter(ent,lower-roman) "\\a0"}
aside:has(>p)::before{float:left;margin-right:3pt;font-size:9pt}
hr.section{border:0;border-top:1px dashed #b0b0b0;margin:12pt 0}
p:has(>br.page){break-after:page}
aim-people,aim-ranges,aim-assets{display:none}
#page-parts,aim-changes,aim-comments{border-top:1px solid #d0d0d0;color:#444;font:9pt/1.4 Arial,sans-serif}
header::before,footer::before,aim-changes::before,aim-comments::before{display:block;font:bold 8pt/1.8 Arial,sans-serif;color:#777}
header::before{content:"Header " attr(id)}
footer::before{content:"Footer " attr(id)}
aim-changes::before{content:"Suggested changes"}
aim-comments::before{content:"Comments"}
aim-change,aim-comment{display:block;margin:0 0 6pt}
aim-change::before,aim-comment::before{display:block;font:9pt/1.4 Arial,sans-serif;color:#777;content:attr(kind) " " attr(in) attr(of) " " attr(after) " \\2013  " attr(by) ", " attr(at)}
aim-change[why]::after{display:block;font:italic 9pt/1.4 Arial,sans-serif;content:attr(why)}
aim-comment[on]::before{content:attr(in) " \\201c" attr(on) "\\201d \\2013  " attr(by) ", " attr(at)}
aim-comment[re]{margin-left:18pt}
aim-changes :is(p,h1,h2,h3,h4,h5,h6)::before,aim-comments :is(p,h1,h2,h3,h4,h5,h6)::before{content:none!important}
aim-changes :is(p,h1,h2,h3,h4,h5,h6),aim-comments :is(p,h1,h2,h3,h4,h5,h6){margin:0!important;padding:0!important;text-indent:0!important}
aim-change ins{color:#1a6b2f}
aim-change del{color:#a11}
@media print{#page-parts,aim-changes,aim-comments{display:none}main{padding:0;max-width:none}hr.section{border:0;margin:0;break-before:page}[style*="--break:continuous"]{break-before:auto}}
""".strip()  # noqa: E501


def line_height(value: str, font: str) -> str:
    factor = METRICS.get(font.strip('"'), 1.2)
    if value.startswith("exact "):
        return value[6:]
    if value.startswith("min "):
        return f"max({value[4:]},{factor}em)"
    return f"{round(float(value or 1) * factor, 3):g}"


def height_of(d: dict[str, str]) -> str:
    return line_height(d.get("--line", "1"), d.get("font-family", ""))


def engine_css(doc: Doc) -> str:
    """Rules for browsers, made from the styles (spec, "Rules for browsers")."""
    styles, out = doc.styles, []
    base = {t: styles.of(t) for t in PARAGRAPHS}
    page = next((r for r in styles.rules if r.kind == "page" and not r.name), None)
    size = (page.get("size") if page else "") or "A4"
    if "pt" in size:
        width = size.split(" ")[0]
    else:
        width = f"{REG['page_sizes'][size.split(' ')[0]]['landscape' in size]}pt"
    margin = (page.get("margin") if page else "") or "72pt"
    m = four(margin)
    out.append(
        f"@media screen{{main{{max-width:{width};padding:{margin}}}#page-parts,aim-changes,"
        f"aim-comments{{max-width:{width};padding:9pt {m[1]} 9pt {m[3]}}}}}"
    )

    def tail(select: str, align: str) -> float:
        """Room for the longest text after the last tab, estimated."""
        cls = re.findall(r"\.([\w-]+)", select)
        found = [
            text_of(n).split("\t")[-1]
            for n in doc.body.walk()
            if n.tag in PARAGRAPHS and "\t" in text_of(n) and set(cls) <= set(n.classes)
        ]
        return 6 + 5.5 * max(map(len, found), default=3) / (2 if align == "center" else 1)

    def extra(select: str, d: dict[str, str], under: dict[str, str]) -> None:
        """What CSS lacks, for the declarations ``d`` over the weaker ``under``."""
        css, font = [], d.get("font-family", under.get("font-family", '"Times New Roman"'))
        if "--line" in d or ("font-family" in d and select[0] != "@"):
            css.append(
                "line-height:" + line_height(d.get("--line", under.get("--line", "1")), font)
            )
        if "--underline" in d:
            kind, _, colour = d["--underline"].partition(" ")
            look = (
                "double"
                if "double" in kind
                else "wavy"
                if "wave" in kind
                else "dotted"
                if "dot" in kind
                else "dashed"
                if "dash" in kind
                else "solid"
            )
            css.append(f"text-decoration:underline {look} {colour}".rstrip())
        if "--strike" in d:
            css.append("text-decoration:line-through double")
        if "--kern" in d:
            css.append("font-kerning:" + ("none" if d["--kern"] == "none" else "normal"))
        if d.get("--auto-space", "none") != "none":
            css += [
                f"margin-{s}:14pt"
                for s, w in (("top", "before"), ("bottom", "after"))
                if d["--auto-space"] in (w, "both")
            ]
        if "--border-gap" in d or any(k.startswith("border") and v != "none" for k, v in d.items()):
            gap = four(d.get("--border-gap", "1pt 4pt"))
            css += [
                f"padding-{s}:{gap[i]}"
                for s, i in (("top", 0), ("bottom", 2))
                if side(d, "border", s) not in ("", "none")
            ]
        if d.get("--widow-control") == "off":
            css.append("orphans:1;widows:1")
        stops = [t.split(" ") for t in d.get("--tabs", "").split(", ") if t[:1].isdigit()]
        if stops:  # browsers have one distance between tabs: aim at the first stop
            room = 0 if stops[0][1] == "left" else tail(select, stops[0][1])
            css.append(f"tab-size:{max(float(stops[0][0][:-2]) - room, 18):g}pt")
        if css:
            out.append(f"{select}{{{';'.join(css)}}}")

    def number(select: str, use: str) -> None:
        if use == "none":
            out.append(f"{select}{{counter-increment:none}}{select}::before{{content:none}}")
            return
        level = styles.level(use)
        if level is None:
            return
        name, depth = use.rsplit(" ", 1)
        at, key = int(depth), counter(name)
        resets = []
        for deeper in range(at + 1, 10):
            low = styles.level(f"{name} {deeper}")
            stop = (low or {}).get("--restart", str(deeper - 1))
            if low and stop != "none" and at <= int(stop):
                resets.append(f"{key}-{deeper} {int(low.get('--start', 1)) - 1}")
        css = [f"counter-increment:{key}-{at}"]
        if resets:
            css.append("counter-set:" + " ".join(resets))
        out.append(f"{select}{{{';'.join(css)}}}")
        text = []
        for piece in re.split(r"(%[1-9])", css_text(level["--text"])):
            if re.fullmatch("%[1-9]", piece):
                upper = styles.level(f"{name} {piece[1]}") or level
                kind = "decimal" if "--legal" in level else level_kind(upper)
                text.append(f"counter({key}-{piece[1]},{CSS_KIND.get(kind, 'decimal')})")
            elif piece:
                text.append(css_string(piece))
        hang = level.get("text-indent", "0")
        look = [f"{n}:{v}" for n, v in level.items() if n in TEXT and n[:2] != "--"]
        if level.get("--follow") == "space":
            text.append('" "')
        elif "--follow" not in level and not hang.startswith("-"):
            text.append(r'"\9"')
        if "--follow" not in level and hang.startswith("-"):
            look += ["display:inline-block", "text-indent:0", f"min-width:{hang[1:]}"]
        out.append(
            f"{select}::before{{{';'.join(['content:' + (' '.join(text) or 'none'), *look])}}}"
        )

    def indent(select: str, use: str, own: dict[str, str]) -> None:
        level = styles.level(use) or {}
        css = [
            f"{n}:{level[n]}"
            for n in ("padding-left", "padding-right", "text-indent")
            if n in level and n not in own
        ]
        if css:
            out.append(f"{select}{{{';'.join(css)}}}")

    # counters: one set per instance of a list
    uses = {list_use(styles, n) for n in doc.body.walk() if n.tag in PARAGRAPHS} - {"none"}
    names = sorted({u.rsplit(" ", 1)[0] for u in uses})
    reset = []
    for name in names:
        for depth in range(1, 10):
            if level := styles.level(f"{name} {depth}"):
                reset.append(f"{counter(name)}-{depth} {int(level.get('--start', 1)) - 1}")
    if reset:
        out.append(f"main,aside,figure,header,footer{{counter-reset:{' '.join(reset)}}}")
    # styles and looks, in their order
    done = set()
    for rule in styles.rules:
        for s in rule.selectors:
            if s in done:
                continue
            done.add(s)
            d = styles.of(s)
            sort = styles.sort_of(s)
            element = s if sort == "p" else styles.element(s[1:])
            under = {} if sort == "p" else base[element]
            select = f":where({s})"
            if "font-family" in d:  # the same rule again, with fonts to fall back on
                out.append(f"{s}{{font-family:{fallback(d['font-family'])}}}")
            extra(select, d, under)
            if sort == "p":
                extra(f":where({s}:is(td *))", {k: v for k, v in d.items() if k == "--line"}, d)
            if "--list" in d:
                number(select, d["--list"])
                indent(f":where({s})" if sort == "p" else f"{element}:where({s})", d["--list"], d)
            if d.get("--contextual") == "1":
                same = s if sort != "p" else f"{s}:not([class])"
                out.append(f"{same}+{same}{{margin-top:0}}{same}:has(+{same}){{margin-bottom:0}}")
    link = styles.of(".hyperlink")
    if link:
        out.append(f":where(a[href]:not([class])){{{plain(link)}}}")
    # bare text of cells and notes is a paragraph
    cell = {k: v for k, v in base["p"].items() if k in TEXT or k in ("text-align", "--line")}
    out.append(f":where(td){{{plain(cell)};line-height:{height_of(cell)}}}")
    for kind, select in (("footnote-text", "aside"), ("endnote-text", "aside.en")):
        note = {
            **cell,
            **{k: v for k, v in styles.of("." + kind).items() if k in TEXT or k == "--line"},
        }
        out.append(f":where({select}){{{plain(note)};line-height:{height_of(note)}}}")
    table_rules(doc, out, base["p"])
    # one-off looks
    for tag, cls, style in dict.fromkeys(
        (n.tag, n.get("class"), n.get("style")) for n in doc.body.walk() if "--" in n.get("style")
    ):
        d = dict(split_declarations(style))
        select = (
            f'{tag}[style="{style}"]'.replace("\\", "\\\\")
            if '"' not in style
            else f"{tag}[style='{style}']"
        )
        if cls:
            select += f'[class="{cls}"]'
        under = dict(base.get(tag, {}))
        for c in cls.split():
            under.update(styles.of("." + c))
        extra(select, d, under)
        if "--list" in d:
            number(select, d["--list"])
            indent(select, d["--list"], d)
        if "--height" in d:
            out.append(f"{select}{{height:{d['--height'].split(' ')[1]}}}")
        if "--before" in d:
            out.append(f'{select}::before{{content:"";display:table-cell}}')
        if d.get("--align") in ("center", "right"):
            both = ";margin-right:auto" if d["--align"] == "center" else ""
            out.append(f"{select}{{margin-left:auto{both}}}")
        if "--wrap" in d:
            floating(select, d, out)
    for n in doc.main.elements():
        if n.tag == "hr":
            name = n.classes[1] if len(n.classes) > 1 else "auto"
            out.append(f":where(#{n.get('id')}~*){{page:{name}}}")
    for n in doc.entries("aim-people"):
        who = css_string(n.get("name"))
        by, end = f'[by="{n.get("id")}"]::before', f'" \\2013  " {who} ", " attr(at)'
        what = 'attr(kind) " " attr(in) attr(of) " " attr(after)'
        out.append(f"aim-change{by}{{content:{what} {end}}}")
        out.append(f'aim-comment{by}{{content:attr(in) " " attr(on) {end}}}')
    return FIXED + "\n" + "\n".join(out)


def fallback(font: str) -> str:
    serif = font.strip('"') in ("Times New Roman", "Cambria", "Georgia", "Garamond")
    mono = font.strip('"') in ("Courier New", "Consolas")
    twin = {"Calibri": "Carlito,", "Cambria": "Caladea,"}.get(font, "")
    return f"{font},{twin}" + (
        "Georgia,serif" if serif else "monospace" if mono else "Arial,sans-serif"
    )


def css_text(value: str) -> str:
    """The text a quoted value of the style block stands for."""
    return re.sub(r"\\(3c |.)", lambda m: "<" if m[1] == "3c " else m[1], value[1:-1])


def css_string(text: str) -> str:
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3c ")
    return f'"{text}"'


def counter(name: str) -> str:
    return "n-" + name.replace("/", "_")


def plain(d: dict[str, str]) -> str:
    return ";".join(
        f"{n}:{fallback(v) if n == 'font-family' else v}"
        for n, v in d.items()
        if not n.startswith("--")
    )


def floating(select: str, d: dict[str, str], out: list[str]) -> None:
    wrap = d["--wrap"].split(" ")
    across = d.get("--at", "column 0, paragraph 0").split(", ")[0].split(" ")
    right = across[1] == "right" or (across[1].endswith("pt") and float(across[1][:-2]) > 200)
    if wrap[0] in ("square", "tight", "through"):
        gap = next((w for w in wrap[1:] if w.endswith("pt")), "9pt")
        edge = "left" if right else "right"
        out.append(f"{select}{{float:{'right' if right else 'left'};margin-{edge}:{gap}}}")
    elif across[1] in ("center", "right"):
        out.append(
            f"{select}{{margin-left:auto{';margin-right:auto' if across[1] == 'center' else ''}}}"
        )


def table_rules(doc: Doc, out: list[str], normal: dict[str, str]) -> None:
    """Parts of table styles as selectors, weaker than any class."""
    top = ":is(thead>tr:first-child,table:not(:has(>thead))>tbody>tr:first-child)"
    end = "tbody>tr:last-child"
    forms = {}
    for t in doc.body.walk():
        if t.tag == "table" and (t.classes or t.get("style")):
            head = next((len(k.elements()) for k in t.elements() if k.tag == "thead"), 0)
            forms[t.get("class"), t.get("data-look"), head, t.get("style")] = t
    for (cls, look, head, style), t in forms.items():
        known = doc.styles.named("table")
        parts = {}
        for c in cls.split():
            for part in known[c].inner if c in known else []:
                parts.setdefault(part.head, {}).update(part.decls)
        own = dict(split_declarations(style))
        if own:
            parts.setdefault("all", {}).update(own)
        select = (
            "table"
            + (f'[class="{cls}"]' if cls else "")
            + (f'[data-look="{look}"]' if look else ":not([data-look])")
        )
        select += f'[style="{style}"]' if style else ":not([style])"
        select += ":has(>thead)" if head else ":not(:has(>thead))"
        on = look.split()
        first = "first-row" in on
        shift = 1 if first and not head else 0  # header row that stands in tbody
        inner = ":not(:last-child)" if "last-row" in on else ""
        odd = f"tbody>tr:nth-child(2n+{1 + shift}){inner}"
        even = f"tbody>tr:nth-child(2n+{2 + shift}){inner}"
        table = {
            "all": ("tr", "td"),
            "first-row": (top, "td"),
            "last-row": (end, "td"),
            "odd-rows": (odd, "td"),
            "even-rows": (even, "td"),
            "first-column": ("tr", "td:first-child"),
            "last-column": ("tr", "td:last-child"),
        }
        skip = 1 if "first-column" in on else 0
        inner = ":not(:last-child)" if "last-column" in on else ""
        table["odd-columns"] = ("tr", f"td:nth-child(2n+{1 + skip}){inner}")
        table["even-columns"] = ("tr", f"td:nth-child(2n+{2 + skip}){inner}")
        for v, vs in (("top", top), ("bottom", end)):
            for h in ("left", "right"):
                table[f"{v}-{h}"] = (vs, "td:first-child" if h == "left" else "td:last-child")
        switch = {
            "odd-rows": "banded-rows",
            "even-rows": "banded-rows",
            "odd-columns": "banded-columns",
            "even-columns": "banded-columns",
        }
        merged = any("rowspan" in c.attrs or "colspan" in c.attrs for c in t.walk())
        for part in REG["table_parts"]:
            if part not in parts:
                continue
            need = [switch.get(part, part)] if part != "all" else []
            if part.startswith(("top-", "bottom-")):
                v, h = part.split("-")
                need = [
                    "first-row" if v == "top" else "last-row",
                    f"{'first' if h == 'left' else 'last'}-column",
                ]
            if not set(need) <= set(on):
                continue
            row, col = table[part]
            if merged and "column" in part and t.get("id"):
                row, col = "tr", merged_cells(t, part)
            cells(out, select, row, col, parts[part], part, normal, top, end)


def merged_cells(t: Node, part: str) -> str:
    """Selector for the cells of a column part, counted by grid place."""
    places, widths, columns = grid(t)
    rows = rows_of(t)
    names = []
    for (y, x), cell in places.items():
        wide = int(cell.get("colspan") or 1)
        if (part == "first-column" and x == 1) or (part == "last-column" and x + wide > columns):
            row = rows[y - 1]
            holder = "thead" if row.up and row.up.tag == "thead" else "tbody"
            at = [r for r in rows if r.up is row.up].index(row) + 1
            nth = row.elements().index(cell) + 1
            names.append(f"#{t.get('id')}>{holder}>tr:nth-child({at})>td:nth-child({nth})")
    return ":is(" + ",".join(names) + ")"


def cells(out, select, row, col, d, part, normal, top, end) -> None:
    """One part of one form of table."""
    cell = f":where({select}) :where({row}>{col})"
    looks = {k: v for k, v in d.items() if k in ("background", "vertical-align", "writing-mode")}
    text = {k: v for k, v in d.items() if k in TEXT or k == "text-align"}
    line = d.get("--line")
    font = d.get("font-family", normal.get("font-family", ""))
    css = [plain(looks), plain(text)]
    if line or "font-family" in d:
        css.append("line-height:" + line_height(line or normal.get("--line", "1"), font))
    if part == "all":
        gaps = {**normal, **{k: v for k, v in d.items() if k.startswith("margin")}}
        box = [side(d, "padding", s) or ("5.4pt" if s in ("left", "right") else "0") for s in SIDES]
        bare = list(box)
        above, below = side(gaps, "margin", "top") or "0", side(gaps, "margin", "bottom") or "0"
        for i, gap in ((0, above), (2, below)):
            if gap != "0":
                box[i] = f"calc({'0pt' if box[i] == '0' else box[i]} + {gap})"
        css.append("padding:" + " ".join(box))
        out.append(f":where({select}) :where(td:has(>p)){{padding:{' '.join(bare)}}}")
    if joined := ";".join(c for c in css if c):
        out.append(f"{cell}{{{joined}}}")
    inner = {**text, **{k: v for k, v in d.items() if k.startswith("margin") and part == "all"}}
    if inner or line:
        height = f";line-height:{line_height(line, font)}" if line else ""
        out.append(
            f"p:where({cell.replace(':where(', ':is(')} *){{{(plain(inner) + height).strip(';')}}}"
        )
    one_row = part not in ("all", "first-column", "last-column", "odd-columns", "even-columns")
    one_col = "column" in part or part.startswith(("top-", "bottom-"))
    across, down = (
        d.get("--inside-h", d.get("border", "")),
        d.get("--inside-v", d.get("border", "")),
    )
    edge = {s: side(d, "border", s) for s in SIDES}

    def draw(r: str, c: str, name: str, value: str) -> None:
        if value:
            out.append(f":where({select}) :where({r}>{c}){{border-{name}:{value}}}")

    if one_row:
        draw(row, col, "top", edge["top"])
        draw(row, col, "bottom", edge["bottom"])
    else:
        draw(row, col, "top", across)
        draw(row, col, "bottom", across)
        draw(top, col, "top", edge["top"])
        draw(end, col, "bottom", edge["bottom"])
    if one_col:
        draw(row, col, "left", edge["left"])
        draw(row, col, "right", edge["right"])
    else:
        draw(row, col, "left", down)
        draw(row, col, "right", down)
        draw(row, f"{col}:first-child", "left", edge["left"])
        draw(row, f"{col}:last-child", "right", edge["right"])


# ---------------------------------------------------------- generated parts
def fill(text: str) -> str:
    """Canonical form, aim-engine, content policy and the last document hash."""
    doc = Doc(text)
    part = doc.part("style", "aim-engine")
    if part is not None:
        part.raw = engine_css(doc)
        part.attrs["data-of"] = f"{REG['spec_version']} {sha(engine_source(doc))[:16]}"
    raw = doc.script("aim-history+jsonl")
    if raw:
        log = [json.loads(line) for line in raw.split("\n")]
        units = Doc(canonical(doc)).units()
        if "doc_hash" in log[-1]:
            log[-1]["doc_hash"] = doc_hash(units)
        first = log[0]
        if "snapshot" in first:
            state = replay(Doc(canonical(doc)), log[1:])
            first["snapshot"] = projection(state).rstrip("\n").split("\n")
            first["doc_hash"] = doc_hash(state)
        doc.part("script", "application/aim-history+jsonl").raw = "\n".join(map(json_line, log))
    return canonical(doc)


# ------------------------------------------------------------- spec tables
SPEC = ROOT / "spec.md"
CSS_WORD = {"same": "same", "engine": "engine", "none": "no"}


def table(head: list[str], rows: list[list[str]]) -> str:
    """A Markdown table; a pipe inside a cell is escaped."""
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(c.replace("|", "\\|") for c in r) + " |" for r in lines)


def ticks(words: list[str]) -> str:
    return ", ".join(f"`{w}`" for w in words)


ANYWHERE = {
    "**text**": {"p", "pstyle", "tstyle", "look", "para", "text", "td", "part", "level"},
    "**paragraphs**": {"p", "pstyle", "look", "para", "part"},
}


def stands_on(carriers: list[str]) -> str:
    """Where a property may stand, with the two common sets by name."""
    left, out = list(carriers), []
    for name, group in ANYWHERE.items():
        if group <= set(left):
            out.append(name)
            left = [c for c in left if c not in group]
    if "table" in left and "tstyle" in left:  # names of table styles
        left.remove("table")
        out.append("part `all` of `@table`")
    return ", ".join([*out, *(REG["carriers"][c] for c in left)])


def spec_tables() -> str:
    """Appendix A of the spec, from the registry."""
    r, out = REG, []

    def part(title: str, *blocks: str) -> None:
        out.append("\n\n".join([f"### A.{len(out) + 1} {title}", *blocks]))

    part(
        "Parts of the body",
        table(["Part", "There", "Holds"], [[f"`{a}`", b, c] for a, b, c in r["file_order"]]),
    )
    part(
        "Elements",
        "`data-control*` stands for the attributes of form controls in A.3. "
        "`del` and `ins` occur in `aim-change` only.",
        table(
            ["Element", "Stands in", "Holds", "Attributes"],
            [
                [f"`{k}`", e["in"], e["holds"], ticks(e["attributes"])]
                for k, e in r["elements"].items()
            ],
        ),
    )
    part(
        "Attributes",
        table(
            ["Attribute", "Value", "Meaning"],
            [[f"`{k}`", a["value"], a["meaning"]] for k, a in r["attributes"].items()],
        ),
        "Attributes of form controls:",
        table(
            ["Attribute", "Value", "Meaning"],
            [[f"`{k}`", a["value"], a["meaning"]] for k, a in r["control_attributes"].items()],
        ),
    )
    orders = r["attribute_order"]
    part(
        "Order of attributes",
        table(
            ["On", "First, in this order"],
            [
                ["`html`", ticks(orders["html"])],
                ["`meta`, `script`", ticks(orders["meta"]) + "; " + ticks(orders["script"])],
                ["elements in a flow and in the text", ticks(orders["first"])],
                ["`a`", ticks(orders["a"])],
                ["`svg` and what is in it", ticks(["id", *orders["svg"]])],
                ["`aim-person`, `aim-change`, `aim-comment`, `aim-range`", ticks(orders["aim"])],
            ],
        ),
        "The others follow by name, those of form controls last in the order of A.3.",
    )
    part(
        "Values",
        "The patterns are regular expressions that fit the whole value. "
        "`[^\\W\\d_A-Z]` is a letter of any script that is not a capital of A to Z.",
        table(
            ["Name", "Pattern", "Meaning"],
            [[k, f"`{v['pattern']}`", v["meaning"]] for k, v in r["values"].items()],
        ),
    )
    groups = []
    for name, names in r["property_groups"].items():
        rows = []
        for n in names:
            d = r["properties"][n]
            on = stands_on(d["on"])
            grammar, word = d["grammar"], d["word"]
            if "page" in d:
                grammar += f"; `@page`: {d['page']['grammar']}"
                word += f"; `@page`: {d['page']['word']}"
            css = CSS_WORD[d["css"]]
            inherits = "yes" if d["inherits"] else ""
            rows.append([f"`{n}`", grammar, word, css, inherits, d["initial"], on])
        head = ["Property", "Value", "In Word", "CSS", "Inherits", "When not said", "Stands on"]
        groups += [f"**{name}**", table(head, rows)]
    part(
        "Properties",
        "The order of this table is the order of declarations. **CSS** says how a "
        "browser gets it: `same` means that the CSS property of this name does what "
        "Word does, `engine` that tools make rules for browsers from it, `no` that "
        "browsers do not show it. **Stands on**: **text** is short for the rules `p` and "
        "`h1` to `h6`, all kinds of styles and looks, paragraphs, `span`, `a`, `td`, "
        "parts of `@table` and levels of `@list`; **paragraphs** for the rules `p` and `h1` "
        "to `h6`, paragraph styles, looks, paragraphs, and parts of `@table`.",
        *groups,
        "**Patterns.** The value of each property fits its pattern as a whole. `<length>` "
        "and the other names in angle brackets are the values of A.5.",
        "```text\n"
        + "\n".join(f"{n}: {d['pattern']}" for n, d in r["properties"].items())
        + f"\nmargin in @page: {r['properties']['margin']['page']['pattern']}\n```",
    )
    cell = r["cell_properties"]
    part(
        "Properties of a cell",
        table(
            ["On `td` it belongs to", "Properties"],
            [
                ["the cell", ticks(cell["cell"])],
                ["its one paragraph", ticks(cell["paragraph"])],
                ["the text of that paragraph", ticks(cell["text"])],
            ],
        ),
    )
    part(
        "Parts of a table style",
        "In the order in which they apply, the later over the earlier.",
        table(
            ["Part", "In Word", "Cells"],
            [[f"`{k}`", f"`{a}`", b] for k, (a, b) in r["table_parts"].items()],
        ),
        table(
            ["Word in `data-look`", "In `w:tblLook`", "Switches on"],
            [[f"`{k}`", f"`{a}`", ticks(b.split(", "))] for k, (a, b) in r["table_looks"].items()],
        ),
    )
    part(
        "Built-in style names",
        "Classes whose name in Word is not the class with capital letters, and the "
        "others that Word brings along.",
        ", ".join(f"`{k}` {v}" for k, v in r["built_in_styles"].items()) + ".",
        "Words that are never the class of a style: " + ticks(r["reserved_classes"]) + ".",
    )
    part(
        "Page sizes and highlight colours",
        table(
            ["Size", "Width and height in points"],
            [[k, f"{w:g} by {h:g}"] for k, (w, h) in r["page_sizes"].items()],
        ),
        "Highlight colours: "
        + ", ".join(f"{k} `{v}`" for k, v in r["highlight_colours"].items())
        + ".",
    )
    part(
        "Fields",
        table(
            ["Field", "Result", "Meaning", "Switches"],
            [
                [k, a, b, " ".join(f"`{x}`" for x in c.split())]
                for k, (a, b, c) in r["fields"].items()
            ],
        ),
        "Written as links instead: "
        + ", ".join(f"{k} as {v}" for k, v in r["refused_fields"].items())
        + ".",
    )
    part(
        "References and form controls",
        table(
            ["`data-show`", "In Word", "Shows"],
            [[k if k[0] == "(" else f"`{k}`", f"`{a}`", b] for k, (a, b) in r["ref_shows"].items()],
        ),
        table(
            ["`data-control`", "In Word", "Meaning"],
            [[f"`{k}`", a, b] for k, (a, b) in r["controls"].items()],
        ),
    )
    part(
        "Kinds of change and range",
        table(
            ["`kind` of a change", "In Word", "Attributes", "Content"],
            [
                [k if k[0] == "(" else f"`{k}`", a, b, c]
                for k, (a, b, c) in r["change_kinds"].items()
            ],
        ),
        table(
            ["`kind` of a range", "In Word", "Needs"],
            [[f"`{k}`", a, b] for k, (a, b) in r["range_kinds"].items()],
        ),
    )
    h = r["history"]
    part(
        "Events",
        table(
            ["`kind`", "Fields", "May have", "Changes the document"],
            [
                [f"`{k}`", ticks(e["required"]), ticks(e["optional"]), e["changes_state"]]
                for k, e in h["events"].items()
            ],
        ),
        table(
            ["`action`", "Holds", "Undone by"],
            [[f"`{k}`", a, b] for k, (a, b) in h["actions"].items()],
        ),
        table(["`target`", "Is"], [[k, v] for k, v in h["targets"].items()]),
        f"`decision` is {ticks(h['decisions'])}. `origin` is {ticks(h['origins'])}; "
        "left out, it is `user`.",
    )
    s = r["security"]
    part(
        "Security lists",
        "Types of `script`: " + ticks(s["script_types"]) + ".",
        "Pictures: " + ticks(s["image_types"]) + ".",
        "Elements of a drawing: " + ticks(s["svg_elements"]) + ".",
        "Attributes of a drawing: " + ticks(s["svg_attributes"]) + ".",
        "Elements of an HTML block, besides those of a drawing: "
        + ticks(s["html_block_elements"])
        + ".",
        "Attributes of an HTML block, besides those of a drawing: "
        + ticks(s["html_block_attributes"])
        + ".",
        "Refused in the CSS of an HTML block: " + ticks(s["html_block_css_refused"]) + ".",
        table(["Limit on", "Is"], [[k, v] for k, v in s["limits"].items()]),
    )
    part(
        "Kinds of rules",
        table(
            ["Rule", "How many", "Holds", "In Word"],
            [[f"`{x['rule']}`", x["count"], x["holds"], x["word"]] for x in r["rules"]],
        ),
    )
    part(
        "Rules of the checker",
        "Codes marked `new` came with 0.6; `changed` ones mean something else than in "
        "0.5; the others kept their meaning.",
        table(
            ["Code", "Level", "Reports", ""],
            [
                [k, a, b, "" if c == "kept" else c]
                for k, (a, b, c) in sorted(r["lint_rules"].items())
            ],
        ),
    )
    part(
        "Rules that ended with 0.5",
        "Their codes are not used again.",
        table(["Code", "Why"], [[k, v] for k, v in r["retired_rules"].items()]),
    )
    return "\n\n".join(out)


def fresh_spec(text: str) -> str:
    """spec.md with its generated parts made again."""
    parts = {
        "note": "```text\n" + "\n".join(textwrap.wrap(REG["note"], 78)) + "\n```",
        "default-styles": "```css\n" + "\n".join(REG["default_styles"]) + "\n```",
        "tables": spec_tables(),
    }
    for name, body in parts.items():
        begin, end = f"<!-- BEGIN {name} (scripts/v06.py tables) -->", f"<!-- END {name} -->"
        head, _, rest = text.partition(begin)
        _, _, tail = rest.partition(end)
        assert rest and end in rest, name
        text = f"{head}{begin}\n{body}\n{end}{tail}"
    return text


def spec_examples(text: str) -> list[tuple[str, str]]:
    """(number, example) of every row of Appendix B."""
    appendix = text.partition("\n## Appendix B")[2]
    rows = re.findall(r"^\| ([A-L]\d+) \|.*\| (.+) \|$", appendix, re.M)
    return [(n, re.sub(r"^`+ ?| ?`+$", "", example)) for n, example in rows]


FRAME = """<!doctype html>
<html lang="en" data-aim="0.6">
<head>
<meta charset="utf-8">
<title>Example</title>
<meta http-equiv="Content-Security-Policy" content="@POLICY@">
<style id="styles">
@STYLES@
</style>
</head>
<body>
<main>
@BODY@
</main>
@REST@
</body>
</html>
"""
# What an example cannot have without the document around it: the other end of
# a reference, the rule of a class, the use of a rule, an id, the engine.
AROUND = {"H001", "S005", "V005", "V024", "V027", "R003", "R007", "S036", "S037", "S043", "S044"}
AROUND |= {"S045", "S046", "S049", "C001", "R005", "S040"}  # an example is on one line


def example_errors(example: str) -> list[tuple[str, int, str]]:
    """Rules that one example of the spec breaks by itself."""
    example = example.replace("\u21e5", "\t").replace("\u2026", "")
    body = [
        '<p id="k2ma">within thirty (30) days of receipt</p>',
        '<table id="t5cz"><tr><td>a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr></table>',
        '<p id="w9re">on time</p>',
    ]
    styles, rest = "main{--layout:15}", ""
    if example.startswith(("main{", "@", "p{", "h1{", ".")):
        styles = example
        if re.match(r"@list \w+/", example):
            styles = f'@list {re.split("[ /]", example)[1]}{{ 1{{--text:"%1."}} }}\n{example}'
    elif example.startswith(("<aim-", "<header", "<symbol")):
        tag = example[1:].split(" ")[0]
        holder = {
            "header": '<section id="page-parts">@</section>',
            "symbol": '<aim-assets><svg width="0" height="0">@</svg></aim-assets>',
        }.get(tag, f"<{tag}s>@</{tag}s>")
        if tag == "aim-comment" and 're="' in example:
            first = '<aim-comment id="m-1" in="k2ma" on="receipt" by="mk" at="2026-12-19T16:20Z">'
            holder = holder.replace("@", first + "Why?</aim-comment>@")
        rest = holder.replace("@", example)
    elif re.match(r"<(p|h[1-6]|table|figure|nav|aside|hr|aim-html|aim-keep)\b", example):
        body.append(example)
    else:
        body.append(f'<p id="ex01">{example}</p>')
    text = FRAME.replace("@POLICY@", REG["security"]["content_policy"])
    text = text.replace("@STYLES@", styles).replace("@BODY@", "\n".join(body))
    found = Check(text.replace("@REST@\n", rest + "\n" if rest else "")).found
    return [f for f in found if f[0] not in AROUND]


def broken_links(text: str) -> list[str]:
    """Links inside the spec that lead to no heading."""
    slugs = {
        re.sub(r"[^\w\- ]", "", h.lower().replace("`", "")).replace(" ", "-")
        for h in re.findall(r"^#+ (.+)$", text, re.M)
    }
    return [a for a in re.findall(r"\]\(#([^)]+)\)", text) if a not in slugs]


def wrong_twins() -> list[tuple[str, str, set[str]]]:
    """(code, name, codes found) for every entry of wrong.json."""
    out = []
    for entry in json.loads((FIXTURES / "wrong.json").read_text("utf-8")):
        text = (FIXTURES / entry["file"]).read_text("utf-8")
        if entry["find"] not in text:
            raise SystemExit(f"{entry['file']}: {entry['find']!r} is not there")
        twin = text.replace(entry["find"], entry["put"], 1)
        out.append((entry["code"], entry["file"], Check(twin).codes))
    return out


def main(argv: list[str]) -> int:
    command, files = (argv or ["check"])[0], [Path(a) for a in argv[1:]]
    bad = 0
    if command == "fill":
        for path in files:
            path.write_text(fill(path.read_text("utf-8")), "utf-8")
    elif command == "check":
        for path in files or sorted(FIXTURES.glob("*.aim")):
            found = Check(path.read_text("utf-8")).found
            bad += bool(found)
            print(path.name, "clean" if not found else "")
            for code, line, message in found:
                print(f"  {code} line {line}: {message}")
    elif command == "tables":
        text = fresh_spec(SPEC.read_text("utf-8"))
        SPEC.write_text(text, "utf-8")
        examples = spec_examples(text)
        for number, example in examples:
            for code, _, message in example_errors(example):
                bad += 1
                print(number, code, message)
        for address in broken_links(text):
            bad += 1
            print("no heading for", address)
        print(f"{len(examples)} examples, {bad} problems")
    elif command == "wrong":
        for code, name, codes in wrong_twins():
            bad += code not in codes
            print("ok  " if code in codes else "MISS", code, name, " ".join(sorted(codes)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
