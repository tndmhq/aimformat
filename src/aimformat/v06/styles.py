"""The closed style grammar and declarations of 0.6."""

from __future__ import annotations

import re
from collections.abc import Iterator
from functools import lru_cache

from .registry import (
    ORDER,
    OTHER_SPELLING,
    PAGE_MARGIN,
    PARAGRAPHS,
    PROPS,
    REG,
    VALUES,
    _value_pattern,
)
from .tree import Node, ancestors, holds_blocks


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
    if size is not None:
        for name, (w, h) in REG["page_sizes"].items():
            if sorted((float(size[1]), float(size[2]))) == sorted((w, h)):
                d["size"] = name + ("" if float(size[1]) == w else " landscape")
    if "--kind" in d and d["--kind"] == level_kind({"--text": d.get("--text", "")}):
        del d["--kind"]
    return list(d.items())


# ------------------------------------------------------------------- styles
def split_outside(text: str, mark: str) -> list[str]:
    """Split at a delimiter outside quoted strings."""
    pieces: list[str] = []
    quoted = escaped = False
    start = 0
    for i, char in enumerate(text):
        if escaped:
            escaped = False
        elif quoted and char == chr(92):
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif char == mark and not quoted:
            if piece := text[start:i].strip():
                pieces.append(piece)
            start = i + 1
    if piece := text[start:].strip():
        pieces.append(piece)
    return pieces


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


def sound(text: str, on: str = "") -> tuple[tuple[str, str], ...]:
    if len(text) <= 512:
        return _sound(text, on)
    return tuple(d for d in split_declarations(text) if fits(*d, on))


@lru_cache(maxsize=4096)
def _sound(text: str, on: str = "") -> tuple[tuple[str, str], ...]:
    """The declarations that fit their grammar."""
    return tuple(d for d in split_declarations(text) if fits(*d, on))


def join_declarations(items: list[tuple[str, str]]) -> str:
    ordered = sorted(items, key=lambda d: ORDER.get(d[0], len(ORDER)))
    return ";".join(f"{n}:{v}" for n, v in ordered)


RULE_HEAD = re.compile(r'([^{}"]+)\{')
RULE_BRACE = re.compile(r'[{}"]')
QUOTED_MARK = re.compile(r'["\\]')


def _read_rule(text: str, at: int, depth_limit: int) -> tuple[str, str, int] | None:
    head = RULE_HEAD.match(text, at)
    if head is None:
        return None
    body = at = head.end()
    depth = 1
    while token := RULE_BRACE.search(text, at):
        at = token.end()
        if token[0] == '"':
            while marker := QUOTED_MARK.search(text, at):
                at = marker.end()
                if marker[0] == '"':
                    break
                if at == len(text) or text[at] == "\n":
                    return None
                at += 1
            else:
                return None
        elif token[0] == "{":
            depth += 1
            if depth > depth_limit:
                return None
        else:
            depth -= 1
            if depth == 0:
                return head[1].strip(), text[body : token.start()], at
    return None


class Rule:
    def __init__(self, head: str, body: str, line: int):
        self.head, self.line = head, line
        self.inner: list[Rule] = []
        self.decls: list[tuple[str, str]] = []  # as written
        self.good: dict[str, str] = {}  # those that fit
        if head.startswith(("@list ", "@table ")):
            self.kind, self.name = head[1:].split(" ", 1)
            self.selectors: list[str] = []
            at = 0
            while at < len(body):
                item = _read_rule(body, at, 1)
                if item is None:
                    break
                inner_head, inner_body, at = item
                self.inner.append(Rule(inner_head, inner_body, line))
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

    def __init__(self, text: str):
        self.rules: list[Rule] = []
        self.rest = ""
        at = 0
        line = 0
        while at < len(text):
            start = at
            while at < len(text) and text[at].isspace():
                at += 1
            line += text.count("\n", start, at)
            if at == len(text):
                break
            item = _read_rule(text, at, 2)
            if item is None:
                self.rest = text[at:].strip()
                break
            head, body, end = item
            self.rules.append(Rule(head, body, line))
            line += text.count("\n", at, end)
            at = end
        self._named: dict[str, dict[str, Rule]] = {}
        for rule in self.rules:
            self._named.setdefault(rule.kind, {})[rule.name] = rule
        self.with_selector: dict[str, list[int]] = {}  # places in ``rules``
        self._by_selector: dict[str, dict[str, str]] = {}
        for i, r in enumerate(self.rules):
            for s in r.selectors:
                self.with_selector.setdefault(s, []).append(i)
                merged = self._by_selector.setdefault(s, {})
                for name, value in r.good.items():
                    put(merged, name, value)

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
        return self._by_selector.get(selector, {}).copy()

    def named(self, kind: str) -> dict[str, Rule]:
        return self._named.get(kind, {})

    def target_carrier(self, target: str) -> str | None:
        if target == "@page" or target.startswith("@page "):
            return "page" if target[5:].strip() in self.named("page") else None
        return self.sort_of(target) if target in self.with_selector else None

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


def level_kind(level: dict[str, str]) -> str:
    return level.get("--kind") or ("decimal" if "%" in level.get("--text", "") else "bullet")


def list_use(styles: Styles, node: Node) -> str:
    """The ``--list`` that holds for a paragraph."""
    own = node.look.get("--list")
    for cls in reversed(node.classes):
        own = own or styles.of("." + cls).get("--list")
    return own or styles.of(node.tag).get("--list", "none")


class StyleError(ValueError):
    """An inline declaration violates the closed grammar."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def parse_style(text: str, carrier: str) -> dict[str, str]:
    """Parse one inline style and refuse unsupported declarations."""
    out: dict[str, str] = {}
    seen: set[str] = set()
    for name, value in split_declarations(text):
        if not name or value == "\0" or name in seen:
            raise StyleError("V006", name)
        if name in OTHER_SPELLING and name not in PROPS:
            raise StyleError("V026", f"{name}: use {OTHER_SPELLING[name]}")
        if name not in PROPS:
            raise StyleError("V007", name)
        if carrier not in PROPS[name]["on"]:
            raise StyleError("V023", name)
        if not fits(name, value, carrier):
            raise StyleError("V008", f"{name}:{value}")
        seen.add(name)
        put(out, name, value)
    return out


def length(value: str, *, signed: bool = False) -> float:
    """Read a length in points, including the unitless zero."""
    pattern = SIGNED_LENGTH if signed else LENGTH
    if not pattern.fullmatch(value):
        raise StyleError("V008", value)
    return float(value.removesuffix("pt"))


def _layer(out: dict[str, str], declarations: dict[str, str], styles: Styles) -> None:
    if use := declarations.get("--list"):
        for key, value in (styles.level(use) or {}).items():
            if key in ("padding-left", "padding-right", "text-indent"):
                put(out, key, value)
    for key, value in declarations.items():
        if key == "--tabs":
            stops = {stop.split()[0]: stop for stop in out.get(key, "").split(", ") if stop}
            for stop in value.split(", "):
                if stop.startswith("clear "):
                    stops.pop(stop[6:], None)
                else:
                    stops[stop.split()[0]] = stop
            out[key] = ", ".join(stops[at] for at in sorted(stops, key=length_key))
        elif key not in ("--based-on", "--next", "--link"):
            put(out, key, value)


def length_key(value: str) -> float:
    return length(value, signed=True)


TablePositions = dict[Node, tuple[dict[Node, tuple[int, int]], int, int]]


def computed_style(
    styles: Styles, node: Node, tables: TablePositions | None = None
) -> dict[str, str]:
    """Compute the properties of an element in the cascade of §4.4."""
    tables = {} if tables is None else tables
    out: dict[str, str] = {}
    for element in [*reversed(list(ancestors(node))), node]:
        own = {key: rule["initial"] for key, rule in PROPS.items()}
        own.update({key: value for key, value in out.items() if PROPS[key].get("inherits")})
        if element.tag == "p" or element.tag in ("td", "aside") and not holds_blocks(element):
            _layer(own, styles.of("p"), styles)
        if element.tag in (*PARAGRAPHS, "td", "aside"):
            for part in _cell_layers(styles, element, tables):
                _layer(own, part, styles)
        if element.tag in PARAGRAPHS and element.tag != "p":
            _layer(own, styles.of(element.tag), styles)
        if element.tag == "a" and not element.classes:
            _layer(own, styles.of(".hyperlink"), styles)
        for cls in sorted(
            element.classes,
            key=lambda c: {"pstyle": 0, "tstyle": 1, "look": 2}[styles.sort_of("." + c)],
        ):
            _layer(own, styles.of("." + cls), styles)
        _layer(own, element.look, styles)
        if element.tag in MARK_STYLE:
            _layer(own, MARK_STYLE[element.tag], styles)
        out = own
    return out


def _cell_layers(styles: Styles, element: Node, tables: TablePositions) -> Iterator[dict[str, str]]:
    # Import here because the grid reads row and cell declarations.
    from .content import grid

    cell = element if element.tag == "td" else element.up
    if cell is None or cell.tag != "td":
        return
    table = next((node for node in ancestors(cell) if node.tag == "table"), None)
    if table is None:
        return
    rules = styles.named("table")
    rule = next((rules[c] for c in table.classes if c in rules), None)
    if rule is None:
        return
    parts = {part.head: part.good for part in rule.inner}
    if table not in tables:
        positions, rows, columns = grid(table)
        origins: dict[Node, tuple[int, int]] = {}
        for position, item in positions.items():
            origins.setdefault(item, position)
        tables[table] = origins, len(rows), columns
    origins, row_count, columns = tables[table]
    row, col = origins.get(cell, (0, 0))
    if not row:
        return
    looks = set(table.get("data-look").split())
    first_row = row == 1 and "first-row" in looks
    last_row = row == row_count and "last-row" in looks and not first_row
    first_col = col == 1 and "first-column" in looks
    last_col = col + cell.number("colspan") - 1 == columns and "last-column" in looks
    use = {"all"}
    for dimension, at, first, last, first_enabled, band_enabled in (
        ("row", row, first_row, last_row, "first-row" in looks, "banded-rows" in looks),
        ("column", col, first_col, last_col, "first-column" in looks, "banded-columns" in looks),
    ):
        if first:
            use.add(f"first-{dimension}")
        if last:
            use.add(f"last-{dimension}")
        if band_enabled and not (first or last):
            size = int(parts.get("all", {}).get(f"--band-{dimension}s", "1"))
            parity = ("odd", "even")[((at - 1 - first_enabled) // size) % 2]
            use.add(f"{parity}-{dimension}s")
    for vertical, active in (("top", first_row), ("bottom", last_row)):
        if active and first_col:
            use.add(f"{vertical}-left")
        if active and last_col:
            use.add(f"{vertical}-right")
    for part in REG["table_parts"]:
        if part in use and part in parts:
            yield parts[part]


MARK_STYLE = {
    "b": {"font-weight": "bold"},
    "i": {"font-style": "italic"},
    "u": {"--underline": "single"},
    "s": {"--strike": "single"},
    "sup": {"vertical-align": "super"},
    "sub": {"vertical-align": "sub"},
}

LENGTH = _value_pattern("<length>")
SIGNED_LENGTH = _value_pattern("<signed>")


def css_text(value: str) -> str:
    """The text that a string in CSS stands for."""

    def decode(match: re.Match[str]) -> str:
        if not match[1]:
            return match[2]
        point = int(match[1], 16)
        if point == 0 or 0xD800 <= point <= 0xDFFF or point > 0x10FFFF:
            raise StyleError("X006", f"invalid CSS escape {match[0]}")
        return chr(point)

    return re.sub(r"\\(?:([0-9a-f]{1,6}) |(.))", decode, value[1:-1])
