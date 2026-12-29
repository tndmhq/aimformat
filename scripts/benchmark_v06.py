"""Measure checking, retained decisions and editing on the requested workloads."""

import re
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

from aimformat.v06 import Edit
from aimformat.v06.content import text_of
from aimformat.v06.engine import engine_css
from aimformat.v06.history import doc_hash_of, json_line, projection
from aimformat.v06.lint import Check, fill
from aimformat.v06.tree import Document

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_v06 import small  # noqa: E402

rows = []
for _y in range(200):
    cells = [
        '<td><a href="https://example.org">link</a></td>' if x < 10 else "<td>text</td>"
        for x in range(50)
    ]
    rows.append("<tr>" + "".join(cells) + "</tr>")
text = small(
    '<table id="aaaa" class="rates">\n' + "\n".join(rows) + "\n</table>",
    "",
    "p{font-family:Calibri}\n@table rates{\nall{color:#112233}\n}",
)
doc = Document(text)
text = text.replace(
    '<style id="aim-engine" data-of="0.6"></style>',
    '<style id="aim-engine" data-of="0.6">' + engine_css(doc) + "</style>",
)
start = perf_counter()
check = Check(text)
elapsed = perf_counter() - start
print(
    f"table: 10000 cells, 2000 links; Check={elapsed:.3f}s; "
    f"codes={sorted(check.codes)}; under3s={elapsed < 3}",
    flush=True,
)

assert elapsed < 3, "the table check exceeded 3 seconds"

large = '<p id="large">' + "word " * 200000 + "</p>"
blocks = [f'<p id="para{i}">old {i}</p>' for i in range(500)]
original = Document(small("\n".join([large, *blocks]), ""))
snapshot = projection(original.units(), {})
now = "2026-12-28T10:00Z"
events = [
    dict(
        kind="baseline",
        label="begin",
        seq=1,
        t=now,
        doc_hash=doc_hash_of(snapshot),
        snapshot=snapshot.rstrip("\n").split("\n"),
    )
]
for i, block in enumerate(blocks):
    events.append(
        dict(
            kind="resolution",
            decision="accepted",
            batch=f"b{i}",
            by="mk",
            change=f"c-{i + 1}",
            seq=i + 2,
            t=now,
            action="modify",
            target=f"para{i}",
            before=block,
            after=block.replace("old", "new"),
            proposed=(
                f'<aim-change id="c-{i + 1}" in="para{i}" by="mk" at="{now}">'
                f"<del>old</del><ins>new</ins> {i}</aim-change>"
            ),
        )
    )
text = small(
    "\n".join([large, *[b.replace("old", "new") for b in blocks]]),
    '<script type="application/aim-history+jsonl">\n'
    + "\n".join(map(json_line, events))
    + "\n</script>",
)
doc = Document(text)
text = text.replace(
    '<style id="aim-engine" data-of="0.6"></style>',
    '<style id="aim-engine" data-of="0.6">' + engine_css(doc) + "</style>",
)
start = perf_counter()
check = Check(text)
elapsed = perf_counter() - start
print(
    f"history: 500 decisions on {len(snapshot.encode())} bytes; Check={elapsed:.3f}s; "
    f"codes={sorted(check.codes)}; under3s={elapsed < 3}",
    flush=True,
)

assert elapsed < 3, "the history check exceeded 3 seconds"

# The fixture is repeated only to construct an explicit 200-page input.
source = (ROOT / "tests/fixtures/v06/01-letter.aim").read_text()
head, rest = source.split("<main>", 1)
page, tail = rest.split("</main>", 1)
pages = [
    re.sub(r'id="([a-z0-9]+)"', lambda m, i=i: f'id="{m[1]}{i}"', page)
    + (f'<p id="page{i}"><br class="page"></p>\n' if i < 199 else "")
    for i in range(200)
]
data = fill(head + "<main>\n" + "".join(pages) + "</main>" + tail).encode()
measurements = []
for _ in range(5):
    start = perf_counter()
    session = Edit(data, by="qa", at="2026-12-29T12:00Z")
    paragraph = next(n for n in session.doc.main.elements() if n.tag == "p" and text_of(n))
    old = text_of(paragraph)
    session.replace(paragraph.get("id"), old, old + " Updated.")
    output = session.save()
    measurements.append((perf_counter() - start) * 1000)
print(
    f"200 pages, {len(data)} input bytes: open/change/save, 5 runs; "
    f"min={min(measurements):.1f}ms median={median(measurements):.1f}ms "
    f"max={max(measurements):.1f}ms; under300ms={max(measurements) < 300}",
    flush=True,
)
assert max(measurements) < 300, "open/change/save exceeded 300 milliseconds"
assert not Check(output.decode()).errors()
