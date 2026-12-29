"""The converter as Python and browsers get it: whole files, in both, with the same bytes.

    uv run --with pytest==9.1.1 --with WHEEL pytest rust/aim-word/tests

``AIM_WORD_WASM`` names the module for browsers when it is not where cargo puts it, and
``AIM_WORD_FILES`` a folder with more Word files.
"""

import base64
import io
import hashlib
import json
import os
import re
import string
import subprocess
import sys
import zipfile
from pathlib import Path

import aimformat_word
import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools"), str(HERE.parents[2] / "scripts")]

import looks  # noqa: E402
import samples  # noqa: E402
import v06  # noqa: E402

WASM = os.environ.get("AIM_WORD_WASM") or (
    HERE.parent / "target/wasm32-unknown-unknown/wasm/aim_word.wasm"
)


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("word")
    for kind in ("paragraph", "table", "pages"):
        (folder / f"{kind}.docx").write_bytes(samples.docx(samples.body(kind)))
    more = os.environ.get("AIM_WORD_FILES")
    return sorted(folder.glob("*.docx")) + (sorted(Path(more).glob("*.docx")) if more else [])


def parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_there_and_back(files):
    for file in files:
        original = file.read_bytes()
        aim, ledger = aimformat_word.import_docx(original)
        assert not v06.Check(aim).errors(), file.name
        assert json.loads(ledger)["balances"], file.name
        docx, left = aimformat_word.export_docx(aim)
        assert json.loads(left) == {"listed": {}}, file.name
        assert parts(docx) == parts(original), file.name


def test_edit_keeps_the_neighbour():
    first = "<w:p><w:r><w:t>one word here</w:t></w:r></w:p>"
    second = "<w:p><w:r><w:t>one word here</w:t></w:r></w:p>"
    original = samples.docx(first + second)
    aim, _ = aimformat_word.import_docx(original)
    changed = aim.replace("one word here", "one edit here", 1)
    edited, left = aimformat_word.export_docx(changed)
    assert json.loads(left) == {"listed": {}}
    expected = parts(original)
    expected["word/document.xml"] = expected["word/document.xml"].replace(
        b"one word here", b"one edit here", 1
    )
    assert parts(edited) == expected


def test_ids_come_from_the_file(files):
    for file in files:
        data = file.read_bytes()
        whole, n, given = hashlib.sha256(data).hexdigest(), 0, ["main"]
        aim, _ = aimformat_word.import_docx(data)
        main = aim.partition("<main>")[2]
        for block in re.findall(r'^<\w+ id="(\w+)"', main, flags=re.M):
            while given[-1] != block:
                n += 1
                h = hashlib.sha256(f"{whole} {n}".encode()).digest()
                signs = string.ascii_lowercase + string.digits
                id = signs[h[0] % 26] + "".join(signs[b % 36] for b in h[1:4])
                if id not in given:
                    given.append(id)
                    assert id == block


def test_the_parent_of_a_style_survives():
    styles = samples.STYLES.replace(
        '<w:name w:val="Defined Term"/>',
        '<w:name w:val="Defined Term"/><w:basedOn w:val="DefaultParagraphFont"/>',
    ).replace(
        "</w:styles>",
        '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
        '<w:name w:val="Default Paragraph Font"/></w:style></w:styles>',
    )
    for sheet, parent in ((styles, ""), (samples.STYLES, "--based-on:none;")):
        aim, _ = aimformat_word.import_docx(samples.docx(samples.body("paragraph"), sheet))
        assert f".defined-term{{--on:text;{parent}font-weight" in aim
        assert parts(aimformat_word.export_docx(aim)[0]) == parts(samples.docx(samples.body("paragraph"), sheet))


def test_a_file_without_styles(tmp_path):
    empty = re.sub("<w:docDefaults>.*(?=</w:styles>)", "", samples.STYLES, flags=re.S)
    aim, _ = aimformat_word.import_docx(samples.docx("<w:p/>", empty))
    assert not v06.Check(aim).errors()


def test_the_same_bytes_in_a_browser(files):
    run = [os.environ.get("NODE", "node"), HERE / "both.mjs", WASM, *files]
    lines = subprocess.run(run, capture_output=True, check=True, timeout=300).stdout.splitlines()
    assert len(lines) == len(files)
    for file, line in zip(files, lines, strict=True):
        there = json.loads(line)
        aim, ledger = aimformat_word.import_docx(file.read_bytes())
        docx, left = aimformat_word.export_docx(aim)
        assert (there["aim"], there["ledger"]) == (aim, ledger), file.name
        assert (base64.b64decode(there["docx"]), there["left"]) == (docx, left), file.name
        styles, main = re.search(
            r'"styles">\n(.*?)</style>.*?<main>\n(.*?)\n</main>', aim, re.S
        ).groups()
        assert there["xml"] == aimformat_word.Sheet(styles).block(main)[0], file.name


def test_the_second_reading_sees_a_change(tmp_path):
    for number, (old, new) in enumerate(
        [("<w:i/>", ""), ('w:val="24"', 'w:val="25"'), ("thirty", "thirsty")]
    ):
        xml = samples.body("paragraph")
        assert old in xml
        for name, text in (("a", xml), ("b", xml.replace(old, new, 1))):
            (tmp_path / f"{name}{number}.docx").write_bytes(samples.docx(text))
        assert looks.difference(tmp_path / f"a{number}.docx", tmp_path / f"b{number}.docx")


def test_a_refusal_is_a_python_error():
    with pytest.raises(ValueError, match="not a ZIP package"):
        aimformat_word.import_docx(b"no")
