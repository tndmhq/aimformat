"""Spec 0.6 agrees with itself: the generated tables of spec.md are fresh, its
examples keep its rules, the example documents conform, and every wrong twin
is reported. The toolkit in src/ does not implement 0.6 yet (test_spec.py
covers what it does implement)."""

import base64
import io
import json
import re
import sys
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
    assert sum(e["why"].startswith("hostile") for e in WRONG) >= 25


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
