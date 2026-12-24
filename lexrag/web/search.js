/* Keyword retrieval for the browser demo: a port of the BM25 mode of retrieval.py and of the scoped
   search in workspace.py. Word lists come from the Python side with the page data. */
const SEARCH = (function () {
  const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  function engine(L, law, k1 = 1.4, b = 0.75) {
    const stop = new Set(L.stop);
    const tokens = t => (t.toLowerCase().match(/[a-z0-9]+(?:-[a-z0-9]+)*/g) || []).filter(x => !stop.has(x) && x.length > 1);
    const counts = t => { const m = new Map(); tokens(t).forEach(x => m.set(x, (m.get(x) || 0) + 1)); return m; };
    function bm25(chunks) {
      const docs = chunks.map(c => counts(c.label + (c.title ? " - " + c.title : "") + "\n" + c.text));
      const lens = docs.map(d => [...d.values()].reduce((x, y) => x + y, 0)), avg = lens.reduce((x, y) => x + y, 0) / Math.max(lens.length, 1), df = new Map();
      docs.forEach(d => d.forEach((_, t) => df.set(t, (df.get(t) || 0) + 1)));
      const idf = new Map([...df].map(([t, f]) => [t, Math.log(1 + (docs.length - f + 0.5) / (f + 0.5))]));
      return (query, k, reg) => {
        const q = tokens(query), out = [];
        docs.forEach((d, i) => {
          if (reg && chunks[i].regulation !== reg) return;
          let s = 0;
          q.forEach(t => { const f = d.get(t); if (f) s += idf.get(t) * f * (k1 + 1) / (f + k1 * (1 - b + b * lens[i] / avg)); });
          if (s > 0) out.push([s, i]);
        });
        return out.sort((x, y) => y[0] - x[0] || y[1] - x[1]).slice(0, k).map(([s, i]) => [chunks[i], s]);
      };
    }
    const lawSearch = bm25(law);
    const expand = q => { const x = Object.keys(L.glossary).filter(k => new RegExp("\\b" + esc(k) + "\\b").test(q.toLowerCase())).map(k => L.glossary[k]); return q + (x.length ? "\n" + x.join("; ") : ""); };
    function route(question) {
      const q = question.toLowerCase(), g = L.gdpr_terms.filter(t => q.includes(t)).length, a = L.ai_terms.filter(t => q.includes(t)).length, both = ["GDPR", "AI Act"];
      const ng = ["gdpr", "2016/679", "data protection regulation"].some(t => q.includes(t)), na = ["ai act", "2024/1689"].some(t => q.includes(t));
      if (ng && na) return both;
      if (ng) return a < 2 ? ["GDPR"] : both;
      if (na) return g < 2 ? ["AI Act"] : both;
      if (g && a) return both;
      return g ? ["GDPR"] : a ? ["AI Act"] : both;
    }
    const art = (reg, n, p) => law.find(c => c.regulation === reg && c.kind === "article" && c.number === n && (!p || c.paragraph === p));
    function searchLaw(question, k) {
      const regs = route(question), hits = [], seen = new Set(), push = (c, score, at) => { if (seen.has(c.id)) return; seen.add(c.id); const h = { c, score }; at === undefined ? hits.push(h) : hits.splice(Math.min(hits.length, at), 0, h); };
      const lists = {};
      regs.forEach(r => { lists[r] = lawSearch(expand(question), k * 3, r).map(([c], rank) => ({ c, score: 0.6 * (c.kind === "recital" ? 0.85 : 1) / (61 + rank) })).sort((x, y) => y.score - x.score); });
      for (const m of question.matchAll(/\b(?:article|art\.?)\s*(\d+)(?:\s*\((\d+)\))?/gi)) law.forEach(c => { if (c.kind === "article" && c.number === m[1] && regs.includes(c.regulation) && (!m[2] || c.paragraph === m[2])) push(c, 1); });
      for (const m of question.matchAll(/\bannex\s+([IVX]+)\b/gi)) law.forEach(c => { if (c.kind === "annex" && c.number === m[1].toUpperCase()) push(c, 1); });
      const quota = regs.length === 1 ? k : Math.max(2, Math.floor(k / regs.length));
      const ls = regs.map(r => lists[r].filter(h => !seen.has(h.c.id)).slice(0, quota));
      for (let i = 0; i < Math.max(0, ...ls.map(l => l.length)); i++) ls.forEach(l => { if (i < l.length) push(l[i].c, l[i].score); });
      hits.slice(0, k).forEach(h => h.c.refs.forEach(r => { if (r.article && r.regulation) { const c = law.find(c => c.regulation === r.regulation && c.kind === "article" && c.number === r.article && (!r.paragraph || c.paragraph === r.paragraph) && !seen.has(c.id)); if (c) push(c, h.score * 0.5); } }));
      if (hits.length) {
        const top = hits[0].c;
        for (const m of `${top.title} ${top.text.slice(0, 300)}`.matchAll(/Article (\d+)\((\d+)\)/g)) { const c = art(top.regulation, m[1], m[2]); if (c && c.id !== top.id) push(c, hits[0].score * 0.5, 2); }
      }
      return hits.slice(0, k + 2).map(h => h.c);
    }
    function searchDocs(question, clauses, collections) {
      if (!clauses.length) return [];
      const extra = (question.toLowerCase().match(/[a-z0-9-]+/g) || []).filter(w => L.synonyms[w]).map(w => L.synonyms[w]);
      return bm25(clauses)(question + (extra.length ? "\n" + extra.join(" ") : ""), 40).filter(([c]) => collections.includes(c.collection)).slice(0, 3).filter(([, s]) => s >= 4).map(([c]) => c);
    }
    function similar(question, approved, threshold) {
      const q = new Set(tokens(question));
      return approved.map(a => { const t = new Set(tokens(a.question)), both = [...q].filter(x => t.has(x)).length; return { a, score: both / Math.max(1, new Set([...q, ...t]).size) }; }).filter(x => x.score >= threshold).sort((x, y) => y.score - x.score);
    }
    return { searchLaw, searchDocs, similar, tokens };
  }
  return { engine };
})();
if (typeof module !== "undefined") module.exports = SEARCH;
