"""Deterministic browser rules for one 0.6 document."""

from __future__ import annotations

import re
from typing import Protocol

from .content import grid, rows_of, text_of
from .registry import LISTS, NAME, NBSP, NOT_IN_CSS, PARAGRAPHS, REG
from .styles import (
    SIDES,
    TablePositions,
    computed_style,
    css_text,
    four,
    level_kind,
    list_use,
    shortest,
    side,
)
from .tree import Document, Node, ancestors, holds_blocks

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


class RuleWriter(Protocol):
    def __call__(self, select: str, body: str, strong: bool = False) -> None: ...


class Sheet:
    """Rules on one line, sorted by rank. Rules of a rank that say the same are
    joined. They are written with ``:where`` and so weaker than any rule of
    the styles, unless ``strong``."""

    def __init__(self) -> None:
        self.rows: dict[tuple[float, bool, str, str], list[str]] = {}

    def add(
        self, rank: float, select: str, body: str, after: str = "", strong: bool = False
    ) -> None:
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


def fixed_rules(doc: Document) -> str:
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
    return {u.tag for u in ancestors(node)}


def line_height(value: str, font: str) -> str:
    factor = METRICS.get(font.strip('"'), 1.2)
    if value.startswith("exact "):
        return value[6:]
    if value.startswith("min "):
        return f"max({value[4:]},{factor}em)"
    return f"{round(float(value or 1) * factor, 3):g}"


def height_of(d: dict[str, str]) -> str:
    return line_height(d.get("--line", "1"), d.get("font-family", ""))


def page_width(doc: Document) -> tuple[str, str]:
    page = next((r for r in doc.styles.rules if r.kind == "page" and not r.name), None)
    size = (page.get("size") if page else "") or "A4"
    if "pt" in size:
        width = size.split(" ")[0]
    else:
        width = f"{REG['page_sizes'][size.split(' ')[0]]['landscape' in size]}pt"
    return width, (page.get("margin") if page else "") or "72pt"


def lacking(doc: Document, d: dict[str, str], under: dict[str, str], classes: set[str]) -> str:
    """What CSS lacks, for the declarations ``d`` over the weaker ``under``."""
    css, font = [], d.get("font-family", under.get("font-family", '"Times New Roman"'))
    if "--line" in d or "font-family" in d:
        css.append("line-height:" + line_height(d.get("--line", under.get("--line", "1")), font))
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


def tail(doc: Document, classes: set[str], align: str) -> float:
    """Room for the longest text after the last tab, estimated."""
    found = [
        text_of(n).split("\t")[-1]
        for n in doc.body.walk()
        if n.tag in PARAGRAPHS and classes <= set(n.classes) and "\t" in text_of(n)
    ]
    return 6 + 5.5 * max(map(len, found), default=3) / (2 if align == "center" else 1)


def number_rules(
    doc: Document, sheet: Sheet, rank: float, select: str, use: str, strong: bool
) -> None:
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


def engine_css(doc: Document) -> str:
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
            note_style = {
                k: v for k, v in styles.of("." + kind).items() if k in TEXT or k == "--line"
            }
            note = {**cell, **note_style}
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
    tables: TablePositions = {}
    decoration_rules(doc, sheet, nodes, tables)
    final_cell_lines(doc, sheet, nodes, tables)
    return fixed_rules(doc) + "".join(out) + sheet.text()


PAINT_TAGS = {
    "main",
    "section",
    "header",
    "footer",
    "figure",
    "aside",
    "nav",
    "table",
    "thead",
    "tbody",
    "tr",
    "td",
    *PARAGRAPHS,
    "span",
    "a",
    "b",
    "i",
    "u",
    "s",
    "sup",
    "sub",
    "aim-keep",
    "aim-change",
    "aim-comment",
    "aim-changes",
    "aim-comments",
}
DECORATIONS = ("--underline", "--strike")


def paint_selector(node: Node) -> str:
    attrs = "".join(
        f"[{name}={css_string(node.get(name))}]"
        for name in ("class", "style")
        if name in node.attrs
    )
    return node.tag + attrs


def contextual_paint(node: Node) -> str:
    parts = []
    for item in [node, *ancestors(node)]:
        if item.tag not in PAINT_TAGS:
            break
        selector = paint_selector(item)
        if item.up is not None:
            selector += f":nth-child({item.up.elements().index(item) + 1})"
        if item.tag == "tr" and item.up is not None and item.up.tag == "table":
            row_number = [k for k in item.up.elements() if k.tag == "tr"].index(item) + 1
            selector = "tbody>" + selector.split(":nth-child(")[0] + f":nth-child({row_number})"
        parts.append(selector)
    return ">".join(reversed(parts))


def decoration_rules(
    doc: Document, sheet: Sheet, nodes: list[Node], tables: TablePositions
) -> None:
    styles = doc.styles
    rule_selectors = {
        selector
        for rule in styles.rules
        for selector in rule.selectors
        if any(name in rule.good for name in DECORATIONS)
    }
    table_styles = {
        rule.name
        for rule in styles.named("table").values()
        if any(set(part.good) & set(DECORATIONS) for part in rule.inner)
    }
    if (
        not rule_selectors
        and not table_styles
        and not any(
            node.tag in ("u", "s")
            or "--underline:" in node.get("style")
            or "--strike:" in node.get("style")
            for node in nodes
        )
    ):
        return
    groups: dict[str, list[tuple[Node, str]]] = {}
    for node in nodes:
        if node.tag not in PAINT_TAGS:
            continue
        direct = (
            node.tag in rule_selectors
            or node.tag in ("u", "s")
            or any("." + c in rule_selectors for c in node.classes)
            or any(key + ":" in node.get("style") for key in DECORATIONS)
            or node.tag == "a"
            and not node.classes
            and ".hyperlink" in rule_selectors
            or node.tag in ("td", "aside")
            and "p" in rule_selectors
        )
        cell = (
            node.tag in ("td", *PARAGRAPHS)
            and table_styles
            and any(
                n.tag == "table" and table_styles.intersection(n.classes) for n in ancestors(node)
            )
        )
        if not direct and not cell:
            continue
        look = computed_style(styles, node, tables)
        under, _, colour = look["--underline"].partition(" ")
        strike = look["--strike"]
        words = []
        if under != "none":
            words.append("underline")
        if strike != "none":
            words.append("line-through")
        if under != "none":
            words.append(next((v for k, v in LINE_KIND.items() if k in under), "solid"))
            if colour:
                words.append(colour)
        elif strike == "double":
            words.append("double")
        body = "text-decoration:" + (" ".join(words) or "none")
        groups.setdefault(paint_selector(node), []).append((node, body))
    for selector, group in groups.items():
        # A classless link selector must not restyle reference and note links.
        if any(n.tag == "a" and not n.classes for n, _ in group):
            if selector == "a":
                selector = "a[href]:not([class])"
        values = {body for _, body in group}
        if len(values) == 1 and (selector != "a" or not rule_selectors):
            sheet.add(REST, selector, group[0][1], strong=True)
        else:
            for node, body in group:
                sheet.add(REST, contextual_paint(node), body, strong=True)


def final_cell_lines(
    doc: Document, sheet: Sheet, nodes: list[Node], tables: TablePositions
) -> None:
    for cell in nodes:
        if cell.tag != "td":
            continue
        children = cell.elements()
        if not children or children[-1].tag != "table":
            continue
        paragraph = Node("p", {})
        paragraph.up = cell
        look = computed_style(doc.styles, paragraph, tables)
        height = height_of(look)
        if re.fullmatch(r"[0-9.]+", height):
            height += "em"
        size = look["font-size"]
        sheet.add(
            REST,
            contextual_paint(cell) + ":has(>table:last-child)",
            f'content:"";display:block;font-size:{size};min-height:{height}',
            "::after",
            strong=True,
        )


INDENTS = ("padding-left", "padding-right", "text-indent")


def one_off(doc: Document, sheet: Sheet, n: Node, base: dict[str, dict[str, str]]) -> None:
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


def table_rules(doc: Document, sheet: Sheet, normal: dict[str, str]) -> None:
    """Parts of table styles as selectors, weaker than any class. The words of
    ``data-look`` are matched one by one."""
    known = doc.styles.named("table")
    found: dict[str, tuple[list[Node], dict[str, dict[str, str]]]] = {}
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


def part_rules(
    add: RuleWriter,
    looks: str,
    tables: list[Node],
    part: str,
    parts: dict[str, dict[str, str]],
    normal: dict[str, str],
) -> None:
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
