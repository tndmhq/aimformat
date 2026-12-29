"""Word files made here, for the tests and the measurements: always the same bytes.

python3 tools/samples.py FOLDER     writes paragraph.docx, table.docx and pages.docx
"""

import io
import random
import sys
import zipfile
from pathlib import Path

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
LINE = '<w:{} w:val="single" w:sz="{}" w:space="0" w:color="{}"/>'
SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")

STYLES = f"""{HEAD}<w:styles {W}>\
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/>\
<w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>\
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>\
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>\
<w:basedOn w:val="Normal"/><w:pPr><w:outlineLvl w:val="0"/></w:pPr>\
<w:rPr><w:b/><w:color w:val="1F3864"/><w:sz w:val="32"/></w:rPr></w:style>\
<w:style w:type="paragraph" w:styleId="Clause"><w:name w:val="Clause"/>\
<w:basedOn w:val="Normal"/><w:rPr><w:sz w:val="21"/></w:rPr></w:style>\
<w:style w:type="character" w:styleId="DefinedTerm"><w:name w:val="Defined Term"/>\
<w:rPr><w:b/><w:color w:val="1F3864"/></w:rPr></w:style>\
<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr>\
<w:tblBorders>{"".join(LINE.format(s, 4, "auto") for s in SIDES)}</w:tblBorders></w:tblPr>\
</w:style>\
</w:styles>"""

WORDS = (
    "the each invoice is payable within thirty days of receipt and parties agree that a notice "
    "sent by letter counts from day after it was posted unless other side shows it arrived later"
).split()


def words(rng: random.Random, n: int) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(n))


def run(text: str, looks: str = "") -> str:
    looks = f"<w:rPr>{looks}</w:rPr>" if looks else ""
    return f'<w:r>{looks}<w:t xml:space="preserve">{text}</w:t></w:r>'


def paragraph(rng: random.Random, style: str = "Clause") -> str:
    """About sixty words in seven runs."""
    return (
        f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
        + run(words(rng, 18).capitalize() + " ")
        + run("Provider", '<w:rStyle w:val="DefinedTerm"/>')
        + run(" " + words(rng, 14) + " ")
        + run(words(rng, 3), "<w:b/><w:i/>")
        + run(" " + words(rng, 12) + " ")
        + run(words(rng, 2), '<w:color w:val="C00000"/><w:sz w:val="24"/><w:u w:val="single"/>')
        + run(" " + words(rng, 10) + ".")
        + "</w:p>"
    )


def table(rng: random.Random, rows: int = 50) -> str:
    """Five columns; a shaded first row over merged columns, a merged cell in each tenth row."""
    widths = (2400, 1700, 1700, 1700, 1700)
    edge = f"<w:tcBorders>{LINE.format('bottom', 12, '1F3864')}</w:tcBorders>"
    shade = '<w:shd w:val="clear" w:color="auto" w:fill="D9E2F3"/>'

    def cell(at: int, text: str, more: str = "", span: int = 1, looks: str = "") -> str:
        width = sum(widths[at : at + span])
        spans = f'<w:gridSpan w:val="{span}"/>' if span > 1 else ""
        return (
            f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{spans}{more}</w:tcPr>'
            f"<w:p>{run(text, looks) if text else ''}</w:p></w:tc>"
        )

    out = [
        '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/>',
        '<w:tblW w:w="9200" w:type="dxa"/></w:tblPr>',
        "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>",
        "<w:tr>" + cell(0, "Service", edge + shade, looks="<w:b/>"),
        cell(1, "Rates in the four quarters", edge + shade, 4, "<w:b/>") + "</w:tr>",
    ]
    for y in range(1, rows):
        merge = {1: '<w:vMerge w:val="restart"/>', 2: "<w:vMerge/>"}.get(y % 10, "")
        first = "" if y % 10 == 2 else words(rng, 2).capitalize()
        numbers = "".join(cell(x, f"{rng.randrange(100, 9999):,}") for x in range(1, 5))
        out.append(f"<w:tr>{cell(0, first, merge)}{numbers}</w:tr>")
    return "".join(out) + "</w:tbl>"


def body(kind: str) -> str:
    rng = random.Random(7)
    if kind == "paragraph":
        return paragraph(rng)
    if kind == "table":
        return table(rng) + "<w:p/>"
    # A page holds nine such paragraphs or one such table: a hundred of each.
    out = []
    for _ in range(100):
        heading = f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>{run(words(rng, 4))}</w:p>'
        out += [heading, *(paragraph(rng) for _ in range(9)), table(rng), "<w:p/>"]
    return "".join(out)


def docx(xml: str, styles: str = STYLES) -> bytes:
    """A package round the content of ``w:body``."""
    kind = "application/vnd.openxmlformats-"
    word = kind + "officedocument.wordprocessingml"

    def override(name: str) -> str:
        part = "document.main" if name == "document" else name
        return f'<Override PartName="/word/{name}.xml" ContentType="{word}.{part}+xml"/>'

    def relation(name: str, target: str) -> str:
        link = f'<Relationship Id="rId1" Type="{OFFICE}/{name}" Target="{target}"/>'
        return f'{HEAD}<Relationships xmlns="{PACKAGE}/relationships">{link}</Relationships>'

    rels = f'<Default Extension="rels" ContentType="{kind}package.relationships+xml"/>'
    types = rels + override("document") + override("styles")
    parts = {
        "[Content_Types].xml": f'{HEAD}<Types xmlns="{PACKAGE}/content-types">{types}</Types>',
        "_rels/.rels": relation("officeDocument", "word/document.xml"),
        "word/_rels/document.xml.rels": relation("styles", "styles.xml"),
        "word/document.xml": f"{HEAD}<w:document {W}><w:body>{xml}</w:body></w:document>",
        "word/styles.xml": styles,
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(zipfile.ZipInfo(name), text, zipfile.ZIP_DEFLATED)
    return out.getvalue()


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    for kind in ("paragraph", "table", "pages"):
        (folder / f"{kind}.docx").write_bytes(docx(body(kind)))
