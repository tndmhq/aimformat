"""The converter as Python and browsers get it: whole files, in both, with the same bytes.

    uv run --with pytest==9.1.1 --with WHEEL pytest rust/aim-word/tests

``AIM_WORD_WASM`` names the module for browsers when it is not where cargo puts it, and
``AIM_WORD_FILES`` a folder with more Word files.
"""

import base64
import json
import os
import re
import subprocess
import sys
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


def without_ids(aim: str) -> str:
    """Ids are drawn from the bytes of the Word file, and an export writes other bytes."""
    return re.sub(r'^(<\w+ id=")\w{4}"', r'\1"', aim, flags=re.M)


def test_there_and_back(files, tmp_path):
    for file in files:
        aim, ledger = aimformat_word.import_docx(file.read_bytes())
        assert not v06.Check(aim).errors(), file.name
        assert json.loads(ledger)["balances"], file.name
        docx, left = aimformat_word.export_docx(aim)
        assert json.loads(left) == {"listed": {}}, file.name
        back = tmp_path / file.name
        back.write_bytes(docx)
        assert not looks.difference(file, back), file.name
        assert without_ids(aimformat_word.import_docx(docx)[0]) == without_ids(aim), file.name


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
            r'"styles">\n(.*?)</style>.*?<main>\n(.*)\n</main>', aim, re.S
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
