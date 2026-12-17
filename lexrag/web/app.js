/* Clause demo: the casebook. Every view is reachable by hash (#ask/4, #read/GDPR-article-33-1,
   #map, #review, #changes, #docs, #eval, #chunking, #admin, #api). The persona on the left decides
   which collections can be read, exactly as the API's team access does. */
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { persona: localStorage.getItem("clause.persona") || "mira" };
if (!D.personas[S.persona] || !["mira", "jonas", "ana"].includes(S.persona)) S.persona = "mira";
const TOC = [["ask", "Ask"], ["map", "Obligation map"], ["review", "Review"], ["changes", "Changes"], ["docs", "Documents"],
  ["eval", "Accuracy"], ["chunking", "Chunking"], ["admin", "Admin"], ["api", "API"]];
const P = () => D.personas[S.persona];
const CL = {}; D.docs.forEach(d => d.clauses.forEach(c => CL[c.id] = Object.assign({ doc: d }, c)));
const collectionOf = id => CL[id] ? CL[id].doc.collection : "eu-law";
const readable = (col, team) => { const t = D.collections[col].teams; return t.includes("*") || t.includes(team || P().team); };
const lawPill = r => r === "GDPR" ? `<span class="pill p-GDPR">GDPR</span>` : r === "AI Act" ? `<span class="pill p-AI">AI Act</span>` : `<span class="pill p-DOC">${esc(r)}</span>`;
const regPill = lawPill;
const labelOf = id => D.law[id] ? D.law[id].label : CL[id] ? CL[id].label : id;
const norm = t => String(t).replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ").trim();
function markQuote(text, quote) {
  if (!quote) return esc(text);
  const t = norm(text), q = norm(quote), i = t.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return esc(t);
  return esc(t.slice(0, i)) + `<mark class="q">${esc(t.slice(i, i + q.length))}</mark>` + esc(t.slice(i + q.length));
}
function chipFor(col) {
  const c = D.collections[col], open = readable(col);
  return `<span class="chip ${open ? (col === "eu-law" ? "c-law" : "c-doc") : "c-lock"}">${open ? "" : "🔒 "}${esc(c.title)}</span>`;
}

/* ---------------------------------------------------------------- reader */
function reader(id, quote, wide) {
  const col = collectionOf(id);
  if (!readable(col)) {
    return `<div class="reader" id="reader"><div class="locked"><span class="chip c-lock">🔒 ${esc(D.collections[col].title)}</span>
      <b>${esc(P().team)} can't read this collection</b><p class="note">The API answers 403 for ${esc(labelOf(id))} and records the refusal in the audit log. Switch to a reader in ${esc(D.collections[col].teams.join(" or "))} to open it.</p></div></div>`;
  }
  if (D.law[id]) {
    const L = D.law[id];
    const paras = L.context.map(x => `<div class="para ${x.id === id ? "here" : ""}"><span class="pl">${esc(x.label)}</span>${x.id === id ? markQuote(L.text, quote) : esc(x.text)}</div>`).join("");
    const relied = L.relied_on_by.filter(c => readable(collectionOf(c)));
    return `<div class="reader" id="reader"><div class="rh"><div><b>${esc(L.label)}</b><div class="note">${esc(L.title || "")}${L.chapter ? " · " + esc(L.chapter) : ""}</div></div>${lawPill(L.regulation)}</div>
      <div class="rb">${L.amended ? `<div class="amended"><b>Corrected on EUR-Lex, 2 December.</b> The index now holds the new wording; reviewed answers citing it went back for review.</div>` : ""}${paras}
      ${relied.length ? `<h3 style="margin-top:14px">Relied on by your documents</h3><div class="refs">${relied.map(c => `<a href="#read/${c}">${esc(labelOf(c))}</a>`).join("")}</div>` : ""}
      <p class="note" style="margin-top:12px"><a href="${esc(L.url)}" target="_blank" rel="noopener">Open on EUR-Lex ↗</a></p></div></div>`;
  }
  const C = CL[id], d = C.doc, same = d.clauses.filter(x => x.number === C.number);
  return `<div class="reader" id="reader"><div class="rh"><div><b>${esc(C.label)}</b><div class="note">${esc(d.title)} · version ${d.version} · owner ${esc(D.personas[d.owner] ? D.personas[d.owner].name : d.owner)} · from ${esc(d.source)}</div></div><span class="chip c-doc">${esc(D.collections[d.collection].title)}</span></div>
    <div class="rb"><h3 style="margin-top:8px">§${esc(C.number)} ${esc(C.section)}</h3>${same.map(x => `<div class="para ${x.id === id ? "here" : ""}"><span class="pl">${esc(x.label)}</span>${x.id === id ? markQuote(x.text, quote) : esc(x.text)}</div>`).join("")}
    ${C.refs.length ? `<h3 style="margin-top:14px">Relies on</h3><div class="refs">${C.refs.map(r => `<a href="#read/${r}">${esc(labelOf(r))}</a>`).join("")}</div>` : ""}
    ${wide ? "" : `<p class="note" style="margin-top:12px"><a href="#read/${id}">Open the whole document</a></p>`}</div></div>`;
}

/* ---------------------------------------------------------------- views */
function ask(i, ci) {
  i = Math.min(Math.max(parseInt(i || "1", 10) || 1, 1), D.asks.length);
  const A = D.asks[i - 1], a = A.by[S.persona];
  ci = Math.min(Math.max(parseInt(ci || "1", 10) || 1, 1), Math.max(1, a.citations.length));
  const idx = D.asks.map((x, j) => `<a href="#ask/${j + 1}" class="${j + 1 === i ? "on" : ""}"><b>${String(j + 1).padStart(2, "0")}</b><span>${esc(x.question)}</span></a>`).join("");
  const cols = Object.keys(D.collections);
  const foot = a.citations.map((c, k) => `<li class="${k + 1 === ci ? "on" : ""}"><a class="cl" href="#ask/${i}/${k + 1}">${esc(c.label)}</a> ${lawPill(c.regulation)}<q>${esc(c.supporting_text)}</q></li>`).join("");
  const others = Object.keys(A.by).filter(p => p !== S.persona && JSON.stringify(A.by[p].citations.map(c => c.id)) !== JSON.stringify(a.citations.map(c => c.id)));
  const cur = a.citations[ci - 1];
  return `<h1>Ask the law and your own documents</h1><p class="lede">Answers cite the regulation or the company clause they rest on, and code checks every quote against the text before it is shown. You only ever search the collections your team may read.</p>
  <div class="desk"><div><div class="qindex" id="qindex">${idx}</div><div class="sheet" id="answer"><p class="q">${esc(a.question)}</p>
    <p>${a.covered ? '<span class="chip c-ok">answered from the sources</span>' : '<span class="chip c-warn">not covered</span>'} ${a.rejected_citations.length ? `<span class="chip c-bad">${a.rejected_citations.length} quote dropped by the check</span>` : ""}</p>
    <div class="answer">${esc(a.answer)}${a.citations.map((c, k) => ` <sup><a href="#ask/${i}/${k + 1}">${k + 1}</a></sup>`).join("")}</div>
    <div class="scope" id="scope">Searched as ${esc(P().name)} (${esc(P().team)}): ${cols.map(chipFor).join("")}</div>
    ${others.length ? `<p class="note" style="margin-top:8px">Reading as ${others.map(p => `<a href="#" data-persona="${p}">${esc(D.personas[p].name)} (${esc(D.personas[p].team)})</a>`).join(" or ")} gives a different answer: different collections, different sources.</p>` : ""}
    ${foot ? `<div class="foot"><h3>Sources, each quote checked</h3><ol>${foot}</ol></div>` : `<p class="note">No citation: the question was stopped before any model call because nothing in the readable collections came close.</p>`}
    <div class="disc">${esc(a.disclaimer)}</div></div>
    <p class="note"><span class="kbd">j</span> <span class="kbd">k</span> next and previous question · <span class="kbd">1</span>–<span class="kbd">9</span> sections · <span class="kbd">?</span> guided tour</p></div>
  <div>${cur ? reader(cur.id, cur.supporting_text) : `<div class="reader" id="reader"><div class="locked"><b>Nothing to open</b><p class="note">This answer has no source to read.</p></div></div>`}</div></div>`;
}
function read(id) {
  if (!D.law[id] && !CL[id]) return `<h1>Not in this demo</h1><p class="lede">${esc(id)} isn't part of the demo's reading set. <a href="#docs">Browse the documents</a>.</p>`;
  const C = CL[id];
  const doc = C && readable(C.doc.collection) ? `<div class="sheet doc"><h4>${esc(C.doc.title)}</h4><div class="meta">Version ${C.doc.version} · effective ${esc(C.doc.effective)} · ${esc(C.doc.source)}</div>${docBody(C.doc, id)}</div>` : "";
  return `<h1>${esc(labelOf(id))}</h1><p class="lede">${C ? "A clause from your workspace, in its document." : "A provision from the official text, with the provisions around it."}</p>
  <div class="desk"><div>${reader(id, "", true)}</div><div>${doc || (D.law[id] && D.law[id].amended ? `<div class="sheet"><h3>The corrected wording</h3><p>${esc(D.law[id].amended)}</p><p class="note">From the corrigendum the watch on EUR-Lex picked up on 2 December.</p></div>` : "")}</div></div>`;
}
function docBody(d, here) {
  let sec = "";
  return d.clauses.map(c => { const h = c.number !== sec ? `<div class="sec">§${esc(c.number)} ${esc(c.section)}</div>` : ""; sec = c.number;
    return h + `<p style="${c.id === here ? "background:var(--ox-soft);padding:2px 4px;border-radius:3px" : ""}"><a href="#read/${c.id}">${esc(c.number + (c.paragraph ? "." + c.paragraph : ""))}</a>${esc(c.text.replace(/^\d+\.\d+\s+/, ""))}${c.refs.length ? " " + c.refs.map(r => `<a href="#read/${r}" class="chip c-law" style="font-family:var(--sans)">${esc(labelOf(r))}</a>`).join(" ") : ""}</p>`; }).join("");
}
function map() {
  const V = D.svc, rows = V.obligations, sum = { met: 0, conflict: 0, missing: 0, recheck: 0 };
  rows.forEach(r => sum[r.status]++);
  const hi = (c, bad) => { let t = esc(c.text.replace(/^\d+\.\d+\s+/, "")); (c.stated || []).forEach(p => t = t.replace(esc(p), `<mark class="${bad ? "" : "okp"}">${esc(p)}</mark>`)); return t; };
  const lead = ["breach-authority", "ai-literacy", "human-oversight"];
  return `<h1>Obligation map</h1><p class="lede">Each obligation is written down in code: the provision it comes from, what a clause meeting it must say and, where the law sets one, the longest period allowed. Code finds the clause in your documents, reads the period it states and compares. No model decides a row.</p>
  <div class="mapsum" id="mapsum"><div><b class="s-met">${sum.met}</b><span>met</span></div><div><b class="s-conflict">${sum.conflict}</b><span>in conflict with the law</span></div><div><b class="s-missing">${sum.missing}</b><span>missing</span></div><div><b class="s-recheck">${sum.recheck}</b><span>to recheck after a change</span></div></div>
  <div class="sheet" style="padding:6px 22px">${rows.slice().sort((a, b) => ["conflict", "recheck", "missing", "met"].indexOf(a.status) - ["conflict", "recheck", "missing", "met"].indexOf(b.status) || lead.indexOf(b.id) - lead.indexOf(a.id)).map(r => `<div class="ob" id="ob-${r.id}">
    <div><span class="stamp s-${r.status}">${esc(r.status)}</span></div>
    <div><div class="t">${esc(r.title)}</div><div class="note"><a href="#read/${r.provision}">${esc(labelOf(r.provision))}</a>${r.limit ? " · the law allows " + esc(r.limit) : ""}</div>${r.why ? `<div class="why">${esc(r.why)}</div>` : ""}</div>
    <div>${r.clauses.length ? r.clauses.map(c => `<div class="cl ${c.ok ? "" : "bad"}"><a href="#read/${c.id}" style="font:600 12px var(--sans)">${esc(c.label)}</a><br>${hi(c, !c.ok)}</div>`).join("") : `<div class="note">No clause in policies, contracts or procedures says this.</div>`}</div></div>`).join("")}</div>
  <h2>How the map moved this week</h2><div class="timeline">${V.history.map(h => `<div><small>${esc(h.at)}</small><b>${esc((rows.find(r => r.id === h.id) || {}).title || h.id)}</b>: ${esc(h.from || "new")} → <span class="s-${esc(h.to)}" style="font-weight:650">${esc(h.to)}</span>
    <div class="note">${h.id === "ai-literacy" ? "The AI Use Policy owner added a training section in SharePoint; the signed webhook re-ingested it." : h.id === "human-oversight" ? "AI Act Article 26(2) was corrected on EUR-Lex; AI Use Policy §3.1 relies on it and waits for its owner." : ""}</div></div>`).join("")}</div>`;
}
function changes() {
  const V = D.svc;
  const fl = V.flags.map(f => `<div class="panel" id="flag-${esc(f.clause)}"><div class="rvh"><span class="pill ${f.status === "open" ? "p-bad" : "p-ok"}">${f.status === "open" ? "waiting for its owner" : "resolved"}</span><span class="note">${esc(f.at)}</span></div>
    <p class="ask"><a href="#read/${f.clause}">${esc(f.label)}</a> relies on <a href="#read/${f.provision}">${esc(labelOf(f.provision))}</a>, which changed.</p>
    <p style="font-size:14.5px;margin:0 0 6px">${esc(f.clause_text)}</p><p class="note">Owner: ${esc(D.personas[f.owner].name)}. The obligation it rests on shows "recheck" on the map until the owner confirms the clause or updates it.</p></div>`).join("");
  const inb = V.inbound.map(e => `<div class="jr"><code>${esc(e.action)}</code> <span class="pill ${e.action === "refused" ? "p-bad" : e.action === "document.duplicate" ? "p-no" : "p-ok"}">${e.action === "refused" ? "refused" : e.action === "document.duplicate" ? "redelivered: same job #" + e.detail.job : e.detail && e.detail.job ? "queued as job #" + e.detail.job : "accepted"}</span><div class="note">${esc(e.at)} · ${esc(e.target)}${e.detail && e.detail.why ? " · " + esc(e.detail.why) : ""}</div></div>`).join("");
  return `<h1>Changes</h1><p class="lede">Two things change under an answer: the law and your own documents. A nightly job compares EUR-Lex with the index, and a signed webhook from SharePoint, Drive or Confluence re-ingests a document the moment it changes. Either way, everything that relied on the old wording comes back to a person.</p>
  <div class="grid"><div><h2 style="margin-top:0">Company clauses flagged by a change in the law</h2>${fl}
  <h2>Document webhook</h2><div class="panel">${inb}<p class="note" style="margin-top:8px">Signed with HMAC-SHA256 over the timestamp and body, accepted inside a five-minute window, each event id handled once. A redelivered event returns the first job.</p></div></div>
  <div><h2 style="margin-top:0">Corrigendum on EUR-Lex, 2 December</h2>${OPS.changes(D, esc)}</div></div>`;
}
function docs() {
  return `<h1>Documents</h1><p class="lede">Your policies, contracts and procedures sit in collections next to the law. Each collection lists the teams that may read it; retrieval and the API enforce it, and every refused read is in the audit log.</p>
  ${Object.entries(D.collections).map(([k, c]) => `<h2>${esc(c.title)} <span class="note">· ${esc(c.source)} · ${c.teams.includes("*") ? "every team" : esc(c.teams.join(", "))}</span></h2>
  ${k === "eu-law" ? `<p class="note">${D.stats.chunks} provisions from the official texts of the GDPR and the EU AI Act. <a href="#chunking">How they are chunked</a>.</p>` :
    `<div class="docs">${D.docs.filter(d => d.collection === k).map(d => readable(k) ? `<div class="sheet doc"><h4>${esc(d.title)}</h4><div class="meta">Version ${d.version} · effective ${esc(d.effective)} · owner ${esc(D.personas[d.owner].name)} · ${esc(d.source)}</div>${docBody(d)}</div>`
      : `<div class="sheet doc lockd"><h4>🔒 ${esc(d.title)}</h4><div class="meta">${esc(P().team)} can't read ${esc(c.title.toLowerCase())}. Titles are listed; clauses are not.</div></div>`).join("")}</div>`}`).join("")}`;
}
function evalv() {
  const pick = (m, s) => D.reports.find(r => r.mode === m && r.split === s);
  const h = pick("hybrid", "questions"), ho = pick("hybrid", "held_out"); const pct = x => Math.round(x * 100) + "%";
  const rows = ["bm25", "dense", "hybrid"].map(m => { const a = pick(m, "questions").summary, b = pick(m, "held_out").summary;
    return `<tr><td>${m === "bm25" ? "BM25 only" : m === "dense" ? "Dense only (bge-small)" : "<b>Hybrid (used)</b>"}</td><td class="n">${pct(a["hit@1"])}</td><td class="n">${pct(a["hit@5"])}</td><td class="n">${a.mrr}</td><td class="n">${pct(b["hit@1"])}</td><td class="n">${pct(b["hit@5"])}</td><td class="n">${b.mrr}</td></tr>`; }).join("");
  const qrows = [...h.rows, ...ho.rows].map(r => `<tr><td>${r.id}</td><td>${esc(r.question)}</td><td>${r.expected.map(esc).join(", ")}</td><td>${r.retrieved.slice(0, 3).map(esc).join(", ")}</td><td>${r["hit@5"] ? '<span class="pill p-ok">rank ' + r.rank + '</span>' : '<span class="pill p-bad">miss</span>'}</td></tr>`).join("");
  const W = D.wseval, ws = W.rows.map(r => `<tr><td>${r.id}</td><td>${esc(r.team)}</td><td>${esc(r.question)}</td><td>${r.expect ? "finds " + esc(labelOf(r.expect)) : "never sees " + esc((D.docs.find(d => d.clauses.some(c => c.id.startsWith(r.forbid))) || { title: r.forbid }).title)}</td><td>${r.ok ? '<span class="pill p-ok">held</span>' : '<span class="pill p-bad">failed</span>'}</td></tr>`).join("");
  return `<h1>Accuracy</h1><p class="lede">Two evals run in CI. The law eval scores retrieval at article level, with a held-out set written after tuning. The workspace eval checks that each team finds its own clauses and never sees a clause from a collection it can't read: one leak fails the build.</p>
  <div class="kpis"><div class="kpi"><b>${pct(h.summary["hit@5"])}</b><span>law: expected article in top 5, tuning set</span></div><div class="kpi"><b>${pct(ho.summary["hit@5"])}</b><span>law: held-out set</span></div>
  <div class="kpi"><b>${pct(W.summary["clause_hit@3"])}</b><span>workspace: right clause in top 3</span></div><div class="kpi"><b>${W.summary.leaks}</b><span>workspace: clauses leaked across teams</span></div></div>
  <div class="panel"><h3>Workspace eval</h3><table><thead><tr><th>ID</th><th>Team</th><th>Question</th><th>Must</th><th>Result</th></tr></thead><tbody>${ws}</tbody></table>
  <p class="note">Obligation statuses matched the reviewer's reading: ${esc(W.summary.obligations_matched)}.</p></div>
  <div class="panel"><h3>Law retrieval by mode</h3><table><thead><tr><th>Retrieval</th><th class="n">Tuning hit@1</th><th class="n">Tuning hit@5</th><th class="n">Tuning MRR</th><th class="n">Held-out hit@1</th><th class="n">Held-out hit@5</th><th class="n">Held-out MRR</th></tr></thead><tbody>${rows}</tbody></table></div>
  <div class="panel"><h3>Every law question</h3><table><thead><tr><th>ID</th><th>Question</th><th>Expected</th><th>Top 3 retrieved</th><th>Result</th></tr></thead><tbody>${qrows}</tbody></table></div>`;
}
function chunking() {
  const s = D.stats; const ex = D.examples.map(e => `<div class="cite"><div class="lbl"><a href="#read/${esc(e.id)}">${esc(e.label)}</a><code>${esc(e.id)}</code></div>
    <div class="t">${esc(e.chapter)}${e.title ? " · " + esc(e.title) : ""}</div><blockquote>${esc(e.text)}${e.text.length >= 700 ? "…" : ""}</blockquote></div>`).join("");
  const d = D.docs.find(x => x.id === "ai-use");
  return `<h1>Chunking by structure</h1><p class="lede">The official EUR-Lex HTML marks every article, paragraph, recital and annex; company documents mark sections and numbered clauses. Chunks follow those marks, never a token window, so every chunk is something you can cite.</p>
  <div class="kpis"><div class="kpi"><b>${s.chunks}</b><span>provisions in the law index</span></div><div class="kpi"><b>${s.kinds.article}</b><span>article paragraphs and points</span></div><div class="kpi"><b>${s.clauses}</b><span>company clauses</span></div><div class="kpi"><b>${s.documents}</b><span>company documents</span></div></div>
  <div class="grid"><div><h2 style="margin-top:0">The law</h2><div class="chain"><span>One chunk per numbered paragraph</span><i>·</i><span>Long paragraphs split at their points, lead-in kept</span><i>·</i><span>Definitions split per term</span><i>·</i><span>Annexes split at their points</span></div>${ex}</div>
  <div><h2 style="margin-top:0">Your documents</h2><div class="chain"><span>Front matter: collection, owner, version</span><i>·</i><span>One chunk per clause "3.1", section heading kept</span><i>·</i><span>"Article 26(2) of the AI Act" resolved to the provision</span></div>
  <div class="sheet doc"><h4>${esc(d.title)}</h4><div class="meta">Version ${d.version}</div>${docBody(d)}</div></div></div>`;
}
function api() {
  return `<h1>API</h1><p class="lede"><code>docker compose up --build</code> starts Qdrant and the FastAPI service. Every <code>/api</code> route takes an API key; keys are stored hashed, revocable and rate limited per key.</p>
  <div class="panel"><h3>Ask as a team member</h3><pre>curl -s localhost:8000/api/questions \\
  -H 'Authorization: Bearer clk_…' -H 'content-type: application/json' \\
  -d '{"question": "${esc(D.asks[4].question)}"}'</pre><p class="note">The answer only uses collections the key's team may read. The response also lists approved answers to similar questions ("asked before").</p></div>
  <div class="panel"><h3>Endpoints</h3><table><tbody>${[["POST /ask", "One grounded answer from the law, statelessly"], ["POST /api/questions", "Answer through the service: team scope, library, review rules, audit"],
    ["GET /api/answers?status=&asker=&q=&offset=&limit=", "The question log, paged and filtered; employees see their own"], ["GET /api/answers/{key}/evidence", "Quotes, text hashes re-checked today, the audit trail"],
    ["GET /api/export/answers.csv", "The question log as CSV (compliance lead, auditor)"], ["GET /api/collections, /api/clauses/{id}", "What your team can read, and one clause in context (403 otherwise)"],
    ["POST /api/documents", "Ingest a policy or contract (Markdown with front matter) as a job"], ["POST /api/webhooks/documents", "Signed change notice from SharePoint, Drive or Confluence"],
    ["GET /api/obligations", "The obligation map, its summary and history"], ["GET /api/flags, POST /api/flags/{id}/resolve", "Clauses flagged by a change in the law"],
    ["POST /api/review/{key}/approve|reject", "Compliance lead only, never your own question"], ["POST /api/texts/check", "Compare EUR-Lex with the index"],
    ["GET|POST /api/keys, DELETE /api/keys/{id}", "Issue and revoke API keys (admin)"], ["GET /api/settings, PUT /api/settings/{key}", "Settings with types and ranges"],
    ["GET /api/jobs, /api/errors, /api/audit, /api/logs, /health", "Admin and audit"]].map(([a, b]) => `<tr><td><code>${esc(a)}</code></td><td>${esc(b)}</td></tr>`).join("")}</tbody></table></div>`;
}
function admin() { return OPS.admin(D, esc) + OPS.admin2(D, esc); }

/* ---------------------------------------------------------------- frame */
function frame() {
  const route = (decodeURIComponent(location.hash.slice(1)) || "ask").split("/")[0];
  const on = route === "read" ? "ask" : route;
  document.getElementById("toc").innerHTML = `<div class="brand">Cl<em>a</em>use</div><div class="brand-sub">Compliance answers from the law and your own documents · Fernhill Logistics workspace</div>
    <div class="label">Reading as</div><div class="persona" id="persona">${["mira", "jonas", "ana"].map(p => `<button data-persona="${p}" class="${p === S.persona ? "on" : ""}" aria-pressed="${p === S.persona}">${esc(D.personas[p].name)}<small>${esc(D.personas[p].team)}</small></button>`).join("")}</div>
    <div class="label hide-narrow">Contents</div><ol>${TOC.map(([k, t], n) => `<li><a href="#${k}" class="${k === on ? "on" : ""}"><b>§${n + 1}</b>${esc(t)}</a></li>`).join("")}</ol>
    <div class="label hide-narrow">${esc(P().team)} can read</div><div class="shelf">${Object.entries(D.collections).map(([k, c]) => `<div><span>${esc(c.title)}</span><span class="${readable(k) ? "open" : "lock"}">${readable(k) ? "open" : "locked"}</span></div>`).join("")}</div>
    <a href="#" class="tourlink hide-narrow" id="tour-again">Guided tour</a>`;
}
function render() {
  const h = decodeURIComponent(location.hash.slice(1)) || "ask"; const [v, a, b] = h.split("/");
  const views = { ask: () => ask(a, b), read: () => read(a), map, review: () => OPS.review(D, esc, regPill), changes, docs, eval: evalv, chunking, admin, api };
  frame();
  document.getElementById("page").innerHTML = `<div class="runhead"><span>${esc((TOC.find(t => t[0] === v) || ["", v === "read" ? "Reader" : "Ask"])[1])}</span><span>Demo on synthetic data · ${esc(P().name)}, ${esc(P().role)}, ${esc(P().team)}</span></div>` + (views[v] || views.ask)();
  if (!h.startsWith("ask/" + (a || "")) || !b) window.scrollTo(0, 0);
  COACH.sync();
}
document.addEventListener("click", e => {
  const p = e.target.closest("[data-persona]");
  if (p) { e.preventDefault(); S.persona = p.dataset.persona; localStorage.setItem("clause.persona", S.persona); render(); COACH.event("persona"); }
  if (e.target.id === "tour-again") { e.preventDefault(); COACH.start(); }
});
document.addEventListener("keydown", e => {
  const t = e.target;
  if ((t && t.closest && t.closest("input,textarea,select")) || e.metaKey || e.ctrlKey || e.altKey) return;
  const h = (location.hash.slice(1) || "ask").split("/");
  if (/^[1-9]$/.test(e.key)) location.hash = TOC[+e.key - 1][0];
  else if ((e.key === "j" || e.key === "k") && h[0] === "ask") { const i = parseInt(h[1] || "1", 10) || 1; location.hash = "ask/" + Math.min(D.asks.length, Math.max(1, i + (e.key === "j" ? 1 : -1))); }
  else if (e.key === "?") COACH.start();
  else if (e.key === "Escape") COACH.stop();
});

/* ---------------------------------------------------------------- guided first run */
const COACH = (function () {
  const KEY = "clause.tour.v1";
  const steps = [
    { go: "ask/5", lit: "#answer", t: "Ask, and see where it comes from", b: "Mira from Legal asked how fast the analytics vendor must report a breach. The answer cites the vendor contract, the GDPR and the company's own retention policy." },
    { go: "ask/5/1", lit: "#reader", t: "Read the source in context", b: "Every source opens here with the quoted words highlighted and the clauses around it. Code checked each quote against this text before the answer was shown." },
    { go: "ask/5", lit: "#persona", t: "Switch who is reading", b: "Pick Ana from Sales. Sales can't read vendor contracts, so her answer is built without the contract, and the contract clause won't open for her.", wait: "persona" },
    { go: "map", lit: "#ob-breach-authority", t: "The obligation map", b: "Code reads the deadline each clause states and compares it with the law: the retention policy gives 5 working days where the GDPR allows 72 hours." },
    { go: "changes", lit: ".grid", t: "When the law or a document changes", b: "A corrigendum to AI Act Article 26(2) flagged the policy clause relying on it. A signed SharePoint webhook re-ingested the updated AI Use Policy, and AI literacy moved to met." },
  ];
  let i = -1;
  const box = () => document.getElementById("coach");
  function show() {
    const s = steps[i]; if (!s) return stop(true);
    if (location.hash.slice(1) !== s.go && !(s.wait && i > 0 && location.hash.slice(1).startsWith("ask/5"))) location.hash = s.go;
    box().innerHTML = `<div class="coach" role="dialog" aria-label="Guided tour"><div class="step">Step ${i + 1} of ${steps.length}</div><b>${esc(s.t)}</b>${esc(s.b)}
      <div class="row"><button class="ghost" id="coach-skip">Skip the tour</button><button id="coach-next">${i + 1 === steps.length ? "Done" : s.wait ? "Next (or switch)" : "Next"}</button></div></div>`;
    document.getElementById("coach-next").onclick = () => { i++; show(); };
    document.getElementById("coach-skip").onclick = () => stop(true);
    sync();
  }
  function sync() {
    document.querySelectorAll(".lit").forEach(x => x.classList.remove("lit"));
    if (i >= 0 && steps[i]) { const el = document.querySelector(steps[i].lit); if (el) el.classList.add("lit"); }
  }
  function start() { i = 0; show(); }
  function stop(done) { i = -1; if (box()) box().innerHTML = ""; sync(); if (done) localStorage.setItem(KEY, "done"); }
  function event(name) { if (i >= 0 && steps[i] && steps[i].wait === name) { setTimeout(() => { i++; show(); }, 400); } }
  function maybeStart() { if (!localStorage.getItem(KEY) && !location.hash) start(); }
  return { start, stop, sync, event, maybeStart };
})();
window.addEventListener("hashchange", render);
render();
COACH.maybeStart();
