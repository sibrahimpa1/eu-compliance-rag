/* contract.py in the browser: read a processor's contract, check it against Article 28(3) and 33(2) of the
   GDPR, and write the changes back into the same Word file. tests/test_contract.py holds the two together. */
const CONTRACT = (function (RULES, DOCX) {
  const NUMBER = /^\s*(?:\(?[0-9]+(?:\.[0-9]+)*[.)]?|\([a-z]{1,3}\)|[a-z]\))\s+/;
  const START = /^(?:\(?[0-9]+(?:\.[0-9]+)*[.)]?|\([a-z]{1,3}\)|[a-z]\)|[-*\u2022])\s/;
  const STOP = /^\s*(?:annex|schedule|appendix|exhibit|signed|signature|in witness)\b/i, CONTROL = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\ufffe\uffff]/g;
  const LONG = 8000, MAX_TEXT = 400000, MAX_XML = 20000000, compiled = {};
  const has = (p, t) => (compiled[p] = compiled[p] || new RegExp(p, "is")).test(t);
  const uniq = xs => [...new Set(xs)];

  function fromText(text) {
    text = text.replace(/^\ufeff+/, "").replace(/\r\n?/g, "\n").replace(CONTROL, "");
    let title = ""; const m = /^---\n([\s\S]*?)\n---\n/.exec(text);
    if (m) { const t = /^title:[ \t]*(.+)$/m.exec(m[1]); title = t ? t[1].trim() : ""; text = text.slice(m[0].length); }
    const lines = text.split("\n"), wrapped = Math.max(...lines.map(x => x.length)) <= 100, blocks = []; let gap = true;
    lines.forEach(line => {
      let s = line.replace(/\s+/g, " ").trim(); if (!s) { gap = true; return; }
      const h = /^#+\s+/.exec(s); if (h) s = s.slice(h[0].length);
      const head = !!h || (s.length < 80 && /^[0-9]+\.?\s+\S/.test(s) && !".;:,".includes(s.slice(-1)));
      const prev = blocks[blocks.length - 1];
      if (wrapped && !gap && !head && prev && !prev.head && !START.test(s)) prev.text += " " + s; else blocks.push({ text: s, head });
      gap = false;
    });
    return named(title, blocks);
  }
  function named(title, blocks) {
    if (!title && blocks.length && blocks[0].text.length < 120 && !NUMBER.test(blocks[0].text)) { title = blocks[0].text.trim(); blocks[0].head = true; }
    if (!blocks.length) throw new Error("There is no text in it.");
    if (blocks.reduce((n, b) => n + b.text.length, 0) > MAX_TEXT) throw new Error("This is longer than a contract: 400,000 characters at most.");
    return { title: title || "Contract", blocks };
  }
  const ENTITY = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };
  const plain = t => t.replace(/&(amp|lt|gt|quot|apos|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});/g, (_, n) => {
    if (ENTITY[n]) return ENTITY[n];
    const c = /^#x/i.test(n) ? parseInt(n.slice(2), 16) : parseInt(n.slice(1), 10);
    return c > 0 && c < 0x110000 && !(c >= 0xd800 && c < 0xe000) ? String.fromCodePoint(c) : "\ufffd";
  });
  function mark(x, key, end, from, to) { if (end) x[key][1] = to; else if (!x[key]) x[key] = [from, 0]; }
  const len = x => (x[0] === "t" ? x[1] : x[2]).length, inProps = r => r.rpr && !r.rpr[1];
  function paragraphs(xml) {
    const out = [], open = [], runs = []; let gone = 0, added = 0, inText = false;
    for (const m of xml.matchAll(/<[^>]*>|[^<]+/g)) {
      const tok = m[0], from = m.index, to = from + tok.length, r = runs[runs.length - 1], p = open[open.length - 1];
      if (tok[0] !== "<") { if (inText && r && !gone) r.parts.push(["t", plain(tok)]); continue; }
      const name = (/^<\/?([^\s/>]+)/.exec(tok) || ["", ""])[1], end = tok.startsWith("</"), empty = tok.endsWith("/>");
      if (name === "w:p") {
        if (end && p) { open.pop(); p.e = to; p.text = p.runs.map(q => q.parts.map(x => x[0] === "t" ? x[1] : x[2]).join("")).join(""); out.push(p); }
        else if (!end && !empty) open.push({ s: from, e: 0, runs: [], ppr: null, text: "" });
      } else if ((name === "w:del" || name === "w:moveFrom") && !empty) gone += end ? -1 : 1;
      else if ((name === "w:ins" || name === "w:moveTo") && !empty) added += end ? -1 : 1;
      else if (name === "w:pPr" && p && !empty) mark(p, "ppr", end, from, to);
      else if (name === "w:r") {
        if (end && r) { runs.pop(); r.e = to; if (p && !r.gone) p.runs.push(r); }
        else if (!end && !empty) runs.push({ s: from, e: 0, rpr: null, parts: [], gone: gone > 0, ins: added > 0, odd: false });
      } else if (name === "w:rPr" && r && !empty && (!p || r.s > p.s)) mark(r, "rpr", end, from, to);
      else if (name === "w:t") inText = !(end || empty);
      else if (["w:tab", "w:br", "w:cr", "w:noBreakHyphen"].includes(name) && r && empty && !inProps(r)) { if (!gone) r.parts.push(["x", tok, name === "w:noBreakHyphen" ? "-" : " "]); }
      else if (r && !end && name !== "w:rPr" && !inProps(r)) r.odd = true;
    }
    return out.sort((a, b) => a.s - b.s);
  }
  function fromXml(xml) {
    const blocks = [];
    paragraphs(xml).forEach((p, i) => {
      if (!p.text.trim()) return;
      const style = p.ppr && /<w:pStyle w:val="([^"]*)"/.exec(xml.slice(...p.ppr));
      blocks.push({ text: p.text, head: !!(style && /^(?:heading|title)/i.test(style[1])), p: i });
    });
    return named("", blocks);
  }

  function parties(W, blocks) {
    const text = blocks.map(b => b.text).join("\n");
    return Object.fromEntries(Object.entries(W.parties).map(([k, names]) => {
      const n = names.map(x => (text.match(new RegExp("\\bthe " + x + "\\b", "gi")) || []).length);
      return [k, names[n.indexOf(Math.max(...n))]];
    }));
  }
  function check(R, contract) {
    const W = R.contract, blocks = contract.blocks, who = parties(W, blocks), cut = b => b.text.slice(0, LONG);
    const live = blocks.map((b, i) => [i, cut(b), b.head]).filter(([, t, h]) => !h && !has(W.defines, t) && !has(W.theirs, t.trim()));
    return W.items.map(item => {
      const found = [], against = [];
      live.forEach(([i, t]) => {
        const hit = item.find.every(p => has(p, t));
        if ((item.against && has(item.against, t)) || (hit && has(W.rules_out, t))) against.push(i); else if (hit) found.push(i);
      });
      const joined = found.map(i => blocks[i].text).join("\n"), lacks = item.needs.filter(([p]) => found.length && !has(p, joined)).map(x => x[1]);
      let late = [];
      if (item.deadline && found.length) {
        const o = R.obligations.find(x => x.id === item.deadline), timed = found.map(i => [i, RULES.limits(o, cut(blocks[i]))]);
        timed.forEach(([i, xs]) => xs.filter(x => !x.ok).forEach(x => late.push([i, [x.start, x.end, x.phrase, x.fix]])));
        if (!timed.some(x => x[1].length) && !has(W.soon, joined)) lacks.push("a deadline");
      }
      const status = against.length || late.length ? "conflict" : !found.length ? "missing" : lacks.length ? "partial" : "covered";
      return { id: item.id, title: item.title, ref: item.ref, label: item.label, status, clauses: against.length ? against : late.length ? uniq(late.map(x => x[0])) : found,
        against: against.length > 0, late: against.length ? [] : late, lacks: status === "partial" ? lacks : [], wording: status === "covered" ? "" : item.wording.replaceAll("{p}", who.p).replaceAll("{c}", who.c) };
    });
  }
  function plan(R, contract, results, picked) {
    const blocks = contract.blocks, change = new Map(), add = [], at = i => { if (!change.has(i)) change.set(i, { whole: [], spans: [] }); return change.get(i); };
    results.forEach(r => {
      if (r.status === "covered" || (picked && !picked.includes(r.id))) return;
      if (r.against) r.clauses.forEach((i, n) => { const c = at(i); if (!n) c.whole.push(r.wording); });
      else if (r.late.length) r.late.forEach(([i, x]) => at(i).spans.push(x));
      else add.push(r.wording);
    });
    const edits = [...change.keys()].sort((a, b) => a - b).map(i => {
      let t = blocks[i].text; const c = change.get(i), m = NUMBER.exec(t);
      const cuts = !c.spans.length || c.whole.length ? [[m ? m[0].length : 0, t.length, c.whole.join(" ")]] : c.spans.map(([s, e, , fix]) => [s, e, fix]);
      cuts.slice().reverse().forEach(([s, e, n]) => { t = t.slice(0, s) + n + t.slice(e); });
      return { at: i, cuts, after: t };
    });
    if (!add.length) return { edits, after: null, section: [] };
    const hits = results.flatMap(r => r.clauses), least = hits.length ? Math.min(...hits) : 0;
    let stop = blocks.findIndex((b, i) => STOP.test(b.text) && b.text.length < 80 && i > least); if (stop < 0) stop = blocks.length;
    const numbered = blocks.slice(0, stop).map(b => /^\s*([0-9]{1,2})(\.[0-9]{1,2})?[.)]?\s/.exec(b.text)).filter(Boolean), title = R.contract.section;
    if (numbered.filter(m => m[2]).length < 2) return { edits, after: stop - 1, section: [title].concat(add) };
    const n = Math.max(...numbered.map(m => parseInt(m[1], 10))) + 1;
    return { edits, after: stop - 1, section: [`${n}. ${title}`].concat(add.map((w, k) => `${n}.${k + 1} ${w}`)) };
  }

  const esc = t => t.replace(CONTROL, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  function amend(xml, contract, planned, author, date) {
    const ps = paragraphs(xml), who = `w:author="${esc(author).replace(/"/g, "&quot;")}" w:date="${esc(date)}"`, swaps = [];
    let id = [...xml.matchAll(/w:id="([0-9]{1,9})"/g)].reduce((n, m) => Math.max(n, parseInt(m[1], 10)), 0);
    const tag = () => `w:id="${++id}" ${who}`;
    planned.edits.forEach(e => {
      const p = ps[contract.blocks[e.at].p], cuts = e.cuts, placed = new Set(); let at = 0;
      p.runs.forEach(r => {
        const a = at, b = at += r.parts.reduce((n, x) => n + len(x), 0);
        if (r.odd || !cuts.some(([s, end]) => s < b && end > a)) return;
        const rpr = r.rpr ? xml.slice(...r.rpr) : ""; let pos = a, bits = "";
        r.parts.forEach(part => {
          if (part[0] === "x") {
            const run = `<w:r>${rpr}${part[1]}</w:r>`; bits += cuts.some(([s, end]) => s <= pos && pos < end) ? `<w:del ${tag()}>${run}</w:del>` : run; pos += part[2].length; return;
          }
          const to = pos + part[1].length, edge = uniq([pos, to].concat(cuts.flatMap(([s, end]) => [s, end]).filter(x => x > pos && x < to))).sort((x, y) => x - y);
          edge.slice(0, -1).forEach((s, j) => {
            const piece = esc(part[1].slice(s - pos, edge[j + 1] - pos)), k = cuts.findIndex(c => c[0] <= s && s < c[1]);
            if (k < 0) { bits += `<w:r>${rpr}<w:t xml:space="preserve">${piece}</w:t></w:r>`; return; }
            if (!placed.has(k) && cuts[k][2]) { const n = `<w:r>${rpr}<w:t xml:space="preserve">${esc(cuts[k][2])}</w:t></w:r>`; bits += r.ins ? n : `<w:ins ${tag()}>${n}</w:ins>`; }
            placed.add(k);
            bits += `<w:del ${tag()}><w:r>${rpr}<w:delText xml:space="preserve">${piece}</w:delText></w:r></w:del>`;
          });
          pos = to;
        });
        swaps.push([r.s, r.e, bits]);
      });
      cuts.forEach((c, k) => { if (!placed.has(k) && c[2]) { const end = p.e - "</w:p>".length; swaps.push([end, end, `<w:ins ${tag()}><w:r><w:t xml:space="preserve"> ${esc(c[2])}</w:t></w:r></w:ins>`]); } });
    });
    if (planned.section.length) {
      const p = ps[contract.blocks[planned.after].p], first = p.runs.find(r => r.rpr), look = first ? xml.slice(...first.rpr) : "";
      const ppr = (p.ppr ? xml.slice(...p.ppr) : "<w:pPr></w:pPr>").replace(/<w:(sectPr|rPr|pPrChange|numPr)\b[^>]*\/>|<w:(sectPr|rPr|pPrChange|numPr)\b[\s\S]*?<\/w:\2>/g, "");
      const bold = (/<w:rFonts\b[^>]*\/>/.exec(look) || [""])[0] + "<w:b/>" + (/<w:sz\b[^>]*\/>/.exec(look) || [""])[0];
      swaps.push([p.e, p.e, planned.section.map((t, i) => `<w:p>${ppr.slice(0, -"</w:pPr>".length)}<w:rPr><w:ins ${tag()}/></w:rPr></w:pPr><w:ins ${tag()}><w:r>${i ? look : `<w:rPr>${bold}</w:rPr>`}<w:t xml:space="preserve">${esc(t)}</w:t></w:r></w:ins></w:p>`).join("")]);
    }
    swaps.sort((a, b) => b[0] - a[0] || b[1] - a[1]).forEach(([s, e, n]) => { xml = xml.slice(0, s) + n + xml.slice(e); });
    return xml;
  }
  const plainXml = c => `<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>${c.blocks.map(b => `<w:p><w:r>${b.head ? "<w:rPr><w:b/></w:rPr>" : ""}<w:t xml:space="preserve">${esc(b.text)}</w:t></w:r></w:p>`).join("")}</w:body></w:document>`;

  /* A Word file: {contract, xml, files}. Everything but document.xml is carried over as it is packed. */
  async function open(bytes) {
    let files; try { files = DOCX.unzip(bytes); } catch (e) { throw new Error("This isn't a Word document (.docx)."); }
    const main = files.find(f => f.name === "word/document.xml");
    if (!main) throw new Error("This isn't a Word document (.docx).");
    let xml; try { xml = await DOCX.inflate(main, MAX_XML); } catch (e) { throw new Error(e.message === "large" ? "This Word file is too large." : "This Word file is damaged."); }
    return { contract: fromXml(xml), xml, files };
  }
  function build(src, planned, author, date) {
    const xml = src.xml || plainXml(src.contract);
    if (!src.xml) src.contract.blocks.forEach((b, i) => { b.p = i; });
    const now = amend(xml, src.contract, planned, author, date);
    return src.files ? DOCX.rezip(src.files, "word/document.xml", now) : DOCX.pack(now);
  }
  return { fromText, fromXml, check, plan, amend, plainXml, open, build };
})(typeof RULES !== "undefined" ? RULES : require("./rules.js"), typeof DOCX !== "undefined" ? DOCX : require("./docx.js"));
if (typeof module !== "undefined") module.exports = CONTRACT;
