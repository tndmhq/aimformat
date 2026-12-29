"""Spec 0.6 agrees with itself: the generated tables of spec.md are fresh, its
examples keep its rules, the example documents conform, and every wrong twin
is reported. These checks exercise the 0.6 core in src/aimformat/v06;
test_spec.py covers the existing 0.5 API."""

import base64
import io
import json
import re
import sys
import time
import zipfile
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import v06  # noqa: E402

SPEC = (ROOT / "spec.md").read_text("utf-8")
DOCUMENTS = sorted(v06.FIXTURES.glob("*.aim"))
WRONG = json.loads((v06.FIXTURES / "wrong.json").read_text("utf-8"))


def test_generated_parts_of_the_spec_are_fresh():
    assert v06.fresh_spec(SPEC) == SPEC, "run python3 scripts/v06.py tables"


def test_links_inside_the_spec_lead_somewhere():
    assert v06.broken_links(SPEC) == []


def test_every_code_named_in_the_text_exists():
    text = SPEC.partition("## Appendix A")[0]
    named = set(re.findall(r"`([SVRXPHKMC]\d{3})`", text))
    assert named <= v06.REG["lint_rules"].keys()


def test_appendix_b_has_every_row_once():
    numbers = [n for n, _ in v06.spec_examples(SPEC)]
    assert len(numbers) == len(set(numbers)) == 107


@pytest.mark.parametrize("number,example", v06.spec_examples(SPEC))
def test_example_in_the_spec_keeps_the_rules(number, example):
    assert v06.example_errors(example) == []


def test_ten_documents():
    assert len(DOCUMENTS) == 10


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_document_conforms(path):
    found = v06.Check(path.read_text("utf-8")).found
    # Only two of the ten carry a history; the others say so with H001.
    assert [f for f in found if f[0] != "H001"] == []


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_generated_parts_of_a_document_are_fresh(path):
    text = path.read_text("utf-8")
    assert v06.fill(text) == text, "run python3 scripts/v06.py fill FILE"


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.stem)
def test_loose_parser_sees_the_same_text(path):
    """The strict parser of the script drops nothing that a plain one reads."""

    class Words(HTMLParser):
        def __init__(self):
            super().__init__()
            self.out = []

        def handle_data(self, data):
            self.out.append(data)

    main = path.read_text("utf-8").split("<main>")[1].split("</main>")[0]
    main = re.sub(r"(<aim-html[^>]*>).*?(</aim-html>)", r"\1\2", main, flags=re.S)
    plain = Words()
    plain.feed(main)
    ours = [k for n in v06.Doc(path.read_text("utf-8")).main.walk() for k in n.kids]
    count = sum(len(k.replace("\n", "")) for k in ours if isinstance(k, str))
    assert count == len("".join(plain.out).replace("\n", ""))


@pytest.mark.parametrize("entry", WRONG, ids=lambda e: f"{e['code']}-{e['file'][:2]}")
def test_wrong_twin_is_reported(entry):
    text = (v06.FIXTURES / entry["file"]).read_text("utf-8")
    assert entry["find"] in text
    twin = text.replace(entry["find"], entry["put"], 1)
    assert entry["code"] in v06.Check(twin).codes, entry["why"]


def test_hostile_twins():
    """What a file must not be able to do to the one who opens it."""
    assert sum(e["why"].startswith("hostile") for e in WRONG) >= 55


def history_of(name):
    text = (v06.FIXTURES / name).read_text("utf-8")
    head, _, rest = text.partition('<script type="application/aim-history+jsonl">\n')
    lines, _, tail = rest.partition("\n</script>")
    return lines.split("\n"), lambda new: "\n".join([head + rest_open, *new]) + "\n</script>" + tail


rest_open = '<script type="application/aim-history+jsonl">'


def test_a_shortened_history_is_reported():
    lines, put = history_of("09-history.aim")
    codes = v06.Check(put(lines[1:])).codes
    assert "H004" in codes and "H006" not in codes


def test_a_history_can_begin_again():
    lines, put = history_of("09-history.aim")
    text = put(lines)
    doc = v06.Doc(text)
    state = v06.projection(doc.units(), doc.pictures)
    again = {
        "doc_hash": v06.doc_hash_of(state),
        "kind": "baseline",
        "label": "taken in by hand",
        "seq": len(lines) + 1,
        "snapshot": state.rstrip("\n").split("\n"),
        "t": "2026-11-09T09:00Z",
    }
    assert v06.Check(put([*lines, v06.json_line(again)])).codes == {"H007"}


def test_a_history_that_does_not_explain_the_document():
    lines, put = history_of("09-history.aim")
    only = json.loads(lines[-1])
    only["seq"] = 1
    assert "H009" in v06.Check(put([v06.json_line(only)])).codes


def test_a_new_author_does_not_break_the_history():
    text = (v06.FIXTURES / "09-history.aim").read_text("utf-8")
    new = text.replace(
        "</aim-people>", '<aim-person id="zz" name="Zoe Zurbuchen"></aim-person>\n</aim-people>'
    ).replace(
        "</aim-changes>",
        '<aim-change id="c-9" kind="delete" of="n3mt" by="zz" at="2026-12-20T10:00Z">'
        "</aim-change>\n</aim-changes>",
    )
    assert v06.Check(v06.fill(new)).codes == set()


def test_the_hash_holds_every_byte_of_a_picture():
    doc = v06.Doc((v06.FIXTURES / "10-import.aim").read_text("utf-8"))
    lines = v06.projection(doc.units(), doc.pictures)
    for symbol in doc.part("aim-assets").elements()[0].elements():
        data = base64.b64decode(symbol.elements()[0].get("href").partition(",")[2])
        line = f"{symbol.get('id')} sha256:{v06.sha(data)} {symbol.get('viewBox')}\n"
        assert line in lines
    other = {k: v.replace("sha256:", "sha256:0") for k, v in doc.pictures.items()}
    assert v06.projection(doc.units(), other) != lines


TOO_MUCH = {
    "elements in a file": ("01-letter.aim", 10),
    "characters in a block": ("01-letter.aim", 10),
    "file": ("01-letter.aim", 1000),
    "elements inside each other": ("08-pictures.aim", 6),
    "tables inside each other": ("04-tables.aim", 1),
    "picture": ("08-pictures.aim", 100),
    "pixels of a picture": ("08-pictures.aim", 1000),
    "HTML block": ("08-pictures.aim", 100),
    "aim-source": ("10-import.aim", 100),
    "one kept part": ("10-import.aim", 100),
    "all kept parts": ("10-import.aim", 1000),
    "number of kept parts": ("10-import.aim", 3),
    "history line": ("09-history.aim", 100),
    "columns of a table": ("04-tables.aim", 2),
    "changes that build on each other": ("06-review.aim", 0),
}


@pytest.mark.parametrize("limit", v06.MOST)
def test_limits(limit, monkeypatch):
    """Each limit is lowered until an example document exceeds it."""
    name, most = TOO_MUCH[limit]
    text = (v06.FIXTURES / name).read_text("utf-8")
    assert "X010" not in v06.Check(text).codes
    monkeypatch.setitem(v06.MOST, limit, most)
    assert "X010" in v06.Check(text).codes


@pytest.mark.parametrize("name", ["/etc/x", "word/../../x"])
def test_kept_parts_stay_in_their_archive(name):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(name, "x")
    with pytest.raises(ValueError):
        v06.read_source(data.getvalue())


@pytest.mark.parametrize(
    "href",
    ["https://a.example/x", "mailto:a@b.example", "file:///C:/a.docx", "ftp://a.example/x"]
    + ["../Annex%20A.docx", "minutes.aim#n1of", "#k2ma"],
)
def test_links_that_are_allowed(href):
    assert v06.link_error(href) == ""


@pytest.mark.parametrize(
    "href",
    ["javascript:alert(1)", "JavaScript:x", "vbscript:x", "data:text/html,x", "blob:x"]
    + ["//a.example/x", "\\\\server\\x", " https://a.example", "java\tscript:x", "c:x", ""],
)
def test_links_that_are_refused(href):
    assert v06.link_error(href)


@pytest.mark.parametrize(
    "code,wrong",
    [
        ("REF k2ma \\r", "V030"),
        ("REF k2ma \\h", "V030"),
        ("REF k2ma \\h \\* MERGEFORMAT", "V030"),
        ("REF k2ma \\r \\t", ""),
        ("REF k2ma \\* Upper", ""),
        ("PAGEREF k2ma \\h", "V030"),
        ("HYPERLINK x", "V030"),
    ],
)
def test_references_that_need_the_form_of_a_field(code, wrong):
    assert v06.field_error(code) == wrong


@pytest.mark.parametrize(
    "css",
    ["a{color:red}", ".a>b:not(.c){background:url( 'data:image/png;base64,x' )}"]
    + [
        "@media (min-width: 40px) and (max-width: 90px){a{width:calc(1px + 2%)}}",
        'a::before{content:"url(x)"}',
    ],
)
def test_css_that_is_allowed(css):
    assert v06.refused_css(css) == ""


@pytest.mark.parametrize(
    "css",
    ["a{b:URL(//x)}", "a{b:url('https://x')}", "a{b:url(data:text/html,x)}", "a{b:attr(x)url(y)}"]
    + [
        ":HOST{}",
        ":host(a){}",
        "a:host-context(b){}",
        "a{b:expression(x)}",
        "a{b:\\75rl(x)}",
        "a{/**/}",
    ]
    + [
        "@import 'x'",
        "@namespace x",
        "</style>",
        "a{b:'x\ny'}",
        "a{b:-webkit-image-set(x)}",
        "a{b:src('x')}",
    ],
)
def test_css_that_is_refused(css):
    assert v06.refused_css(css)


def test_text_cannot_leave_a_style_or_a_script():
    assert v06.css_string("</style>") == '"\\3c /style>"'
    assert v06.css_text('"\\3c /style>"') == "</style>"
    line = v06.json_line({"a": "</script><!--"})
    assert "</" not in line and "<!--" not in line and json.loads(line) == {"a": "</script><!--"}


# ---------------------------------------------------------- numbers and texts
def small(body, rest="", styles="p{font-family:Calibri}"):
    """A document as small as it can be."""
    people = '<aim-people>\n<aim-person id="mk" name="M. Keller"></aim-person>\n</aim-people>\n'
    text = v06.FRAME.replace("@POLICY@", v06.REG["security"]["content_policy"])
    text = text.replace("@STYLES@", "main{--layout:15}\n" + styles).replace("@BODY@", body)
    lanes, script, history = rest.partition("<script")
    lanes += "\n" if lanes and not lanes.endswith("\n") else ""
    rules = '<style id="aim-engine" data-of="0.6"></style>'  # empty: M006, and they are made
    rest = f"{people}{lanes}{rules}" + ("\n" if script else "") + script + history
    return text.replace("@REST@", rest)


def in_time(text):
    """The codes, found in less than a second of work."""
    start = time.process_time()
    codes = v06.Check(text).codes
    assert time.process_time() - start < 1
    return codes


# For each kind of value the largest one, and one above.
LARGEST = {
    "length": ("99999.95pt", "100000pt"),
    "signed": ("-99999.95pt", "-100000pt"),
    "size": ("99999.99pt", "100000pt"),
    "half": ("9999.5pt", "10000pt"),
    "number": ("99.9999", "100"),
    "integer": ("99999", "100000"),
    "line": ("99.875pt solid", "100pt solid"),
    "two": ("99", "100"),
    "nine": ("999999999", "1000000000"),
}
# Every property with a number: its values with the number left open.
NUMBERS = {
    **dict.fromkeys(["--tab", "--hyphen-zone", "--fit", "--header-at", "--footer-at"], "<length>"),
    **dict.fromkeys(["margin-top", "margin-bottom", "padding-left", "padding-right"], "<length>"),
    **dict.fromkeys(["padding-top", "padding-bottom"], "<length>"),
    **dict.fromkeys(["letter-spacing", "text-indent", "margin-left"], "<signed>"),
    **dict.fromkeys(["border", *(f"border-{side}" for side in v06.SIDES)], "<line>"),
    **dict.fromkeys(["--border-between", "--border-bar", "--inside-h", "--inside-v"], "<line>"),
    **dict.fromkeys(["--hyphen-limit", "--start", "--page-start"], "<integer>"),
    **dict.fromkeys(["--before", "--after", "--band-rows", "--band-columns"], "<two>"),
    **dict.fromkeys(["--header", "--header-first", "--header-even"], "hd<nine>"),
    **dict.fromkeys(["--footer", "--footer-first", "--footer-even"], "ft<nine>"),
    "size": "<length> <length>",
    "--restart": ("8", "9"),
    "--complex": "bold italic <half>",
    "font-size": "<half>",
    "vertical-align": "<signed>",
    "--scale": ("999%", "1000%"),
    "--kern": "<half>",
    "--line": ["<number>", "exact <length>", "min <length>"],
    "margin": ["0 0 <length>", "<length> 0"],
    "margin-right": "<signed>",
    "--border-gap": "<length> 0 0 <length>",
    "--outline": ("9", "10"),
    "--list": ("legal 9", "legal 10"),
    "--tabs": ["<signed> left", "clear <signed>", "9pt left, <signed> right dot"],
    "width": ["<size>", ("999.9%", "1000%")],
    "padding": "0 0 0 <length>",
    "--height": ["min <length>", "exact <length>"],
    "height": "<size>",
    "--at": ["page <signed>, page 0", "page 0, page <signed>"],
    "--wrap": "square <length> 0 0 <length>",
    "z-index": ("9999999999", "10000000000"),
    "--turn": ("359.99", "360"),
    "--columns": ["<two> line", "3 <length>", "<length> 0 <length>"],
    "--line-numbers": [("999", "1000"), "1 from <integer>", "1 gap <length>"],
    "--border-at": "page <length> 0 0 0",
    "--grid": "lines <length> <signed>",
}


def largest(shape):
    """The largest value of a shape, one above, and one of 5000 digits."""
    if isinstance(shape, tuple):
        right, wrong = shape
        return right, [wrong, re.sub(r"\d+", "9" * 5000, wrong, count=1)]
    kinds = re.findall(r"<(\w+)>", shape)
    right, wrong = shape, []
    for kind in kinds:
        right = right.replace(f"<{kind}>", LARGEST[kind][0], 1)
    for i in range(len(kinds)):
        for one_above in (LARGEST[kinds[i]][1], "9" * 5000 + "pt"):
            put = [LARGEST[k][0] for k in kinds]
            put[i] = one_above
            pieces = re.split(r"<\w+>", shape)
            wrong.append("".join(a + b for a, b in zip(pieces, [*put, ""], strict=True)))
    return right, wrong


def cells(table="", col="", tr="", td="", styles="p{font-family:Calibri}"):
    cols = f'<colgroup><col style="{col}"><col></colgroup>' if col else ""
    tr, td = (f' style="{d}"' if d else "" for d in (tr, td))
    row = f"<tr{tr}><td{td}>a</td><td>b</td></tr>"
    return small(f'<table id="t5cz"{table}>{cols}\n{row}\n</table>', styles=styles)


def words(d, attribute="style", styles="p{font-family:Calibri}"):
    return small(f'<p id="k2ma" {attribute}="{d}">a</p>', styles=styles)


HERE = {  # a place for the declarations of each carrier
    "main": lambda d: small("<hr>").replace("--layout:15", "--layout:15;" + d),
    "page": lambda d: small("<hr>", styles=f"@page{{{d}}}"),
    "section": lambda d: small(f'<hr id="k2ma" class="section" style="{d}">\n<p id="k3ma">a</p>'),
    "level": lambda d: words("--list:legal 1", styles=f"@list legal{{\n1{{{d}}}\n}}"),
    "part": lambda d: cells(
        ' class="grid" data-look="first-row"',
        styles=f"@table grid{{\nfirst-row{{{d}}}\nodd-rows{{{d}}}\n}}",
    ),
    "table": lambda d: cells(f' style="{d}"'),
    "tr": lambda d: cells(tr=d),
    "td": lambda d: cells(td=d),
    "col": lambda d: cells(col=d),
    "p": lambda d: words("ltr", "dir", f"p{{{d}}}"),
    "pstyle": lambda d: words("c", "class", f".c{{{d}}}"),
    "tstyle": lambda d: small(
        '<p id="k2ma"><span class="c">a</span></p>', styles=f".c{{--on:text;{d}}}"
    ),
    "look": lambda d: words("c", "class", f".c{{--look:1;{d}}}"),
    "para": words,
    "text": lambda d: small(f'<p id="k2ma">a<span style="{d}">b</span></p>'),
    "figure": lambda d: small(f'<figure id="k2ma" style="{d}"><p>a</p></figure>'),
    "svg": lambda d: small(f'<p id="k2ma"><svg style="{d}"></svg></p>'),
    "aim-html": lambda d: small(f'<aim-html id="k2ma" style="{d}"></aim-html>'),
}


def test_every_property_with_a_number_is_known_here():
    number = re.compile(r"\\d|\[1-|<(?:length|signed|size|half|number|integer|line)>")
    props = v06.REG["properties"]
    assert {n for n, p in props.items() if number.search(p["pattern"])} == NUMBERS.keys()
    assert HERE.keys() == v06.REG["carriers"].keys()


@pytest.mark.parametrize("name", NUMBERS)
def test_largest_number_of_a_property(name):
    """The largest value is right and the next one is not, wherever the
    property stands, and neither costs more than it should."""
    shapes = NUMBERS[name] if isinstance(NUMBERS[name], list) else [NUMBERS[name]]
    for carrier in v06.REG["properties"][name]["on"]:
        for shape in shapes:
            if (name, carrier) == ("margin", "page"):
                shape = "0 0 <length>"
            right, wrong = largest(shape)
            if v06.fits(name, right, carrier):  # 0 0 <length> is none of a paragraph's
                codes = in_time(HERE[carrier](f"{name}:{right}"))
                assert not codes & {"S000", "V008"}, (carrier, right)
            for value in wrong:
                codes = in_time(HERE[carrier](f"{name}:{value}"))
                assert codes & {"V003", "V006", "V008"}, (carrier, value[:40])


NINE = LARGEST["nine"]
# Every attribute, id and address with a number: where it stands, with @ for
# the number, the largest value and one above.
COUNTED = {
    "colspan": ("04-tables.aim", 'colspan="3">Quarter', 'colspan="@">Quarter', ("63", "64")),
    "rowspan": ("04-tables.aim", 'rowspan="2">Team', 'rowspan="@">Team', ("65534", "65535")),
    "data-keep": ("10-import.aim", 'data-keep="k1"', 'data-keep="k@"', NINE),
    "width": ("08-pictures.aim", '<image width="120"', '<image width="@"', NINE),
    "height": ("08-pictures.aim", 'height="40"', 'height="@"', NINE),
    "viewBox": ("08-pictures.aim", 'viewBox="0 0 120 40"', 'viewBox="0 0 @ 40"', NINE),
    "n": ("06-review.aim", ' n="2"', ' n="@"', NINE),
    "pos": ("06-review.aim", ' pos="4"', ' pos="@"', NINE),
    "end-n": ("06-review.aim", 'end="Services"', 'end="Services" end-n="@"', NINE),
    "end-pos": ("06-review.aim", 'end="Services"', 'end-pos="@"', NINE),
    "at": (
        "06-review.aim",
        "2026-12-19T16:20Z",
        "@",
        ("9999-12-31T23:59:59Z", "9999-12-32T00:00Z"),
    ),
    "data-date": ("07-form.aim", "1987-05-14", "@", ("9999-12-31", "9999-13-01")),
    "row": ("06-review.aim", "t5cz r4 c2", "t5cz r@ c2", ("99999", "100000")),
    "column": ("06-review.aim", "t5cz r4 c2", "t5cz r4 c@", ("99999", "100000")),
    "change": ("06-review.aim", 'id="c-12"', 'id="c-@"', NINE),
    "comment": ("06-review.aim", 'id="m-4"', 'id="m-@"', NINE),
    "range": ("06-review.aim", 'id="r-2"', 'id="r-@"', NINE),
    "header": ("05-sections.aim", 'id="hd1"', 'id="hd@"', NINE),
    "footer": ("05-sections.aim", 'id="ft1"', 'id="ft@"', NINE),
}


def test_every_attribute_with_a_number_is_known_here():
    rows = {**v06.REG["attributes"], **v06.REG["control_attributes"]}
    assert {n for n, r in rows.items() if "\\d" in r.get("pattern", "")} <= COUNTED.keys()


@pytest.mark.parametrize("name", COUNTED)
def test_largest_number_of_an_attribute(name):
    file, find, put, (right, wrong) = COUNTED[name]
    text = (v06.FIXTURES / file).read_text("utf-8")
    assert find in text
    grammar = {"V003", "P002", "P013", "S015"}
    assert not in_time(text.replace(find, put.replace("@", right), 1)) & grammar
    for value in (wrong, "9" * 5000):  # R006: an address; S037: the size of a picture
        codes = in_time(text.replace(find, put.replace("@", value), 1))
        assert codes & {*grammar, "R006", "S037"}


@pytest.mark.parametrize(
    "find,put,code",
    [
        ("Dear", "&#" + "9" * 5000 + ";Dear", "S000"),
        ("Dear Ms Brunner", "<span>" * 20_000 + "x" + "</span>" * 20_000, "X010"),
        ("Dear Ms Brunner", "<b>" * 20_000, "X010"),
        ("p{", "p{--line:" + "(" * 20_000 + ";", "V008"),
        ("p{", "p{" * 20_000, "V020"),
        ("p{", 'p{font-family:"' + "\\\\" * 20_000 + ";", "V020"),
    ],
    ids=["character", "elements", "open elements", "brackets", "rules", "backslashes"],
)
def test_text_that_only_costs_work(find, put, code):
    text = (v06.FIXTURES / "01-letter.aim").read_text("utf-8")
    assert find in text
    assert code in in_time(text.replace(find, put, 1))


@pytest.mark.parametrize("put", ["[" * 100_000, '{"a":' * 100_000, '"seq":' + "9" * 5000 + ","])
def test_history_that_only_costs_work(put):
    lines, new = history_of("09-history.aim")
    assert "H002" in in_time(new([lines[0], put + lines[1], *lines[2:]]))


def test_work_grows_with_the_size_and_not_with_its_square():
    """Twenty thousand things in a file are checked in seconds."""
    ids = [f"p{i:04}" for i in range(2000)]
    who = 'by="mk" at="2026-12-20T10:04Z"'
    comments = "\n".join(
        f'<aim-comment id="m-{i + 1}" in="{key}" on="words" {who}>Hm</aim-comment>'
        for i, key in enumerate(ids)
    )
    changes = "\n".join(
        f'<aim-change id="c-{i + 1}" in="{key}" {who}>Some <del>words</del></aim-change>'
        for i, key in enumerate(ids)
    )
    body = "\n".join(f'<p id="{key}">Some words</p>' for key in ids)
    lanes = f"<aim-changes>\n{changes}\n</aim-changes>\n"
    text = small(body, f"{lanes}<aim-comments>\n{comments}\n</aim-comments>")
    start = time.process_time()
    v06.Check(text)
    assert time.process_time() - start < 10  # half a second on a laptop


# What would end a string, a rule or the element, if it got there as it is.
NASTY = [
    "x']{}main{display:none}x[y='",
    'x"}main{display:none}x{y:"',
    "x\\",
    "\\",
    "</style><script>alert(1)</script>",
    "x\u2028y\u00a0\u00ad",
    "}",
    "/*",
    "\\3c ",
    "\\a ",
    "*/ url(//a.example)",
]


@pytest.mark.parametrize("nasty", NASTY)
def test_no_text_gets_out_of_its_string(nasty):
    """The same rules, whatever a font, a list or an author is called."""

    def rules(word):
        said = word.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3c ")
        said = f'"{said}"'  # the three escapes that a string of the styles has
        styles = f"p{{font-family:{said}}}\n.c{{font-family:{said}}}\n"
        styles += f"@list legal{{\n1{{--text:{said}}}\n}}\n.d{{--list:legal 1}}"
        style = v06.escape_text(f"font-family:{said};--line:1").replace('"', "&quot;")
        body = f'<p id="k2ma" style="{style}">a</p>\n<p id="k3ma" class="c">a</p>'
        text = small(body + '\n<p id="k4ma" class="d">a</p>', styles=styles)
        doc = v06.Doc(text.replace("M. Keller", v06.escape_text(word).replace('"', "&quot;")))
        assert word in {v06.css_text(d["font-family"]) for d in [doc.styles.of(".c")]}
        css = v06.engine_css(doc)
        assert v06.refused_rules(css, doc) == "" and "<" not in css
        return [
            (
                medium,
                re.sub(r'"(?:[^"\\]|\\.)*"', '""', head),
                [d.split(":")[0] for d in body.split(";")],
            )
            for medium, head, body in v06.read_rules(css)
        ]

    plain = [(m, h, [n for n in d if n.strip()]) for m, h, d in rules("Harmless")]
    assert [(m, h) for m, h, _ in rules(nasty)] == [(m, h) for m, h, _ in plain]


@pytest.mark.parametrize("name", ["04-tables.aim", "06-review.aim"])
def test_no_attribute_becomes_a_rule(name):
    """A hostile value in each attribute in turn: it is a string, a name, or no
    rules are made."""
    doc = v06.Doc((v06.FIXTURES / name).read_text("utf-8"))
    for node in [n for n in doc.root.walk() if n.attrs]:
        for a, value in list(node.attrs.items()):
            for hostile in ('x"]{}main{display:none}[y="', "x,main", "x{}main{display:none}y"):
                node.attrs[a] = f"{value};color:{hostile}" if a == "style" else hostile
                try:
                    css = v06.engine_css(doc)
                except ValueError as refused:
                    assert "not a name" in str(refused)
                else:
                    assert v06.refused_rules(css, doc) == ""
            node.attrs[a] = value


@pytest.mark.parametrize("wrong", ["x\ny", "x\x00y", "x\x0by", 'x"y'])
def test_text_that_no_string_of_the_styles_holds(wrong):
    """A line break or a control character is refused where it is written, and
    does not get into the rules for browsers."""
    text = small('<p id="k2ma" class="c">a</p>', styles=f'.c{{font-family:"{wrong}"}}')
    check = v06.Check(text)
    assert check.codes & {"S000", "S050", "V008", "V020"}


# ----------------------------------------- one thing at a time in the lanes
# For each attribute of a pending change, a comment or a range: values that are
# wrong, or that name another place.
OTHER = {
    "id": ["c-1", "k2ma", "x"],
    "kind": [*(k for k in v06.REG["change_kinds"] if k != "(words)"), "(words)", ""],
    "base": ["c-1", "c-4", "c-99"],
    "group": ["Two words"],
    "in": ["w9re", "b7kd", "t5cz r3 c2", "c-3", "zz9z"],
    "of": ["w9re", "b7kd", "t5cz r2", "t5cz", "zz9z"],
    "as": ["p", "h1", "rates", "nothing"],
    "from": ["c-1", "c-4", "c-99"],
    "after": ["w9re", "k2ma", "r1", "zz9z", ""],
    "on": ["Rates", "Services", "Zebra"],
    "n": ["1", "2", "0"],
    "pos": ["0", "3", "999"],
    "to": ["w9re", "j5mk", "b7kd", "zz9z"],
    "end": ["Rates", "Zebra"],
    "end-n": ["2"],
    "end-pos": ["2"],
    "was": ["x"],
    "class": ["x1", "clause", "nothing"],
    "style": ["text-align:center", "--turn:4", "text-align:middle"],
    "dir": ["rtl", "up"],
    "data-look": ["last-row", "big"],
    "re": ["m-1", "m-2", "m-99"],
    "done": ["", "yes"],
    "name": ["Other", ""],
    "data-field": ["PAGE"],
    "data-control": ["rich"],
    "by": ["zz"],
    "at": ["2026-12-20 10:04", "2026-02-30T10:04Z"],
    "why": [""],
}
# What can be left out, or said otherwise, and the file still keeps the rules.
# A person or a tool may want that; nothing in the file can tell it is not so.
AS_RIGHT = {
    "c-1": "group=- at=- why=-",
    "c-2": "at=-",
    # an added paragraph can stand in other places and have other words
    "c-3": "group=- after=- after=k2ma at=- why=- 2 words",
    # another paragraph can be deleted, moved, joined or split
    "c-4": "kind=move kind=join of=w9re of=b7kd of=t5cz to=j5mk at=-",
    "c-5": "of=w9re after=- after=w9re after=k2ma at=-",
    "c-6": "kind=delete kind=move of=w9re at=-",
    "c-7": "on=Services at=-",
    # another look
    "c-8": "of=b7kd as=p as=h1 class=x1 style=text-align:center dir=rtl data-look=last-row at=-",
    "c-9": "at=-",
    "c-10": "at=- 2 words",
    "c-11": "at=-",
    "c-12": "class=x1 style=- style=text-align:center dir=rtl data-look=- data-look=last-row at=-",
    # the new words can be others; that they were moved need not be said
    "c-13": "at=- why=- 1 words",
    "c-14": "at=-",
    "c-15": "from=- at=- 1 words",
    "c-16": "at=- 1 words",
    "m-1": "done= at=- 1 words",
    "m-2": "at=- 1 words",
    "m-3": "n=1 done=- at=- 4 words",
    "m-4": "pos=0 pos=3 done= at=- 1 words",
    "m-5": "done= at=- 1 words",
    "m-6": "in=w9re in=b7kd pos=0 pos=3 was=- was=x done= at=- 1 words",
    "r-1": "of=b7kd of=t5cz to=- to=j5mk name=Other",
    "r-2": "name=Other",
}


@pytest.mark.parametrize("name", AS_RIGHT)
def test_each_field_of_a_pending_thing_is_checked(name):
    """One attribute, or the words between two tags, is changed at a time; what
    no rule notices has to stand in the list above."""
    text = (v06.FIXTURES / "06-review.aim").read_text("utf-8")
    line = v06.inline([v06.Doc(text).ids[name]])
    assert line in text
    unnoticed = []
    for a, values in OTHER.items():
        for value in [None, *values]:
            node = v06.Doc(text).ids[name]
            if value == (node.get(a) if a in node.attrs else None):
                continue
            node.attrs.pop(a, None) if value is None else node.attrs.update({a: value})
            if not v06.Check(text.replace(line, v06.inline([node]))).codes - {"C001", "H001"}:
                unnoticed.append(f"{a}={'-' if value is None else value}")
    words = [m.span() for m in re.finditer(r"(?<=>)[^<>]+(?=<)", line)]
    others = [text.replace(line, line[:a] + "Zebra" + line[b:]) for a, b in words]
    if free := [t for t in others if not v06.Check(t).errors()]:
        unnoticed.append(f"{len(free)} words")
    assert " ".join(unnoticed) == AS_RIGHT[name]


def test_the_list_above_has_every_pending_thing():
    doc = v06.Doc((v06.FIXTURES / "06-review.aim").read_text("utf-8"))
    lanes = ("aim-changes", "aim-comments", "aim-ranges")
    assert [n.get("id") for tag in lanes for n in doc.entries(tag)] == list(AS_RIGHT)
    entries = v06.REG["elements"]
    known = {
        a for t in ("aim-change", "aim-comment", "aim-range") for a in entries[t]["attributes"]
    }
    assert known - {"data-lock", "data-control*"} == OTHER.keys() - {"data-control"}


# Fields of events that are free: a name, a reason, the clock ("clocks are not
# trusted"), which events belong together, where the document came from.
FREE = {"t", "label", "batch", "why", "source", "origin", "converter"}
HASH = "sha256:" + "0" * 64
PLACE = {"in": "main", "after": "p1pr"}
CHANGE = (
    '<aim-change id="c-4" in="p1pr" by="cl" at="2026-11-04T09:10Z">Keller<ins> x</ins></aim-change>'
)
EVENT = {  # another right-looking value for each field of an event
    "seq": 99,
    "kind": "checkpoint",
    "t": "2026-11-03T10:15Z",
    "by": "zz",
    "batch": "b9",
    "action": "modify",
    "target": "n3mt",
    "before": '<p id="x1x1">x</p>',
    "after": '<p id="x1x1">x</p>',
    "line": 2,
    "anchor": PLACE,
    "from": PLACE,
    "to": PLACE,
    "origin": "reconcile",
    "why": "Because.",
    "source": "chat",
    "change": "c-9",
    "decision": "accepted",
    "reopens": 2,
    "proposed": CHANGE,
    "tweaked": True,
    "base": {"before": CHANGE, "after": CHANGE},
    "label": "x",
    "doc_hash": HASH,
    "changes_hash": HASH,
    "snapshot": ["x"],
    "converter": "x",
    "units": [["x", "0" * 16]],
    "file_hash": HASH,
    "ids": {},
}


def test_each_field_of_an_event_is_checked():
    """The same for the history: a field is left out, changed or added, and in
    the markup that events hold, one text or attribute at a time."""
    lines, put = history_of("09-history.aim")
    assert EVENT.keys() == v06.REG["history"]["fields"].keys()

    def passes(i, event):
        return not v06.Check(put([*lines[:i], v06.json_line(event), *lines[i + 1 :]])).errors()

    unnoticed = set()
    for i, line in enumerate(lines):
        event = json.loads(line)
        for name, value in EVENT.items():
            without = {k: v for k, v in event.items() if k != name}
            if name in event and passes(i, without):
                unnoticed.add((i + 1, "-" + name))
            if event.get(name) != value and passes(i, {**event, name: value}):
                unnoticed.add((i + 1, name))
        for name in event.keys() & {"before", "after", "proposed", "base", "anchor", "from", "to"}:
            whole = json.dumps(event[name], ensure_ascii=False)
            parts = r'(?<=>)[^<>"]+(?=<)|(?<==\\")[^"\\]+' + (r'|(?<=: ")[a-z0-9]+(?=")')
            for m in re.finditer(parts, whole):
                other = json.loads(whole[: m.start()] + "zebra" + whole[m.end() :])
                if passes(i, {**event, name: other}):
                    unnoticed.add((i + 1, f"{name}: {m[0]}"))
    found = {(i, name) for i, name in unnoticed if name.lstrip("-") not in FREE}
    # What a person settled in other words than were proposed can have been
    # proposed in any; a reason is a reason. A baseline need not name anyone,
    # and the lane may have been another at an earlier checkpoint.
    assert found == {
        (1, "-by"),
        (1, "changes_hash"),
        (7, "changes_hash"),
        (8, "proposed: The sum contains the trees."),
        (8, "proposed: , including the trees"),
        (9, "proposed: Not decided at the meeting."),
        (16, "-changes_hash"),
        (16, "changes_hash"),  # H011, a warning
    }


# ------------------------------------------------- changes that hang together
WHO = 'by="mk" at="2026-12-21T09:00Z"'
RIGHT = {  # what may stand beside the changes of 06-review.aim
    "words of an added row": (
        f'<aim-change id="c-20" base="c-10" in="c-10 r1 c2" {WHO}>1,<del>2</del><ins>3</ins>00'
        "</aim-change>"
    ),
    "words of an added paragraph": (
        f'<aim-change id="c-20" base="c-3" in="q7rt" {WHO}>exceeds <del>10%</del><ins>8%</ins> of'
        "</aim-change>"
    ),
    "a block behind an added one": (
        f'<aim-change id="c-20" kind="add" base="c-3" after="q7rt" {WHO}><p id="q8rt">More.</p>'
        "</aim-change>"
    ),
    "the same words of the document for two changes, others taken away": (
        f'<aim-change id="c-20" base="c-1" in="k2ma" {WHO}>days<del> of receipt</del></aim-change>'
        f'\n<aim-change id="c-21" in="k2ma" {WHO}>Each <del>invoice</del><ins>bill</ins>'
        "</aim-change>"
    ),
    "a change of a change of a change": (
        f'<aim-change id="c-20" base="c-2" in="k2ma" {WHO}>forty-five<ins> working</ins> days'
        f'</aim-change>\n<aim-change id="c-21" base="c-20" in="k2ma" {WHO}><del>working</del>'
        "<ins>bank</ins> days</aim-change>"
    ),
    "the second part of a split": (
        f'<aim-change id="c-20" base="c-7" in="r4sp" {WHO}>gives <del>ten</del><ins>five</ins>'
        " days</aim-change>"
    ),
    "words across a join": (
        f'<aim-change id="c-20" base="c-6" in="j4mk" {WHO}>January<del>,</del>by the</aim-change>'
    ),
    "columns": (
        f'<aim-change id="c-20" kind="delete" of="t5cz c1" on="Service" to="t5cz c2" end="Rate" '
        f"{WHO}></aim-change>"
    ),
    "a chain of ninety": "\n".join(
        f'<aim-change id="c-{30 + i}" {f"""base="c-{29 + i}" """ if i else ""}in="v8rq" {WHO}>'
        f"first <ins>x{i}</ins>{f'x{i - 1}' if i else 'year'}</aim-change>"
        for i in range(90)
    ),
}


@pytest.mark.parametrize("name", RIGHT)
def test_changes_that_fit_together(name):
    text = (v06.FIXTURES / "06-review.aim").read_text("utf-8")
    more = text.replace("</aim-changes>", RIGHT[name] + "\n</aim-changes>")
    assert v06.Check(v06.fill(more)).errors() == []


@pytest.mark.parametrize(
    "words,proposed,changes_something",
    [
        ("one <b><i>two</i></b>", "one <b>two</b>", True),
        ("<b>a</b> x a y", "x <b>a</b> y", True),
        ("one <b>two</b>", "one <span>two</span>", True),
        ("one <b>two</b>", "one <b>two</b>", False),
        ("one two", "one <span>two</span>", False),
        ('<a href="#k2ma"><b>two</b></a>', "<b>two</b>", False),
    ],
)
def test_format_change_of_words_changes_their_marks(words, proposed, changes_something):
    change = f'<aim-change id="c-1" kind="format" in="k2ma" {WHO}>{proposed}</aim-change>'
    text = small(f'<p id="k2ma">{words}</p>', f"<aim-changes>\n{change}\n</aim-changes>")
    assert ("P020" in v06.Check(text).codes) != changes_something


ONE, TWO, SIX = (
    '<p id="aaaa">One two three.</p>',
    '<p id="bbbb">Four five.</p>',
    '<p id="cccc" class="clause">Six.</p>',
)
NEW, MORE = '<p id="nnnn">New.</p>', '<p id="mmmm">More.</p>'
OTHERS, STYLED = ONE.replace("two", "2"), ONE.replace(">One", ' class="clause">One')
JOINED = '<p id="aaaa">One two three.Four five.</p>'
SPLIT = ('<p id="aaaa">One</p>', '<p id="nnnn"> two three.</p>')
TABLE = '<table id="tttt">\n<tr><td>a</td></tr>\n<tr><td>b</td></tr>\n</table>'
LONGER = TABLE.replace("\n</table>", "\n<tr><td>c</td></tr>\n</table>")
ROW = "<table><tr><td>c</td></tr></table>"
WORDS = 'in="aaaa" @>One <del>two</del><ins>2</ins> three'


def modify(before, after, target="aaaa", **more):
    return {"action": "modify", "target": target, "before": before, "after": after, **more}


def add(block, after, **more):
    place = {"in": "main", "after": after}
    return {"action": "add", "target": block[7:11], "after": block, "anchor": place, **more}


def delete(block, after, **more):
    place = {"in": "main", "after": after}
    return {"action": "delete", "target": block[7:11], "before": block, "anchor": place, **more}


def move(target, before, after):
    ends = ({"in": "main", "after": name} for name in (before, after))
    return {"action": "move", "target": target, **dict(zip(("from", "to"), ends, strict=True))}


ACCEPTED = [  # name, before, after, the change, its events, whether that is right
    ("words", [ONE], [OTHERS], WORDS, [modify(ONE, OTHERS)], True),
    ("other words", [ONE], [OTHERS], WORDS.replace("2", "II"), [modify(ONE, OTHERS)], False),
    (
        "other words, and it says so",
        [ONE],
        [OTHERS],
        WORDS.replace("2", "II"),
        [modify(ONE, OTHERS, tweaked=True)],
        True,
    ),
    ("tweaked, and not", [ONE], [OTHERS], WORDS, [modify(ONE, OTHERS, tweaked=True)], False),
    ("no such words", [ONE], [OTHERS], WORDS.replace("One", "1"), [modify(ONE, OTHERS)], False),
    (
        "another block",
        [ONE, TWO],
        [ONE, NEW.replace("nnnn", "bbbb")],
        WORDS,
        [modify(TWO, NEW.replace("nnnn", "bbbb"), "bbbb")],
        False,
    ),
    (
        "two new blocks",
        [ONE, TWO],
        [ONE, NEW, MORE, TWO],
        f'kind="add" after="aaaa" @>{NEW}{MORE}',
        [add(NEW, "aaaa"), add(MORE, "nnnn")],
        True,
    ),
    ("a new first block", [ONE], [NEW, ONE], f'kind="add" @>{NEW}', [add(NEW, None)], True),
    (
        "a new block elsewhere",
        [ONE, TWO],
        [ONE, TWO, NEW],
        f'kind="add" after="aaaa" @>{NEW}',
        [add(NEW, "bbbb")],
        False,
    ),
    (
        "another new block",
        [ONE],
        [ONE, NEW],
        'kind="add" after="aaaa" @>' + NEW.replace("New", "Neu"),
        [add(NEW, "aaaa")],
        False,
    ),
    ("deleted", [ONE, TWO], [ONE], 'kind="delete" of="bbbb" @>', [delete(TWO, "aaaa")], True),
    (
        "another deleted",
        [ONE, TWO, SIX],
        [ONE, TWO],
        'kind="delete" of="bbbb" @>',
        [delete(SIX, "bbbb")],
        False,
    ),
    (
        "moved",
        [ONE, TWO, SIX],
        [TWO, ONE, SIX],
        'kind="move" of="aaaa" after="bbbb" @>',
        [move("aaaa", None, "bbbb")],
        True,
    ),
    (
        "moved elsewhere",
        [ONE, TWO, SIX],
        [TWO, SIX, ONE],
        'kind="move" of="aaaa" after="bbbb" @>',
        [move("aaaa", None, "cccc")],
        False,
    ),
    (
        "joined",
        [ONE, TWO],
        [JOINED],
        'kind="join" of="aaaa" @>',
        [modify(ONE, JOINED), delete(TWO, "aaaa")],
        True,
    ),
    (
        "split",
        [ONE],
        [*SPLIT],
        'kind="split" in="aaaa" on="One" @><p id="nnnn"></p>',
        [modify(ONE, SPLIT[0]), add(SPLIT[1], "aaaa")],
        True,
    ),
    (
        "another look",
        [ONE],
        [STYLED],
        'kind="format" of="aaaa" as="clause" @>',
        [modify(ONE, STYLED)],
        True,
    ),
    (
        "a look that was not proposed",
        [ONE],
        [STYLED],
        'kind="format" of="aaaa" as="h1" @>',
        [modify(ONE, STYLED)],
        False,
    ),
    (
        "a look, and other words",
        [ONE],
        [STYLED.replace("two", "2")],
        'kind="format" of="aaaa" as="clause" @>',
        [modify(ONE, STYLED.replace("two", "2"))],
        False,
    ),
    (
        "a new row",
        [TABLE],
        [LONGER],
        f'kind="add" in="tttt" after="r2" on="b" @>{ROW}',
        [{"action": "modify", "target": "tttt", "line": 4, "after": "<tr><td>c</td></tr>"}],
        True,
    ),
]


@pytest.mark.parametrize("case", ACCEPTED, ids=lambda c: c[0])
def test_accepted_changes_explain_the_document(case):
    """The state before is found from the events, and the change that is said
    to have led to them has to be one that can."""
    _, before, after, change, events, right = case
    styles = "p{font-family:Calibri}\nh1{font-weight:bold}\n.clause{margin-left:20pt}"

    def file(blocks, history=""):
        return small("\n".join(blocks), history, styles)

    first = v06.Doc(file(before))
    state = v06.projection(first.units(), first.pictures)
    begin = {"kind": "baseline", "label": "begin", "seq": 1, "t": "2026-11-03T09:00Z"}
    begin |= {"doc_hash": v06.doc_hash_of(state), "snapshot": state.rstrip("\n").split("\n")}
    shared = {"batch": "b1", "by": "mk", "change": "c-1", "decision": "accepted"}
    shared |= {"kind": "resolution", "t": "2026-11-03T10:00Z"}
    log = [begin, *({**shared, "seq": i, **e} for i, e in enumerate(events, 2))]
    log[1]["proposed"] = f'<aim-change id="c-1" {change}</aim-change>'.replace("@", WHO)
    lines = "\n".join(map(v06.json_line, log))
    codes = v06.Check(file(after, f"{rest_open}\n{lines}\n</script>")).codes
    assert ("H006" not in codes) == right and not codes & {"H002", "H003"}


def test_a_decision_can_be_undone():
    """The change stands in the lane again, as it was, and the document or the
    base reads as before."""
    lines, put = history_of("09-history.aim")
    log = [json.loads(line) for line in lines[:15]]  # without the last checkpoint
    back = {k: log[i]["proposed"] for k, i in (("accepted", 7), ("rejected", 8))}

    def codes(events, change, body=("", "")):
        text = put([v06.json_line(e) for e in events])
        text = text.replace("</aim-changes>", change + "\n</aim-changes>").replace(*body, 1)
        return v06.Check(text).codes - {"M001", "M005"}

    assert "H006" in codes(log, back["rejected"])
    reopen = {
        "kind": "resolution",
        "decision": "reopened",
        "reopens": log[8]["seq"],
        "change": log[8]["change"],
        "seq": 16,
        "batch": "b7",
        "by": log[8]["by"],
        "t": "2026-11-05T11:50Z",
    }
    assert codes([*log, reopen], back["rejected"]) == set()
    assert codes(log, back["rejected"].replace("Not decided", "Decided")) == {"H006"}
    assert "H006" in codes(log, back["accepted"])
    undo = {**log[7], "kind": "direct_edit", "origin": "undo", "seq": 16, "batch": "b7"}
    undo |= {"before": log[7]["after"], "after": log[7]["before"], "t": "2026-11-05T11:50Z"}
    for name in ("change", "decision", "proposed", "tweaked"):
        undo.pop(name, None)
    body = (log[7]["after"], log[7]["before"])
    assert "H006" in codes([*log, undo], back["accepted"], body)
    reopen.update(reopens=log[7]["seq"], change=log[7]["change"], seq=17)
    assert codes([*log, undo, reopen], back["accepted"], body) == set()


def test_registry_is_one_consistent_set():
    reg = v06.REG
    groups = [n for names in reg["property_groups"].values() for n in names]
    assert groups == list(reg["properties"])
    for name, prop in reg["properties"].items():
        assert set(prop["on"]) <= reg["carriers"].keys(), name
        if prop["initial"] and "`" not in prop["initial"]:
            assert v06.VALUES[name].fullmatch(prop["initial"]), name
    for element, entry in reg["elements"].items():
        for a in entry["attributes"]:
            known = reg["attributes"].keys() | reg["control_attributes"].keys()
            assert a.rstrip("*") in known, (element, a)
    assert not reg["lint_rules"].keys() & reg["retired_rules"].keys()


def test_numbers_of_lists():
    """The three rules of "How a number is made", with an instance."""
    doc = v06.Doc((v06.FIXTURES / "03-contract.aim").read_text("utf-8"))
    numbers = v06.list_numbers(doc)

    def shown(key, show="", seen_from=None):
        number = numbers[id(doc.ids[key])]
        here = numbers.get(id(doc.ids[seen_from]), []) if seen_from else []
        return v06.shown_reference(show, doc.ids[key], number, here)

    assert shown("h4x2") == "2" and shown("k2ma") == "2.1" and shown("s2hr") == "1.2(b)"
    assert shown("p2kw") == "(2)" and shown("g4aa") == "(3)"
    assert shown("s2hr", "number-here") == "(b)"
    # The plain form leaves out what the reference stands under itself.
    assert shown("s2hr", seen_from="s3pl") == "(b)"
    assert shown("s2hr", seen_from="c1rp") == "(b)"
    assert shown("s2hr", seen_from="w9re") == "1.2(b)"
    assert shown("s2hr", "number-full", seen_from="s3pl") == "1.2(b)"
    assert shown("k2ma", seen_from="w9re") == "2.1"


def test_one_spelling_of_values():
    def tidy(text, on):
        return v06.join_declarations(v06.tidy(v06.split_declarations(text), on))

    assert tidy("margin:6pt 0 6pt", "para") == "margin:6pt 0"
    assert tidy("margin-top:6pt;margin-bottom:8pt", "para") == "margin:6pt 0 8pt"
    assert tidy("margin:0 0 6pt;margin-bottom:0", "para") == "margin:0"
    assert tidy("margin:72pt 72pt 72pt 72pt", "page") == "margin:72pt"
    assert tidy("padding:2pt 5.4pt 2pt 5.4pt", "td") == "padding:2pt 5.4pt"
    assert tidy("padding:2pt;padding-left:0", "td") == "padding:2pt 2pt 2pt 0"
    assert tidy("size:841.9pt 595.3pt", "page") == "size:A4 landscape"
    assert tidy("--columns:3 36pt line", "page") == "--columns:3 line"
    assert tidy("--columns:200pt 36pt 100pt", "page") == "--columns:200pt 36pt 100pt"
    sides = ";".join(f"border-{s}:.5pt solid" for s in v06.SIDES)
    assert tidy(sides, "td") == "border:.5pt solid" and tidy(sides, "table") == sides
    assert tidy("margin:3pc", "para") == "margin:3pc"  # not in the grammar: left alone


def test_the_size_of_a_picture_comes_from_its_bytes():
    jpeg = b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x0b\x08\x00\x02\x00\x03\x01\x01\x11\x00"
    webp = b"RIFF\x00\x00\x00\x00WEBPVP8X\x0a\x00\x00\x00\x00\x00\x00\x00\x02\x00\x00\x01\x00\x00"
    assert v06.picture_size("image/jpeg", jpeg) == (3, 2)
    assert v06.picture_size("image/webp", webp) == (3, 2)
    assert v06.picture_size("image/gif", base64.b64decode(v06.DOT)) == (1, 1)
    bitmap = b"BM" + bytes(16) + b"\x03\x00\x00\x00\xfe\xff\xff\xff"
    assert v06.picture_size("image/bmp", bitmap) == (3, 2)
    assert v06.picture_size("image/png", jpeg) is None
