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
import datetime
import hashlib
import io
import json
import os
import re
import sys
import textwrap
import zipfile
import zlib
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REG = json.loads((ROOT / "src/aimformat/registry-0.6.json").read_text("utf-8"))
FIXTURES = ROOT / "tests" / "fixtures" / "v06"
PROPS = REG["properties"]
ORDER = {name: i for i, name in enumerate(PROPS)}
VOID = set("area base br col embed hr img input link meta source track wbr".split())
HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
PARAGRAPHS = ("p", *HEADINGS)
FLOW = (*PARAGRAPHS, "table", "figure", "aside", "nav", "aim-html", "aim-keep")
MARKS = ("span", "b", "i", "u", "s", "sup", "sub")
INLINE = (*MARKS, "a", "br", "svg", "math")
STYLED = (*PARAGRAPHS, "table")
LISTS = ("aim-people", "aim-changes", "aim-comments", "aim-ranges")
SVG_NAMES = {n.lower(): n for n in REG["security"]["svg_elements"]}
SVG_ATTRS = {n.lower(): n for n in REG["security"]["svg_attributes"]}
COUNTED = r"[1-9]\d{0,4}"  # a number in an address
ADDRESS = re.compile(rf"([a-z][a-z0-9-]*)(?: r({COUNTED}))?(?: c({COUNTED}))?(?: b({COUNTED}))?")
PICTURE = re.compile(r"#(img-[0-9a-f]{6,64})")
INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff\ufffc]")
NOT_IN_CSS = re.compile("[\x00-\x1f\x7f-\xa0\xad\u2028\u2029]|" + INVISIBLE.pattern)
NOT_ALLOWED = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f]")
MOST = {name: most for name, (most, _) in REG["security"]["limits"].items()}
LONGEST = 80  # characters of a quote
NBSP = "\u00a0"
MARK = "\ufffc"  # stands for a picture or a mark without text


def _value_pattern(pattern: str) -> re.Pattern[str]:
    while m := re.search(r"<([a-z]+)>", pattern):
        pattern = pattern.replace(m[0], f"(?:{REG['values'][m[1]]['pattern']})")
    return re.compile(pattern)


VALUES = {name: _value_pattern(p["pattern"]) for name, p in PROPS.items()}
PAGE_MARGIN = _value_pattern(PROPS["margin"]["page"]["pattern"])
NAME = _value_pattern("<name>")
FITS = {
    name: re.compile(row["pattern"])
    for name, row in {**REG["attributes"], **REG["control_attributes"]}.items()
    if "pattern" in row
}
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
        self.places: tuple | None = None  # the grid of a table, once it is made
        self.rows: list[Node] = []  # and its rows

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
        """The declarations as they are written, right or wrong."""
        return split_declarations(self.get("style"))

    @property
    def look(self) -> dict[str, str]:
        """The declarations that fit their grammar, and nothing else. What is
        computed is computed from these."""
        return dict(sound(self.get("style")))

    def number(self, name: str, other: int = 1) -> int:
        """An attribute that counts, when it fits its pattern."""
        value = self.get(name)
        return int(value) if FITS[name].fullmatch(value) else other


class Broken(Exception):
    """The file cannot be read at all (S000)."""


# What damaged data can raise while it is read.
UNREADABLE = (
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
    RuntimeError,
    EOFError,
    zlib.error,
)


class TooMuch(ValueError):
    """A limit of the spec is exceeded (X010)."""


class _Builder(HTMLParser):
    """Strict: every element is closed, in order. The canonical form never
    relies on what an HTML parser would repair."""

    CDATA_CONTENT_ELEMENTS = ("script", "style", "aim-html")  # taken as they are

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#file", {}, 1)
        self.open = [self.root]
        self.notes: list[tuple[str, int, str]] = []

    def handle_starttag(self, tag, attrs, closed=False):
        line = self.getpos()[0]
        if len(self.open) >= MOST["elements inside each other"]:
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
        self.notes.append(("S007", self.getpos()[0], data[:40]))


def parse(text: str) -> tuple[Node, list[tuple[str, int, str]]]:
    builder = _Builder()
    builder.feed(text)
    builder.close()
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
    values = [attribute(name, node.attrs[name]) for name in attribute_order(node)]
    return "<" + " ".join([node.tag, *values]) + end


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
        return [open_tag(node), *node.raw.strip("\n").split("\n"), end]
    return [open_tag(node) + node.raw.strip("\n") + end]


def serialize(root: Node) -> str:
    page = root.elements()[0]
    head, body = page.elements()
    out = ["<!doctype html>", open_tag(page), "<head>"]
    for node in head.elements():
        if node.tag == "style":
            rules = Styles(node.raw).text().rstrip("\n").split("\n")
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


def carrier_of(node: Node | None) -> str:
    """The word for an element in the column "Stands on" of the properties."""
    tag = node.tag if node else ""
    return {
        **dict.fromkeys(PARAGRAPHS, "para"),
        "hr": "section",
        "a": "text",
        "span": "text",
        "aim-keep": "figure",
    }.get(tag, tag)


def shortest(words: list[str]) -> list[str]:
    """One to four values for the sides, in as few words as CSS allows."""
    top, right, bottom, left = four(" ".join(words))
    if left != right:
        return [top, right, bottom, left]
    if bottom != top:
        return [top, right, bottom]
    return [top, right] if right != top else [top]


def tidy(decls: list[tuple[str, str]], on: str) -> list[tuple[str, str]]:
    """The one spelling of the values of a rule or an element. What does not
    fit its grammar is left alone; the checker reports it."""
    d = dict(decls)
    if len(d) != len(decls) or not all(fits(n, v, on) for n, v in decls):
        return decls
    boxes = on in ("td", "table", "part", "figure")
    for name in ("padding", "border"):
        own = {s: d[f"{name}-{s}"] for s in SIDES if f"{name}-{s}" in d}
        if name == "padding" and boxes and own and (name in d or len(own) == 4):
            values = {s: own.get(s) or side(d, name, s) for s in SIDES}
            d[name] = " ".join(shortest(list(values.values())))
        elif name == "border" and name in d:
            for s in own:
                if own[s] == d[name]:
                    del d[f"{name}-{s}"]
            continue
        elif name == "border" and len(own) == 4 == list(own.values()).count(own["top"]):
            if on in ("table", "part"):
                continue  # there `border` draws the lines inside as well
            d[name] = own["top"]
        else:
            continue
        for s in own:
            del d[f"{name}-{s}"]
    if on != "page" and ("margin" in d or {"margin-top", "margin-bottom"} <= d.keys()):
        above, below = side(d, "margin", "top"), side(d, "margin", "bottom")
        d.pop("margin-top", None), d.pop("margin-bottom", None)
        d["margin"] = f"{above} 0 {below}" if above != below else f"{above} 0"
        if above == below == "0":
            d["margin"] = "0"
    for name in ("padding", "--border-gap", *(["margin"] if on == "page" else [])):
        if name in d:
            d[name] = " ".join(shortest(d[name].split(" ")))
    if "--wrap" in d:
        words = d["--wrap"].split(" ")
        far = [w for w in words if w[0] in ".0123456789"]
        rest = [w for w in words[1:] if w not in far]
        d["--wrap"] = " ".join([words[0], *(shortest(far) if far else []), *rest])
    if re.match(r"\d+ ", d.get("--columns", "")):
        d["--columns"] = d["--columns"].replace(" 36pt", "")
    size = re.fullmatch(r"([\d.]+)pt ([\d.]+)pt", d.get("size", ""))
    for name, (w, h) in REG["page_sizes"].items() if size else ():
        if sorted((float(size[1]), float(size[2]))) == sorted((w, h)):
            d["size"] = name + ("" if float(size[1]) == w else " landscape")
    if "--kind" in d and d["--kind"] == level_kind({"--text": d.get("--text", "")}):
        del d["--kind"]
    return list(d.items())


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


def fits(name: str, value: str, on: str = "") -> bool:
    """Whether a value is one that the property can have there."""
    pattern = PAGE_MARGIN if (name, on) == ("margin", "page") else VALUES.get(name)
    return bool(pattern and pattern.fullmatch(value))


@lru_cache(maxsize=4096)
def sound(text: str, on: str = "") -> tuple[tuple[str, str], ...]:
    """The declarations that fit their grammar."""
    return tuple(d for d in split_declarations(text) if fits(*d, on))


def join_declarations(items: list[tuple[str, str]]) -> str:
    ordered = sorted(items, key=lambda d: ORDER.get(d[0], len(ORDER)))
    return ";".join(f"{n}:{v}" for n, v in ordered)


class Rule:
    def __init__(self, head: str, body: str, line: int):
        self.head, self.line = head, line
        self.inner: list[Rule] = []
        self.decls: list[tuple[str, str]] = []  # as written
        self.good: dict[str, str] = {}  # those that fit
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
            self.good = dict(sound(body, "page" if self.kind == "page" else ""))

    def get(self, name: str) -> str:
        return self.good.get(name, "")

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
        self.with_selector: dict[str, list[int]] = {}  # places in ``rules``
        for i, r in enumerate(self.rules):
            for s in r.selectors:
                self.with_selector.setdefault(s, []).append(i)

    def text(self) -> str:
        return "".join(r.text() + "\n" for r in self.rules) + self.rest

    def tidy(self) -> None:
        """One spelling for every value; what is said by saying nothing goes."""
        for r in self.rules:
            on = {"rule": "main" if r.head == "main" else "para"}.get(r.kind, r.kind)
            r.decls = tidy(r.decls, on)
            for part in r.inner:
                part.decls = tidy(part.decls, "level" if r.kind == "list" else "part")
            if len(r.selectors) == 1 and self.sort_of(r.selectors[0]) == "pstyle":
                name = r.selectors[0][1:]
                element = self.element(name)
                needless = [("--based-on", element)]
                needless.append(("--next", name if element == "p" else "p"))
                r.decls = [d for d in r.decls if d not in needless]

    def of(self, selector: str) -> dict[str, str]:
        """What the rules with this selector say together."""
        out: dict[str, str] = {}
        for i in self.with_selector.get(selector, []):
            for name, value in self.rules[i].good.items():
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

    def rank(self, cls: str) -> int:
        """Place of a class in an attribute: words of the format, then the
        style, then the looks in the order of their rules."""
        if cls in REG["reserved_classes"] or cls in self.named("table"):
            return -1
        return self.with_selector.get("." + cls, [len(self.rules)])[0]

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
        out = dict(found[0].good)
        for r in lists[m[1] + m[2]].inner if m[2] and m[1] + m[2] in lists else []:
            if r.head == m[3]:
                out.update(r.good)
        return out


FLOWS = ("td", "aside", "figure", "header", "footer", "nav", "aim-keep")
HOLDS_TEXT = ("td", "aside", "figure", "aim-keep", "aim-comment", "aim-change", "ins", "del")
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
# A text and where each of its characters comes from: (address or change, number).
Seen = tuple[str, list[tuple[str, int]]]


def from_one(text: str, name: str) -> Seen:
    return text, [(name, i) for i in range(len(text))]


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


def first_text(node: Node) -> str:
    """The first text in a cell, note or row that has any."""
    if node.tag in ("tr", "table") or holds_blocks(node):
        return next(filter(None, map(first_text, node.elements())), "")
    return text_of(node)


def first_words(text: str, most: int = 40) -> str:
    """The beginning of a text, up to the end of a word."""
    if len(text) <= most:
        return text
    cut = text[: most + 1].rfind(" ")
    return text[:cut] if cut > 0 else text[:most]


def grid(table: Node) -> tuple[dict[tuple[int, int], Node], list[int], int]:
    """Place of every cell, width of every row, number of columns. Made row by
    row from the cells that still reach down, so it needs no more room than a
    row has columns; a row that is wider than a table can be ends there."""
    if table.places:
        return table.places
    rows, most = rows_of(table), MOST["columns of a table"]
    cells: dict[tuple[int, int], Node] = {}
    widths, down = [], {}  # down: column -> rows that its merged cell still covers
    for y, row in enumerate(rows, 1):
        x = 1 + int(row.look.get("--before", 0))
        mine: dict[int, int] = {}
        for cell in row.elements():
            while x in down:
                x += 1
            if x > most:
                break
            cells[(y, x)] = cell
            wide, high = cell.number("colspan"), cell.number("rowspan")
            mine |= {x + i: high for i in range(wide)}
            x += wide
        last = max([*down, *mine], default=x - 1)
        clash = bool(down.keys() & mine.keys())  # a wide cell over one from above
        widths.append(-1 if clash else last + int(row.look.get("--after", 0)))
        down = {c: n - 1 for c, n in {**down, **mine}.items() if n > 1}
    cols = sum(len(k.elements()) for k in table.elements() if k.tag == "colgroup")
    table.places = (cells, widths, cols or max(widths, default=0))
    return table.places


def rows_of(table: Node) -> list[Node]:
    if not table.rows:
        parts = [k.elements() if k.tag == "thead" else [k] for k in table.elements()]
        table.rows = [r for part in parts for r in part if r.tag == "tr"]
    return table.rows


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

    def table(self, name: str) -> Node | None:
        """The table with an id, or the one with the rows, cells or columns that
        a pending change adds."""
        node = self.ids.get(name)
        if node is not None and node.tag == "aim-change":
            node = node.elements()[0] if [k.tag for k in node.elements()] == ["table"] else None
        return node if node is not None and node.tag == "table" else None

    def at(self, address: str) -> Node | None:
        """The element an address names; None when there is none."""
        m = ADDRESS.fullmatch(address)
        node = self.ids.get(m[1]) if m else None
        if not m or node is None:
            return None
        if m[2] or m[3]:
            node = self.table(m[1])
            if node is None:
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

    def first(self, address: str) -> str:
        """The first text of what an address names; of a row or a column, that
        of its first cell with text."""
        node, m = self.at(address), re.fullmatch(r"\S+ c(\d+)", address)
        if not m or node is None or node.tag != "table":
            return first_text(node) if node is not None else ""
        column = [c for (_, x), c in sorted(grid(node)[0].items()) if x == int(m[1])]
        return next(filter(None, map(first_text, column)), "")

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
        part, out = self.part("aim-assets"), {}
        for n in part.walk() if part else ():
            if n.tag == "symbol":
                out[n.get("id")] = f"{n.get('id')} sha256:{picture_hash(n)} {n.get('viewBox')}"
        return out

    def changes_hash(self, until: str = "~") -> str:
        """Hash of the pending changes made up to a time, and of their authors."""
        changes = [n for n in self.entries("aim-changes") if n.get("at") <= until]
        authors = {n.get("by") for n in changes}
        people = [n for n in self.entries("aim-people") if n.get("id") in authors]
        return "sha256:" + sha("".join(inline([n]) + "\n" for n in [*people, *changes]))


PART_TAGS = {"main": "<main>", "page-parts": '<section id="page-parts">'}


def picture_hash(symbol: Node) -> str:
    """SHA-256 of the bytes of a picture, or of the markup of a drawing."""
    data = picture_bytes(symbol)
    return sha(inline(symbol.kids, True) if data is None else data)


def picture_bytes(symbol: Node) -> bytes | None:
    """The bytes of a stored picture; None for a drawing."""
    inner = symbol.elements()
    if [n.tag for n in inner] != ["image"]:
        return None
    try:
        return base64.b64decode(inner[0].get("href").partition(";base64,")[2], validate=True)
    except ValueError:
        return b""


def projection(units: list[tuple[str, str, str]], pictures: dict[str, str]) -> str:
    """The text whose SHA-256 is the document hash."""
    out, open_part, source = [], "", []
    for part, target, lines in units:
        if part != open_part or part == "datalist":
            if open_part and open_part != "datalist":
                out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
            if part and part != "datalist":
                out.append(PART_TAGS.get(part, f"<{part}>"))
            open_part = part
        if target == "aim:styles":
            lines = f'<style id="styles">\n{lines}\n</style>'
        (source if target == "aim:source" else out).append(lines)
    if open_part and open_part != "datalist":
        out.append("</section>" if open_part == "page-parts" else f"</{open_part}>")
    named = sorted(set(PICTURE.findall("\n".join(out))))
    out += [pictures[key] for key in named if key in pictures]
    return "\n".join([*out, *source]) + "\n"


def doc_hash(units: list[tuple[str, str, str]], pictures: dict[str, str]) -> str:
    return "sha256:" + sha(projection(units, pictures))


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
        lacking = REG["refused_fields"][word][1].split()
        own = re.sub(r" \\\* MERGEFORMAT\b", "", code)
        return "" if any(f" {switch}" in own for switch in lacking) else "V030"
    return "" if word in REG["fields"] else "V032"


# -------------------------------------------------------------------- rules
class Check:
    """All rules over one document. ``found`` holds (code, line, message)."""

    def __init__(self, text: str):
        self.found: list[tuple[str, int, str]] = []
        self.text, self.lines = text, text.split("\n")
        if len(text.encode()) > MOST["file"]:
            self.say("X010", 0, "file too large")
            return
        try:
            self.doc = doc = Doc(text)
        except TooMuch as e:
            self.say("X010", 0, str(e))
            return
        except (Broken, ValueError) as e:  # ValueError: a character reference of 5,000 digits
            self.say("S000", 0, str(e))
            return
        self.found += doc.notes
        for n in doc.html.walk():
            if n.tag == "table":
                if sum(u.tag == "table" for u in up(n)) == MOST["tables inside each other"]:
                    self.say("X010", n.line, "a table is nested too deep")
        if m := NOT_ALLOWED.search(text):
            self.say("S050", text.count("\n", 0, m.start()) + 1, repr(m[0]))
        self.used: set[str] = set()
        self.lane: dict[str, Node] = {}  # the pending changes by id
        self.new_ones: list[Node] = []  # changes that add blocks to main
        self.order = {id(n): i for i, n in enumerate(doc.body.walk())}
        self.kid_at = {id(k): i for n in doc.body.walk() for i, k in enumerate(n.kids)}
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
        head, seen = doc.head.elements(), []
        for n in head:
            if n.tag == "meta":
                key = self.meta(n)
            elif n.tag not in ("title", "style", "script"):
                self.say("S029", n.line, n.tag)
                continue
            else:
                key = n.tag
            if key in seen:
                self.say("S030" if key == "aim-note" else "S013", n.line, key)
            seen.append(key)
        for key, code in (("charset", "S003"), ("title", "S004"), ("policy", "X007")):
            if key not in seen:
                self.say(code, doc.head.line)
        if [head_rank(n) for n in head] != sorted(map(head_rank, head)):
            self.say("S014", doc.head.line, "in the head")
        order = [row[0] for row in REG["file_order"]]
        last, seen = -1, set()
        for n in doc.body.elements():
            key = {"section": "section#page-parts", "style": "style#aim-engine"}.get(n.tag, n.tag)
            if n.tag == "script":
                key = f"script {n.get('type')}"
            if n.tag in ("script", "style") and key not in order:
                continue  # reported by the walk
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
        if any(isinstance(k, str) and k.strip() for k in doc.root.kids):
            self.say("S028", 1)

    def meta(self, n: Node) -> str:
        """Which of the closed list of ``meta`` elements this one is."""
        names, value = set(n.attrs), n.get("content")
        if names == {"charset"}:
            if n.get("charset") != "utf-8":
                self.say("S003", n.line)
            return "charset"
        if names == {"http-equiv", "content"}:
            if n.get("http-equiv") == "Content-Security-Policy":
                if value != REG["security"]["content_policy"]:
                    self.say("X007", n.line)
                return "policy"
        elif names == {"name", "content"} and (head_rank(n)[0] < 50 or n.get("name")[9:]):
            if n.get("name") == "aim-note" and value != REG["note"]:
                self.say("S030", n.line, value[:40])
            if head_rank(n)[0] < 50 or n.get("name").startswith("property:"):
                return n.get("name")
        self.say("X011", n.line, " ".join(f"{a}={v}" for a, v in n.attrs.items())[:80])
        return str(id(n))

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
        styles, ranks = self.doc.styles, [4]
        for s in rule.selectors:
            if s not in PARAGRAPHS and not (s.startswith(".") and NAME.fullmatch(s[1:])):
                self.say("V021", rule.line, s)
                return 4
            sort = styles.sort_of(s)
            ranks = [] if s is rule.selectors[0] else ranks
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
            for name in ("--based-on", "--next", "--link"):
                other = rule.get(name)
                if other and other not in (*PARAGRAPHS, "none"):
                    self.used.add(other)
                    if not styles.of("." + other):
                        self.say("V005", rule.line, f"{name}:{other}")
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
            if rule.kind == "list" and "/" not in rule.name and not inner.get("--text"):
                self.say("V006", rule.line, f"{rule.head} {inner.head} has no --text")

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
            elif not fits(name, value, carrier):
                self.say("V008", line, f"{name}:{value[:60]}")
        names = [n for n, _ in decls]
        if len(names) != len(set(names)):
            self.say("V006", line, "a property twice in one rule")

    # --------------------------------------------------------- vocabulary
    def vocabulary(self) -> None:
        """One walk over every element, wherever it stands: main, headers,
        changes, comments, pictures, formulas, HTML blocks. What is not in
        the closed lists for its place is reported."""
        doc, sec = self.doc, REG["security"]
        for n in doc.html.walk():
            above = [u.tag for u in up(n)]
            self.addresses(n)
            texts = [k for k in n.kids if isinstance(k, str)]
            if m := NOT_ALLOWED.search("".join([*texts, *(v or "" for v in n.attrs.values())])):
                self.say("S050", n.line, repr(m[0]))
            if n.tag in FORBIDDEN:
                self.say("X001", n.line, n.tag)
            elif n.tag == "script":
                if above[0] != "body" or n.get("type") not in sec["script_types"]:
                    data = n.get("type").startswith("text/") and "javascript" not in n.get("type")
                    self.say("S010" if data and above[0] == "body" else "X004", n.line)
            elif n.tag == "style" and (above[0], n.get("id")) not in (
                ("head", "styles"),
                ("body", "aim-engine"),
            ):
                self.say("X005", n.line)
            elif n.tag == "meta" and above[0] != "head":
                self.say("X011", n.line)
            elif "math" in above:
                self.listed(n, sec["mathml_elements"], sec["mathml_attributes"], "V002", "V003")
                if any(texts) and n.tag not in ("mi", "mn", "mo", "mtext", "ms"):
                    self.say("S008", n.line, n.tag)
                elif n.elements() and n.tag in ("mi", "mn", "mo", "mtext", "ms"):
                    self.say("S042", n.line, f"an element in <{n.tag}>")
            elif "symbol" in above:
                self.listed(n, sec["svg_elements"], sec["svg_attributes"], "X009", "X009")
            else:
                self.place(n, above[0] if above else "")
                self.values(n)

    def listed(self, n: Node, tags: list[str], names: list[str], tag: str, name: str) -> None:
        if n.tag not in tags:
            self.say(tag, n.line, f"<{n.tag}>")
        for a in n.attrs:
            if a not in names:
                self.say(name, n.line, f"{a} on <{n.tag}>")

    def place(self, n: Node, above: str) -> None:
        """An element of the document: known, where it may stand, with
        attributes it may have, and text only where text belongs."""
        known = REG["elements"].get(n.tag)
        if above in LISTS and [n.tag] != REG["elements"][above]["children"]:
            self.say("P001", n.line, f"<{n.tag}> in <{above}>")
        if n.tag in OTHER_ELEMENTS or (n.tag == "hr" and "class" not in n.attrs):
            self.say("V026", n.line, f"<{n.tag}>")
            return
        if known is None:
            self.say("X009" if n.tag in SVG_NAMES.values() else "V002", n.line, n.tag)
            return
        if n.tag in ("ins", "del") and not any(u.tag == "aim-change" for u in up(n)):
            self.say("V026", n.line, f"<{n.tag}> outside a change")
        elif above in REG["elements"] and above not in ("head", "body"):
            holds = REG["elements"][above]["children"]
            if n.up is not None and n.up.up is not None and n.up.up.tag == "aim-assets":
                holds = ["symbol"]
            fits = {t for name in holds for t in REG["children"].get(name, [name])}
            change = {"ins", "del"} if any(u.tag == "aim-change" for u in up(n)) else set()
            if n.tag not in fits | (change if "text" in holds else set()):
                self.say("S042", n.line, f"<{n.tag}> in <{above}>")
        if not {"text", "words"} & set(known["children"]) and n.tag != "aim-html":
            if any(isinstance(k, str) and k.strip() for k in n.kids):
                self.say("S008", n.line, n.tag)
        allowed = set(known["attributes"])
        if "data-control*" in allowed:
            allowed |= set(REG["control_attributes"])
        for a in n.attrs:
            if a not in allowed:
                self.say("V003", n.line, f"{a} on <{n.tag}>")
        if n.tag == "aim-html":
            self.html_block(n)

    def addresses(self, n: Node) -> None:
        """No handlers, and no address that runs or loads something."""
        for a, value in n.attrs.items():
            bare = re.sub(r"[\s\x00-\x20]", "", value or "").lower()
            if a.startswith("on") and len(a) > 2:
                self.say("X002", n.line, a)
            elif a in ("href", "src") and not bare.startswith("data:image/"):
                if re.match("(javascript|vbscript|data):", bare):
                    self.say("X003", n.line, bare[:40])
        if n.tag == "a" and "href" in n.attrs and (bad := link_error(n.get("href"))):
            self.say("V009", n.line, bad)
        if n.tag == "use" and not any(u.tag == "symbol" for u in up(n)):
            if not PICTURE.fullmatch(n.get("href")):
                self.say("V009", n.line, n.get("href")[:40])

    def values(self, n: Node) -> None:
        """Attribute values, classes, style and field code of one element."""
        carrier = carrier_of(n)
        if n.tag != "aim-change":
            self.declarations(n.style, carrier, n.line)
            for name, value in n.style if carrier == "text" else ():
                if mark := AS_MARK.get((name, value)):
                    self.say("V026", n.line, f"{name}:{value} is written <{mark}>")
        use = n.look.get("--list", "none")
        if use != "none" and self.doc.styles.level(use) is None:
            self.say("V024", n.line, use)
        for a in n.attrs.keys() & FITS.keys() - {"at"}:
            pattern, value = FITS[a].pattern, n.get(a)
            if a in ("width", "height") and n.tag == "svg":
                pattern = "0" if n.up.tag == "aim-assets" else REG["values"]["size"]["pattern"]
            if not re.fullmatch(pattern, value) or (a == "data-date" and not a_day(value)):
                self.say("V003", n.line, f"{a}={value[:60]!r}")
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
                    if name in PROPS and name != "--look" and carrier not in PROPS[name]["on"]:
                        self.say("V013", n.line, f"{cls} sets {name} on <{n.tag}>")
        if n.tag == "hr" and n.classes[:1] != ["section"]:
            self.say("S049", n.line, n.get("class"))

    # -------------------------------------------------------------- flows
    def check_flow(self, node: Node, where: str) -> None:
        """The members of a flow and what they hold, recursively."""
        for kid in node.elements():
            if where in ("main", "new") and "id" not in kid.attrs:
                self.say("S043", kid.line, f"<{kid.tag}>")
            if kid.tag in ("header", "footer") and where == "part":
                self.check_flow(kid, "header")
            elif kid.tag == "hr":
                if where not in ("main", "new"):
                    self.say("S049", kid.line, "section break inside something")
            elif kid.tag in PARAGRAPHS:
                self.check_text(kid)
            elif kid.tag == "table":
                self.check_table(kid)
            elif kid.tag in ("figure", "aside", "nav", "aim-keep"):
                if kid.tag == "aside" and where not in ("main", "new"):
                    self.say("S044", kid.line, "a note stands in main")
                self.either(kid)
            if where in ("main", "part") and kid.tag != "aim-html" and self.lines_differ(kid):
                self.say("S040", kid.line, f"<{kid.tag}>")
        if any(isinstance(k, str) and k.strip() for k in node.kids):
            self.say("S041" if holds_blocks(node) else "S008", node.line, node.tag)

    def lines_differ(self, block: Node) -> bool:
        """A block takes as many lines as the canonical form gives it."""
        want = block_lines(block)
        have = self.lines[block.line - 1 : block.line - 1 + len(want)]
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
        if max(columns, *widths, 0) > MOST["columns of a table"]:
            self.say("X010", table.line, f"{max(columns, *widths)} columns")
        parts = [k.elements() for k in table.elements() if k.tag == "thead"]
        parts.append([k for k in table.elements() if k.tag == "tr"])
        for rows in parts:
            for left, row in zip(range(len(rows), 0, -1), rows, strict=True):
                if any(cell.number("rowspan") > left for cell in row.elements()):
                    self.say("S047", row.line, "a merged cell reaches out of its rows")
        for y, w in enumerate(widths, 1):
            if w != columns:
                fills = f"fills {w} of {columns} columns" if w >= 0 else "has cells over each other"
                self.say("S047", table.line + y, f"row {y} {fills}")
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
        if len(raw.encode()) > MOST["HTML block"]:
            self.say("X010", node.line, "HTML block too large")
            return
        body = re.fullmatch(
            r'<div><template shadowrootmode="open">(.*)</template></div>', raw, re.S
        )
        if not body or not node.get("aria-label"):
            self.say("X008", node.line, "one div with a shadow root, and a description")
            return
        if not BLOCK_MARKUP.fullmatch(body[1]):
            self.say("X008", node.line, "a tag that is not written out: quotes, one space")
            return
        try:
            tree, notes = parse(body[1])
        except (Broken, ValueError) as e:
            self.say("X010" if isinstance(e, TooMuch) else "X008", node.line, str(e))
            return
        for code, _, message in notes:
            self.say("X008", node.line, f"{code} {message}")
        usable = can_be_used(tree)
        for n in list(tree.walk())[1:]:
            inside = "svg" in {u.tag for u in up(n)}
            tags = sec["svg_elements" if inside else "html_block_elements"]
            names = {*sec["html_block_attributes"], *sec["svg_attributes"]}
            if n.tag not in tags and n.tag != "style":
                self.say("X008", node.line, f"<{n.tag}>")
            for a in n.attrs.keys() - names:
                self.say("X008", node.line, f"{a} on <{n.tag}>")
            if bad := outside(n, usable):
                self.say("X008", node.line, bad)
            css = n.raw if n.tag == "style" else n.get("style")
            if bad := refused_css(css):
                self.say("X008", node.line, f"in CSS: {bad}")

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
                here = next((numbers[id(u)] for u in up(n) if id(u) in numbers), [])
                want = shown_reference(n.get("data-show"), target, numbers.get(id(target)), here)
                if want is not None and text_of(n) != want:
                    self.say("R005", n.line, f"{text_of(n)!r} should be {want!r}")

    def people(self) -> None:
        known = {n.get("id") for n in self.doc.entries("aim-people")}
        for tag in ("aim-changes", "aim-comments"):
            for n in self.doc.entries(tag):
                if n.get("by") not in known:
                    self.say("R007", n.line, n.get("by"))
                if "at" in n.attrs and not is_time(n.get("at")):
                    self.say("P013", n.line, n.get("at"))

    # -------------------------------------------------- places and changes
    def guard(self, n: Node, address: str, name: str) -> None:
        """An address that counts carries the first words of what it names."""
        have, text = n.attrs.get(name), self.doc.first(address)
        if (" " in address) != (have is not None):
            missing = "missing" if have is None else "needless"
            self.say("R008", n.line, f"{address}: {name} {missing}")
        elif have is not None and not text.startswith(have):
            self.say("R001", n.line, f"{address} begins {first_words(text)!r}")
        elif have == "" != text or len(have or "") > LONGEST:
            self.say("R008", n.line, f"{address}: {name} should be {first_words(text)!r}")

    def locate(self, n: Node, text: str, words: str, nth: str, pos: str) -> tuple | None:
        """Start and end of a place in a text."""
        if any(v and not FITS[a].fullmatch(v) for a, v in (("n", nth), ("pos", pos))):
            return None  # V003
        if pos:
            if int(pos) > len(text):
                self.say("R004", n.line, pos)
                return None
            return int(pos), int(pos)
        if not words:
            self.say("R008", n.line, "neither words nor a number")
            return None
        starts = [m.start() for m in re.finditer(f"(?={re.escape(words)})", text)]
        if not starts or (nth and int(nth) > len(starts)):
            self.say("R001", n.line, words[:60])
            return None
        if (len(starts) > 1) != bool(nth):
            self.say("R002", n.line, words[:60])
        at = starts[int(nth or 1) - 1]
        return at, at + len(words)

    def spot(self, n: Node, address: str, words: str, nth: str, pos: str) -> tuple | None:
        """Start and end of a place in the text of a block of the document."""
        block = self.doc.at(address)
        if block is None or self.proposed_in(block):
            missing = block is not None or address.split(" ")[0] not in self.doc.ids
            self.say("R003" if missing else "R006", n.line, address)
            return None
        return self.locate(n, text_of(block), words, nth, pos)

    def together(self, n: Node) -> bool:
        """The attributes of an entry are those of its kind, and all are there."""
        rules, kind = REG["together"], n.get("kind") or "(words)"
        rows = [r[1:] for r in rules["rows"] if r[0] == n.tag and r[1] in ("", kind)]
        allowed = {*rules["always"][n.tag], *rules["kinds"].get(kind, [])}
        if "data-control*" in allowed:
            allowed |= REG["control_attributes"].keys()
        code = "P020" if n.tag == "aim-change" else "R008"
        if "id" not in n.attrs:
            self.say("P002", n.line, f"<{n.tag}> without an id")
        have = n.attrs.keys()
        beside = {"end": {"to", "in"}, "end-n": {"end"}, "was": {"pos"}}
        if n.tag != "aim-change":  # there the content is the quote
            beside["n"] = {"on"}
        for part, whole in beside.items():
            if part in have and not whole & have:
                self.say("R008", n.line, f"`{part}` without `{' or '.join(sorted(whole))}`")
        guard = " " in n.get("to")  # there `end` is the guard of the address
        for a, b in (("pos", "n"), ("end-pos", "end-n"), *([] if guard else [("end-pos", "end")])):
            if {a, b} <= have:
                self.say("R008", n.line, f"`{a}` and `{b}` at once")
        for _, needs, may in rows:
            if set(needs) <= n.attrs.keys():
                more = sorted(n.attrs.keys() - allowed - {*needs, *may})
                empty = [a for a in n.attrs if not n.get(a) and a not in ("on", "end", "done")]
                if more or empty:
                    self.say(code, n.line, f"{kind}: {' '.join([*more, *empty])}")
                return not more
        self.say(code, n.line, f"{kind} needs {' or '.join(' '.join(r[1]) for r in rows)}")
        return False

    # ------------------------------------------------ what a change works on
    def proposed_in(self, node: Node | None) -> str:
        """The pending change that holds a node, by id."""
        around = [node, *up(node)] if node is not None else []
        return next((u.get("id") for u in around if u.tag == "aim-change"), "")

    def bases(self, change: Node) -> list[Node]:
        """The changes that one builds on, the nearest first."""
        out, step = [], self.lane.get(change.get("base"))
        while step is not None and len(out) < MOST["changes that build on each other"]:
            out.append(step)
            step = self.lane.get(step.get("base"))
        return out

    def row_of_things(self, n: Node) -> list[Node] | None:
        """The things from ``of`` to ``to``: blocks, rows, or the cells between
        two corners; None when they do not follow each other in one place."""
        doc, first = self.doc, self.doc.at(n.get("of"))
        last = doc.at(n.get("to")) if n.get("to") else first
        a, b = (ADDRESS.fullmatch(n.get(k) or n.get("of")) for k in ("of", "to"))
        if first is None or last is None or not a or not b:
            return None
        counts = [[bool(m[2]), bool(m[3]), bool(m[4])] for m in (a, b)]
        if counts[0] != counts[1] or (any(counts[0]) and a[1] != b[1]):
            return None  # a row to a column, or to a block outside
        if (a[2] or a[3]) and not a[4]:
            table = doc.table(a[1])
            top, end = int(a[2] or 1), int(b[2] or MOST["file"])
            if not a[3]:
                return rows_of(table)[top - 1 : end] or None
            left, right = int(a[3]), int(b[3])
            cells = grid(table)[0].items()
            return [c for (y, x), c in cells if top <= y <= end and left <= x <= right] or None
        if first.up is not last.up or first.up is None:
            return None
        kids = first.up.kids[self.kid_at[id(first)] : self.kid_at[id(last)] + 1]
        return [k for k in kids if isinstance(k, Node)] or None

    def next_block(self, block: Node, step: int = 1) -> Node | None:
        """The neighbour of a block in its flow."""
        at = self.kid_at[id(block)] + step
        while block.up and 0 <= at < len(block.up.kids):
            if isinstance(kid := block.up.kids[at], Node):
                return kid
            at += step
        return None

    def after_join(self, block: Node) -> Node | None:
        """The paragraph that goes on in this one when its mark is deleted."""
        after = self.next_block(block)
        while after and (after.tag == "aside" or after.tag == "figure" and "--wrap" in after.look):
            after = self.next_block(after)
        return after if after and after.tag in PARAGRAPHS else None

    def touches(self, change: Node, address: str) -> bool:
        """Whether a change does something to what an address names."""
        block = self.doc.at(address)
        if change.get("in") == address or self.proposed_in(block) == change.get("id"):
            return True
        if not change.get("of") or block is None:
            return False
        things = self.row_of_things(change) or []
        if change.get("kind") == "join" and things and things[0].tag in PARAGRAPHS:
            things = [*things, self.after_join(things[0])]
        around = [block, *up(block)]
        return any(t is u for t in things for u in around)

    def seen_after(self, change: Node | None, address: str) -> Seen | None:
        """The text of a block when a change and all it builds on are accepted;
        None when it is gone, without a change the text of the document."""
        chain = [change, *self.bases(change)] if change is not None else []
        i = next((i for i, c in enumerate(chain) if (id(c), address) in self.seen), len(chain))
        if i < len(chain):
            text = self.seen[id(chain[i]), address]
        else:
            if (0, address) not in self.seen:
                block = self.doc.at(address)
                here = from_one(text_of(block), address) if block is not None else None
                self.seen[0, address] = here
            text = self.seen[0, address]
        for c in reversed(chain[:i]):
            text = self.seen[id(c), address] = self.settled(c, address, text)
        return text

    def settled(self, c: Node, address: str, text: Seen | None) -> Seen | None:
        """What accepting one change makes of the text of one block."""
        kind, name, block = c.get("kind"), c.get("id"), self.doc.at(address)
        base = next(iter(self.bases(c)), None)
        if kind == "add" and self.proposed_in(block) == name:
            return from_one(text_of(block), name)
        if kind == "split":
            whole = self.seen_after(base, c.get("in"))
            place = whole and self.quiet(c, whole[0], c.get("on"))
            if place and address == c.get("in"):
                return whole[0][: place[1]], whole[1][: place[1]]
            if place and self.proposed_in(block) == name:
                return whole[0][place[1] :], whole[1][place[1] :]
        if kind in ("delete", "join") and block is not None:
            things = self.row_of_things(c) or []
            if kind == "delete" and any(t is u for t in things for u in [block, *up(block)]):
                return None
            next_one = self.after_join(things[0]) if kind == "join" and things else None
            if next_one is not None and next_one is block:
                return None
            if next_one is not None and things[0] is block and text:
                more = self.seen_after(base, next_one.get("id"))
                return (text[0] + more[0], text[1] + more[1]) if more else text
        if kind or c.get("in") != address or text is None:
            return text
        old, new, at = "", [], 0
        for tag, piece in self.quoted(c):
            if tag != "ins":
                old += piece
        place = self.quiet(c, text[0], old)
        if place is None:
            return text
        at, fresh = place[0], 0
        for tag, piece in self.quoted(c):
            if tag == "ins":
                new += [(ch, (name, fresh + i)) for i, ch in enumerate(piece)]
                fresh += len(piece)
                continue
            if tag != "del":
                new += zip(piece, text[1][at : at + len(piece)], strict=True)
            at += len(piece)
        said = "".join(ch for ch, _ in new)
        return (
            text[0][: place[0]] + said + text[0][place[1] :],
            [*text[1][: place[0]], *(o for _, o in new), *text[1][place[1] :]],
        )

    def quiet(self, n: Node, text: str, words: str) -> tuple | None:
        """``locate`` for a change that is checked and reported by itself."""
        found = self.found
        self.found = []
        place = self.locate(n, text, words, n.get("n"), n.get("pos"))
        self.found = found
        return place

    def quoted(self, n: Node) -> list[tuple[str, str]]:
        """The content of a change of words as (tag, text), without its notes."""
        kids = [k for k in n.kids if isinstance(k, str) or k.tag != "aside"]
        return [(k.tag if isinstance(k, Node) else "", text_of(wrap(k))) for k in kids]

    # ---------------------------------------------------------- the changes
    def changes(self) -> None:
        doc, taken, moved = self.doc, {}, {}
        entries = [n for n in doc.entries("aim-changes") if n.tag == "aim-change"]
        self.lane = {n.get("id"): n for n in entries}
        self.seen: dict[tuple[int, str], Seen | None] = {}
        self.edits: list[tuple[Node, str, list]] = []
        self.broken = self.circles()
        for n in entries:
            kind = n.get("kind") or "(words)"
            if "kind" in n.attrs and n.get("kind") not in set(REG["change_kinds"]) - {"(words)"}:
                self.say("P003", n.line, kind)
                continue
            if not self.together(n):
                continue
            if n.get("base") and n.get("base") not in self.lane:
                self.say("P022", n.line, n.get("base"))
                continue
            if n.get("id") in self.broken:
                self.say(self.broken[n.get("id")], n.line, f"the bases of {n.get('id')}")
                continue
            if "from" in n.attrs:
                self.moved_words(n, moved)
            self.one_change(n, kind)
            if kind in ("delete", "format", "move", "join") and n.get("of"):
                self.once(n, kind, taken)
        self.no_two_on_the_same()

    def circles(self) -> dict[str, str]:
        """Changes whose bases lead back to themselves (P015) or are too many
        (X010), and those that build on them."""
        depth: dict[str, int] = {}
        bad: set[str] = set()
        for name in self.lane:
            path: dict[str, None] = {}
            step = name
            while step in self.lane and step not in depth and step not in bad and step not in path:
                path[step] = None
                step = self.lane[step].get("base")
            if step in path or step in bad:
                bad |= path.keys()
                continue
            for step in reversed(path):
                depth[step] = depth.get(self.lane[step].get("base"), 0) + 1
        most = MOST["changes that build on each other"]
        return dict.fromkeys(bad, "P015") | {k: "X010" for k, deep in depth.items() if deep > most}

    def moved_words(self, n: Node, moved: dict[str, str]) -> None:
        """Words that were moved: this insertion names the deletion."""
        other = self.lane.get(n.get("from"))
        gone = {t for t, _ in self.quoted(other)} - {""} if other is not None else set()
        come = {t for t, _ in self.quoted(n)} - {""}
        if other is None or other.get("kind") or gone != {"del"} or come != {"ins"}:
            self.say("P022", n.line, f"from {n.get('from')}: no words that move")
        elif n.get("from") in moved:
            self.say("P018", n.line, f"{moved[n.get('from')]} moves the same words")
        moved[n.get("from")] = n.get("id")

    def once(self, n: Node, kind: str, taken: dict[tuple, str]) -> None:
        """One thing has one pending deletion, one format change, one move."""
        address = ADDRESS.fullmatch(n.get("of"))
        if address and address[3] and not address[2]:  # columns
            last = ADDRESS.fullmatch(n.get("to") or n.get("of"))
            columns = range(int(address[3]), int(last[3] or 0) + 1) if last else ()
            things: list = [(address[1], x) for x in columns]
        elif self.doc.at(n.get("of")) is None:
            things = [n.get("of")]  # a style or a page setup
        else:
            things = [id(t) for t in self.row_of_things(n) or []]
        for thing in things:
            if (thing, kind) in taken:
                code = "P018" if kind == "move" else "P009"
                self.say(code, n.line, f"{kind} of {n.get('of')}, as in {taken[thing, kind]}")
                break
        taken |= {(thing, kind): n.get("id") for thing in things}

    def no_two_on_the_same(self) -> None:
        """Two changes never touch the same characters, whichever way they lead
        to them, and never insert at the same point."""
        gone: dict[tuple[str, int], str] = {}
        points: dict[tuple, str] = {}
        looks: dict[tuple[str, int], str] = {}
        clash: dict[str, tuple[Node, str]] = {}
        for n, what, places in self.edits:
            for place in places:
                mine = {"del": gone, "format": looks}.get(what, points)
                other = mine.setdefault(place, n.get("id"))
                if other != n.get("id"):
                    clash.setdefault(n.get("id"), (n, other))
        for n, what, places in self.edits:
            for left, right in places if what == "ins" else ():
                other = gone.get(left)
                if other and other == gone.get(right) and other != n.get("id"):
                    clash.setdefault(n.get("id"), (n, other))
        for n, other in clash.values():
            self.say("P021", n.line, f"{other} touches the same words")

    def one_change(self, n: Node, kind: str) -> None:
        doc, bases = self.doc, self.bases(n)
        tags = {k.tag for k in n.elements()}
        full = {a: n.get(a) for a in ("of", "to", "after", "in")}
        if re.match(r"[rc]\d", full["after"]):  # counted in the table or row that `in` names
            first = full["after"] in ("r0", "c0")
            full["after"] = n.get("in") + ("" if first else " " + full["after"])
        named = []
        for a, value in full.items():
            style = a == "of" and (value.startswith(("@page", ".")) or value in PARAGRAPHS)
            if not value or style:
                continue
            node = doc.at(value)
            if node is None and not (value in self.lane and value != n.get("id")):
                missing = value.split(" ")[0] not in doc.ids
                code = "P011" if a == "after" else "P008" if missing else "R006"
                self.say(code, n.line, value)
                return
            holder = self.proposed_in(node)
            if holder and holder not in {b.get("id") for b in bases}:
                self.say("P022", n.line, f"{value} is part of {holder}, which is not a base")
                return
            named.append(value)
        if bases and not any(self.touches(bases[0], v) for v in named):
            self.say("P022", n.line, f"{n.get('base')} does nothing to {' '.join(named)}")
            return
        if "of" in n.attrs:
            self.whole_thing(n, kind, full)
        elif kind == "add":
            self.addition(n, tags, full)
        elif kind == "split":
            parts = n.elements()
            empty = all(k.tag in PARAGRAPHS and not k.kids for k in parts)
            if not empty or ["id" in k.attrs for k in parts] not in ([True], [False, True]):
                self.say("P020", n.line, "an empty block with the id of the second part")
            if n.get("pos") not in ("", "0") or ("pos" in n.attrs) == ("on" in n.attrs):
                self.say("R008", n.line, "the words before the split are quoted")
            seen = self.seen_after(next(iter(bases), None), n.get("in"))
            if seen is None:
                self.say("P022", n.line, f"{n.get('in')} is gone in the base")
            else:
                place = self.locate(n, seen[0], n.get("on"), n.get("n"), n.get("pos"))
                if place:
                    self.edits.append((n, "ins", [self.point(seen, place[1], n.get("in"))]))
        else:
            self.words(n, kind, next(iter(bases), None))

    def point(self, seen: Seen, at: int, address: str) -> tuple:
        """The two characters between which something is inserted."""
        origins = seen[1]
        left = origins[at - 1] if at else ("start", address)
        return left, origins[at] if at < len(origins) else ("end", address)

    def whole_thing(self, n: Node, kind: str, full: dict[str, str]) -> None:
        """delete, move, join, format with ``of``."""
        doc, block = self.doc, self.doc.at(n.get("of"))
        if n.kids:
            self.say("P020", n.line, f"{kind} of a thing holds nothing")
        things = self.row_of_things(n)
        if kind == "move" and " " in full["of"] + full["after"]:
            self.say("P020", n.line, "rows, columns and cells are deleted and added, not moved")
        elif full["of"] == full["to"]:
            self.say("R008", n.line, "`to` repeats `of`")
        elif block is not None:
            self.guard(n, full["of"], "on")
            if full["to"]:
                self.guard(n, full["to"], "end")
            if things is None:
                self.say("R004", n.line, f"{full['of']} to {full['to']}: not one after the other")
        if things and kind == "move":
            self.lands(n, full)
            target, stays = doc.at(full["after"]), self.next_block(things[0], -1)
            if any(target is t for t in things) or (target is stays and not full["in"]):
                self.say("P020", n.line, "the blocks stand there already")
        if things and kind == "join":
            if block.tag == "td":
                if len(things) < 2:
                    self.say("P020", n.line, "cells that are merged go from `of` to `to`")
            elif block.tag not in PARAGRAPHS or full["to"] or self.after_join(block) is None:
                self.say("P020", n.line, "no paragraph that goes on in this one")
        if kind != "format":
            return
        style = n.get("as")
        if block is None:
            fits = not style and "style" in n.attrs
        elif block.tag == "table":
            fits = style == "none" or style in doc.styles.named("table")
        elif block.tag in PARAGRAPHS:
            own = doc.styles.of("." + style)
            fits = style in PARAGRAPHS or own and doc.styles.sort_of("." + style) == "pstyle"
        else:
            fits = not style and (block.tag != "hr" or n.classes[:1] == ["section"])
        if not fits:
            self.say("P020", n.line, f"format of <{block.tag if block else 'style'}> as {style!r}")
        for cls in n.classes:
            if block is not None and block.tag != "hr" and doc.styles.sort_of("." + cls) != "look":
                self.say("V013", n.line, f"{cls}: the style is named by `as`")
        self.declarations(n.style, carrier_of(block) if block else "pstyle", n.line)
        self.used |= {style, *n.classes}
        if block is not None:
            named = [c for c in block.classes if doc.styles.sort_of("." + c) != "look"]
            if block.tag in (*PARAGRAPHS, "table"):
                own, looks = (
                    (named or ["none" if block.tag == "table" else block.tag]),
                    block.classes,
                )
                looks = [c for c in looks if c not in named]
            else:
                own, looks = [""], block.classes
            now = [own[0], looks, block.look, block.get("dir"), block.get("data-look")]
            if now == [style, n.classes, n.look, n.get("dir"), n.get("data-look")]:
                self.say("P020", n.line, "it looks like that already")

    def lands(self, n: Node, full: dict[str, str]) -> None:
        """Where new or moved blocks go: behind one, or first in a flow."""
        holder = self.doc.at(full["in"])
        if full["in"] and (full["after"] or holder is None or holder.tag not in FLOWS):
            self.say("P020", n.line, "`in` names a flow, when no block stands before")

    def addition(self, n: Node, tags: set[str], full: dict[str, str]) -> None:
        doc, holder = self.doc, self.doc.at(full["in"])
        if full["after"] != n.get("in"):
            self.guard(n, full["after"] or full["in"], "on")
        elif "on" in n.attrs:
            self.say("R008", n.line, "nothing stands before the first one")
        if holder is not None and holder.tag in ("table", "tr"):
            if tags != {"table"} or len(n.elements()) > 1 or "id" in n.elements()[0].attrs:
                self.say("P023", n.line, "rows and cells stand in a table")
                return
            after = n.get("after") or " "
            if after[0] not in "rc":
                self.say("P011", n.line, "added rows and cells name what stands before them")
            self.check_table(n.elements()[0])
            _, widths, _ = grid(n.elements()[0])
            _, _, columns = grid(holder) if holder.tag == "table" else ({}, [], 0)
            if after[0] == "r" and set(widths) != {columns}:
                self.say("S047", n.line, f"added rows fill {widths} of {columns} columns")
            rows = len(rows_of(holder)) if holder.tag == "table" else 1
            if after[0] == "c" and len(rows_of(n.elements()[0])) != rows:
                self.say("P023", n.line, f"an added column has {rows} rows")
        elif not tags or tags - {*FLOW, "hr"}:
            self.say("P020", n.line, "added blocks")
        else:
            self.lands(n, full)
            before = doc.at(full["after"])
            lands = before.up if before is not None else holder or doc.main
            self.check_flow(n, "new" if lands is doc.main or lands in self.new_ones else "change")
            if lands is doc.main or lands in self.new_ones:
                self.new_ones.append(n)

    def words(self, n: Node, kind: str, base: Node | None) -> None:
        """Words that go, come or change their look."""
        changed = {"(words)": {"ins", "del"}, "format": set(MARKS)}.get(kind, set())
        if not changed & {k.tag for k in n.walk()}:
            self.say("P020", n.line, "no change inside")
            return
        marks = {
            k.get("href")[1:]
            for k in n.walk()
            if k.tag == "a" and k.classes[:1] and k.classes[0] in ("fn", "en")
        }
        for note in [k for k in n.elements() if k.tag == "aside"]:
            if note.get("id") not in marks:
                self.say("S044", note.line, f"{note.get('id')} lacks its mark")
        old, edits = "", []
        for tag, piece in self.quoted(n):
            if tag == "ins" and kind == "(words)":
                edits.append(("ins", len(old), len(old)))
                continue
            if tag == "del" or (tag and kind == "format"):
                edits.append((tag if tag == "del" else "format", len(old), len(old) + len(piece)))
            old += piece
        address = n.get("in")
        block, seen = self.doc.at(address), self.seen_after(base, address)
        if block is None or seen is None:
            self.say("P022" if base is not None else "P008", n.line, f"{address}: no text there")
            return
        if ("pos" in n.attrs) != (not old):
            self.say("R008", n.line, "words to quote" if old else "no words and no number")
            return
        if not old:  # the first words of an empty paragraph or cell
            self.guard(n, address, "on")
            if seen[0]:
                self.say("R008", n.line, "there are words to quote around the change")
        elif "on" in n.attrs:
            self.say("R008", n.line, "the change quotes the words itself")
        if any(a == b and tag != "ins" for tag, a, b in edits):
            self.say("P020", n.line, "a mark around no words")
        parts = [k for k in n.kids if isinstance(k, str) or k.tag != "aside"]
        for one, two in zip(parts, parts[1:], strict=False):
            both = {k.tag: inline(k.kids) for k in (one, two) if isinstance(k, Node)}
            if both.keys() == {"ins", "del"} and both["ins"] == both["del"]:
                self.say("P020", n.line, "the same words go and come")
        place = self.locate(n, seen[0], old, n.get("n"), n.get("pos"))
        if place is None:
            return
        if kind == "format" and base is None:
            if marked(n) == marked(block)[slice(*place)]:
                self.say("P020", n.line, "the words look like that already")
        for tag, a, b in edits:
            a, b = place[0] + a, place[0] + b
            places = [self.point(seen, a, address)] if tag == "ins" else seen[1][a:b]
            self.edits.append((n, tag, places))

    def remarks(self) -> None:
        """Comments and ranges."""
        doc = self.doc
        names: set[str] = set()
        for span in doc.main.walk():
            name = span.get("data-name").lower()
            if name and name in names:
                self.say("S018", span.line, f"two bookmarks named {name}")
            names.add(name)
        first_ones = {c.get("id") for c in doc.entries("aim-comments") if "re" not in c.attrs}
        for n in doc.entries("aim-comments") + doc.entries("aim-ranges"):
            if n.tag == "aim-range":
                kind = n.get("kind")
                need = {"bookmark": "name", "control": "data-control", "field": "data-field"}
                if kind not in need:
                    self.say("P003", n.line, kind)
                elif need[kind] not in n.attrs:
                    self.say("V003", n.line, f"a {kind} needs {need[kind]}")
                    continue
                if n.get("name") and n.get("name").lower() in names:  # Word drops the second one
                    self.say("S018", n.line, f"two bookmarks named {n.get('name')}")
                names.add(n.get("name").lower())
            elif n.tag != "aim-comment":
                continue  # P001
            if not self.together(n):
                continue
            first = "of" if n.get("of") else "in"
            if n.get("to") and n.get("to") == n.get(first):
                self.say("R008", n.line, f"`to` repeats `{first}`")
            if n.get("re"):
                if n.get("re") not in first_ones:
                    self.say("R003", n.line, f"{n.get('re')} is not the first comment of a thread")
            elif n.get("of"):
                ends = []
                for a, words in (("of", "on"), ("to", "end")):
                    thing = doc.at(n.get(a)) if n.get(a) else None
                    if n.get(a) and (thing is None or self.proposed_in(thing)):
                        missing = thing is not None or n.get(a).split(" ")[0] not in doc.ids
                        self.say("R003" if missing else "R006", n.line, n.get(a))
                    elif thing is not None:
                        self.guard(n, n.get(a), words)
                        ends.append(self.order.get(id(thing), 0))
                counted = " " in n.get("of") + n.get("to")
                if ends != sorted(ends) or (counted and ends and self.row_of_things(n) is None):
                    self.say("R004", n.line, n.get("id"))
            else:
                self.stretch(n)

    def in_a_change(self, n: Node, change: Node) -> None:
        """A comment on words that exist only in a pending change."""
        if change.get("kind") == "add":
            leaves = [k for k in change.walk() if k.tag in (*PARAGRAPHS, "td", "aside", "figure")]
            texts = [text_of(k) for k in leaves if not holds_blocks(k)]
            seen: Seen | None = from_one("\n".join(texts), change.get("id"))
        else:
            seen = self.seen_after(change, change.get("in"))
        extra = sorted({"to", "pos", "end-pos"} & n.attrs.keys())
        if extra or not n.get("on"):
            self.say("R008", n.line, f"in a pending change words are quoted: {' '.join(extra)}")
            return
        place = self.locate(n, seen[0] if seen else "", n.get("on"), n.get("n"), "")
        if place and "end" in n.attrs:
            stop = self.locate(n, seen[0], n.get("end"), n.get("end-n"), "")
            if stop and stop[1] < place[0]:
                self.say("R004", n.line, n.get("id"))
            place = stop and (place[0], stop[1])
        if place and not any(o[0] == change.get("id") for o in seen[1][slice(*place)]):
            self.say("R008", n.line, f"the words stand in {change.get('in')} itself")

    def stretch(self, n: Node) -> None:
        """A place in words, from ``in`` and ``on`` to ``to`` and ``end``."""
        doc, change = self.doc, self.lane.get(n.get("in"))
        if change is not None:
            if change.get("id") not in self.broken:
                self.in_a_change(n, change)
            return
        start = self.spot(n, n.get("in"), n.get("on"), n.get("n"), n.get("pos"))
        block = doc.at(n.get("in"))
        if start is None or block is None:
            return
        if "pos" in n.attrs:
            self.guard(n, n.get("in"), "on")
        if max(len(n.get("on")), len(n.get("end"))) > LONGEST:
            self.say("R008", n.line, "a long stretch has its first and last words, `on` and `end`")
        stop, last = start, block
        if "end" in n.attrs or "end-pos" in n.attrs:
            address = n.get("to") or n.get("in")
            stop = self.spot(n, address, n.get("end"), n.get("end-n"), n.get("end-pos"))
            last = doc.at(address)
            if stop is None or last is None:
                return
            ends = (self.order.get(id(k), 0) for k in (block, last))
            if (next(ends), start[0]) > (next(ends), stop[1]):
                self.say("R004", n.line, n.get("id"))
            if last is block and stop[1] - start[0] <= LONGEST:
                self.say("R008", n.line, "`on` can quote all of it")
        elif n.get("to"):
            self.say("R008", n.line, "`to` without the words that end the range")
        if n.tag == "aim-range" and last is block:
            crossed = any(
                a < start[0] < b < stop[1] or start[0] < a < stop[1] < b for a, b in pieces(block)
            )
            if not crossed:
                self.say("V026", n.line, f"a {n.get('kind')} inside one block is a span")

    # ----------------------------------------------------- pictures, parts
    def pictures(self) -> None:
        doc, sec = self.doc, REG["security"]
        part = doc.part("aim-assets")
        symbols = {n.get("id"): n for n in part.walk() if n.tag == "symbol"} if part else {}
        for n in doc.body.walk():
            if n.tag == "use" and not any(u.tag == "symbol" for u in up(n)):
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
            usable = can_be_used(symbol)
            for n in list(symbol.walk())[1:]:
                if bad := outside(n, usable):
                    self.say("X009", n.line, bad)
            inner = symbol.elements()
            if [n.tag for n in inner] == ["image"]:
                kind, _, code = inner[0].get("href").partition(";base64,")
                kind = kind.removeprefix("data:")
                if kind not in sec["image_types"]:
                    self.say("V009", symbol.line, kind[:40])
                    continue
                if len(code) * 3 // 4 > MOST["picture"]:
                    self.say("X010", symbol.line, f"{key} is too large")
                    continue
                data = picture_bytes(symbol) or b""
                size = picture_size(kind, data)
                stated = tuple(inner[0].number(a, 0) for a in ("width", "height"))
                if kind != "image/svg+xml" and (not size or size != stated):
                    self.say("S037", symbol.line, f"{key} is {size}, stated {stated}")
                if symbol.get("viewBox") != "0 0 {} {}".format(*stated):
                    self.say("S037", symbol.line, f"{key}: the viewBox is not the whole picture")
                if stated[0] * stated[1] > MOST["pixels of a picture"]:
                    self.say("X010", symbol.line, f"{key} has too many pixels")
            if not picture_hash(symbol).startswith(key[4:]):
                self.say("S037", symbol.line, key)

    def kept(self) -> None:
        doc = self.doc
        part = doc.part("script", "application/aim-source")
        marks = {n.get("data-keep"): n for n in doc.body.walk() if "data-keep" in n.attrs}
        if part is None:
            return
        try:
            code = "".join(part.raw.split())
            if len(code) * 3 // 4 > MOST["aim-source"]:
                raise TooMuch("aim-source")
            data = base64.b64decode(code, validate=True)
            self.source = read_source(data)
            kept = self.source["manifest"]["kept"].keys()
        except (*UNREADABLE, zipfile.BadZipFile) as e:
            self.say("X010" if isinstance(e, TooMuch) else "K001", part.line, str(e))
            return
        if part.get("data-hash") != "sha256:" + sha(data):
            self.say("K002", part.line)
        for key in marks.keys() - kept:
            self.say("K003", marks[key].line, key)
        for key in kept - marks.keys():
            self.say("K004", part.line, key)

    def engine(self) -> None:
        """The rules for browsers are made again and compared as a whole, so
        they show nothing that the document does not say."""
        doc = self.doc
        part = doc.part("style", "aim-engine")
        if part is None:
            self.say("S005", 0)
            if any(n.tag == "aim-html" for n in doc.body.walk()):
                self.say("X012", 0)
            return
        if part.get("data-of") != REG["spec_version"]:
            self.say("S006", part.line, part.get("data-of"))
        else:
            try:
                same = part.raw.strip("\n") == engine_css(doc)
            except (ValueError, KeyError, IndexError):
                same = False  # the document has errors that are reported elsewhere
            if not same:
                self.say("M006", part.line)
        if bad := refused_rules(part.raw.strip("\n"), doc):
            self.say("X006", part.line, bad[:160])

    def caches(self) -> None:
        doc, now = self.doc, doc_hash(self.doc.units(), self.doc.pictures)
        raw = doc.script("aim-meta+json")
        try:
            meta = json.loads(raw) if raw else {"toc": [], "toc_doc_hash": now}
            if meta.get("toc_doc_hash") == now and meta.get("toc") != outline(doc) and raw:
                self.say("M003", 0, "not the outline of this document")
            if "toc" not in meta and "summary" not in meta:
                self.say("M004", 0)
            if "toc" in meta and meta.get("toc_doc_hash") != now:
                self.say("M005", 0)
            if "summary" in meta:
                parts = meta["summary"]
                if parts.keys() != {"doc_hash", "model", "text"} or not all(
                    isinstance(v, str) for v in parts.values()
                ):
                    self.say("M003", 0, "summary")
                elif parts["doc_hash"] != now:
                    self.say("M001", 0)
        except UNREADABLE as e:
            self.say("M003", 0, str(e))
        for line in filter(None, doc.script("aim-embeddings+jsonl").split("\n")):
            try:
                entry = json.loads(line)
                block, stated = doc.at(entry["block"]), entry["text_hash"]
            except UNREADABLE as e:
                self.say("M003", 0, f"embedding: {e}")
                continue
            text = "\n".join(block_lines(block)) + "\n" if block is not None else ""
            if stated != "sha256:" + sha(text):
                self.say("M002", 0, entry["block"])

    def history(self) -> None:
        raw = self.doc.script("aim-history+jsonl")
        if not raw:
            self.say("H001", 0)
            return
        start = self.doc.part("script", "application/aim-history+jsonl").line
        log, last = [], 0
        people = {n.get("id") for n in self.doc.entries("aim-people")}
        for i, line in enumerate(raw.split("\n"), start + 1):
            if len(line.encode()) > MOST["history line"]:
                self.say("X010", i, "history line too long")
            try:
                event = json.loads(line)
            except UNREADABLE:
                event = None
            if not isinstance(event, dict):
                self.say("H002", i)
                return
            if json_line(event) != line:
                self.say("H005", i)
            if bad := event_error(event):
                self.say("H003", i, bad)
                return
            if last and event["seq"] != last + 1:
                self.say("H003", i, "seq")
            last = event["seq"]
            writer = re.match(
                r'<aim-change (?:[a-z-]+="[^"]*" )*?by="([^"]*)"', event.get("proposed", "")
            )
            for by in [event.get("by"), writer and writer[1]]:
                if by is not None and by not in people:
                    self.say("R007", i, by)
            if event["kind"] == "baseline" and log:
                self.say("H007", i)
                log = []  # the history begins again
            log.append(event)
        if log[0]["seq"] > 1 and log[0]["kind"] != "baseline":
            self.say("H004", start)
        gone: set[str] = set()
        settled: dict[tuple[str, str], str] = {}
        for i, event in enumerate(log):
            if event["kind"] == "resolution":  # the first event of a decision holds the change
                key, said = (event["change"], event["batch"]), event["decision"] + event["by"]
                if ("proposed" in event) == (key in settled) or settled.get(key, said) != said:
                    self.say(
                        "H003", start + 1 + i, f"{key[0]}: `proposed` stands in the first event"
                    )
                    return
                settled[key] = said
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
        end = log[-1]
        if end["kind"] == "checkpoint" and "changes_hash" in end:
            if end["changes_hash"] != self.doc.changes_hash(end["t"]):
                self.say("H011", start + len(raw.split("\n")), end["label"])
        first = log[0]
        if first["kind"] == "baseline":
            self.origin(first, state, start)
        elif first["seq"] == 1 and any(p for p, _, _ in state):
            self.say("H009", start)

    def origin(self, first: dict, state: list[tuple[str, str, str]], line: int) -> None:
        lines = projection(state, self.doc.pictures)
        if doc_hash_of(lines) != first["doc_hash"]:
            self.say("H008", line)
        if "snapshot" in first:
            if "\n".join([*first["snapshot"], ""]) != lines:
                self.say("H008", line)
            return
        source = getattr(self, "source", None)
        if source is None:
            return
        listed = [[t, sha(text + "\n")[:16]] for _, t, text in state]
        before = projection([u for u in state if u[1] != "aim:source"], self.doc.pictures)
        if source["first"] != before or listed != first["units"]:
            self.say("H010", line)


FORBIDDEN = set(
    """
    iframe object embed form input button select textarea video audio canvas base frame
    frameset applet link template slot dialog portal fencedframe noscript plaintext xmp
    marquee map area source track picture
    """.split()
)
OTHER_ELEMENTS = set(
    """
    strong em ul ol li th tbody tfoot img div article blockquote pre code mark kbd font center
    big small figcaption caption
    """.split()
)


def a_day(text: str) -> bool:
    """Whether a date or a time names a day that exists."""
    try:
        return bool(datetime.date(*map(int, text[:10].split("-"))))
    except ValueError:
        return False


def is_time(text: str) -> bool:
    return bool(FITS["at"].fullmatch(text)) and a_day(text)


def up(node: Node):
    while node.up is not None:
        node = node.up
        yield node


def wrap(kid: Node | str) -> Node:
    holder = Node("#", {})
    holder.kids = [kid]
    return holder


def link_error(href: str) -> str:
    """What is wrong with the address of a link, or an empty string."""
    scheme = re.match(r"([A-Za-z][A-Za-z0-9+.-]*):", href)
    if not href or re.search(r'[\s\\<>"]', href) or href.startswith("//"):
        return f"{href[:40]!r}"
    if scheme and scheme[1] not in REG["security"]["link_schemes"]:
        return f"{scheme[1]}:"
    return ""


def can_be_used(root: Node) -> set[str]:
    """Addresses of the things in a drawing that hold no ``use`` themselves."""
    holders = {id(u) for n in root.walk() if n.tag == "use" for u in [n, *up(n)]}
    return {f"#{n.get('id')}" for n in root.walk() if "id" in n.attrs and id(n) not in holders}


def outside(n: Node, usable: set[str]) -> str:
    """An address in a drawing or an HTML block that leaves it, or that could
    make it grow without end; else an empty string."""
    for a, value in n.attrs.items():
        value = value or ""
        if "url(" in value.lower() and a != "style" and not re.fullmatch(r"url\(#[\w-]+\)", value):
            return f"{a}={value[:40]}"
        if a == "href" and n.tag == "use":
            if value not in usable:
                return f"use of {value[:40]}: not in the drawing, or it holds a use itself"
        elif a in ("href", "src"):
            kind = value.removeprefix("data:").partition(";base64,")[0]
            if n.tag not in ("image", "img") or kind not in REG["security"]["image_types"]:
                return f"{a}={value[:40]}"
    return ""


# Tags in an HTML block are written out, so that every parser reads the same.
BLOCK_MARKUP = re.compile(
    r"""(?:[^<]|</?[A-Za-z][A-Za-z0-9]*(?:[ ][A-Za-z][A-Za-z-]*=(?:"[^"<]*"|'[^'<]*'))*/?>)*"""
)
CSS_TOKEN = re.compile(
    r"""(?P<string>"[^"\\\n]*"|'[^'\\\n]*')
    |url\(\s*(?P<url>"[^"\\\n]*"|'[^'\\\n]*'|[^\s"'()\\]*)\s*\)
    |(?P<function>-{0,2}[a-z_][\w-]*)\(
    |(?P<at>@[\w-]+)
    |(?P<host>:host)
    |-{0,2}[a-z_][\w-]*
    |[^"'\\<@]""",
    re.X | re.I,
)


def refused_css(css: str) -> str:
    """Reads CSS token by token against the closed lists; returns what is not
    in them. Escapes and comments are refused, so a word is what it looks like."""
    sec, at = REG["security"], 0
    if "/*" in css:
        return "a comment"
    while at < len(css):
        m = CSS_TOKEN.match(css, at)
        if not m:
            return repr(css[at : at + 12])
        if m["url"] is not None:
            if not m["url"].strip("\"'").lower().startswith("data:image/"):
                return m[0][:40]
        elif m["function"] and m["function"].lower() not in sec["css_functions"]:
            return m[0]
        elif m["at"] and m["at"][1:].lower() not in sec["css_at_rules"]:
            return m[0]
        elif m["host"]:
            return m[0]
        at = m.end()
    return ""


STRING = REG["engine"]["names"]["string"]
RULE_HEAD = re.compile(rf"((?:{STRING}|[^\"'\\{{}}<;])+)\{{")
RULE_BODY = re.compile(rf"((?:{STRING}|[^\"'\\{{}}<])*)\}}")
SAID = {"counter", "attr", "var", "calc", "max"}  # functions in the rules for browsers


def read_rules(css: str) -> list[tuple[str, str, str]]:
    """(medium, selector, declarations) of every rule; ValueError when the text
    is not such rules from end to end."""
    out, medium, at = [], "", 0
    while at < len(css):
        if medium and css[at] == "}":
            medium, at = "", at + 1
            continue
        if not (head := RULE_HEAD.match(css, at)):
            raise ValueError(f"no rule: {css[at : at + 60]}")
        at = head.end()
        if head[1] in ("@media screen", "@media print") and not medium:
            medium = head[1][7:]
            continue
        if not (body := RULE_BODY.match(css, at)):
            raise ValueError(f"no end: {css[at : at + 60]}")
        out.append((medium, head[1], body[1]))
        at = body.end()
    if medium:
        raise ValueError("a medium is not closed")
    return out


def commas(text: str) -> list[str]:
    """Split at commas outside brackets and strings."""
    out, deep, start = [], 0, 0
    for m in re.finditer(rf"{STRING}|[(),]", text):
        deep += {"(": 1, ")": -1}.get(m[0], 0)
        if m[0] == "," and not deep:
            out.append(text[start : m.start()])
            start = m.end()
    return [*out, text[start:]]


def alone(selector: str) -> list[str]:
    """``:where(a,b)::before`` as ``a::before`` and ``b::before``, and
    ``p:where(a,b)`` as ``p:where(a)`` and ``p:where(b)``."""
    m = re.match(r"([a-z0-9]*):where\(", selector)
    if not m:
        return [selector]
    deep, end = 1, m.end()
    while deep and (n := re.compile(rf"{STRING}|[()]").search(selector, end)):
        deep, end = deep + {"(": 1, ")": -1}.get(n[0], 0), n.end()
    inner, after = commas(selector[m.end() : end - 1]), selector[end:]
    return [f"{m[1]}:where({s}){after}" if m[1] else s + after for s in inner]


def _forms() -> list[tuple[str, re.Pattern[str], set[str]]]:
    names, out = REG["engine"]["names"], []
    for what, pattern, sets in REG["engine"]["forms"]:
        for name, meant in names.items():
            pattern = pattern.replace(f"<{name}>", f"(?:{meant})")
        out.append((what, re.compile(pattern), set(sets.split())))
    return out


FORMS = _forms()


def refused_rules(css: str, doc: Doc) -> str:
    """What the rules for browsers hold that the closed list (Appendix A.19)
    does not have there. The text is read as a browser reads it, whoever made
    it, so a mistake in the procedure that makes the rules shows here."""
    styles, engine = doc.styles, REG["engine"]
    try:
        rules = read_rules(css)
    except ValueError as e:
        return str(e)
    levels = [p.get("--text") or '""' for r in styles.named("list").values() for p in r.inner]
    words = {*engine["words"], *(w for t in levels for w in re.split("%[1-9]", css_text(t)))}
    names = {n.get("name") for n in doc.entries("aim-people")}
    good = [r.good for rule in styles.rules for r in [rule, *rule.inner]]
    unseen = any(d.get("display") == "none" for d in good)
    for medium, head, body in rules:
        decls = split_declarations(body)
        if head.startswith("@"):
            letters = r"system:symbolic;symbols:([a-z] ){25}[a-z]"
            if head not in ("@counter-style aim-a", "@counter-style aim-A") or not re.fullmatch(
                letters, body, re.I
            ):
                return head
            continue
        for selector in (s for whole in commas(head) for s in alone(whole)):
            found = [(what, sets) for what, form, sets in FORMS if form.fullmatch(selector)]
            if not found:
                return f"selector {selector}"
            what, sets = found[0]
            for name, value in decls:
                bare = re.sub(STRING, "", value)
                said = {css_text(s) for s in re.findall(STRING, value)}
                if name not in sets:
                    return f"{name} on {selector}"
                if set(re.findall(r"([\w-]+)\(", bare)) - SAID or re.search(r"[@\\]|//", bare):
                    return f"{name}:{value}"
                if name == "display" and "none" in bare:
                    beside = medium == "print" and selector != "main"
                    styled = unseen and what not in ("the page", "parts that are seen")
                    if not (what in engine["hidden"] or beside or styled):
                        return f"{name}:{value} on {selector}"
                if said and name not in ("content", "--who", "font-family", "font"):
                    return f"{name}:{value}"
                if (name == "content" and said - words) or (name == "--who" and said - names):
                    return f"{name}:{value}"
    return ""


def canonical(doc: Doc) -> str:
    """The document in its one spelling."""
    root = copy.deepcopy(doc.root)
    head, body = root.elements()[0].elements()
    head.kids = sorted(head.elements(), key=head_rank)
    for node in root.walk():
        holds = REG["elements"].get(node.tag, {}).get("children", ["text"])
        if holds_blocks(node) or not {"text", "words"} & set(holds):
            node.kids = [k for k in node.kids if isinstance(k, Node) or k.strip()]
        elif node.tag in (*PARAGRAPHS, *HOLDS_TEXT):
            node.kids = nest(node.kids)
        if node.classes:
            node.attrs["class"] = " ".join(sorted(node.classes, key=doc.styles.rank))
        if "style" in node.attrs:
            named = doc.at(node.get("of")) if node.tag == "aim-change" else node
            node.attrs["style"] = join_declarations(tidy(node.style, carrier_of(named)))
        if node.tag == "style" and node.up is head:
            styles = Styles(node.raw)
            styles.tidy()
            node.raw = styles.text()
        elif node.tag == "script" and node.get("type") == "application/aim-source":
            node.raw = "".join(node.raw.split())
        elif node.tag == "script" and node.get("type") == "application/aim-meta+json":
            try:
                node.raw = json_line(json.loads(node.raw))
            except UNREADABLE:
                pass  # M003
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
    ends: dict[tuple, list[int]] = {}  # first and last run of what is never cut
    for i, (_, keys) in enumerate(runs):
        for k in keys:
            if k[-1] == "whole":
                ends.setdefault(k, [i, i])[1] = i

    def reach(key: tuple, at: int, last: int, opened: list[tuple]) -> int:
        end = at
        while end < last and key in runs[end + 1][1]:
            end += 1
        if key[-1] == "whole":
            return end
        while end >= at:  # a mark ends before what it would cut
            whole = [ends[k] for k in runs[end][1] if k in ends and k not in opened]
            cut = [first for first, final in whole if min(final, last) > end]
            if not cut:
                break
            end = max(min(cut), at) - 1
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
    own = node.look.get("--list")
    for cls in reversed(node.classes):
        own = own or styles.of("." + cls).get("--list")
    return own or styles.of(node.tag).get("--list", "none")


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


def level_kind(level: dict[str, str]) -> str:
    return level.get("--kind") or ("decimal" if "%" in level.get("--text", "") else "bullet")


def list_numbers(doc: Doc) -> dict[int, list[tuple[tuple, tuple]]]:
    """The number of every numbered paragraph, by ``id()`` of its node: the
    pieces of its full number, each with the count that it stands for. The
    last piece is what the paragraph itself shows."""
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


def said(piece: tuple[str, dict[str, tuple[int, str]]]) -> str:
    """The text of one piece of a number."""
    text, shown = piece
    made = re.sub("%([1-9])", lambda m: shown_number(*shown[m[1]]) if m[1] in shown else m[0], text)
    return made.rstrip(". ")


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


# ------------------------------------------------------- history, kept parts
def json_line(event: dict) -> str:
    text = json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.replace("</", "<\\/").replace("<!--", "<\\u0021--")


def doc_hash_of(text: str) -> str:
    return "sha256:" + sha(text)


PARTS = ["main", "page-parts", "aim-comments", "aim-ranges", "datalist"]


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

    lane, first = Lane(doc), {}
    batches: dict[str, set[str]] = {}
    for event in log:
        if event["kind"] == "resolution":
            batches.setdefault(event["batch"], set()).add(event["change"])
            if "proposed" in event:
                first[event["change"], event["batch"]] = event["proposed"]
    for event in reversed(log):
        where = f"event {event['seq']}: "
        if "doc_hash" in event and doc_hash(state, doc.pictures) != event["doc_hash"]:
            if event["kind"] != "baseline":
                raise ValueError(where + "the document had another hash")
        action, target = event.get("action"), event.get("target", "")
        try:
            if event["kind"] == "resolution" and action:
                change = read_change(first[event["change"], event["batch"]])
                if wrong := misled(change, event, "proposed" in event):
                    raise ValueError(f"{event['change']}: {wrong}")
        except ValueError as e:
            raise ValueError(where + str(e)) from e
        if action == "modify":
            i = index(target)
            part, _, text = state[i]
            old, new = event.get("before"), event.get("after")
            if "line" in event:
                lines, at = text.split("\n"), event["line"] - 1
                size = len(new.split("\n")) if new is not None else 0
                if at > len(lines) or lines[at : at + size] != (new.split("\n") if size else []):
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
        try:  # the document is now as it was when this was decided
            lane.before(event, batches.get(event.get("batch", ""), set()), state)
        except ValueError as e:
            raise ValueError(where + str(e)) from e
    return state


def outline(doc: Doc) -> list[dict]:
    """The sections of the document (spec, "Outline and summary")."""

    def words(node: Node) -> int:
        if holds_blocks(node) or node.tag in ("table", "thead", "tr", "colgroup"):
            return sum(map(words, node.elements()))
        return len(text_of(node).replace(MARK, " ").split())

    blocks, out = doc.main.elements(), []
    heads = [i for i, n in enumerate(blocks) if n.tag in HEADINGS]
    if blocks and heads[:1] != [0]:
        heads.insert(0, 0)
    for i in heads:
        level = int(blocks[i].tag[1]) if blocks[i].tag in HEADINGS else 1
        end = next((j for j in heads if j > i and int(blocks[j].tag[1]) <= level), len(blocks))
        if blocks[i].tag not in HEADINGS:
            end = heads[1] if len(heads) > 1 else len(blocks)
        entry = {"blocks": end - i, "id": blocks[i].get("id"), "level": level}
        title = text_of(blocks[i]) if blocks[i].tag in HEADINGS else ""
        out.append({**entry, "title": title, "words": sum(map(words, blocks[i:end]))})
    return out


def event_error(event: dict) -> str:
    """What is wrong with an event taken alone, or an empty string."""
    history = REG["history"]
    fields = history["events"].get(str(event.get("kind")))
    if not fields:
        return f"kind {event.get('kind')}"
    missing = set(fields["required"]) - event.keys()
    extra = event.keys() - {*fields["required"], *fields["optional"]}
    if missing or extra:
        return " ".join(sorted(missing | extra))
    fits = {
        "number": lambda v: type(v) is int and v > 0,
        "text": lambda v: isinstance(v, str),
        "time": lambda v: isinstance(v, str) and is_time(v),
        "hash": lambda v: isinstance(v, str) and re.fullmatch("sha256:[0-9a-f]{64}", v),
        "object": lambda v: isinstance(v, dict),
        "object or text": lambda v: isinstance(v, str if event["kind"] == "upgrade" else dict),
        "list": lambda v: isinstance(v, list),
        "true": lambda v: v is True,
        "any": lambda v: True,
    }
    for name, value in event.items():
        empty = value == "" and name not in ("before", "after")
        if empty or not fits[history["fields"][name][0]](value):
            return f"{name}: {str(value)[:40]}"
    origin = event.get("source") if event["kind"] == "baseline" else None
    if origin is not None:
        sound_one = isinstance(origin, dict) and origin.keys() == {"name", "sha256"}
        if not sound_one or not all(isinstance(v, str) and v for v in origin.values()):
            return "source"
        if not re.fullmatch("[0-9a-f]{64}", origin["sha256"]):
            return "source"
    if "snapshot" in event and not all(isinstance(line, str) for line in event["snapshot"]):
        return "snapshot"
    needs = {"add": {"after", "anchor"}, "delete": {"before", "anchor"}, "move": {"from", "to"}}
    needs["modify"] = set() if {"before", "after"} & event.keys() else {"before"}
    if "line" not in event:
        needs["modify"] = {"before", "after"}
    may = {**needs, "modify": {"before", "after", "line"}}.get(str(event.get("action")), set())
    holds = {"before", "after", "line", "anchor", "from", "to", "target"} & event.keys()
    if event["kind"] in ("direct_edit", "resolution") and holds - may - {"target"}:
        return f"{event.get('action')} with {' '.join(sorted(holds - may))}"
    if event["kind"] == "baseline" and len({"snapshot", "units"} & event.keys()) != 1:
        return "one of `snapshot` and `units`"
    if "action" in event:
        if event["action"] not in history["actions"] or "target" not in event:
            return "action"
        if lacks := needs.get(event["action"], set()) - event.keys():
            return f"{event['action']} without {' '.join(sorted(lacks))}"
        for name in {"anchor", "from", "to"} & event.keys():
            place = event[name]
            if place.keys() != {"in", "after"} or place["in"] not in PARTS:
                return name
    elif event["kind"] == "direct_edit" or "target" in event:
        return "action"
    if event.get("origin", "user") not in history["origins"]:
        return "origin"
    if event["kind"] != "resolution":
        return ""
    if event["decision"] not in history["decisions"]:
        return f"decision {event['decision']}"
    if event["decision"] == "rejected" and {"action", "base", "tweaked"} & event.keys():
        return "a rejected change leaves the document as it is"
    base = event.get("base", {"before": "", "after": ""})
    if base.keys() != {"before", "after"} or not all(isinstance(v, str) for v in base.values()):
        return "base"
    if "base" in event and "action" in event:
        return "base"
    if not {"action", "base", "proposed"} & event.keys():
        return "a decision without `proposed`"
    if event["decision"] == "accepted" and not {"action", "base"} & event.keys():
        return "accepted, and neither the document nor its base changes"
    return ""


# What a change says about its place. It follows the text, and has no event.
PLACE = {"base", "in", "of", "to", "after", "on", "end", "n", "pos"}
# The actions that a kind of change can lead to: on its own block, on the notes
# that go or come with it, on rules that a new look needs.
LEADS_TO = {
    "": {"modify", "add", "delete"},
    "add": {"add", "modify"},
    "delete": {"delete", "modify"},
    "move": {"move", "modify", "add", "delete"},  # the last three into or out of a cell
    "join": {"modify", "delete", "move"},
    "split": {"modify", "add", "move"},
    "format": {"modify"},
}


def read_change(markup: str) -> Node:
    """A pending change as an event holds it."""
    try:
        found = parse(markup)[0].elements()
    except Broken as e:
        raise ValueError(f"not a change: {e}") from e
    if [n.tag for n in found] != ["aim-change"] or inline(found) != markup:
        raise ValueError(f"not a change: {markup[:60]}")
    return found[0]


def news(change: Node, all_of_it: bool = False) -> str:
    """What a change says that is new: who, when, why, which kind, and the new
    words or blocks. Its place and the words it quotes follow the text."""
    attrs = [a for a in change.attrs if a not in PLACE or all_of_it]
    head = " ".join(attribute(a, change.attrs[a]) for a in sorted(attrs))
    kids = change.kids
    if not change.get("kind"):
        kids = [k for k in kids if isinstance(k, Node) and k.tag in ("ins", "aside")]
    elif change.get("kind") == "format":
        kids = change.elements()
    return head + inline(kids)


def shown(lines: str) -> str | None:
    """The text of the lines of an event; None when they are only a part."""
    try:
        root = parse(lines)[0]
    except Broken:
        return None
    leaves = [n for n in root.walk() if n.tag in (*PARAGRAPHS, "td", "aside", "figure")]
    return "\n".join(text_of(n) for n in leaves if not holds_blocks(n))


def replaced(before: str, after: str, old: str, new: str) -> bool:
    """Whether ``after`` is ``before`` with one ``old`` replaced by ``new``."""
    if len(after) - len(before) != len(new) - len(old):
        return False
    same = len(os.path.commonprefix([before, after]))
    end = len(os.path.commonprefix([before[::-1], after[::-1]]))
    at = before.find(old, max(0, len(before) - len(old) - end))
    while 0 <= at <= same:
        if after.startswith(new, at):
            return True
        at = before.find(old, at + 1)
    return False


def words_of(change: Node) -> tuple[str, str]:
    """The text that a change of words quotes, and what it makes of it."""
    kids = [k for k in change.kids if isinstance(k, str) or k.tag != "aside"]
    texts = [(k.tag if isinstance(k, Node) else "", text_of(wrap(k))) for k in kids]
    old = "".join(t for tag, t in texts if tag != "ins")
    return old, "".join(t for tag, t in texts if tag != "del")


def lands_in(change: Node) -> str:
    """The id that a change names for its place."""
    return (change.get("of") or change.get("in") or change.get("after")).split(" ")[0]


def misled(change: Node, event: dict, first: bool) -> str:
    """Whether an accepted change can have led to its event; ``tweaked`` says
    that a person changed what it proposed."""
    kind, action = change.get("kind"), event["action"]
    before, after = event.get("before", ""), event.get("after", "")
    if action not in LEADS_TO.get(kind, set()):
        return f"{kind or 'a change of words'} does not lead to {action}"
    if kind == "delete" and event.get("tweaked"):
        return "a deletion cannot be tweaked"
    named = lands_in(change)
    own = event["target"] == named or f' id="{named}"' in before + after
    if kind == "add" and action == "add":
        new = {k.get("id"): "\n".join(block_lines(k)) for k in change.elements()}
        if (new.get(event["target"]) == after) == bool(event.get("tweaked")):
            return "`tweaked` and the block it adds do not agree"
    elif first and not own:
        return f"it is about {named}, the event about {event['target']}"
    old, new_ones = shown(before), shown(after)
    if not own or action != "modify" or old is None or new_ones is None:
        return ""
    if kind == "" and words_of(change)[0] not in old:
        return "it quotes other words"
    if kind == "" and replaced(old, new_ones, *words_of(change)) == bool(event.get("tweaked")):
        return "`tweaked` and the words it proposes do not agree"
    if kind == "format" and old != new_ones:
        return "a format change with other words"
    if kind == "format" and change.get("of") == event["target"]:
        block, style = parse(after)[0].elements()[0], change.get("as")
        plain_tag = style in (*PARAGRAPHS, "none")
        looks = [*([] if plain_tag or not style else [style]), *change.classes]
        same = [block.classes, block.get("style"), block.get("dir"), block.get("data-look")]
        asked = [looks, change.get("style"), change.get("dir"), change.get("data-look")]
        as_asked = same == asked and (style not in PARAGRAPHS or block.tag == style)
        if as_asked == bool(event.get("tweaked")):
            return "`tweaked` and the look it proposes do not agree"
    return ""


def landed(change: Node, event: dict, state: list[tuple[str, str, str]]) -> bool:
    """Whether new or moved blocks stand where the change says: behind
    ``after`` with its notes and the figures at it. ``state`` is that before."""
    if event.get("action") not in ("add", "move") or change.get("in") or event.get("tweaked"):
        return True
    place, name = event["anchor" if event["action"] == "add" else "to"], change.get("after")
    order = [u[1] for u in state if u[1] != event["target"]]
    if not name or name not in order:
        return bool(name) or change.get("kind") not in ("add", "move") or place["after"] is None
    if change.get("kind") not in ("add", "move"):
        return True
    if place["after"] not in order[order.index(name) :]:
        return False
    texts = {u[1]: u[2] for u in state}
    between = order[order.index(name) + 1 : order.index(place["after"]) + 1]
    return all(texts[k].startswith(("<aside", "<figure")) for k in between)


def results(text: str, change: Node) -> list[str]:
    """What a change of words can make of a text that holds its block."""
    old, new = words_of(change)
    starts = [m.start() for m in re.finditer(f"(?={re.escape(old)})", text)][:50] if old else [0]
    return [text[:at] + new + text[at + len(old) :] for at in starts]


def into_the_base(change: Node, both: dict[str, Node], text: str | None, tweaked: bool) -> str:
    """Whether a change that was accepted into its base made ``after`` of
    ``before``. ``text`` is that of the block of the base."""
    before, after = both["before"], both["after"]
    if before.attrs != after.attrs or before.get("id") != change.get("base"):
        return "the base has other attributes"
    if before.get("kind") == "add":
        pairs = list(zip(before.elements(), after.elements(), strict=False))
        other = [(a, b) for a, b in pairs if inline([a]) != inline([b])]
        if change.get("kind") or change.get("in").split(" ")[0] == before.get("id"):
            return ""
        if len(before.elements()) != len(after.elements()) or len(other) != 1:
            return "the base has other blocks"
        old, new = (shown(inline([n])) or "" for n in other[0])
        fits = lands_in(change) == other[0][0].get("id")
        as_asked = replaced(old, new, *words_of(change))
        return "" if fits and as_asked != tweaked else "the base reads otherwise"
    if change.get("kind") or before.get("kind"):
        return ""
    if lands_in(change) != lands_in(before) or text is None:
        return f"it is about {lands_in(change)}, the base about {lands_in(before)}"
    if words_of(before)[0] != words_of(after)[0]:
        return "the base quotes other words"
    pairs = [(a, b) for a in results(text, before) for b in results(text, after)]
    if any(replaced(a, b, *words_of(change)) for a, b in pairs) == tweaked:
        return "the base does not read as this change makes it"
    return ""


class Lane:
    """The pending changes, followed backwards through the history."""

    def __init__(self, doc: Doc):
        entries = [n for n in doc.entries("aim-changes") if n.tag == "aim-change"]
        self.now = {n.get("id"): n for n in entries}
        self.moved: set[str] = set()  # those whose place may have followed the text
        self.undone: set[str] = set()  # targets that a later event has put back

    def same(self, a: Node, b: Node) -> bool:
        exact = a.get("id") not in self.moved
        return inline([a]) == inline([b]) if exact else news(a) == news(b)

    def before(self, event: dict, batch: set[str], state: list[tuple[str, str, str]]) -> None:
        """Take one event back; ValueError when it does not fit."""
        if event.get("origin") == "undo":
            self.undone.add(event["target"])
        if "action" in event:
            self.moved |= self.now.keys()
        if event["kind"] == "resolution" and "proposed" in event:
            self.settle(event, batch, state)

    def settle(self, event: dict, batch: set[str], state: list[tuple[str, str, str]]) -> None:
        change, name = read_change(event["proposed"]), event["change"]
        kind, at = change.get("kind"), change.attrs.get("at")
        if change.get("id") != name or ("kind" in change.attrs and kind not in LEADS_TO):
            raise ValueError(f"`proposed` is not {name}")
        if at is not None and not is_time(at):
            raise ValueError(f"{name}: at={at!r}")
        place = lands_in(change)
        inside = f' id="{place}"'
        holds = next((u for u in state if u[1] == place), None) if place else None
        holds = holds or next((u for u in state if place and inside in u[2]), None)
        if place and holds is None and kind != "format":
            if not any(inside in inline([n]) for n in self.now.values()):
                raise ValueError(f"{name} is about {place}, which was not there")
        if not landed(change, event, state):
            raise ValueError(f"{name} landed elsewhere than behind {change.get('after') or '-'}")
        base, again = change.get("base"), self.now.get(name)
        if again is not None and not self.same(again, change):
            raise ValueError(f"{name} is another one later")
        if again is not None and "action" in event and event["target"] not in self.undone:
            raise ValueError(f"{name} is accepted and still pending")
        if "action" in event and base:
            raise ValueError(f"{name} went into the document before its base {base}")
        if "base" in event:
            both = {k: read_change(v) for k, v in event["base"].items()}
            text = shown(holds[2]) if holds else None
            if wrong := into_the_base(change, both, text, "tweaked" in event):
                raise ValueError(wrong)
            later = self.now.get(base)
            if later is None:
                raise ValueError(f"{base} is neither pending nor settled later")
            back = again is not None and self.same(later, both["before"])  # undone since
            if not back and not self.same(later, both["after"]):
                raise ValueError(f"{base} reads otherwise later")
            self.now[base] = both["before"]
            self.moved.discard(base)
        elif base and base not in self.now and base not in batch:
            raise ValueError(f"the base {base} was not pending")
        self.now[name] = change
        self.moved.discard(name)


def read_source(data: bytes) -> dict:
    """The kept parts, unpacked within the limits."""
    room, out = MOST["all kept parts"], {"parts": {}}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist()) > MOST["number of kept parts"]:
            raise TooMuch("too many entries")
        for item in z.infolist():
            name = item.filename
            if name.startswith("/") or ".." in name.split("/") or re.search(r"[\\:\x00]", name):
                raise ValueError(f"name of a part: {name}")
            if name in out["parts"]:
                raise ValueError(f"twice in the archive: {name}")
            with z.open(item) as f:
                content = f.read(min(room, MOST["one kept part"]) + 1)
            room -= len(content)
            if room < 0 or len(content) > MOST["one kept part"]:
                raise TooMuch("kept parts")
            out["parts"][name] = content
    out["manifest"] = json.loads(out["parts"]["aim/manifest.json"])
    out["first"] = out["parts"]["aim/first.html"].decode()
    return out


def picture_size(kind: str, data: bytes) -> tuple[int, int] | None:
    """Width and height that the bytes of a picture state; None when they are
    not a picture of this kind. A drawing in a file has no size to check."""

    def big(a: int, b: int) -> int:
        return int.from_bytes(data[a:b], "big")

    def small(a: int, b: int) -> int:
        return int.from_bytes(data[a:b], "little")

    if kind == "image/png" and data[:8] == b"\x89PNG\r\n\x1a\n":
        return big(16, 20), big(20, 24)
    if kind == "image/gif" and data[:6] in (b"GIF87a", b"GIF89a"):
        return small(6, 8), small(8, 10)
    if kind == "image/bmp" and data[:2] == b"BM":
        return small(18, 22), abs(int.from_bytes(data[22:26], "little", signed=True))
    if kind == "image/webp" and data[:4] + data[8:12] == b"RIFFWEBP":
        if data[12:16] == b"VP8X":
            return small(24, 27) + 1, small(27, 30) + 1
        if data[12:16] == b"VP8L":
            return (small(21, 25) & 0x3FFF) + 1, (small(21, 25) >> 14 & 0x3FFF) + 1
        return small(26, 28) & 0x3FFF, small(28, 30) & 0x3FFF
    at = 2 if kind == "image/jpeg" and data[:2] == b"\xff\xd8" else len(data)
    while at + 9 < len(data) and data[at] == 0xFF:
        if 0xC0 <= data[at + 1] <= 0xCF and data[at + 1] not in (0xC4, 0xC8, 0xCC):
            return big(at + 7, at + 9), big(at + 5, at + 7)
        at += 2 + big(at + 2, at + 4)
    return None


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
TEXT = set(REG["property_groups"]["Characters"]) - {"background", "--highlight", "vertical-align"}
CSS_KIND = {
    "decimal": "decimal",
    "lower-alpha": "aim-a",
    "upper-alpha": "aim-A",
    "lower-roman": "lower-roman",
    "upper-roman": "upper-roman",
    "leading-zero": "decimal-leading-zero",
}
LINE_KIND = {"double": "double", "wave": "wavy", "dot": "dotted", "dash": "dashed"}
# Order of the rules; what comes later wins where two are equally strong.
PLAIN, CELLS, HEADS, STYLES, LOOKS, ONE_OFFS, REST = range(1, 8)


class Sheet:
    """Rules on one line, sorted by rank. Rules of a rank that say the same are
    joined. They are written with ``:where`` and so weaker than any rule of
    the styles, unless ``strong``."""

    def __init__(self) -> None:
        self.rows: dict[tuple[float, bool, str, str], list[str]] = {}

    def add(self, rank: float, select: str, body: str, after: str = "", strong=False) -> None:
        if body:
            self.rows.setdefault((rank, strong, select, after), []).append(body)

    def text(self) -> str:
        joined: dict[tuple[float, bool, str, str], list[str]] = {}
        for (rank, strong, select, after), bodies in self.rows.items():
            joined.setdefault((rank, strong, after, ";".join(bodies)), []).append(select)
        out = []
        for (_, strong, after, body), selects in sorted(joined.items(), key=lambda j: j[0][0]):
            if strong:
                out.append(",".join(s + after for s in selects) + f"{{{body}}}")
            else:
                out.append(f":where({','.join(selects)}){after}{{{body}}}")
        return "".join(out)


def fixed_rules(doc: Doc) -> str:
    """What does not depend on the styles; only for what the document has."""
    nodes = [n for n in doc.body.walk()]
    tags = {n.tag for n in nodes}
    every = " ".join(n.get("style") for n in nodes)
    out = [":root{color-scheme:light}body{margin:0;background:#fff}"]
    beside = [
        s for s, tag in (("#page-parts", "section"), *((t, t) for t in LISTS[1:3])) if tag in tags
    ]
    areas, side_areas = ",".join(["main", *beside]), ",".join(beside)
    out.append(f"{areas}{{display:block;box-sizing:border-box;margin:0 auto}}")
    blocks = [t for t in PARAGRAPHS if t in tags]
    texts = ",".join(blocks + [t for t in ("td", "aside") if t in tags])
    out.append(
        f":where({texts}){{margin:0;font:normal 10pt/1.15 "
        '"Times New Roman",serif;color:canvastext;white-space:pre-wrap;'
        "overflow-wrap:break-word;tab-size:36pt;font-kerning:none}"
    )
    if any(n.tag in ("td", "aside") and holds_blocks(n) for n in nodes):
        out.append(":where(td,aside):has(>p,>h1,>h2,>h3,>table){white-space:normal}")
    if any(n.tag in (*PARAGRAPHS, "td") and not n.kids for n in nodes):
        empty = ",".join([*blocks, "td"])
        out.append(f":where({empty}):empty::after{{content:{css_string(chr(0x200B))}}}")

    def when(needed: bool, rules: str) -> None:
        if needed:
            out.append(rules)

    when("b" in tags, "b{font-weight:bold}")
    when({"sup", "sub"} & tags != set(), "sup,sub{font-size:65%;line-height:0}")
    when(
        "table" in tags,
        ":where(table){border-collapse:collapse}:where(td){vertical-align:top;padding:0 5.4pt}",
    )
    boxes = ",".join(t for t in ("figure", "nav", "aim-html", "aim-keep") if t in tags)
    when(boxes != "", f":where({boxes}){{display:block;margin:0;box-sizing:border-box}}")
    when("aim-html" in tags, "aim-html{position:relative;contain:content;overflow:hidden}")
    when("--turn:" in every, '[style*="--turn:"]{rotate:calc(var(--turn)*1deg)}')
    for way, scale in (("h", "-1 1"), ("v", "1 -1"), ("both", "-1 -1")):
        when(f"--flip:{way}" in every, f'[style*="--flip:{way}"]{{scale:{scale}}}')
    counted: list[str] = []
    for kind, own, style in (("fn", ":not(.en)", ""), ("en", ".en", ",lower-roman")):
        if not any(n.tag == "a" and n.classes[:1] == [kind] for n in nodes):
            continue
        counted += [kind, f"{kind}t"]
        out.append(
            f"a.{kind}:empty{{counter-increment:{kind}}}"
            f"a.{kind}:empty::after{{content:counter({kind}{style});font-size:65%;"
            f"vertical-align:super;line-height:0}}aside{own}{{counter-increment:{kind}t}}"
            f"aside{own}::before{{content:counter({kind}t{style}) {css_string(NBSP)}}}"
        )
    when(bool(counted), f"body{{counter-reset:{' '.join(counted)}}}")
    if "aside" in tags:
        out.append("aside{margin:2pt 0 6pt 18pt;padding-left:6pt;border-left:1pt solid #d0d0d0}")
        out.append("aside:has(>p)::before{float:left;margin-right:3pt;font-size:9pt}")
    marks = [f"a.{k}" for k in ("ref", "fn", "en") if any(n.classes[:1] == [k] for n in nodes)]
    marks += ["nav a"] if "nav" in tags else []
    when(bool(marks), f"{','.join(marks)}{{color:inherit;text-decoration:none}}")
    when("hr" in tags, "hr{border:0;border-top:1px dashed #b0b0b0;margin:12pt 0}")
    when(any(n.classes == ["page"] for n in nodes), "p:has(>br.page){break-after:page}")
    unseen = ",".join(t for t in ("aim-people", "aim-ranges", "aim-assets") if t in tags)
    when(unseen != "", f"{unseen}{{display:none}}")
    if beside:
        small = "font:9pt/1.4 Arial,sans-serif;color:#777"
        out.append(
            f"{side_areas}{{border-top:1px solid #d0d0d0;color:#444;font:9pt/1.4 Arial,sans-serif}}"
        )
        titles = [t for t in ("header", "footer") if t in tags] + [b for b in beside if b[0] != "#"]
        out.append(
            ",".join(f"{t}::before" for t in titles)
            + "{display:block;font:bold 8pt/1.8 Arial,sans-serif;color:#777}"
        )
        words = {
            "header": '"Header " attr(id)',
            "footer": '"Footer " attr(id)',
            "aim-changes": '"Suggested changes"',
            "aim-comments": '"Comments"',
        }
        out += [f"{t}::before{{content:{words[t]}}}" for t in titles]
    if "aim-changes" in beside or "aim-comments" in beside:
        entries = [t[:-1] for t in beside if t[0] != "#"]
        out.append(f"{','.join(entries)}{{display:block;margin:0 0 6pt}}")
        heads = ",".join(f"{t}::before" for t in entries)
        out.append(f"{heads}{{display:block;{small}}}")
        end = '" \u2013  " var(--who) ", " attr(at)'
        if "aim-change" in entries:
            where = 'attr(kind) " " attr(in) attr(of) " " attr(after)'
            out.append(
                f"aim-change::before{{content:{where} {end}}}aim-change[why]::after{{display:block;"
                "font:italic 9pt/1.4 Arial,sans-serif;content:attr(why)}aim-change[style]"
                "{all:unset!important;display:block!important;margin:0 0 6pt!important}"
                "ins{color:#1a6b2f}del{color:#a11}"
            )
        if "aim-comment" in entries:
            quote = '" \u201c" attr(on) "\u201d"'
            out.append(
                f"aim-comment::before{{content:attr(in) attr(of) {end}}}"
                f"aim-comment[on]::before{{content:attr(in) attr(of) {quote} {end}}}"
            )
            if any("re" in n.attrs for n in nodes):
                out.append("aim-comment[re]{margin-left:18pt}")
                out.append('aim-comment[re]::before{content:var(--who) ", " attr(at)}')
        authors = {n.get("by") for n in nodes if n.tag in entries}
        for n in doc.entries("aim-people"):
            if n.get("id") in authors:
                name = css_string(n.get("name"))
                out.append(f"[by={css_name(n.get('id'))}]{{--who:{name}}}")
        inner = f":is({','.join(b for b in beside if b[0] != '#')}) :is({','.join(blocks)})"
        if any(n.tag in PARAGRAPHS and up_tags(n) & set(entries) for n in nodes):
            out.append(f"{inner}::before{{content:none!important}}")
            small = "margin:0!important;padding:0!important;text-indent:0!important"
            out.append(f"{inner}{{font:inherit!important;{small}}}")
    hidden = f"{side_areas}{{display:none}}" if beside else ""
    breaks = "hr{border:0;margin:0;break-before:page}" if "hr" in tags else ""
    same = '[style*="--break:continuous"]'
    breaks += f"{same}{{break-before:auto}}" if "--break:continuous" in every else ""
    out.append(f"@media print{{{hidden}main{{padding:0;max-width:none}}{breaks}}}")
    return "".join(out)


def up_tags(node: Node) -> set[str]:
    return {u.tag for u in up(node)}


def line_height(value: str, font: str) -> str:
    factor = METRICS.get(font.strip('"'), 1.2)
    if value.startswith("exact "):
        return value[6:]
    if value.startswith("min "):
        return f"max({value[4:]},{factor}em)"
    return f"{round(float(value or 1) * factor, 3):g}"


def height_of(d: dict[str, str]) -> str:
    return line_height(d.get("--line", "1"), d.get("font-family", ""))


def page_width(doc: Doc) -> tuple[str, str]:
    page = next((r for r in doc.styles.rules if r.kind == "page" and not r.name), None)
    size = (page.get("size") if page else "") or "A4"
    if "pt" in size:
        width = size.split(" ")[0]
    else:
        width = f"{REG['page_sizes'][size.split(' ')[0]]['landscape' in size]}pt"
    return width, (page.get("margin") if page else "") or "72pt"


def lacking(doc: Doc, d: dict[str, str], under: dict[str, str], classes: set[str]) -> str:
    """What CSS lacks, for the declarations ``d`` over the weaker ``under``."""
    css, font = [], d.get("font-family", under.get("font-family", '"Times New Roman"'))
    if "--line" in d or "font-family" in d:
        css.append("line-height:" + line_height(d.get("--line", under.get("--line", "1")), font))
    if "--underline" in d:
        kind, _, colour = d["--underline"].partition(" ")
        look = next((v for k, v in LINE_KIND.items() if k in kind), "solid")
        line = "none" if kind == "none" else f"underline {look} {colour}".rstrip()
        css.append(f"text-decoration:{line}")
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
        room = 0 if stops[0][1] == "left" else tail(doc, classes, stops[0][1])
        css.append(f"tab-size:{max(float(stops[0][0][:-2]) - room, 18):g}pt")
    return ";".join(css)


def tail(doc: Doc, classes: set[str], align: str) -> float:
    """Room for the longest text after the last tab, estimated."""
    found = [
        text_of(n).split("\t")[-1]
        for n in doc.body.walk()
        if n.tag in PARAGRAPHS and classes <= set(n.classes) and "\t" in text_of(n)
    ]
    return 6 + 5.5 * max(map(len, found), default=3) / (2 if align == "center" else 1)


def number_rules(doc: Doc, sheet: Sheet, rank: float, select: str, use: str, strong: bool) -> None:
    """The number of a list before a paragraph."""
    styles = doc.styles
    if use == "none":
        sheet.add(rank, select, "counter-increment:none", strong=strong)
        sheet.add(rank, select, "content:none", "::before", strong=strong)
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
    css = f"counter-increment:{key}-{at}"
    sheet.add(
        rank, select, css + (f";counter-set:{' '.join(resets)}" if resets else ""), strong=strong
    )
    text = []
    for piece in re.split(r"(%[1-9])", css_text(level.get("--text", '""'))):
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
        text.append(css_string("\t"))
    if "--follow" not in level and hang.startswith("-"):
        look += ["display:inline-block", "text-indent:0", f"min-width:{hang[1:]}"]
    body = ";".join(["content:" + (" ".join(text) or "none"), *look])
    sheet.add(rank, select, body, "::before", strong=strong)


def engine_css(doc: Doc) -> str:
    """Rules for browsers, made from the document (spec, "Rules for browsers")."""
    styles, sheet = doc.styles, Sheet()
    nodes = [n for n in doc.body.walk()]
    tags = {n.tag for n in nodes}
    classes = {c for n in nodes for c in n.classes} | {n.get("as") for n in nodes}
    base = {t: styles.of(t) for t in PARAGRAPHS}
    width, margin = page_width(doc)
    m = four(margin)
    beside = [
        s for s, t in (("#page-parts", "section"), *((t, t) for t in LISTS[1:3])) if t in tags
    ]
    areas = (
        f"{','.join(beside)}{{max-width:{width};padding:9pt {m[1]} 9pt {m[3]}}}" if beside else ""
    )
    out = [f"@media screen{{main{{max-width:{width};padding:{margin}}}{areas}}}"]
    # counters: one set per instance of a list
    lists = [n for n in nodes if n.tag in PARAGRAPHS and not up_tags(n) & set(LISTS)]
    uses = {list_use(styles, n) for n in lists} - {"none"}
    reset, kinds = [], set()
    for name in sorted({u.rsplit(" ", 1)[0] for u in uses}):
        for depth in range(1, 10):
            if level := styles.level(f"{name} {depth}"):
                reset.append(f"{counter(name)}-{depth} {int(level.get('--start', 1)) - 1}")
                kinds.add(level_kind(level))
    for kind, letters in (("lower-alpha", "abcdefghijklmnopqrstuvwxyz"), ("upper-alpha", "")):
        if kind in kinds:
            symbols = " ".join(letters or "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
            out.append(f"@counter-style {CSS_KIND[kind]}{{system:symbolic;symbols:{symbols}}}")
    if reset:
        apart = [t for t in ("main", "aside", "figure", "header", "footer") if t in tags]
        out.append(f"{','.join(apart)}{{counter-reset:{' '.join(reset)}}}")
    # styles and looks
    for s in dict.fromkeys(s for rule in styles.rules for s in rule.selectors):
        sort = styles.sort_of(s)
        if s.removeprefix(".") not in (tags if sort == "p" else classes):
            continue
        s = css_select(s)
        d = styles.of(s)
        rank = {"p": PLAIN if s == "p" else HEADS, "look": LOOKS}.get(sort, STYLES)
        element = s if sort == "p" else styles.element(s[1:])
        if "font-family" in d:  # the same rule again, with fonts to fall back on
            sheet.add(rank, s, f"font-family:{fallback(d['font-family'])}", strong=True)
        if "--highlight" in d:
            sheet.add(rank, s, f"background:{highlight(d['--highlight'])}", strong=True)
        own = {s[1:]} if s[0] == "." else set()
        sheet.add(rank, s, lacking(doc, d, {} if sort == "p" else base[element], own))
        if "--list" in d and d["--list"].rsplit(" ", 1)[0] in {
            u.rsplit(" ", 1)[0] for u in uses
        } | {"none"}:
            number_rules(doc, sheet, rank, s, d["--list"], strong=False)
            level = styles.level(d["--list"]) or {}
            inherited = plain({k: v for k, v in level.items() if k in INDENTS and k not in d})
            select = {"p": f":where({s})", "look": s}.get(sort, f"{element}:where({s})")
            sheet.add(rank, select, inherited, strong=True)
        if d.get("--contextual") == "1":
            same = s if sort != "p" else f"{s}:not([class])"
            sheet.add(rank, f"{same}+{same}", "margin-top:0", strong=True)
            sheet.add(rank, f"{same}:has(+{same})", "margin-bottom:0", strong=True)
    if any(n.tag == "a" and not n.classes for n in nodes):
        sheet.add(PLAIN, "a[href]:not([class])", plain(styles.of(".hyperlink")))
    # bare text of cells and notes is a paragraph
    cell = {k: v for k, v in base["p"].items() if k in TEXT or k in ("text-align", "--line")}
    if "td" in tags:
        sheet.add(PLAIN, "td", f"{plain(cell)};line-height:{height_of(cell)}".strip(";"))
    for kind, select in (("footnote-text", "aside:not(.en)"), ("endnote-text", "aside.en")):
        if any(n.tag == "aside" and bool(n.classes) == (kind[0] == "e") for n in nodes):
            own = {k: v for k, v in styles.of("." + kind).items() if k in TEXT or k == "--line"}
            note = {**cell, **own}
            sheet.add(PLAIN, select, f"{plain(note)};line-height:{height_of(note)}".strip(";"))
    table_rules(doc, sheet, base["p"])
    for n in {(n.tag, n.get("class"), n.get("style")): n for n in nodes}.values():
        if any(k[:2] == "--" for k in n.look) and n.tag != "aim-change":
            one_off(doc, sheet, n, base)
    for n in doc.main.elements():
        if n.tag == "hr":
            name = n.classes[1] if len(n.classes) > 1 else "auto"
            here = f"#{css_name(n.get('id'))}~*"
            sheet.add(REST + n.line / 1e9, here, f"page:{css_name(name)}")
    return fixed_rules(doc) + "".join(out) + sheet.text()


INDENTS = ("padding-left", "padding-right", "text-indent")


def one_off(doc: Doc, sheet: Sheet, n: Node, base: dict[str, dict[str, str]]) -> None:
    """The ``style`` attribute of an element."""
    d, select = n.look, one(n)
    under = dict(base.get(n.tag, {}))
    for c in n.classes:
        under.update(doc.styles.of("." + c))
    css = [lacking(doc, d, under, set(n.classes))]
    if "--highlight" in d:
        css.append(f"background:{highlight(d['--highlight'])}")
    if "--height" in d:
        css.append(f"height:{d['--height'].split(' ')[1]}")
    if d.get("--align") in ("center", "right"):
        css.append("margin-left:auto" + (";margin-right:auto" if d["--align"] == "center" else ""))
    if "--wrap" in d:
        css.append(floating(d))
    sheet.add(ONE_OFFS, select, ";".join(filter(None, css)), strong=True)
    if "--before" in d:
        sheet.add(ONE_OFFS, select, 'content:"";display:table-cell', "::before", strong=True)
    if "--list" in d and n.tag in PARAGRAPHS:
        number_rules(doc, sheet, ONE_OFFS, select, d["--list"], strong=True)
        level = doc.styles.level(d["--list"]) or {}
        inherited = plain({k: v for k, v in level.items() if k in INDENTS and k not in d})
        sheet.add(ONE_OFFS, select, inherited, strong=True)


def highlight(name: str) -> str:
    return REG["highlight_colours"].get(name, "none")


def fallback(font: str) -> str:
    serif = font.strip('"') in ("Times New Roman", "Cambria", "Georgia", "Garamond")
    mono = font.strip('"') in ("Courier New", "Consolas")
    twin = {"Calibri": "Carlito,", "Cambria": "Caladea,"}.get(font, "")
    return f"{css_font(font)},{twin}" + (
        "Georgia,serif" if serif else "monospace" if mono else "Arial,sans-serif"
    )


def css_text(value: str) -> str:
    """The text that a string in CSS stands for."""
    return re.sub(
        r"\\(?:([0-9a-f]{1,6}) |(.))",
        lambda m: chr(int(m[1], 16)) if m[1] else m[2],
        value[1:-1],
    )


def css_string(text: str) -> str:
    """The one way in which text gets into the rules for browsers: a string in
    which nothing can end the string, the rule or the style element."""
    text = text.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3c ")
    return '"' + NOT_IN_CSS.sub(lambda m: f"\\{ord(m[0]):x} ", text) + '"'


def css_name(name: str) -> str:
    """The one way in which a name gets into them: as it is, or not at all."""
    if not NAME.fullmatch(name):
        raise ValueError(f"not a name: {name[:40]!r}")
    return name


def css_select(selector: str) -> str:
    """The selector of a rule of the styles."""
    return selector if selector in PARAGRAPHS else "." + css_name(selector[1:])


def css_font(value: str) -> str:
    return css_string(css_text(value)) if value[:1] == '"' else value


def one(n: Node) -> str:
    """Selector for elements with the tag, the classes and the style of this one."""
    classes = "".join("." + css_name(c) for c in n.classes)
    return f"{n.tag}{classes}[style={css_string(n.get('style'))}]"


def counter(name: str) -> str:
    return "n-" + "_".join(map(css_name, name.split("/")))


def plain(d: dict[str, str]) -> str:
    return ";".join(
        f"{n}:{fallback(v) if n == 'font-family' else v}"
        for n, v in d.items()
        if not n.startswith("--")
    )


def floating(d: dict[str, str]) -> str:
    wrap = d["--wrap"].split(" ")
    across = d.get("--at", "column 0, paragraph 0").split(", ")[0].split(" ")
    right = across[1] == "right" or (across[1].endswith("pt") and float(across[1][:-2]) > 200)
    if wrap[0] in ("square", "tight", "through"):
        gap = next((w for w in wrap[1:] if w.endswith("pt")), "9pt")
        edge = "left" if right else "right"
        return f"float:{'right' if right else 'left'};margin-{edge}:{gap}"
    if across[1] in ("center", "right"):
        return "margin-left:auto" + (";margin-right:auto" if across[1] == "center" else "")
    return ""


TOP_ROW = ">:is(thead,tbody:not(thead+*))>tr:first-child"
CELL_LINES = ("padding", "border", "--inside", "--line", "text-align")


def table_rules(doc: Doc, sheet: Sheet, normal: dict[str, str]) -> None:
    """Parts of table styles as selectors, weaker than any class. The words of
    ``data-look`` are matched one by one."""
    known, found = doc.styles.named("table"), {}
    tables = [n for n in doc.body.walk() if n.tag == "table"]
    for t in tables:
        for c in t.classes:
            if c in known:
                parts = {p.head: p.good for p in known[c].inner}
                found.setdefault(f"table.{css_name(c)}", ([], parts))[0].append(t)
    for t in tables:
        own = {k: v for k, v in t.look.items() if k.startswith(CELL_LINES)}
        if own:
            select = f"table[style={css_string(t.get('style'))}]"
            found.setdefault(select, ([], {"all": own}))[0].append(t)
    rank = [CELLS + 0.0]

    def add(select: str, body: str, strong: bool = False) -> None:
        rank[0] += 1e-5
        sheet.add(rank[0], select, body, strong=strong)

    for select, (tables, parts) in found.items():
        for part in REG["table_parts"]:
            words = part_words(part)
            using = [t for t in tables if set(words) <= set(t.get("data-look").split())]
            if part in parts and using:
                looks = select + "".join(f"[data-look~={w}]" for w in words)
                part_rules(add, looks, using, part, parts, normal)


def part_words(part: str) -> list[str]:
    """The words of ``data-look`` that switch a part on."""
    if part == "all":
        return []
    if part.startswith(("top-", "bottom-")):
        down, across = part.split("-")
        return [
            "first-row" if down == "top" else "last-row",
            "first-column" if across == "left" else "last-column",
        ]
    return [next(k for k, (_, on) in REG["table_looks"].items() if part in on.split(", "))]


def bands(part: str, size: int, tables: list[Node], rows: bool) -> list[tuple[str, str]]:
    """(condition on the table, selector) for one band of rows or columns.
    Bands begin after the first row or column where that is switched on."""
    first, last = ("first-row", "last-row") if rows else ("first-column", "last-column")
    forms, out = set(), []
    for t in tables:
        head = next((len(k.elements()) for k in t.elements() if k.tag == "thead"), 0)
        forms.add((head if rows else 0, first in t.get("data-look").split()))
    ending = any(last in t.get("data-look").split() for t in tables)
    path = ">tbody>:last-child" if rows else ">*>*>:last-child"
    stop = f":not([data-look~={last}]{path})" if ending else ""
    step, begin = 2 * size, 1 if part.startswith("odd") else size + 1
    for head, on in sorted(forms):
        only = (
            ""
            if len(forms) == 1
            else (f"[data-look~={first}]" if on else f":not([data-look~={first}])")
        )
        if rows and len(forms) > 1:
            only += (
                f":has(>thead>tr:nth-child({head}):last-child)" if head else ":not(:has(>thead))"
            )
        for band in range(begin, begin + size):
            at = band + on - head
            place = f":nth-child({step}n+{at if at > 0 else at % step})"
            out.append((only, (">tbody>tr" if rows else "td") + place + stop))
            if rows and head > on:
                out.append((only, f">thead>tr:nth-child({step}n+{band + on})"))
    return out


def part_rules(add, looks: str, tables: list[Node], part: str, parts: dict, normal: dict) -> None:
    """One part of one table style."""
    d, every = parts[part], parts.get("all", {})
    top, end = [("", TOP_ROW)], [("", ">tbody>tr:last-child")]
    if any(len(rows_of(t)) == 1 for t in tables):  # in a table of one row the first row counts
        end = [("", ">tbody>tr:last-child:not(tbody:not(thead+*)>:only-child)")]
    rows, cols = [("", ">*>tr")], [("", "td")]
    if part == "first-row" or part.startswith("top-"):
        rows = top
    elif part == "last-row" or part.startswith("bottom-"):
        rows = end
    elif part.endswith("-rows"):
        rows = bands(part, int(every.get("--band-rows", 1)), tables, True)
    if part == "first-column" or part.endswith("-left"):
        cols = [("", "td:first-child")]
    elif part == "last-column" or part.endswith("-right"):
        cols = [("", "td:last-child")]
    elif part.endswith("-columns"):
        cols = bands(part, int(every.get("--band-columns", 1)), tables, False)
    by_place = []
    if part in ("first-column", "last-column"):  # a merged cell hides who is first in a row
        merged = [
            t
            for t in tables
            if t.get("id")
            and any(
                {"rowspan", "colspan"} & c.attrs.keys() or "--before" in c.look for c in t.walk()
            )
        ]
        by_place = [s for t in merged for s in merged_cells(t, part)]
        looks += "".join(f":not(#{css_name(t.get('id'))})" for t in merged)

    def cells(rows: list[tuple[str, str]], cols: list[tuple[str, str]], after: str = "") -> str:
        found = [f"{looks}{a}{b}{row}>{col}{after}" for a, row in rows for b, col in cols]
        return ",".join(found + [s + after for s in by_place])

    line, font = d.get("--line"), d.get("font-family", normal.get("font-family", ""))
    text = {k: v for k, v in d.items() if k in TEXT or k == "text-align"}
    css = [
        plain({k: v for k, v in d.items() if k in ("background", "vertical-align", "writing-mode")})
    ]
    css.append(plain(text))
    height = line_height(line or normal.get("--line", "1"), font)
    if line or "font-family" in d:
        css.append(f"line-height:{height}")
    blocks = any(c.tag == "td" and holds_blocks(c) for t in tables for c in t.walk())
    if part == "all":
        gaps = {**normal, **{k: v for k, v in d.items() if k.startswith("margin")}}
        box = [side(d, "padding", s) or ("5.4pt" if s in ("left", "right") else "0") for s in SIDES]
        bare = " ".join(shortest(box))
        for i, s in ((0, "top"), (2, "bottom")):
            gap = side(gaps, "margin", s) or "0"
            if gap != "0":
                box[i] = f"calc({'0pt' if box[i] == '0' else box[i]} + {gap})"
        padding = " ".join(shortest(box)) if "calc" not in "".join(box) else " ".join(box)
        css.append(f"padding:{padding}")
        across, down = (
            d.get("--inside-h", d.get("border", "")),
            d.get("--inside-v", d.get("border", "")),
        )
        edge = {s: side(d, "border", s) for s in SIDES}
        one = {across, down, *edge.values()}
        if len(one) == 1:
            css.append(f"border:{across}" if across else "")
            across = down = ""
            edge = {}
    else:
        across, down = (
            d.get("--inside-h", d.get("border", "")),
            d.get("--inside-v", d.get("border", "")),
        )
        edge = {s: side(d, "border", s) for s in SIDES}
    row_part = "row" in part or part.startswith(("top-", "bottom-"))
    column_part = "column" in part or part.startswith(("top-", "bottom-"))
    lines = {
        "top": edge.get("top") if row_part else across,
        "bottom": edge.get("bottom") if row_part else across,
        "left": edge.get("left") if column_part else down,
        "right": edge.get("right") if column_part else down,
    }
    css += [f"border-{s}:{v}" for s, v in lines.items() if v]
    add(cells(rows, cols), ";".join(filter(None, css)))
    if not row_part:
        for s, ends in (("top", top), ("bottom", end)):
            if edge.get(s) and edge[s] != across:
                add(cells(ends, cols), f"border-{s}:{edge[s]}")
    if not column_part:
        for s, place in (("left", "first"), ("right", "last")):
            if edge.get(s) and edge[s] != down:
                add(cells(rows, [("", f"td:{place}-child")]), f"border-{s}:{edge[s]}")
    if not blocks:
        return
    if part == "all":
        add(cells(rows, cols, ":has(>p)"), f"padding:{bare}")
    inner = {**text, **{k: v for k, v in d.items() if k.startswith("margin")}}
    add(f"p:where({cells(rows, cols, '>*')})", plain(inner), strong=True)
    if line or "font-family" in d:
        add(cells(rows, cols, ">p"), f"line-height:{height}")


def merged_cells(t: Node, part: str) -> list[str]:
    """Selectors for the cells of a column part, counted by grid place."""
    places, _, columns = grid(t)
    rows, names = rows_of(t), []
    for (y, x), cell in places.items():
        wide = cell.number("colspan")
        if (part == "first-column" and x == 1) or (part == "last-column" and x + wide > columns):
            row = rows[y - 1]
            holder = "thead" if row.up and row.up.tag == "thead" else "tbody"
            at = [r for r in rows if r.up is row.up].index(row) + 1
            nth = row.elements().index(cell) + 1
            names.append(
                f"#{css_name(t.get('id'))}>{holder}>tr:nth-child({at})>td:nth-child({nth})"
            )
    return names


# ---------------------------------------------------------- generated parts
def fill(text: str) -> str:
    """Canonical form, the rules for browsers, the outline and the last hash."""
    doc = Doc(canonical(Doc(text)))
    part = doc.part("style", "aim-engine")
    if part is not None:
        part.raw = engine_css(doc)
        part.attrs["data-of"] = REG["spec_version"]
    raw = doc.script("aim-history+jsonl")
    if raw:
        log = [json.loads(line) for line in raw.split("\n")]
        if "doc_hash" in log[-1]:
            log[-1]["doc_hash"] = doc_hash(doc.units(), doc.pictures)
        first = log[0]
        if "snapshot" in first:
            state = replay(doc, log[1:])
            first["snapshot"] = projection(state, doc.pictures).rstrip("\n").split("\n")
            first["doc_hash"] = doc_hash(state, doc.pictures)
        doc.part("script", "application/aim-history+jsonl").raw = "\n".join(map(json_line, log))
    if raw := doc.script("aim-meta+json"):
        meta = json.loads(raw)
        if "toc" in meta:
            meta["toc"] = outline(doc)
            meta["toc_doc_hash"] = doc_hash(doc.units(), doc.pictures)
        doc.part("script", "application/aim-meta+json").raw = json_line(meta)
    return serialize(doc.root)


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
        "Parts of the head and the body",
        "In the head, each on a line of its own (`S014`, `X011`):",
        table(["Part", "There", "Holds"], [[f"`{a}`", b, c] for a, b, c in r["head_order"]]),
        "In the body:",
        table(["Part", "There", "Holds"], [[f"`{a}`", b, c] for a, b, c in r["file_order"]]),
    )
    part(
        "Elements",
        "`data-control*` stands for the attributes of form controls in A.3. "
        "What is not in this table, or not in the column **Holds** of the element around "
        "it, does not occur (`V002`, `V003`, `S042`).",
        table(
            ["Element", "Stands in", "Holds", "Attributes"],
            [
                [f"`{k}`", e["in"], e["holds"], ticks(e["attributes"])]
                for k, e in r["elements"].items()
            ],
        ),
    )
    spelled = {**r["attributes"], **r["control_attributes"]}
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
        "**Patterns.** The whole value fits. On `svg` in the text `width` and `height` are a "
        "`<size>` of A.5, on the `svg` of the pictures `0`. Dates and times are days that exist.",
        "```text\n"
        + "\n".join(f"{k}: {a['pattern']}" for k, a in spelled.items() if a.get("pattern"))
        + "\n```",
    )
    orders = r["attribute_order"]
    part(
        "Order of attributes",
        table(
            ["On", "First, in this order"],
            [
                ["`html`", ticks(orders["html"])],
                ["`meta`", ticks(orders["meta"])],
                ["`script`; `style`", ticks(orders["script"]) + "; " + ticks(orders["style"])],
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
        "Written as links instead:",
        table(
            ["Field", "Written", "As a field only with one of these switches"],
            [
                [k, a, " ".join(f"`{x}`" for x in b.split())]
                for k, (a, b) in r["refused_fields"].items()
            ],
        ),
        "`\\* MERGEFORMAT` is not carried: a tool that computes a result again keeps its look. "
        "`\\h` is not either, since a reference in `.aim` is always a link.",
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
    beside, rows = r["together"], []
    for tag, kind, needs, may in beside["rows"]:
        name = kind if kind[:1] in ("(", "") else f"`{kind}`"
        word, holds = r["change_kinds"].get(kind, ("", ""))
        rows.append([tag, [name, word, ticks(needs), ticks(may), holds]])
    always = {tag: ticks(names) for tag, names in beside["always"].items()}
    part(
        "Kinds of change and range",
        "What an entry names decides what else it may have; the first row whose **Needs** are "
        "there holds (`P020`, `R008`). Every `aim-change` may have " + always["aim-change"] + ".",
        table(
            ["`kind` of a change", "In Word", "Needs", "May have", "Content"],
            [row for tag, row in rows if tag == "aim-change"],
        ),
        "Every `aim-comment` has " + always["aim-comment"] + ", every `aim-range` "
        f"{always['aim-range']} and what its kind needs:",
        table(
            ["Element", "Needs", "May have"],
            [[f"`{tag}`", row[2], row[3]] for tag, row in rows if tag != "aim-change"],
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
        table(["Field", "Is", "Meaning"], [[f"`{k}`", a, b] for k, (a, b) in h["fields"].items()]),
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
        "Schemes of links: " + ticks(s["link_schemes"]) + "; or a path without one.",
        "Pictures: " + ticks(s["image_types"]) + ".",
        "Elements of a drawing: " + ticks(s["svg_elements"]) + ".",
        "Attributes of a drawing: " + ticks(s["svg_attributes"]) + ".",
        "Elements of a formula: " + ticks(s["mathml_elements"]) + ".",
        "Their attributes: " + ticks(s["mathml_attributes"]) + ".",
        "Elements of an HTML block; in its `svg` those of a drawing: "
        + ticks(s["html_block_elements"])
        + ".",
        "Attributes of an HTML block, besides those of a drawing: "
        + ticks(s["html_block_attributes"])
        + ".",
        "Rules with `@` in the CSS of an HTML block: " + ticks(s["css_at_rules"]) + ".",
        "Functions in it: " + ticks(s["css_functions"]) + ".",
        table(["Limit on", "Is"], [[k, v] for k, (_, v) in s["limits"].items()]),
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
    e = r["engine"]
    part(
        "Selectors in the rules for browsers",
        "The rules of section 15 are read back against this list (`X006`), whatever made "
        "them. Before that, a selector with commas is taken apart, and `:where(a,b)::before` "
        "is read as `a::before` and `b::before`. Each one fits a pattern as a whole and sets "
        "only the properties named under it. A `<name>` in a pattern stands for the pattern at "
        "the end.",
        "```text\n"
        + "\n".join(f"{what}\n  {form}\n  sets: {sets}" for what, form, sets in e["forms"])
        + "\n\n"
        + "\n".join(f"<{k}>: {v}" for k, v in e["names"].items())
        + "\n```",
        "Around the rules stand at most `@media screen` and `@media print`, and "
        "`@counter-style aim-a` and `aim-A` with the 26 letters. Functions are "
        + ticks(sorted(SAID))
        + ". Strings stand in `content`, `font`, `font-family` and `--who` only; those of "
        "`content` are texts of the lists of this document or one of these: "
        + ", ".join(f"`{json.dumps(w)}`" for w in e["words"] if w)
        + "; those of `--who` are names from `aim-people`. `display:none` is for the parts "
        "that are not seen, in print for what stands beside the text, and where a style of the "
        "document says it.",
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
# What cannot be asked of one line without the document it stands in: a
# history, a use of a rule, a target with the number that a reference shows.
AROUND = {"H001", "V027", "R005"}
DOT = "R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"  # a picture of one pixel
RANKS = ("main", "@page{", "@page ", "@list ", "p{", ".p{", ".t{", ".l{", "@table ")


def stand_ins(example: str) -> tuple[dict[str, int], list[str], str]:
    """What an example names and does not hold: rules with their rank, blocks,
    and parts beside the text."""
    rules, blocks, rest = {}, [], ""
    for tag, _, names in re.findall(r"<([a-z0-9-]+)([^<>]*?) (?:class|as)=\"([^\"]+)\"", example):
        for name in set(names.split()) - set(REG["reserved_classes"]) - {"none"}:
            if tag in ("p", "aim-change") or tag in HEADINGS:
                level = f"--outline:{tag[1]}" if tag in HEADINGS else "margin:0"
                rules[f".{name}{{{level}}}"] = 5
            elif tag == "table":
                rules[f"@table {name}{{\nall{{margin:0}}\n}}"] = 8
            elif tag == "hr":
                rules[f"@page {name}{{margin:72pt}}"] = 2
            else:
                rules[f".{name}{{--on:text;font-weight:bold}}"] = 6
    for name in re.findall(r"--(?:based-on|next|link):([\w-]+)", example):
        if name not in (*PARAGRAPHS, "none") and f".{name}{{" not in example:
            rules[f".{name}{{margin:0}}"] = 5
    for name, level in re.findall(r"--list:([\w-]+)[/\w-]* (\d)", example):
        rules[f'@list {name}{{\n{level}{{--text:"%{level}."}}\n}}'] = 3
    if m := re.match(r"@list ([\w-]+)/", example):
        rules[f'@list {m[1]}{{\n1{{--text:"%1."}}\n}}'] = 3
    for key in dict.fromkeys(re.findall(r'href="#(\w+)"', example)):
        if key not in ("k2ma", "w9re") and "img-" not in key and 'class="fn"' not in example:
            blocks.append(f'<p id="{key}">Somewhere else</p>')
    parts = dict.fromkeys(re.findall(r"--(header|footer)(?:-first|-even)?:((?:hd|ft)\d+)", example))
    if parts:
        inner = "".join(f'<{t} id="{key}"><p>Report</p></{t}>' for t, key in parts)
        rest += f'<section id="page-parts">{inner}</section>'
    if 'by="mk"' in example:
        rest += '<aim-people><aim-person id="mk" name="Maria Keller"></aim-person></aim-people>'
    return rules, blocks, rest


def example_errors(example: str) -> list[tuple[str, int, str]]:
    """Rules that one example of the spec breaks, in a document made around it."""
    example = example.replace("\u21e5", "\t")
    rules, blocks, rest = stand_ins(example)
    rules.setdefault("main{--layout:15}", 0)
    after, assets = "", ""
    body = [
        '<p id="k2ma">within thirty (30) days of receipt</p>',
        '<table id="t5cz"><tr><td>a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr></table>',
        '<p id="w9re">on time</p>',
        *blocks,
    ]
    tag = m[1] if (m := re.match(r"<([a-z0-9-]+)", example)) else ""
    if example.startswith(("main{", "@", "p{", "h1{", ".")):
        rank = (
            next(i for i, r in enumerate(RANKS) if example.startswith((r, r.replace("p", "h1"))))
            if example[0] != "."
            else 6
            if "--on:text" in example
            else 5
        )
        rules = {r: k for r, k in rules.items() if rank or k}
        rules[example] = rank
    elif tag in ("header", "footer"):
        rules[f"@page{{--{tag}:{re.search('id=.([a-z0-9]+)', example)[1]}}}"] = 1
        rest = f'<section id="page-parts">{example}</section>'
    elif tag == "symbol":
        key = re.search('id="([^"]+)"', example)[1]
        body.append(
            '<p id="ex01"><svg role="img" aria-label="Dot" width="1pt" height="1pt">'
            f'<use href="#{key}"/></svg></p>'
        )
        assets = f'<aim-assets><svg width="0" height="0">{example}</svg></aim-assets>'
    elif tag.startswith("aim-") and tag not in ("aim-html", "aim-keep"):
        first = '<aim-comment id="m-1" in="k2ma" on="receipt" by="mk" at="2026-12-19T16:20Z">'
        first = first + "Why?</aim-comment>" if ' re="' in example else ""
        rest += f"<{tag}s>{first}{example}</{tag}s>"
    elif tag == "aside":
        kind, key = ("en" if 'class="en"' in example else "fn"), re.search('id="(.+?)"', example)
        body += [f'<p id="ex01">Text<a class="{kind}" href="#{key[1]}"></a></p>', example]
    elif tag in (*FLOW, "hr"):
        if ' id="' not in example.partition(">")[0]:  # a writer gives every block one
            example = f'<{tag} id="ex01"{example[len(tag) + 1 :]}'
        body.append(example)
    else:
        body.append(f'<p id="ex01">{example}</p>')
        if m := re.search(r'class="(fn|en)" href="#(\w+)"', example):
            body.append(
                f'<aside id="{m[2]}"' + (' class="en"' if m[1] == "en" else "") + ">Note</aside>"
            )
    if m := re.search(r'data-options="(\w+)"', example):
        rest += f'<datalist id="{m[1]}"><option>at once</option></datalist>'
    if "<use" in example:
        key = "img-" + sha(base64.b64decode(DOT))[:6]
        assets = (
            f'<aim-assets><svg width="0" height="0"><symbol id="{key}" viewBox="0 0 1 1"><image '
            f'width="1" height="1" href="data:image/gif;base64,{DOT}"/></symbol></svg></aim-assets>'
        )
    after = '<style id="aim-engine" data-of=""></style>' + assets
    text = FRAME.replace("@POLICY@", REG["security"]["content_policy"])
    text = text.replace("@STYLES@", "\n".join(sorted(rules, key=rules.get)))
    filled = fill(text.replace("@BODY@", "\n".join(body)).replace("@REST@", rest + after))
    found = [f for f in Check(filled).found if f[0] not in AROUND]
    if "".join(example.split()) not in "".join(filled.split()):
        found.append(("C001", 0, "the example is not in canonical form"))
    return found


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
            check = Check(path.read_text("utf-8"))
            bad += bool(check.errors())
            print(path.name, "" if check.found else "clean")
            for code, line, message in check.found:
                print(f"  {REG['lint_rules'][code][0]} {code} line {line}: {message}")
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
