// The browser's module on some files, for test_module.py: what it makes goes to standard output
// as one line of JSON for each file.
import { readFile } from "node:fs/promises";
import { load } from "../js/aim-word.mjs";

const [module, ...files] = process.argv.slice(2);
const word = await load(await readFile(module));
const base64 = (bytes) => Buffer.from(bytes).toString("base64");
for (const file of files) {
  const { text, listed } = word.importDocx(new Uint8Array(await readFile(file)));
  const back = word.exportDocx(text);
  const styles = text.split('<style id="styles">\n')[1].split("</style>")[0];
  const main = text.split("<main>\n")[1].split("\n</main>")[0];
  word.setSheet(styles);
  const made = { aim: text, ledger: listed, docx: base64(back.docx), left: back.listed };
  console.log(JSON.stringify({ ...made, xml: word.blockToWord(main).text }));
}
