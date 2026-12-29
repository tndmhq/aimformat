// node tools/speed_node.mjs MODULE.wasm FOLDER    FOLDER as written by samples.py
import { readFile } from "node:fs/promises";
import { load } from "../js/aim-word.mjs";
import { speed } from "./speed.mjs";

const [module, folder] = process.argv.slice(2);
const samples = {};
for (const name of ["paragraph", "table", "pages"]) {
  samples[name] = new Uint8Array(await readFile(`${folder}/${name}.docx`));
}
const word = await load(await readFile(module));
console.table(speed(word, samples, () => performance.now()));
