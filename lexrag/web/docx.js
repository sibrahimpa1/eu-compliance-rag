/* The Word export of docx.py for the browser: the document with the redline as tracked changes. */
const DOCX = (function (marks) {
  const xml = t => t.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  const run = (t, tag) => `<w:r><w:${tag || "t"} xml:space="preserve">${xml(t)}</w:${tag || "t"}></w:r>`;
  const para = (inner, bold) => `<w:p>${bold ? inner.replace(/<w:r>/g, "<w:r><w:rPr><w:b/></w:rPr>") : inner}</w:p>`;
  const HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
  const TYPES = HEAD + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>';
  const RELS = HEAD + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>';
  function documentXml(doc, edit, author, date) {
    const who = `w:author="${xml(author).replace(/"/g, "&quot;")}" w:date="${xml(date)}"`; let n = 0;
    const mark = (op, t) => { n++; return op === "ins" ? `<w:ins w:id="${n}" ${who}>${run(t)}</w:ins>` : `<w:del w:id="${n}" ${who}>${run(t, "delText")}</w:del>`; };
    const out = [para(run(doc.title), true)], fresh = para(mark("ins", edit.after)), number = edit.clause.split("-").slice(-2)[0];
    let section = null, done = false;
    doc.clauses.forEach(c => {
      if (c.number !== section) {
        if (edit.kind === "insert" && section === number) { out.push(fresh); done = true; }
        section = c.number; out.push(para(run(`${c.number}. ${c.section}`), true));
      }
      out.push(edit.kind === "replace" && c.id === edit.clause ? para(marks(edit.before, edit.after).map(([op, t]) => op === "same" ? run(t) : mark(op, t)).join("")) : para(run(c.text)));
    });
    if (edit.kind === "insert" && !done) { if (section !== number) out.push(para(mark("ins", `${number}. ${edit.heading}`))); out.push(fresh); }
    return `${HEAD}<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${out.join("")}</w:body></w:document>`;
  }
  const TABLE = Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
  const crc = b => { let c = 0xffffffff; for (const x of b) c = TABLE[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
  /* A zip with stored (uncompressed) entries, next to entries of another zip carried over as they were packed. */
  function zip(files) {
    const enc = new TextEncoder(), parts = [], dir = []; let at = 0;
    const le = (...xs) => { const b = []; xs.forEach(([v, n]) => { for (let i = 0; i < n; i++) b.push(Math.floor(v / 2 ** (8 * i)) & 255); }); return Uint8Array.from(b); };
    files.forEach(([name, text, was]) => {
      const n = enc.encode(name), d = was ? was.data : enc.encode(text), c = was ? was.crc : crc(d), meta = [[20, 2], [0x800, 2], [was ? was.method : 0, 2], [0, 2], [33, 2], [c, 4], [d.length, 4], [was ? was.size : d.length, 4], [n.length, 2], [0, 2]];
      const h = le([0x04034b50, 4], ...meta);
      parts.push(h, n, d); dir.push(le([0x02014b50, 4], [20, 2], ...meta, [0, 2], [0, 2], [0, 2], [0, 4], [at, 4]), n);
      at += h.length + n.length + d.length;
    });
    const size = dir.reduce((x, b) => x + b.length, 0);
    const all = parts.concat(dir, [le([0x06054b50, 4], [0, 2], [0, 2], [files.length, 2], [files.length, 2], [size, 4], [at, 4], [0, 2])]);
    const out = new Uint8Array(all.reduce((x, b) => x + b.length, 0)); let i = 0;
    all.forEach(b => { out.set(b, i); i += b.length; });
    return out;
  }
  function unzip(b) {
    const v = new DataView(b.buffer, b.byteOffset, b.byteLength), out = []; let end = b.length - 22;
    while (end >= 0 && v.getUint32(end, true) !== 0x06054b50) end--;
    if (end < 0) throw new Error("not a zip");
    let at = v.getUint32(end + 16, true);
    for (let i = v.getUint16(end + 10, true); i > 0; i--) {
      if (v.getUint32(at, true) !== 0x02014b50) throw new Error("damaged");
      const n = v.getUint16(at + 28, true), from = v.getUint32(at + 42, true), packed = v.getUint32(at + 20, true), start = from + 30 + v.getUint16(from + 26, true) + v.getUint16(from + 28, true);
      if (start + packed > b.length || v.getUint16(at + 8, true) & 1) throw new Error("damaged");
      out.push({ name: new TextDecoder().decode(b.subarray(at + 46, at + 46 + n)), method: v.getUint16(at + 10, true), crc: v.getUint32(at + 16, true), size: v.getUint32(at + 24, true), data: b.subarray(start, start + packed) });
      at += 46 + n + v.getUint16(at + 30, true) + v.getUint16(at + 32, true);
    }
    return out;
  }
  /* The text of one entry, never more than max bytes of it, whatever the file says about itself. */
  async function inflate(f, max) {
    if (f.size > max) throw new Error("large");
    if (f.method !== 0 && f.method !== 8) throw new Error("packed another way");
    const src = new Blob([f.data]).stream(), rd = (f.method ? src.pipeThrough(new DecompressionStream("deflate-raw")) : src).getReader(), parts = []; let n = 0;
    for (;;) { const { done, value } = await rd.read(); if (done) break; n += value.length; if (n > max) { rd.cancel(); throw new Error("large"); } parts.push(value); }
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(await new Blob(parts).arrayBuffer());
  }
  const pack = xmlText => zip([["[Content_Types].xml", TYPES], ["_rels/.rels", RELS], ["word/document.xml", xmlText]]);
  const rezip = (files, name, text) => zip(files.map(f => f.name === name ? [name, text] : [f.name, null, f]));
  const build = (doc, edit, author, date) => pack(documentXml(doc, edit, author, date));
  return { documentXml, build, unzip, inflate, pack, rezip };
})(typeof RULES !== "undefined" ? RULES.marks : require("./rules.js").marks);
if (typeof module !== "undefined") module.exports = DOCX;
