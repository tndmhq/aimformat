"""A second reading of a Word file, written apart from the converter and with nothing but the
standard library, so that a mistake made in both directions of the converter still shows.

    python3 tests/looks.py A.docx B.docx     the first places where two files look different

``looks`` gives each paragraph of the text as its letters with what they look like, and each cell
with its place, size, shading, width and lines, as far as the prototype carries them.
"""

import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
THROUGH = (
    "sdt",
    "sdtContent",
    "customXml",
    "smartTag",
    "hyperlink",
    "fldSimple",
    "del",
    "moveFrom",
    "bdo",
)
KINDS = ("single", "dotted", "dashed", "double")
OFF = ("0", "false", "off")
TOGGLES = ("b", "i", "bCs", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow", "emboss", "imprint", "vanish", "specVanish")


def val(e, name="val"):
    return e.get(W + name) if e is not None else None


def members(e):
    for kid in e:
        if kid.tag in [W + t for t in THROUGH]:
            yield from members(kid)
        else:
            yield kid


class File:
    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            part = {n.lower(): n for n in z.namelist()}

            def read(name):
                return ElementTree.fromstring(z.read(part[name])) if name in part else None

            self.body = read("word/document.xml").find(W + "body")
            styles, theme = read("word/styles.xml"), read("word/theme/theme1.xml")
        self.theme = {}
        for which in ("major", "minor"):
            latin = theme.find(f".//{A}{which}Font/{A}latin") if theme is not None else None
            self.theme[which] = latin.get("typeface") if latin is not None else None
        found = styles.findall(W + "style") if styles is not None else []
        self.styles = {val(s, "styleId"): s for s in reversed(found)}
        self.normal = None
        for s in found:
            if val(s, "type") == "paragraph" and val(s, "default") in ("1", "true", "on"):
                self.normal = val(s, "styleId")
        default = (
            styles.find(f"{W}docDefaults/{W}rPrDefault/{W}rPr") if styles is not None else None
        )
        self.defaults = self.said(default)

    def said(self, properties):
        """The properties that a ``w:rPr`` states."""
        out = {}
        for e in properties if properties is not None else ():
            tag = e.tag.removeprefix(W)
            if tag in TOGGLES:
                out[tag] = val(e) not in OFF
            elif tag == "sz" and val(e).isdigit():
                out[tag] = int(val(e))
            elif tag == "color":
                out[tag] = (val(e) or "").lower()
            elif tag == "u" and val(e):
                colour = (val(e, "color") or "auto").lower()
                out[tag] = "none" if val(e) == "none" else f"{val(e)} {colour}"
            elif tag == "rFonts":
                theme = val(e, "asciiTheme")
                font = (
                    self.theme["major" if theme.startswith("major") else "minor"] if theme else None
                )
                if font or val(e, "ascii"):
                    out[tag] = font or val(e, "ascii")
        return out

    def chain(self, style, kind):
        out, seen = [], []
        while (
            style in self.styles and style not in seen and val(self.styles[style], "type") == kind
        ):
            seen.append(style)
            out.insert(0, self.styles[style])
            style = val(self.styles[style].find(W + "basedOn"))
        return out

    def styled(self, style, kind):
        out = {}
        for s in self.chain(style, kind):
            for key, val in self.said(s.find(W + "rPr")).items():
                if key not in TOGGLES:
                    out[key] = val
                elif val:
                    out[key] = not out.get(key, False)
        return out

    def letters(self, p):
        named = val(p.find(f"{W}pPr/{W}pStyle"))
        if not self.chain(named, "paragraph"):
            named = self.normal
        paragraph, out = self.styled(named, "paragraph"), []
        for r in members(p):
            if r.tag != W + "r":
                continue
            properties = r.find(W + "rPr")
            character = self.styled(val(r.find(f"{W}rPr/{W}rStyle")), "character")
            look = {
                "b": False,
                "i": False,
                "sz": 20,
                "color": "auto",
                "u": "none",
                "rFonts": "Times New Roman",
            }
            look |= self.defaults | paragraph | character
            for toggle in TOGGLES:  # ECMA-376, part 1, 17.7.3
                look[toggle] = (
                    self.defaults.get(toggle, False)
                    ^ paragraph.get(toggle, False)
                    ^ character.get(toggle, False)
                )
            look |= self.said(properties)
            for e in members(r):
                tag, text = e.tag.removeprefix(W), ""
                if tag in ("t", "delText"):
                    text = (e.text or "") + "".join(kid.tail or "" for kid in e)
                    keep = e.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
                    text = (
                        (text if keep else text.strip(" \t\r\n"))
                        .replace("\n", " ")
                        .replace("\r", " ")
                    )
                elif tag in ("br", "cr"):
                    text = {"page": "\f", "column": "\v"}.get(val(e, "type"), "\n")
                else:
                    text = {"tab": "\t", "noBreakHyphen": "\u2011", "softHyphen": "\xad"}.get(
                        tag, ""
                    )
                out += [(c, tuple(sorted(look.items()))) for c in text if not "\x7f" <= c <= "\x9f"]
        return out

    def lines(self, e, sides):
        out = {}
        for side in e if e is not None else ():
            name = {"start": "left", "end": "right"}.get(
                side.tag.removeprefix(W), side.tag.removeprefix(W)
            )
            if name in sides:
                size = min(max(int(val(side, "sz") or 4), 2), 96)
                kind = val(side) if val(side) in KINDS else "single"
                colour = (val(side, "color") or "auto").lower()
                out[name] = "none" if val(side) in ("nil", "none", None) else (kind, size, colour)
        return out

    def table(self, t):
        four = ("top", "left", "bottom", "right")
        borders = {}
        for s in self.chain(val(t.find(f"{W}tblPr/{W}tblStyle")), "table"):
            borders |= self.lines(s.find(f"{W}tblPr/{W}tblBorders"), (*four, "insideH", "insideV"))
        borders |= self.lines(t.find(f"{W}tblPr/{W}tblBorders"), (*four, "insideH", "insideV"))
        yield "table", tuple(sorted(borders.items()))
        grid = [round(float(val(c, "w") or 0)) for c in t.iterfind(f"{W}tblGrid/{W}gridCol")]
        yield "columns", tuple(grid)
        for y, row in enumerate(r for r in members(t) if r.tag == W + "tr"):
            x = int(val(row.find(f"{W}trPr/{W}gridBefore")) or 0)
            after = int(val(row.find(f"{W}trPr/{W}gridAfter")) or 0)
            yield "row", (y, x, after)
            for cell in (c for c in members(row) if c.tag == W + "tc"):
                p = cell.find(W + "tcPr")
                p = p if p is not None else ElementTree.Element("none")
                span = int(val(p.find(W + "gridSpan")) or 1)
                merge = p.find(W + "vMerge")
                state = None if merge is None else val(merge) or "continue"
                fill = (val(p.find(W + "shd"), "fill") or "auto").lower()
                width = (
                    val(p.find(W + "tcW"), "w") if val(p.find(W + "tcW"), "type") == "dxa" else None
                )
                width = (
                    None
                    if width in (None, "0") or round(float(width)) == sum(grid[x : x + span])
                    else width
                )
                yield "occupancy", (y, x, span, state)
                if state != "continue":
                    lines = tuple(sorted(self.lines(p.find(W + "tcBorders"), four).items()))
                    yield "cell", (y, x, span, fill, width, lines)
                    yield from self.flow(cell)
                x += span

    def flow(self, holder):
        for e in members(holder):
            if e.tag == W + "p":
                yield "p", self.letters(e)
            elif e.tag == W + "tbl":
                yield from self.table(e)


def looks(path):
    document = File(path)
    return list(document.flow(document.body))


def difference(a, b):
    """Where two files look different first; empty when they do not."""
    one, two = looks(a), looks(b)
    for i, (x, y) in enumerate(zip(one, two, strict=False)):
        if x != y:
            if x[0] == y[0] == "p":
                pairs = [(c, d) for c, d in zip(x[1], y[1], strict=False) if c != d]
                x, y = (
                    pairs[0]
                    if pairs
                    else ("".join(c for c, _ in x[1]), "".join(c for c, _ in y[1]))
                )
            return f"{i}: {x}\n   {y}"
    return "" if len(one) == len(two) else f"{len(one)} and {len(two)} things"


if __name__ == "__main__":
    found = difference(*map(Path, sys.argv[1:3]))
    print(found or "the same")
    sys.exit(bool(found))
