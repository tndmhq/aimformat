"""The same in a browser: Chromium without a window, through Playwright.

uv run --with playwright==1.61.0 tools/speed_browser.py MODULE.wasm FOLDER
"""

import functools
import http.server
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGE = """async () => {
  const { load } = await import("/js/aim-word.mjs");
  const { speed } = await import("/tools/speed.mjs");
  const bytes = async (name) => new Uint8Array(await (await fetch("/" + name)).arrayBuffer());
  const samples = {};
  for (const n of ["paragraph", "table", "pages"]) samples[n] = await bytes(n + ".docx");
  const start = performance.now();
  const word = await load(await fetch("/module.wasm"));
  const loaded = performance.now() - start;
  // what a person feels at the first key: nothing is compiled for speed yet
  const styles = "p{font-size:11pt}";
  const first = performance.now();
  word.setSheet(styles);
  word.blockToWord('<p id="k2ma">Each <b>invoice</b> is payable.</p>');
  const key = performance.now() - first;
  const out = { "load the module": { middle: loaded }, "first key": { middle: key } };
  return Object.assign(out, speed(word, samples, () => performance.now()));
}"""


def main() -> None:
    module, samples = map(Path, sys.argv[1:3])
    here = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(dir=samples) as name:
        root = Path(name)
        for folder in ("js", "tools"):
            shutil.copytree(here / folder, root / folder)
        for file in samples.glob("*.docx"):
            shutil.copy(file, root)
        shutil.copy(module, root / "module.wasm")
        (root / "index.html").write_text("<!doctype html><title>speed</title>")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=name)
        handler.log_message = lambda *_: None  # type: ignore[attr-defined]
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
            print("Chromium", browser.version)
            for what, row in page.evaluate(PAGE).items():
                print(f"{what:40}", "  ".join(f"{k} {v:.4g}" for k, v in row.items()))
            browser.close()
        server.shutdown()


if __name__ == "__main__":
    main()
