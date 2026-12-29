"""Vocabulary shared by the 0.6 reader, checker and browser rules."""

import json
import re
from importlib.resources import files

REG = json.loads(files("aimformat").joinpath("registry-0.6.json").read_text("utf-8"))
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
    "text-decoration": "--underline and --strike",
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
    ("--underline", "single"): "u",
    ("--strike", "single"): "s",
    ("vertical-align", "super"): "sup",
    ("vertical-align", "sub"): "sub",
}
