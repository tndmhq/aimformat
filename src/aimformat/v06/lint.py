"""Findings from the 0.6 grammar and document invariants."""

from __future__ import annotations

import base64
import json
import re
import zipfile
from dataclasses import asdict

from .address import AddressError, guard_error, locate_text, sections
from .content import grid, list_numbers, marked, pieces, rows_of, shown_reference, text_of
from .decision import state_document
from .engine import engine_css
from .history import (
    a_day,
    doc_hash,
    doc_hash_of,
    event_error,
    is_time,
    json_line,
    picture_bytes,
    picture_hash,
    picture_size,
    projection,
    read_change,
    read_source,
    replay,
    sha,
)
from .registry import (
    ADDRESS,
    AS_MARK,
    FITS,
    FLOW,
    LISTS,
    LONGEST,
    MARKS,
    MOST,
    NAME,
    NOT_ALLOWED,
    OTHER_SPELLING,
    PARAGRAPHS,
    PICTURE,
    PROPS,
    REG,
    SVG_NAMES,
)
from .styles import (
    FLOWS,
    HOLDS_TEXT,
    Rule,
    Styles,
    carrier_of,
    class_for,
    css_text,
    fits,
    join_declarations,
    name_for,
    split_declarations,
    tidy,
)
from .tree import (
    UNREADABLE,
    Broken,
    Document,
    Node,
    TooMuch,
    ancestors,
    block_lines,
    head_rank,
    holds_blocks,
    inline,
    parse,
    serialize,
)

Seen = tuple[str, list[tuple[str, int]]]


def from_one(text: str, name: str) -> Seen:
    return text, [(name, i) for i in range(len(text))]


class Check:
    """All rules over one document. ``found`` holds (code, line, message)."""

    @classmethod
    def changed(cls, document: Document, roots: list[Node]) -> Check:
        """Validate edited units and global links in an already checked document.

        Retained events are constructed by the operation kernel. Replaying the
        entire old history is an open/check operation, not a per-keystroke check.
        """
        check = cls.__new__(cls)
        check.doc = document
        check.text = ""
        check.lines = []
        check.found = []
        check.used = set()
        check.lane = {}
        check.new_ones = []
        check.order = {id(n): i for i, n in enumerate(document.body.walk())}
        check.kid_at = {id(k): i for n in document.body.walk() for i, k in enumerate(n.kids)}
        check.check_styles()
        for root in roots:
            check.vocabulary(root)
            if root.tag in PARAGRAPHS:
                check.check_text(root)
            elif root.tag == "table":
                check.check_table(root)
            elif root.tag in ("aside", "figure", "aim-comment", "header", "footer"):
                check.either(root)
        check.identifiers()
        check.notes_and_parts()
        check.references()
        check.people()
        check.changes()
        check.remarks()
        check.pictures()
        return check

    def __init__(self, text: str, *, document: Document | None = None):
        self.found: list[tuple[str, int, str]] = []
        self.text = text
        if len(text) > MOST["file"]:
            self.say("X010", 0, "file too large")
            return
        self.lines = text.split("\n")
        try:
            self.doc = doc = document if document is not None else Document(text)
        except TooMuch as e:
            self.say("X010", 0, str(e))
            return
        except (Broken, ValueError) as e:  # ValueError: a character reference of 5,000 digits
            self.say("S000", 0, str(e))
            return
        self.found += doc.notes
        for n in doc.html.walk():
            if n.tag == "table":
                if sum(u.tag == "table" for u in ancestors(n)) == MOST["tables inside each other"]:
                    self.say("X010", n.line, "a table is nested too deep")
        if text.startswith("\ufeff"):
            self.say("S050", 1, "byte order mark")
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
        last, body_seen = -1, set()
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
            if key in body_seen and key != "datalist":
                self.say("S013", n.line, key)
            elif order.index(key) < last:
                self.say("S014", n.line, key)
            body_seen.add(key)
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
        rank, seen_rank = 0, 0
        names: dict[str, str] = {}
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
                if other and other != "none":
                    selector = other if other in PARAGRAPHS else "." + other
                    if selector.startswith("."):
                        self.used.add(other)
                    if selector not in styles.with_selector:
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
            if rule.kind == "table" and (parent := inner.get("--based-on")) and parent != "none":
                if parent not in self.doc.styles.named("table"):
                    self.say("V005", rule.line, f"--based-on:{parent}")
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
            elif name == "--list" and carrier in ("table", "part"):
                self.say("V023", line, "--list: write it on the paragraphs")
            elif carrier not in PROPS[name]["on"]:
                self.say("V023", line, f"{name} on {REG['carriers'].get(carrier, carrier)}")
            elif not fits(name, value, carrier):
                self.say("V008", line, f"{name}:{value[:60]}")
        names = [n for n, _ in decls]
        if len(names) != len(set(names)):
            self.say("V006", line, "a property twice in one rule")

    # --------------------------------------------------------- vocabulary
    def vocabulary(self, root: Node | None = None) -> None:
        """One walk over every element, wherever it stands: main, headers,
        changes, comments, pictures, formulas, HTML blocks. What is not in
        the closed lists for its place is reported."""
        doc, sec = self.doc, REG["security"]
        for n in (root if root is not None else doc.html).walk():
            above = [u.tag for u in ancestors(n)]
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
        if n.tag in ("ins", "del") and not any(u.tag == "aim-change" for u in ancestors(n)):
            self.say("V026", n.line, f"<{n.tag}> outside a change")
        elif above in REG["elements"] and above not in ("head", "body"):
            holds = REG["elements"][above]["children"]
            if n.up is not None and n.up.up is not None and n.up.up.tag == "aim-assets":
                holds = ["symbol"]
            fits = {t for name in holds for t in REG["children"].get(name, [name])}
            change = {"ins", "del"} if any(u.tag == "aim-change" for u in ancestors(n)) else set()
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
            if a.startswith("on") and len(a) > 2:
                self.say("X002", n.line, a)
            elif a in ("href", "src"):
                bare = re.sub(r"[\s\x00-\x20]", "", value or "").lower()
                if bare.startswith(("javascript:", "vbscript:", "data:")) and not bare.startswith(
                    "data:image/"
                ):
                    self.say("X003", n.line, bare[:40])
        if n.tag == "a" and "href" in n.attrs and (bad := link_error(n.get("href"))):
            self.say("V009", n.line, bad)
        if n.tag == "use" and not any(u.tag == "symbol" for u in ancestors(n)):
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
        if (
            use != "none"
            and not getattr(self, "_checking_history", False)
            and self.doc.styles.level(use) is None
        ):
            self.say("V024", n.line, use)
        for a in n.attrs.keys() & FITS.keys() - {"at"}:
            pattern, value = FITS[a].pattern, n.get(a)
            if a in ("width", "height") and n.tag == "svg":
                pattern = (
                    "0"
                    if n.up is not None and n.up.tag == "aim-assets"
                    else REG["values"]["size"]["pattern"]
                )
            if not re.fullmatch(pattern, value) or (a == "data-date" and not a_day(value)):
                self.say("V003", n.line, f"{a}={value[:60]!r}")
        if n.tag != "aim-change" and not getattr(self, "_checking_history", False):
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
        styles, sorts = self.doc.styles, []
        set_by: dict[str, str] = {}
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
            if "." + cls not in styles.with_selector:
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
        end = want[-1][-6:]
        return bool(have) and (not have[-1].endswith(end) or any(h[:1] in " \t" for h in have))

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
        if inline(tree.kids) != body[1]:
            self.say("X008", node.line, "HTML block must equal its serialized tree")
        usable = can_be_used(tree)
        for n in list(tree.walk())[1:]:
            inside = "svg" in {u.tag for u in ancestors(n)}
            tags = sec["svg_elements" if inside else "html_block_elements"]
            names = {*sec["html_block_attributes"], *sec["svg_attributes"]}
            if (n.tag not in tags and n.tag != "style") or (inside and n.tag == "style"):
                self.say("X008", node.line, f"<{n.tag}>")
            for a in n.attrs.keys() - names:
                self.say("X008", node.line, f"{a} on <{n.tag}>")
            if bad := outside(n, usable):
                self.say("X008", node.line, bad)
            if n.tag == "style" and "<" in n.raw:
                self.say("X008", node.line, "raw style text contains <; use a CSS escape")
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
            inside = any(u.tag == "aim-assets" for u in ancestors(n)) and n.tag != "symbol"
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
            holder = next((u for u in [mark, *ancestors(mark)] if u.up is flow), None)
            members = flow.elements()
            i = members.index(note)
            while i and members[i - 1].tag == "aside":
                i -= 1
            if holder is None or not i or members[i - 1] is not holder:
                self.say("S044", note.line, f"{key} does not follow the block of its mark")
        if list(marks) != list(notes):
            self.say("S044", 0, "notes must stand in the order of their marks")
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
        refs: list[Node] = []
        for n in doc.body.walk():
            if n.get("class").split(maxsplit=1)[:1] == ["ref"]:
                refs.append(n)
            if n.tag == "a" and n.get("href").startswith("#") and n.get("href")[1:] not in doc.ids:
                self.say("R003", n.line, n.get("href"))
            if n.get("data-to") and n.get("data-to") not in doc.ids:
                self.say("R003", n.line, n.get("data-to"))
            if n.get("data-options") and doc.part("datalist", n.get("data-options")) is None:
                self.say("R003", n.line, n.get("data-options"))
            show = n.get("data-show").split()
            if show and (
                any(w not in REG["ref_shows"] or w.startswith("(") for w in show)
                or (len(show) == 2 and show[1] != "above")
                or len(show) > 2
            ):
                self.say("V003", n.line, n.get("data-show"))
        if not refs:
            return
        numbers = list_numbers(doc)
        main = doc.main
        for n in refs:
            if n.get("href")[1:] in doc.ids and main in ancestors(n):
                target = doc.ids[n.get("href")[1:]]
                here = next((numbers[id(u)] for u in ancestors(n) if id(u) in numbers), [])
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
        if error := guard_error(address, self.doc.first(address), n.attrs.get(name), name):
            self.say(error.code, n.line, error.detail)

    def locate(self, n: Node, text: str, words: str, nth: str, pos: str) -> tuple[int, int] | None:
        found = locate_text(text, words, nth, pos)
        if not isinstance(found, AddressError):
            return found
        if found.code != "V003":
            self.say(found.code, n.line, found.detail)
        if found.code == "R002":
            at = text.find(words)
            return at, at + len(words)
        return None

    def spot(self, n: Node, address: str, words: str, nth: str, pos: str) -> tuple | None:
        """Start and end of a place in the text of a block of the document."""
        block = self.doc.at(address)
        if block is None or self.proposed_in(block):
            missing = block is not None or address.split(" ")[0] not in self.doc.ids
            self.say("R003" if missing else "R006", n.line, address)
            return None
        if holds_blocks(block) or block.tag in ("table", "tr", "header", "footer"):
            self.say("R006", n.line, f"{address}: choose a text block")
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
        around = [node, *ancestors(node)] if node is not None else []
        return next((u.get("id") for u in around if u.tag == "aim-change"), "")

    def bases(self, change: Node) -> list[Node]:
        """The changes that one builds on, the nearest first."""
        out: list[Node] = []
        step = self.lane.get(change.get("base"))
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
            if table is None:
                return None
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
            following = self.after_join(things[0])
            if following is not None:
                things = [*things, following]
        around = [block, *ancestors(block)]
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
        if kind == "add" and block is not None and self.proposed_in(block) == name:
            return from_one(text_of(block), name)
        if kind == "split":
            whole = self.seen_after(base, c.get("in"))
            place = whole and self.quiet(c, whole[0], c.get("on"))
            if whole and place and address == c.get("in"):
                return whole[0][: place[1]], whole[1][: place[1]]
            if whole and place and self.proposed_in(block) == name:
                return whole[0][place[1] :], whole[1][place[1] :]
        if kind in ("delete", "join") and block is not None:
            things = self.row_of_things(c) or []
            if kind == "delete" and any(t is u for t in things for u in [block, *ancestors(block)]):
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
        doc = self.doc
        taken: dict[tuple, str] = {}
        moved: dict[str, str] = {}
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
        if block is not None and block.tag not in (*FLOW, "tr", "td", "hr"):
            self.say("R006", n.line, "choose a block, row, column or cell")
            return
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
        if things and block is not None and kind == "join":
            if block.tag == "td":
                if len(things) < 2:
                    self.say("P020", n.line, "cells that are merged go from `of` to `to`")
            elif block.tag not in PARAGRAPHS or full["to"] or self.after_join(block) is None:
                self.say("P020", n.line, "no paragraph that goes on in this one")
        if kind != "format":
            return
        style = n.get("as")
        if block is None:
            name = n.get("of")
            carrier = doc.styles.target_carrier(name)
            if carrier is None:
                self.say("V005", n.line, f"format of {name}")
                return
            fits = not style and "style" in n.attrs
            if name.startswith("."):
                self.used.add(name[1:])
        elif block.tag == "table":
            fits = style == "none" or style in doc.styles.named("table")
        elif block.tag in PARAGRAPHS:
            fits = (
                style in PARAGRAPHS
                or "." + style in doc.styles.with_selector
                and doc.styles.sort_of("." + style) == "pstyle"
            )
        else:
            fits = not style and (block.tag != "hr" or n.classes[:1] == ["section"])
        if not fits:
            self.say("P020", n.line, f"format of <{block.tag if block else 'style'}> as {style!r}")
        for cls in n.classes:
            if block is not None and block.tag != "hr" and doc.styles.sort_of("." + cls) != "look":
                self.say("V013", n.line, f"{cls}: the style is named by `as`")
        self.declarations(
            n.style,
            carrier_of(block) if block else doc.styles.target_carrier(n.get("of")) or "",
            n.line,
        )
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
        if holds_blocks(block) or block.tag in ("table", "tr", "header", "footer"):
            self.say("R006", n.line, f"{address}: choose a text block")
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
        if seen is not None and place and "end" in n.attrs:
            stop = self.locate(n, seen[0], n.get("end"), n.get("end-n"), "")
            if stop and stop[1] < place[0]:
                self.say("R004", n.line, n.get("id"))
            place = stop and (place[0], stop[1])
        if (
            seen is not None
            and place
            and not any(o[0] == change.get("id") for o in seen[1][slice(*place)])
        ):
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
            found = self.spot(n, address, n.get("end"), n.get("end-n"), n.get("end-pos"))
            last_block = doc.at(address)
            if found is None or last_block is None:
                return
            stop, last = found, last_block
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
            if n.tag == "use" and not any(u.tag == "symbol" for u in ancestors(n)):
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
                if not kind.startswith("data:"):
                    self.say("X009", symbol.line, "picture href must start with data:")
                    continue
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
        doc = self.doc
        raw = doc.script("aim-meta+json")
        if not raw and not doc.script("aim-embeddings+jsonl"):
            return
        now = doc_hash(doc.units(), doc.pictures)
        try:
            meta = json.loads(raw) if raw else {"toc": [], "toc_doc_hash": now}
            if (
                meta.get("toc_doc_hash") == now
                and meta.get("toc") != [asdict(section) for section in sections(doc)]
                and raw
            ):
                self.say("M003", 0, "not the outline of this document")
            if "toc" not in meta and "summary" not in meta:
                self.say("M004", 0)
            if "toc" in meta and meta.get("toc_doc_hash") != now:
                self.say("M005", 0)
            if "summary" in meta:
                parts = meta["summary"]
                if (
                    not isinstance(parts, dict)
                    or parts.keys() != {"doc_hash", "model", "text"}
                    or not all(isinstance(v, str) for v in parts.values())
                ):
                    self.say("M003", 0, "summary")
                elif parts["doc_hash"] != now:
                    self.say("M001", 0)
        except UNREADABLE as e:
            self.say("M003", 0, str(e))
        for line in filter(None, doc.script("aim-embeddings+jsonl").split("\n")):
            try:
                entry = json.loads(line)
                if json_line(entry) != line:
                    self.say("M003", 0, "embedding must be canonical JSON")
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
        part = self.doc.part("script", "application/aim-history+jsonl")
        assert part is not None
        start, last = part.line, 0
        log: list[dict] = []
        people = {n.get("id") for n in self.doc.entries("aim-people")}
        for i, line in enumerate(raw.split("\n"), start + 1):
            if len(line.encode()) > MOST["history line"]:
                self.say("X010", i, "history line too long")
                return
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
            if event["kind"] == "resolution" and event["decision"] != "reopened":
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
            state = replay(self.doc, log, self.retained_proposals)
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

    def retained_proposals(self, event: dict, state: list[tuple[str, str, str]]) -> None:
        line = self.doc.part("script", "application/aim-history+jsonl")
        event_line = line.line if line is not None else 0
        saved_doc = self.doc
        self.doc = state_document(state)
        fragments = [event["proposed"]] if "proposed" in event else []
        if "base" in event:
            fragments.extend(event["base"].values())
        start = len(self.found)
        try:
            for fragment in fragments:
                change = read_change(fragment)
                lane = Node("aim-changes", {})
                change.up = lane
                lane.kids = [change]
                self.vocabulary(change)
                if change.get("kind") == "format" and "style" in change.attrs:
                    target = change.get("of")
                    carrier = self.doc.styles.target_carrier(target)
                    if carrier is None and target.startswith("@page"):
                        self.say("V005", event_line, f"format of {target}")
                        carrier = "page"
                    block = self.doc.at(target)
                    if block is not None:
                        carrier = carrier_of(block)
                    if carrier is None:
                        self.say("V005", event_line, f"format of {target}")
                    else:
                        self.declarations(change.style, carrier, event_line)
        except ValueError as exc:
            self.say("H006", event_line, str(exc))
        finally:
            self.doc = saved_doc
        self.found[start:] = [(code, event_line, detail) for code, _, detail in self.found[start:]]

    def origin(self, first: dict, state: list[tuple[str, str, str]], line: int) -> None:
        start = len(self.found)
        self._checking_history = True
        try:
            self.vocabulary(state_document(state).html)
        except Broken as exc:
            self.say("H006", line, str(exc))
        finally:
            self._checking_history = False
        self.found[start:] = [(code, line, detail) for code, _, detail in self.found[start:]]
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
    holders = {id(u) for n in root.walk() if n.tag == "use" for u in [n, *ancestors(n)]}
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
        for name, meant in reversed(list(names.items())):
            pattern = pattern.replace(f"<{name}>", f"(?:{meant})")
        out.append((what, re.compile(pattern), set(sets.split())))
    return out


FORMS = _forms()


def refused_rules(css: str, doc: Document) -> str:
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
                try:
                    said = {css_text(s) for s in re.findall(STRING, value)}
                except ValueError as exc:
                    return str(exc)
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


def normalize(doc: Document) -> None:
    """Normalize a mutable tree before recording its resulting history units."""
    doc.head.kids = [*sorted(doc.head.elements(), key=head_rank)]
    for node in doc.root.walk():
        holds = REG["elements"].get(node.tag, {}).get("children", ["text"])
        if holds_blocks(node) or not {"text", "words"} & set(holds):
            node.kids = [k for k in node.kids if isinstance(k, Node) or k.strip()]
        elif node.tag in (*PARAGRAPHS, *HOLDS_TEXT) and len(node.kids) != 0:
            if any(isinstance(k, Node) for k in node.kids):
                node.kids = nest(node.kids)
        if node.classes:
            node.attrs["class"] = " ".join(sorted(node.classes, key=doc.styles.rank))
        if "style" in node.attrs:
            named = doc.at(node.get("of")) if node.tag == "aim-change" else node
            carrier = (
                carrier_of(named) if named else doc.styles.target_carrier(node.get("of")) or ""
            )
            node.attrs["style"] = join_declarations(tidy(node.style, carrier))
        if node.tag == "style" and node.up is doc.head:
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


def canonical(doc: Document) -> str:
    """The document in its one spelling."""
    from .tree import copy_document

    copied = copy_document(doc)
    normalize(copied)
    return serialize(copied.root, lambda raw: Styles(raw).text())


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


def field_error(code: str) -> str:
    """Rule a field code breaks, or an empty string (grammar: spec, "Fields")."""
    inside: list[str] = []
    i = 0  # open quotes and braces, innermost last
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


def fill(text: str) -> str:
    """Canonical form, the rules for browsers, the outline and the last hash."""
    original = Document(text)
    try:
        for rule in original.styles.rules:
            if rule.kind == "page" and any(k == "size" and v != rule.get(k) for k, v in rule.decls):
                raise ValueError("invalid page size")
        engine_css(original)
    except (ValueError, KeyError) as exc:
        raise Broken(
            f"browser rules cannot be made: {exc}; correct the style or page setup"
        ) from exc
    doc = Document(canonical(original))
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
        history = doc.part("script", "application/aim-history+jsonl")
        assert history is not None
        history.raw = "\n".join(map(json_line, log))
    if raw := doc.script("aim-meta+json"):
        meta = json.loads(raw)
        if "toc" in meta:
            meta["toc"] = [asdict(section) for section in sections(doc)]
            meta["toc_doc_hash"] = doc_hash(doc.units(), doc.pictures)
        cached = doc.part("script", "application/aim-meta+json")
        assert cached is not None
        cached.raw = json_line(meta)
    return serialize(doc.root, lambda raw: Styles(raw).text())


def lint(document: Document | str | bytes) -> list[tuple[str, int, str]]:
    """Return (code, line, message) findings for a file or an already read tree."""
    if isinstance(document, Document):
        return Check(document.text, document=document).found
    if isinstance(document, bytes):
        if len(document) > MOST["file"]:
            return [("X010", 0, "file too large")]
        try:
            document = document.decode("utf-8")
        except UnicodeDecodeError:
            return [("S050", 1, "file is not UTF-8")]
    return Check(document).found
