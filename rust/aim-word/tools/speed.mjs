// How long the module takes, in Node or in a page. `samples` holds the files of samples.py.

export function speed(word, samples, now) {
  // The middle and the slowest twentieth of many rounds, in milliseconds. A clock of a browser
  // ticks in tenths, so a round is as many calls as take a few milliseconds.
  function time(call, rounds = 60) {
    call();
    const from = now();
    let calls = 0;
    while (now() - from < 20) calls += 1, call();
    const many = Math.max(1, Math.ceil(calls / 5));
    const times = [];
    for (let i = 0; i < rounds; i++) {
      const start = now();
      for (let j = 0; j < many; j++) call();
      times.push((now() - start) / many);
    }
    times.sort((a, b) => a - b);
    const at = (part) => Number(times[Math.floor(part * (rounds - 1))].toFixed(4));
    return { middle: at(0.5), slow: at(0.95) };
  }
  const out = {};
  for (const [name, docx] of Object.entries(samples)) {
    const rounds = name === "pages" ? 9 : 60;
    const aim = word.importDocx(docx).text;
    out[`${name}: import file`] = time(() => word.importDocx(docx), rounds);
    out[`${name}: export file`] = time(() => word.exportDocx(aim), rounds);
    if (name === "pages") continue;
    const styles = aim.split('<style id="styles">\n')[1].split("</style>")[0];
    const main = aim.split("<main>\n")[1].split("\n</main>")[0];
    const block = name === "table" ? main.slice(0, main.indexOf("</table>") + 8) : main;
    out[`${name}: read the styles`] = time(() => word.setSheet(styles));
    out[`${name}: .aim block to Word XML`] = time(() => word.blockToWord(block));
    const xml = word.blockToWord(block).text;
    out[`${name}: Word XML block to .aim`] = time(() => word.blockToAim(xml, "k2ma"));
    // the first call of a fresh page is not compiled yet
    out[`${name}: sizes`] = { aim: block.length, xml: xml.length };
  }
  return out;
}
