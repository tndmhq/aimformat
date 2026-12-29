// The converter in a browser or in Node. The module imports nothing: no file, no network, no clock.
//
//   const word = await load(await fetch("aim_word.wasm"));      // or the bytes
//   const { text, listed } = word.importDocx(bytes);
//   word.setSheet(stylesText); word.blockToWord('<p id="k2ma">…</p>').text;

const utf8 = new TextEncoder();
const text = new TextDecoder();

export async function load(source) {
  const bytes = source instanceof Response ? await source.arrayBuffer() : source;
  const { instance } = await WebAssembly.instantiate(bytes);
  const wasm = instance.exports;

  // Every call takes its arguments out of the memory and leaves two results there.
  function call(name, ...values) {
    const rooms = values.map((value) => {
      if (typeof value === "number") return [value];
      const data = typeof value === "string" ? utf8.encode(value) : value;
      if (data.length > 256 * 1024 * 1024) throw new Error("WASM_LIMIT: input exceeds 256 MiB");
      const at = wasm.room(data.length);
      if (at === 0) throw new Error("WASM_LIMIT: input buffer was refused");
      new Uint8Array(wasm.memory.buffer, at, data.length).set(data);
      return [at, data.length];
    });
    const refused = wasm[name](...rooms.flat());
    const [first, second] = [0, 1].map(
      (i) => new Uint8Array(wasm.memory.buffer, wasm.result(i), wasm.result_length(i)),
    );
    if (refused) throw new Error(text.decode(first));
    return [first, second];
  }
  const words = ([first, second]) => ({ text: text.decode(first), listed: text.decode(second) });

  return {
    importDocx: (docx) => words(call("import_docx", docx)),
    exportDocx: (aim) => {
      const [docx, listed] = call("export_docx", aim);
      return { docx: docx.slice(), listed: text.decode(listed) };
    },
    setSheet: (styles) => void call("set_sheet", styles),
    blockToWord: (aim) => words(call("block_to_word", aim)),
    setStyles: (styles, theme = "") => void call("set_styles", styles, theme),
    blockToAim: (xml, id, { check = true } = {}) =>
      words(call("block_to_aim", xml, id, Number(check))),
  };
}
