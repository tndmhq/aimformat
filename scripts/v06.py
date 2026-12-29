#!/usr/bin/env python3
"""Check the specification's examples and maintain its generated tables.

The 0.6 library supplies the document reader, checker and generated CSS.
"""

from __future__ import annotations

import base64
import json
import re
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "v06"
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))

from aimformat.v06.content import list_numbers as list_numbers  # noqa: E402
from aimformat.v06.content import shown_reference as shown_reference  # noqa: E402
from aimformat.v06.engine import css_string as css_string  # noqa: E402
from aimformat.v06.engine import engine_css as engine_css  # noqa: E402
from aimformat.v06.history import doc_hash_of as doc_hash_of  # noqa: E402
from aimformat.v06.history import json_line as json_line  # noqa: E402
from aimformat.v06.history import picture_size as picture_size  # noqa: E402
from aimformat.v06.history import projection as projection  # noqa: E402
from aimformat.v06.history import read_source as read_source  # noqa: E402
from aimformat.v06.history import sha as sha  # noqa: E402
from aimformat.v06.lint import SAID  # noqa: E402
from aimformat.v06.lint import Check as Check  # noqa: E402
from aimformat.v06.lint import field_error as field_error  # noqa: E402
from aimformat.v06.lint import fill as fill  # noqa: E402
from aimformat.v06.lint import link_error as link_error  # noqa: E402
from aimformat.v06.lint import read_rules as read_rules  # noqa: E402
from aimformat.v06.lint import refused_css as refused_css  # noqa: E402
from aimformat.v06.lint import refused_rules as refused_rules  # noqa: E402
from aimformat.v06.registry import FLOW, HEADINGS, PARAGRAPHS  # noqa: E402
from aimformat.v06.registry import MOST as MOST  # noqa: E402
from aimformat.v06.registry import REG as REG  # noqa: E402
from aimformat.v06.registry import VALUES as VALUES  # noqa: E402
from aimformat.v06.styles import SIDES as SIDES  # noqa: E402
from aimformat.v06.styles import css_text as css_text  # noqa: E402
from aimformat.v06.styles import fits as fits  # noqa: E402
from aimformat.v06.styles import join_declarations as join_declarations  # noqa: E402
from aimformat.v06.styles import split_declarations as split_declarations  # noqa: E402
from aimformat.v06.styles import tidy as tidy  # noqa: E402
from aimformat.v06.tree import Document as Doc  # noqa: E402, F401
from aimformat.v06.tree import escape_text as escape_text  # noqa: E402
from aimformat.v06.tree import inline as inline  # noqa: E402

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
        "left out, it is `user`. A `reopened` decision requires `reopens` and has no action.",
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
        if name == "none":
            continue
        if name in PARAGRAPHS:
            rules.setdefault(f"{name}{{}}", 4)
        elif f".{name}{{" not in example:
            rules[f".{name}{{}}"] = 5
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
            try:
                filled = fill(path.read_text("utf-8"))
            except (ValueError, KeyError) as exc:
                print(f"{path.name}: {exc}")
                bad += 1
                continue
            path.write_text(filled, "utf-8")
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
