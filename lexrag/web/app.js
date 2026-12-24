/* The page: an open book. The left leaf lists or asks, the right leaf shows what it leads to. Every view
   has a hash, and older links (#ask/2, #read/…, #map, #review, #changes, #docs, #eval, #chunking, #api) keep working. */
const D = JSON.parse(document.getElementById("data").textContent);
D.law.forEach(c => { c.url = D.eurlex[c.regulation] + "#" + c.anchor; });
const ST = makeStore(D, RULES), FIND = SEARCH.engine(D.rules.words, D.law);
const KEY = "clause.v2", $ = id => document.getElementById(id);
const esc = s => String(s === null || s === undefined ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const now = () => Date.now() / 1000;
const store = { get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode: the demo still works, it just isn't kept */ } } };
let S, undo = null, filter = "";
const who = { id: ["mira", "jonas", "ana"].includes(store.get("clause.persona")) ? store.get("clause.persona") : "mira" };
try { S = JSON.parse(store.get(KEY)); } catch (e) { S = null; }
if (!S || S.v !== D.build) S = ST.fresh(now());
const save = () => store.set(KEY, JSON.stringify(S));

/* ------------------------------------------------------------ small parts */
const P = () => D.personas[who.id], name = u => (D.personas[u] || { name: u === "system" ? "System" : u }).name;
const show = l => String(l).replace(/ §/g, " ");
const lab = id => show(ST.label(S, id));
const link = (id, t) => `<a href="#read/${esc(id)}">${esc(t || lab(id))}</a>`;
const day = t => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
const stamp = t => `${day(t)}, ${new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
const body = t => t.replace(/^\d+\.\d+\s+/, "");
const span = h => { const m = Math.max(0, Math.round(Math.abs(h) * 60)); return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`; };
const WORD = { met: "Met", conflict: "Conflict", missing: "Missing", recheck: "Recheck" };
const stat = s => `<span class="st s-${esc(s.replace(/ /g, "-"))}">${esc(WORD[s] || s.charAt(0).toUpperCase() + s.slice(1))}</span>`;
const btn = (act, label, cls, off, data) => `<button type="button" class="${cls || ""}" data-do="${act}"${off ? " disabled" : ""}${Object.entries(data || {}).map(([k, v]) => ` data-${k}="${esc(v)}"`).join("")}>${esc(label)}</button>`;
const empty = (t, more) => `<div class="empty"><p>${esc(t)}</p>${more || ""}</div>`;
const asMira = () => btn("persona", "Read as Mira Costa", "quiet", false, { to: "mira" });
function marked(text, quote) {
  const t = ST.norm(text), q = ST.norm(quote || ""), i = q ? t.toLowerCase().indexOf(q.toLowerCase()) : -1;
  return i < 0 ? esc(t) : `${esc(t.slice(0, i))}<mark>${esc(t.slice(i, i + q.length))}</mark>${esc(t.slice(i + q.length))}`;
}
function tracked(a, b, trim) {
  return RULES.marks(a, b).map(([op, t], i, all) => {
    if (op !== "same") return `<${op}>${esc(t)}</${op}>`;
    const w = t.split(" ");
    if (!trim || w.length <= 28) return esc(t);
    return (i ? esc(w.slice(0, 12).join(" ")) + " " : "") + "… " + (i < all.length - 1 ? esc(w.slice(-12).join(" ")) : "");
  }).join("");
}
const row = (href, on, main, side, sub) => `<a class="row${on ? " on" : ""}" href="${href}"${on ? ' aria-current="true"' : ""}><span class="rm">${main}${sub ? `<small>${sub}</small>` : ""}</span>${side ? `<span class="rs">${side}</span>` : ""}</a>`;
const tabs = (label, xs) => `<nav class="tabs" aria-label="${label}">${xs.map(([h, t, on]) => `<a href="${h}"${on ? ' aria-current="page"' : ""}>${esc(t)}</a>`).join("")}</nav>`;
const field = (id, label, control, hint) => `<div class="field"><label for="${id}">${esc(label)}</label>${control}${hint ? `<small>${hint}</small>` : ""}</div>`;

/* ------------------------------------------------------------ the text of a provision or a clause */
function reader(id, quote) {
  const L = ST.law[id];
  if (L) {
    const same = D.law.filter(c => c.regulation === L.regulation && c.kind === L.kind && c.number === L.number), was = D.law_was[id];
    const by = S.docs.flatMap(d => ST.reads(who.id, d.collection) ? d.clauses.filter(c => c.refs.includes(id)) : []);
    const gone = quote && !ST.norm(L.text).toLowerCase().includes(ST.norm(quote).toLowerCase());
    const several = same.length > 1;
    return `<header class="head"><div><h1>${esc(several ? L.label.replace(/(\(\w+\)|point \S+)+$/, "").trim() : L.label)}</h1><p>${esc([L.title, L.chapter].filter(Boolean).join(", "))}</p></div><a class="out" href="${esc(L.url)}" target="_blank" rel="noopener">EUR-Lex</a></header>
      ${gone ? `<p class="alert">The quoted words are no longer in this text.</p>` : ""}
      ${was ? `<section class="block"><h2>Corrected on 2 December (sample)</h2><p class="legal">${tracked(was, L.text, true)}</p></section>` : ""}
      ${by.length ? `<p class="refs">Used by ${by.map(c => link(c.id)).join(", ")}</p>` : ""}
      <div class="legal">${same.map(c => `<p${c.id === id && several ? ' class="here"' : ""} id="p-${esc(c.id)}">${c.id === id ? marked(c.text, quote) : esc(c.text)}</p>`).join("")}</div>`;
  }
  const c = ST.clause(S, id);
  if (!c) return empty("This text isn't in the index.", `<p><a href="#docs">Open the contents</a></p>`);
  if (!ST.reads(who.id, c.doc.collection)) return closed(c.doc.collection);
  return docPage(c.doc, id, quote);
}
const closed = col => empty(`${P().team} can't read ${D.collections[col].title.toLowerCase()}.`, `<p class="quiet">${esc(D.collections[col].teams.join(" and "))} can.</p>${asMira()}`);
function docPage(d, id, quote) {
  let sec = "";
  const gone = quote && !ST.holds(S, { id, supporting_text: quote });
  return `<header class="head"><div><h1>${esc(d.title)}</h1><p>Version ${d.version}, owner ${esc(name(d.owner))}, from ${esc(d.source)}</p></div></header>${gone ? `<p class="alert">The quoted words are no longer in this text.</p>` : ""}
    <div class="legal doc">${d.clauses.map(c => { const h = c.number !== sec ? `<h2>${esc(c.number)}. ${esc(c.section)}</h2>` : ""; sec = c.number;
      return `${h}<div class="cl${c.id === id ? " here" : ""}" id="p-${esc(c.id)}"><a href="#read/${esc(c.id)}">${esc(c.number)}.${esc(c.paragraph)}</a><p>${c.id === id ? marked(body(c.text), quote && body(quote)) : esc(body(c.text))}${c.refs.length ? `<small>${c.refs.map(r => link(r)).join(", ")}</small>` : ""}</p></div>`; }).join("")}</div>`;
}

/* ------------------------------------------------------------ questions */
const openAnswers = () => D.svc.answers.filter(a => ["in review", "stale"].includes(S.answers[a.key].status));
const qTabs = on => tabs("Questions", [["#ask", "Ask", on === "ask"], ["#review", ST.can(who.id, "review.read") ? `Review ${openAnswers().length}` : "My questions", on === "review"]]);
const cols = () => Object.keys(D.collections).filter(c => ST.reads(who.id, c));
function free(q) {
  const flat = S.docs.flatMap(d => d.clauses.map(c => ({ id: c.id, label: c.label, title: c.section, text: c.text, collection: d.collection })));
  return FIND.searchDocs(q, flat, cols()).map(c => c.id).concat(FIND.searchLaw(q, 5).map(c => c.id));
}
const approved = () => D.svc.library.filter(l => { const a = D.svc.answers.find(x => x.question === l.question && S.answers[x.key].status === "approved"); return a && a.citations.every(c => ST.reads(who.id, ST.collection(S, c.id))); });
function ask(n, k, deep) {
  const custom = n === "q", q = custom ? k : null;
  const i = custom ? -1 : Math.min(Math.max(parseInt(n || "5", 10) || 1, 1), D.asks.length);
  const ci = Math.max(parseInt(custom ? deep : k, 10) || 1, 1);
  let right = "", open = "";
  if (custom) {
    const ids = free(q), like = FIND.similar(q, approved(), 0.35)[0], id = ids[Math.min(ci, ids.length) - 1];
    open = ids.length ? `${like ? `<p>Asked before: <a href="#ask/${D.asks.findIndex(a => a.question === like.a.question) + 1}">${esc(like.a.question)}</a></p>` : ""}<h3>Closest passages</h3><ol class="cites">${ids.map((x, j) => `<li><a class="cite${x === id ? " on" : ""}" href="#ask/q/${encodeURIComponent(q)}/${j + 1}"><b>${esc(lab(x))}</b><span>${esc(body(ST.text(S, x)).slice(0, 130))}…</span></a></li>`).join("")}</ol><p class="quiet">No model runs in this demo, so only the listed questions have a sample answer.</p>` : empty("Nothing in the law or your documents matches these words.");
    right = id ? reader(id) : empty("No source to show.");
  } else {
    const a = D.asks[i - 1].by[who.id], c = a.citations[Math.min(ci, a.citations.length) - 1], broken = a.citations.filter(x => !ST.holds(S, x));
    open = `${broken.length ? `<p class="alert">${esc(lab(broken[0].id))} has changed since this answer. Check it before you rely on it.</p>` : ""}
      <div class="answer">${esc(show(a.answer))}</div>
      ${a.citations.length ? `<ol class="cites">${a.citations.map((x, j) => `<li><a class="cite${x === c ? " on" : ""}" href="#ask/${i}/${j + 1}"${x === c ? ' aria-current="true"' : ""}><b>${esc(lab(x.id))}</b><span>${esc(x.supporting_text)}</span></a></li>`).join("")}</ol>` : ""}
      <p class="quiet">${a.covered ? "Sample answer. Not legal advice." : "Not covered by the texts, so there is no answer."}</p>`;
    right = c ? reader(c.id, c.supporting_text) : empty("No source to show.");
  }
  const item = (href, text, on) => `<li class="${on ? "on" : ""}">${on ? `<h2>${esc(text)}</h2>${open}` : `<a href="${href}">${esc(text)}</a>`}</li>`;
  const mine = S.asked.filter(x => x.by === who.id);
  return { deep: custom ? !!deep : !!k, focus: true, left: `${qTabs("ask")}<form class="askbox" data-form="ask"><label for="q">Ask about the law or your documents</label><div><input id="q" name="q" maxlength="500" autocomplete="off" placeholder="How long can we keep payroll records?"><button class="primary">Ask</button></div></form>
    <ul class="qs">${custom && !mine.some(x => x.q === q) ? item("", q, true) : ""}${mine.map(x => item("#ask/q/" + encodeURIComponent(x.q), x.q, x.q === q)).join("")}${D.asks.map((x, j) => item(`#ask/${j + 1}`, x.question, j + 1 === i)).join("")}</ul>`, right };
}
function review(key) {
  const all = D.svc.answers.filter(a => ST.can(who.id, "review.read") || a.user === who.id), rank = a => ["stale", "in review"].indexOf(S.answers[a.key].status) < 0 ? 1 : 0;
  all.sort((a, b) => rank(a) - rank(b));
  const a = all.find(x => x.key === key) || all[0];
  const left = qTabs("review") + (all.length ? all.map(x => row(`#review/${esc(x.key)}`, x === a, esc(x.question), stat(S.answers[x.key].status), `${esc(name(x.user))}, ${esc(x.at)}`)).join("") : empty("You haven't asked anything yet.", `<p><a href="#ask">Ask a question</a></p>`));
  if (!a) return { left, right: empty("Your questions show up here.") };
  const s = S.answers[a.key], waits = ["in review", "stale"].includes(s.status), block = ST.decideBlock(S, who.id, a);
  return { deep: !!key, left, right: `<header class="head"><div><h1>${esc(a.question)}</h1><p>${esc(name(a.user))}, ${esc(a.at)}</p></div>${stat(s.status)}</header>
    ${s.reasons.length ? `<ul class="plain">${s.reasons.map(r => `<li>${esc(show(r))}</li>`).join("")}</ul>` : ""}
    ${s.by ? `<p>${esc(name(s.by))}: ${esc(s.note || "no note")}</p>` : ""}
    ${waits && ST.can(who.id, "review.read") ? `<div class="block">${block && block.hard ? `<p class="quiet">${esc(block.why)}</p>` : `${field("note", "Note", `<input id="note" maxlength="300">`)}<div class="acts">${btn("approve", "Approve", "primary", !!block, { key: a.key })}${btn("reject", "Reject", "", false, { key: a.key })}</div>${block ? `<p class="quiet">${esc(block.why)}</p>` : ""}`}</div>` : ""}
    <section class="block"><h2>Answer</h2><p class="answer">${esc(show(a.answer))}</p></section>
    ${a.citations.map(c => { const col = ST.collection(S, c.id); if (!ST.reads(who.id, col)) return `<section class="block"><p class="quiet">A source your team can't read.</p></section>`;
      const ok = ST.holds(S, c); return `<section class="block"><h2>${link(c.id)}${ok ? "" : ` <span class="st s-conflict">Quote no longer in the text</span>`}</h2><p class="legal">${ok ? `<mark>${esc(c.supporting_text)}</mark>` : D.law_was[c.id] ? tracked(D.law_was[c.id], ST.text(S, c.id), true) : `<del>${esc(c.supporting_text)}</del>`}</p></section>`; }).join("")}` };
}

/* ------------------------------------------------------------ obligations */
const ORDER = ["conflict", "recheck", "missing", "met"];
let editing = null;
function mapView(id) {
  if (!ST.can(who.id, "obligations.read")) return { left: `<h1>Obligations</h1>${empty("Compliance, admins and auditors work with this map.", asMira())}`, right: empty("Nothing to show for your role.") };
  const rows = ST.map(S).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)), r = rows.find(x => x.id === id) || rows[0];
  const left = `<h1>Obligations</h1>${ORDER.map(s => { const xs = rows.filter(x => x.status === s); return xs.length ? `<h2 class="group">${WORD[s]} <span>${xs.length}</span></h2>${xs.map(x => row(`#map/${x.id}`, x === r, esc(x.title), "", esc(ST.label(S, x.provision)))).join("")}` : ""; }).join("")}`;
  const e = ST.redline(S, r), done = S.redlines[r.id] && S.redlines[r.id].status === "accepted" ? S.redlines[r.id] : null;
  const doc = e && S.docs.find(d => d.id === e.document), own = doc && doc.owner === who.id;
  const titles = Object.fromEntries(rows.map(x => [x.id, x.title]));
  const moves = S.moves.filter(m => m.id === r.id).map(m => [stamp(m.at), m.from, m.to]).concat(D.svc.history.filter(h => h.id === r.id).map(h => [h.at, h.from, h.to]).reverse());
  let work = "";
  if (e) work = `<section class="block"><h2>${e.kind === "insert" ? "Add to" : "Change"} ${e.kind === "insert" ? `${link(doc.clauses[0].id, doc.title)}, ${esc(e.heading.toLowerCase())}` : link(e.clause)}</h2>
      ${editing === r.id ? `<form data-form="redline" data-id="${r.id}">${field("wording", "Wording", `<textarea id="wording" rows="5" maxlength="2000">${esc(body(e.after))}</textarea>`)}<div class="acts"><button class="primary">Save wording</button>${btn("edit", "Cancel", "", false, { id: "" })}</div></form>`
      : `<p class="legal">${tracked(e.before, e.after)}</p><p class="quiet">${esc(cap(e.why.join("; ")))}.</p>
      <table class="effect"><caption>If accepted</caption><tbody>${e.effect.moves.length ? e.effect.moves.map(m => `<tr><td>${esc(titles[m.id])}</td><td>${stat(m.from)} to ${stat(m.to)}</td></tr>`).join("") : `<tr><td>No obligation changes.</td></tr>`}</tbody></table>
      <div class="acts">${btn("accept", "Accept change", "primary", !own || e.effect.worse.length > 0, { id: r.id })}${btn("edit", "Edit wording", "", !own, { id: r.id })}${r.status === "recheck" ? btn("keep", "Clause is still right", "", false, { p: r.provision }) : ""}${btn("word", "Download for Word", "", false, { id: r.id })}</div>
      ${own ? e.effect.worse.length ? `<p class="alert">This wording breaks ${esc(e.effect.worse.map(w => titles[w].toLowerCase()).join(", "))}.</p>` : "" : `<p class="quiet">${esc(name(doc.owner))} owns this document and decides.</p>`}`}</section>`;
  else if (done) work = `<section class="block"><h2>Changed ${link(done.edit.clause)}</h2><p class="legal">${tracked(done.edit.before, done.edit.after)}</p><p class="quiet">${esc(name(done.by))}, ${stamp(done.at)}</p><div class="acts">${btn("undoredline", "Undo change", "", !ST.undoable(S, r.id), { id: r.id })}</div></section>`;
  const hit = c => { let t = esc(body(c.text)); c.stated.forEach(p => { t = t.replace(esc(p), `<mark>${esc(p)}</mark>`); }); return t; };
  return { deep: !!id, left, right: `<header class="head"><div><h1>${esc(r.title)}</h1><p>${link(r.provision)}${r.limit ? `, ${esc(r.limit)}` : ""}</p></div>${stat(r.status)}</header>
    ${r.why && r.status !== "missing" ? `<p>${esc(cap(show(r.why)))}.</p>` : ""}
    ${work}<section class="block"><h2>The law${D.law_was[r.provision] ? ", with a sample correction" : ""}</h2><p class="legal">${esc(clip(ST.text(S, r.provision), 700))}</p></section>
    ${r.clauses.length && !done ? `<section class="block"><h2>Your clauses</h2>${r.clauses.map(c => ST.reads(who.id, ST.collection(S, c.id)) ? `<p class="legal">${link(c.id)}<br>${hit(c)}</p>` : `<p class="quiet">${esc(show(c.label))}, which your team can't read.</p>`).join("")}</section>` : ""}
    ${moves.length ? `<section class="block"><h2>History</h2><table><tbody>${moves.map(m => `<tr><td>${esc(m[0])}</td><td>${stat(m[1])} to ${stat(m[2])}</td></tr>`).join("")}</tbody></table></section>` : ""}` };
}
const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
const clip = (t, n) => t.length > n ? t.slice(0, t.lastIndexOf(" ", n)) + " …" : t;

/* ------------------------------------------------------------ AI systems */
const CLASS = D.rules.classes;
const answerText = (q, v) => (Array.isArray(v) ? v : [v]).map(x => x === "unsure" ? "Not sure" : (ST.Q[q].options.find(o => o[0] === x) || ["", x])[1]).join(", ");
function systems(id) {
  const mine = S.assessments.filter(a => ST.sees(who.id, a.owner)), a = mine.find(x => x.id === id);
  if (a) return { left: questionnaire(a), right: verdict(a), both: true };
  const first = mine[0];
  return { left: `<div class="lead"><h1>AI systems</h1>${btn("newsystem", "Add a system", "primary")}</div>${id ? `<p class="alert">That system isn't here, or your role can't open it.</p>` : ""}${mine.length ? mine.map(x => row(`#systems/${x.id}`, false, esc(x.name), stat(x.status), `${esc(CLASS[ST.result(S, x).class])}, ${esc(name(x.owner))}`)).join("") : empty("You have no AI systems yet.")}`,
    right: first ? verdict(first, true) : empty("Add a system to classify it under the AI Act.") };
}
function questionnaire(a) {
  const r = ST.result(S, a), edit = ST.mayEdit(who.id, a.owner), off = edit ? "" : " disabled", rests = new Set(r.rests_on.map(x => x.id)); let part = "";
  const clauses = S.docs.filter(d => ST.reads(who.id, d.collection)).flatMap(d => d.clauses);
  const qs = r.visible.map(id => {
    const q = ST.Q[id], v = a.facts[id], ev = a.evidence[id], h = q.part !== part ? `<h2 class="group">${esc(q.part)}</h2>` : ""; part = q.part;
    const has = x => Array.isArray(v) ? v.includes(x) : v === x, long = q.options.length > 4;
    const opts = q.options.concat([["unsure", "Not sure"]]).map(([x, t]) => `<label class="opt"><input type="${q.many ? "checkbox" : "radio"}" name="f-${id}" id="f-${id}-${x}" data-answer="${id}" value="${x}"${has(x) ? " checked" : ""}${off}><span>${esc(t)}</span></label>`).join("");
    const held = ev && ev.clause && !ST.reads(who.id, ST.collection(S, ev.clause));
    const evid = v === undefined || (!ev && !edit) ? "" : `<details class="evid"${ev || (rests.has(id) && !ev) ? " open" : ""}><summary>Evidence${rests.has(id) && !ev ? ", needed to sign" : ""}</summary><div class="two">${field(`e-${id}-c`, "Clause", `<select id="e-${id}-c" data-evidence="${id}" data-part="clause"${off}><option value="">None</option>${held ? `<option selected value="${esc(ev.clause)}">A clause your team can't read</option>` : ""}${clauses.map(c => `<option value="${c.id}"${ev && ev.clause === c.id ? " selected" : ""}>${esc(show(c.label))} ${esc(clip(body(c.text), 60))}</option>`).join("")}</select>`)}${field(`e-${id}-n`, "Note", `<input id="e-${id}-n" data-evidence="${id}" data-part="note" maxlength="1000" value="${esc(ev ? ev.note : "")}"${off}>`)}</div></details>`;
    return `${h}<fieldset${r.open_on === id ? ' class="next"' : ""}><legend>${esc(q.q)} <a href="#read/${ref(q.ref)}" class="prov">${esc(refLabel(q.ref))}</a></legend><div class="opts${long ? " long" : ""}">${opts}</div>${evid}</fieldset>`;
  }).join("");
  return `<p class="back"><a href="#systems">All AI systems</a></p><div class="field"><label for="sname">Name</label><input id="sname" class="big" data-system="name" maxlength="120" value="${esc(a.name)}"${off}></div>${field("spurpose", "What it does", `<input id="spurpose" data-system="purpose" maxlength="1000" value="${esc(a.purpose)}"${off}>`)}<p class="narrow result">${esc(r.class === "open" ? "Not decided yet" : CLASS[r.class])}</p>${qs}`;
}
/* A question may name a whole article or annex; its first provision is the one to open. */
const ref = r => ST.law[r] ? r : (D.law.find(c => c.id.startsWith(r + "-")) || { id: r }).id;
const refLabel = r => ST.law[r] ? ST.law[r].label : r === "AIAct-annex-III" ? "AI Act Annex III" : ST.law[ref(r)] ? ST.law[ref(r)].label.replace(/\([^)]*\)$/, "") : r;
function verdict(a, summary) {
  const r = ST.result(S, a), why = ST.signBlock(S, who.id, a);
  return `<header class="head"><div>${summary ? `<p><a href="#systems/${a.id}">${esc(a.name)}</a></p>` : ""}<h1>${esc(r.class === "open" ? "Not decided yet" : CLASS[r.class])}</h1><p>Revision ${a.revision}${a.signed_by && a.status === "signed" ? `, signed by ${esc(name(a.signed_by))} on ${day(a.signed_at)}` : `, ${esc(name(a.owner))}`}</p></div>${stat(a.status)}</header>
    ${a.reopened && a.status !== "signed" ? `<div class="alert">${a.reopened.map(x => `<p>${link(x.ref, show(x.label))} ${esc(x.what)}${D.law_was[x.ref] ? " (sample correction)" : ""} after ${a.signed_by ? esc(name(a.signed_by)) + " signed" : "this was signed"}.</p>`).join("")}</div>` : ""}
    ${r.class === "open" ? `<section class="block"><h2>Could still be</h2><ul class="plain">${r.possible.map(c => `<li>${esc(CLASS[c])}</li>`).join("")}</ul></section>` : ""}
    ${summary ? `<div class="acts"><a class="button" href="#systems/${a.id}">Open assessment</a></div>` : `<div class="acts">${btn("sign", "Sign", "primary", !!why, { id: a.id })}${why ? `<span class="quiet">${esc(why)}</span>` : ""}</div>`}
    ${r.rests_on.length ? `<section class="block"><h2>Rests on</h2><table><thead><tr><th>Answer</th><th>Otherwise</th></tr></thead><tbody>${r.rests_on.map(x => `<tr><td>${esc(ST.Q[x.id].q)}<br><b>${esc(answerText(x.id, a.facts[x.id]))}</b></td><td>${x.leads.map(c => esc(CLASS[c])).join("<br>")}</td></tr>`).join("")}</tbody></table></section>` : ""}
    ${r.duties.length ? `<section class="block"><h2>Duties</h2><table><thead><tr><th>Duty</th><th>In your documents</th></tr></thead><tbody>${r.duties.map(d => `<tr><td>${esc(d.text)}<br><a href="#read/${ref(d.ref)}">${esc(refLabel(d.ref))}</a></td><td>${d.status ? ST.can(who.id, "obligations.read") ? `<a href="#map/${d.obligation}">${stat(d.status)}</a>` : stat(d.status) : `<span class="quiet">Not tracked</span>`}</td></tr>`).join("")}</tbody></table><p class="quiet">Not legal advice. Dates of application aren't tracked.</p></section>` : ""}
    ${a.history.length || (a.signed_by && a.status !== "signed") ? `<section class="block"><h2>Signed before</h2><table><tbody>${(a.signed_by && a.status !== "signed" ? [a] : []).concat(a.history.slice().reverse()).map(h => `<tr><td>Revision ${h.revision}</td><td>${esc(CLASS[h.signed_class])}</td><td>${esc(name(h.signed_by))}, ${day(h.signed_at)}</td></tr>`).join("")}</tbody></table></section>` : ""}`;
}

/* ------------------------------------------------------------ breaches */
const DID = { reported: "Reported", changed: "Updated", notify: "Authority notified", complete: "Remaining information sent", people: "People told", close: "Closed" };
const FIELD = { title: "title", aware_at: "time of awareness", processor: "processor", processor_aware_at: "processor's time", nature: "what happened", subjects: "who is affected", subjects_n: "number of people", records: "data", records_n: "number of records", contact: "contact point", consequences: "consequences", measures: "measures", risk: "risk", exempt: "exception", risk_reason: "reason", delay_reason: "reasons for the delay" };
function breaches(id) {
  const mine = S.breaches.filter(b => ST.sees(who.id, b.by)), b = mine.find(x => x.id === id);
  if (b) return { left: facts(b), right: clock(b), both: true, flip: true };
  const first = mine.find(x => x.status === "open") || mine[0], t = now();
  const side = x => { const n = ST.breach(S, x, t).steps.find(s => s.id === "notify"); return x.status === "closed" ? stat("closed") : n.state === "due" ? `<span class="num">${span((n.due - t) / 3600)} left</span>` : n.state === "overdue" ? `<span class="st s-conflict">Overdue ${span((t - n.due) / 3600)}</span>` : stat("open"); };
  return { left: `<div class="lead"><h1>Breaches</h1>${btn("newbreach", "Report a breach", "primary")}</div>${id ? `<p class="alert">That case isn't here, or your role can't open it.</p>` : ""}${mine.length ? mine.map(x => row(`#breaches/${x.id}`, false, esc(x.facts.title), side(x), `Aware ${stamp(x.facts.aware_at)}`)).join("") : empty("You haven't reported a breach.")}`, right: first ? clock(first, true) : empty("A reported breach shows its 72-hour clock here.") };
}
const local = t => { if (!t) return ""; const d = new Date(t * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
function facts(b) {
  const f = b.facts, shut = b.status === "closed" || !ST.mayEdit(who.id, b.by), off = shut ? " disabled" : "", lead = ST.can(who.id, "review.decide") && !shut;
  const line = (k, l, extra) => field("b-" + k, l, `<input id="b-${k}" data-fact="${k}" value="${esc(f[k])}" maxlength="4000"${extra || ""}${off}>`), area = (k, l) => field("b-" + k, l, `<textarea id="b-${k}" data-fact="${k}" rows="3" maxlength="4000"${off}>${esc(f[k])}</textarea>`);
  const count = (k, l) => line(k, l, ' type="number" min="0" step="1" inputmode="numeric"'), time = (k, l) => field("b-" + k, l, `<input type="datetime-local" id="b-${k}" data-fact="${k}" value="${local(f[k])}" max="${local(now())}"${k === "aware_at" && b.done.notify !== undefined ? " disabled" : off}>`);
  const radio = (k, xs, ok) => `<div class="opts long">${xs.map(([v, t]) => `<label class="opt"><input type="radio" name="b-${k}" id="b-${k}-${v || "none"}" data-fact="${k}" value="${v}"${(f[k] || "") === v ? " checked" : ""}${ok ? "" : " disabled"}><span>${esc(t)}</span></label>`).join("")}</div>`;
  const contracts = S.docs.filter(d => d.collection === "contracts"), late = now() > f.aware_at + 72 * 3600;
  return `<p class="back"><a href="#breaches">All breaches</a></p><div class="field"><label for="b-title">Title</label><input id="b-title" class="big" data-fact="title" maxlength="200" value="${esc(f.title)}"${off}></div>
    <div class="two">${time("aware_at", "We became aware")}${field("b-processor", "Processor", `<select id="b-processor" data-fact="processor"${off}><option value="">None</option>${contracts.map(d => `<option value="${d.id}"${f.processor === d.id ? " selected" : ""}>${esc(ST.reads(who.id, "contracts") ? d.title : "Vendor contract")}</option>`).join("")}</select>`)}</div>
    ${f.processor ? time("processor_aware_at", "The processor became aware") : ""}${area("nature", "What happened")}
    <div class="two">${line("subjects", "Who is affected")}${count("subjects_n", "How many people")}${line("records", "Which data")}${count("records_n", "How many records")}</div>
    ${area("consequences", "Likely consequences")}${area("measures", "Measures taken or planned")}${line("contact", "Contact point")}
    <fieldset><legend>Risk to the people affected <a class="prov" href="#read/GDPR-article-33-1">GDPR Article 33(1)</a></legend>${radio("risk", [["", "Not assessed"], ["none", "Unlikely"], ["risk", "A risk"], ["high", "A high risk"]], lead)}${lead || shut ? "" : `<small>The compliance lead assesses the risk.</small>`}</fieldset>
    ${f.risk === "none" ? area("risk_reason", "Why a risk is unlikely") : ""}
    ${f.risk === "high" ? `<fieldset><legend>An exception applies <a class="prov" href="#read/${ref("GDPR-article-34-3")}">GDPR Article 34(3)</a></legend>${radio("exempt", [["", "No"], ["a", "The data was unreadable, such as encrypted"], ["b", "Later measures removed the high risk"], ["c", "Telling each person takes disproportionate effort, so a public notice instead"]], lead)}</fieldset>` : ""}
    ${late && f.risk !== "none" && b.done.notify === undefined || f.delay_reason ? area("delay_reason", "Reasons for the delay") : ""}`;
}
let draftOf = "notification";
function clock(b, summary) {
  const t = now(), v = ST.breach(S, b, t), f = b.facts, n = v.steps.find(s => s.id === "notify"), lead = ST.can(who.id, "review.decide");
  const H = x => (x - f.aware_at) / 3600, end = Math.max(84, Math.min(H(t) + 12, 400), v.policy && f.risk !== "none" ? v.policy + 14 : 0), at = h => Math.max(0, Math.min(100, 100 * h / end)).toFixed(2);
  const big = b.status === "closed" ? "Closed" : n.state === "not needed" ? "No notification needed" : n.state === "due" ? `${span((n.due - t) / 3600)} left` : n.state === "overdue" ? `Overdue by ${span((t - n.due) / 3600)}` : `Notified ${n.state === "late" ? "late, " : ""}after ${span(H(n.at))}`;
  const marks = [["aware", 0, "Aware"], ["limit", 72, "72 h"]].concat(v.policy && v.policy > 72 && f.risk !== "none" ? [["policy", v.policy, "Your policy"]] : []);
  const doing = { notify: "Record as notified", complete: "Record as sent", people: "Record as told", record: "Close the case" };
  const next = v.steps.find(s => ["due", "overdue"].includes(s.state) && doing[s.id]), act = next && (next.id === "record" ? "close" : next.id);
  const drafts = { notification: ["For the authority", v.notification], letter: ["For the people affected", v.letter], log: ["Log", null] }, rows = drafts[draftOf][1];
  return `${summary ? "" : `<p class="back narrow"><a href="#breaches">All breaches</a></p><h2 class="narrow">${esc(f.title)}</h2>`}<header class="head"><div>${summary ? `<p><a href="#breaches/${b.id}">${esc(f.title)}</a></p>` : ""}<h1 class="num">${esc(big)}</h1><p>${n.state === "due" || n.state === "overdue" ? `Tell the authority by ${stamp(n.due)}` : `Aware ${stamp(f.aware_at)}`}</p></div>${stat(b.status)}</header>
    <div class="track" role="img" aria-label="${esc(`${span(H(t))} since you became aware; the limit is 72 hours${marks[2] ? `; your policy says ${Math.round(v.policy)}` : ""}`)}"><div class="bar"><i class="run${n.state === "overdue" || n.state === "late" ? " over" : ""}" data-w="${at(n.at ? H(n.at) : H(t))}"></i></div>${marks.map(([k, h, l]) => `<span class="mk ${k}${at(h) > 80 ? " end" : ""}" data-x="${at(h)}">${esc(l)}</span>`).join("")}</div>
    ${marks[2] ? `<p class="alert">Your policy allows ${Math.round(v.policy)} hours, which is later than the law. ${ST.can(who.id, "obligations.read") ? `<a href="#map/breach-authority">See the change</a>` : ""}</p>` : ""}
    ${summary ? `<div class="acts"><a class="button" href="#breaches/${b.id}">Open case</a></div>` : ""}
    <table class="steps"><thead><tr><th>Step</th><th>Due</th><th>State</th></tr></thead><tbody>${v.steps.filter(s => s.id !== "policy").map(s => `<tr><td>${esc(s.title)}${s.ref ? `<br><a href="#read/${ref(s.ref)}">${esc(refLabel(s.ref))}</a>` : ""}</td><td class="num">${s.due ? stamp(s.due) : s.id === "people" && s.state === "due" ? "Without undue delay" : ""}</td><td>${stat(s.state)}${s.at ? `<br><small>${stamp(s.at)}</small>` : ""}</td></tr>`).join("")}</tbody></table>
    ${summary ? "" : `${act && b.status !== "closed" ? `<div class="acts">${btn("breach", doing[next.id], "primary", !lead || !!v.blocked[act], { id: b.id, act })}<span class="quiet">${esc(lead ? v.blocked[act] : "The compliance lead does this.")}</span></div>` : ""}
    <section class="block">${`<div class="tabs" role="group" aria-label="Drafts">${Object.entries(drafts).map(([k, [l]]) => `<button type="button" data-do="draft" data-to="${k}" aria-pressed="${k === draftOf}">${l}</button>`).join("")}</div>`}
    ${rows ? `<dl class="draft">${rows.map(([l, x]) => `<div><dt>${esc(l)}</dt><dd class="${x ? "" : "gap"}">${x ? esc(x) : "Missing"}</dd></div>`).join("")}</dl><div class="acts">${btn("copy", "Copy text", "", false, { id: b.id })}</div>`
      : `<table><tbody>${b.log.slice().reverse().map(e => `<tr><td class="num">${stamp(e.at)}</td><td>${esc(DID[e.what])}${e.fields.length ? `: ${esc(e.fields.map(x => FIELD[x]).join(", "))}` : ""}<br><small>${esc(name(e.by))}</small></td></tr>`).join("")}</tbody></table>`}</section>`}`;
}

/* ------------------------------------------------------------ sources */
const sTabs = on => tabs("Sources", [["#docs", "Contents", on === "docs"], ["#changes", "Changes", on === "changes"]]);
function contents(id) {
  const cur = id && ST.law[id], q = filter.trim();
  if (q.length > 1) {
    const flat = S.docs.filter(d => ST.reads(who.id, d.collection)).flatMap(d => d.clauses), t = q.toLowerCase();
    const xs = flat.filter(c => (show(c.label) + c.text).toLowerCase().includes(t)).concat(D.law.filter(c => (c.label + " " + c.title + " " + c.text).toLowerCase().includes(t))), part = x => { const i = x.text.toLowerCase().indexOf(t); return i < 0 ? esc(clip(x.text, 110)) : `${i > 40 ? "…" : ""}${esc(x.text.slice(Math.max(0, i - 40), i))}<mark>${esc(x.text.slice(i, i + t.length))}</mark>${esc(x.text.slice(i + t.length, i + t.length + 70))}…`; };
    return `<p class="quiet" role="status">${xs.length} ${xs.length === 1 ? "passage" : "passages"}</p>${xs.slice(0, 60).map(c => row(`#read/${c.id}`, c.id === id, esc(show(c.label)), "", part(c))).join("")}${xs.length > 60 ? `<p class="quiet">The first 60 are shown.</p>` : ""}`;
  }
  const docs = Object.entries(D.collections).filter(([k]) => k !== "eu-law").map(([k, c]) => `<h2 class="group">${esc(c.title)}</h2>${ST.reads(who.id, k) ? S.docs.filter(d => d.collection === k).map(d => row(`#read/${d.clauses[0].id}`, d.clauses.some(x => x.id === id), esc(d.title), "", `Version ${d.version}, ${esc(name(d.owner))}`)).join("") : `<p class="quiet">${esc(P().team)} can't read these.</p>`}`).join("");
  const law = ["GDPR", "AI Act"].map(reg => {
    const groups = new Map();
    D.law.filter(c => c.regulation === reg).forEach(c => { const g = c.kind === "recital" ? "Recitals" : c.kind === "annex" ? "Annexes" : c.chapter.split(" / ")[0], k = c.kind + c.number; if (!groups.has(g)) groups.set(g, new Map()); if (!groups.get(g).has(k)) groups.get(g).set(k, c); });
    const on = c => cur && cur.regulation === reg && cur.kind === c.kind && cur.number === c.number;
    return `<h2 class="group">${reg}</h2>${[...groups].map(([g, m]) => { const xs = [...m.values()]; return `<details class="toc"${xs.some(on) ? " open" : ""}><summary>${esc(g)}</summary>${g === "Recitals" ? `<p class="nums">${xs.map(c => `<a href="#read/${c.id}"${on(c) ? ' aria-current="true"' : ""}>${esc(c.number)}</a>`).join(" ")}</p>` : xs.map(c => row(`#read/${c.id}`, on(c), `${c.kind === "annex" ? "Annex" : "Article"} ${esc(c.number)}`, "", esc(c.title))).join("")}</details>`; }).join("")}`;
  }).join("");
  return docs + law;
}
function sources(id) {
  const at = id || S.docs.find(d => ST.reads(who.id, d.collection)).clauses[0].id;
  return { deep: !!id, focus: true, left: `${sTabs("docs")}<div class="field"><label for="find">Find in the texts</label><input id="find" type="search" autocomplete="off" value="${esc(filter)}"></div><div id="toc">${contents(at)}</div>`, right: reader(at) };
}
function changes(id) {
  const xs = D.changes, c = xs.find(x => x.id === id) || xs[0];
  const hit = D.svc.answers.filter(a => a.citations.some(x => x.id === c.id) && ["stale", "rejected"].includes(S.answers[a.key].status)), fl = S.flags.filter(f => f.provision === c.id), sy = S.assessments.filter(a => ST.sees(who.id, a.owner) && (a.reopened || []).some(x => x.ref === c.id)), ob = D.rules.obligations.filter(o => o.provision === c.id);
  const reopened = hit.filter(a => ST.can(who.id, "review.read") || a.user === who.id).map(a => [`<a href="#review/${esc(a.key)}">${esc(a.question)}</a>`, S.answers[a.key].status]).concat(fl.filter(f => ST.reads(who.id, ST.collection(S, f.clause))).map(f => [link(f.clause), f.status === "open" ? "recheck" : "resolved"]), sy.map(a => [`<a href="#systems/${a.id}">${esc(a.name)}</a>`, a.status]), ST.can(who.id, "obligations.read") ? ob.map(o => [`<a href="#map/${o.id}">${esc(o.title)}</a>`, ST.statuses(S)[o.id]]) : []);
  return { deep: !!id, left: sTabs("changes") + xs.map(x => row(`#changes/${x.id}`, x === c, esc(x.label), "", `${esc(x.at)}, ${esc(x.what)}`)).join(""),
    right: `<header class="head"><div><h1>${esc(c.label)}</h1><p>${esc(c.title)}</p></div></header><section class="block"><h2>${esc(c.what)}, ${esc(c.at)}</h2>${c.parts.map(([a, b]) => `<p class="legal">${tracked(a, b, true)}</p>`).join("")}</section>
      ${c.law ? `<section class="block"><h2>What it reopened</h2>${reopened.length ? `<table><tbody>${reopened.map(([l, s]) => `<tr><td>${l}</td><td>${stat(s)}</td></tr>`).join("")}</tbody></table>` : `<p class="quiet">Nothing you can see rests on it.</p>`}</section>` : ""}<p class="block">${link(c.open, "Open the text")}</p>` };
}

/* ------------------------------------------------------------ admin */
const ADMIN = [["admin/access", "Access", 1], ["admin/audit", "Audit log", 1], ["admin/jobs", "Jobs and webhooks", 1], ["admin/settings", "Settings", 1], ["eval", "Accuracy"], ["chunking", "Chunking"], ["api", "API"]];
const CAN = { ask: "Ask", read: "Read", "review.read": "Read the review queue", "review.decide": "Decide on answers and sign", "corpus.check": "Check EUR-Lex", "documents.ingest": "Add documents", "obligations.read": "Open the obligation map", "ops.read": "Read jobs and audit log",
  "errors.manage": "Handle failed jobs", "settings.edit": "Change settings", "keys.manage": "Issue API keys", export: "Export", "worker.run": "Run jobs now" };
const table = (head, rows, cls) => `<div class="wide"><table class="${cls || ""}">${head ? `<thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead>` : ""}<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const page = (title, inner) => `<header class="head"><div><h1>${title}</h1></div></header>${inner}`;
const block = (t, inner) => `<section class="block"><h2>${t}</h2>${inner}</section>`;
function admin(sec, deep) {
  const V = D.svc, key = ADMIN.some(a => a[0] === sec) ? sec : "admin/access", locked = ADMIN.find(a => a[0] === key)[2] && !ST.can(who.id, "ops.read");
  const left = `<h1>Admin</h1>${ADMIN.map(([h, t]) => row("#" + h, h === key, esc(t))).join("")}`;
  if (locked) return { deep, left, right: page(ADMIN.find(a => a[0] === key)[1], empty("Your role can't open this.", asMira())) };
  const pct = x => Math.round(x * 100) + "%", yes = `<span aria-label="yes">Yes</span>`, no = `<span class="quiet" aria-label="no">No</span>`;
  const views = {
    "admin/access": () => page("Access", block("Who can read what", table(["Collection", "Teams"], Object.values(D.collections).map(c => [esc(c.title), c.teams.includes("*") ? "Everyone" : esc(c.teams.join(", "))]))) + block("Who can do what", table(["Action"].concat(V.roles.roles), Object.entries(V.roles.actions).map(([a, r]) => [esc(CAN[a] || a)].concat(r.map(x => x ? yes : no))))) + block("API keys", table(["Key", "Person", "Label", "State"], V.keys.map(k => [`<code>${esc(k.id)}</code>`, esc(name(k.user)), esc(k.label), stat(k.revoked ? "revoked" : "active")])))),
    "admin/audit": () => page("Audit log", `${S.log.length ? block("In this browser", table(null, S.log.slice(0, 40).map(e => [`<span class="num">${stamp(e.at)}</span>`, esc(name(e.actor)), `<code>${esc(e.action)}</code>`, esc(lab(e.target.replace(/^clause:/, "")))]))) : ""}${block(V.verify.ok ? "Sample week, chain intact" : "Sample week, chain broken", table(["When", "Who", "Action", "On", "Hash"], V.audit.map(e => [`<span class="num">${esc(e.at)}</span>`, esc(name(e.actor)), `<code>${esc(e.action)}</code>${e.detail && e.detail.why ? `<br><small>${esc(e.detail.why)}</small>` : ""}`, esc(e.target || ""), `<code>${esc(e.hash)}</code>`])))}`),
    "admin/jobs": () => page("Jobs and webhooks", block("Jobs", table(["Kind", "Done", "Retried", "Failed"], V.kinds.map(k => [`<code>${esc(k.kind)}</code>`, k.done, k.retried, k.dead]), "nums")) + block("Retried", table(["Job", "Error", "Outcome"], V.notable.filter(j => j.attempts > 1).map(j => [`<code>${esc(j.kind)}</code><br><small>${esc(j.at)}</small>`, esc(j.error), `${stat(j.status)}<br><small>attempt ${j.attempts}</small>`]))) + block("Sent", table(["Event", "When", "State"], V.deliveries.map(d => [`<code>${esc(d.event)}</code>`, esc(d.at), stat(d.status === "done" ? "delivered" : d.status)]))) + block("Received", table(["Event", "When", "Note"], V.inbound.map(e => [`<code>${esc(e.action)}</code>`, esc(e.at), esc((e.detail && e.detail.why) || (e.action === "document.duplicate" ? "same event, handled once" : ""))]))) + block("Connections", table(["System", "Mode"], V.integrations.map(a => [esc(a.name), esc(a.mode)])))),
    "admin/settings": () => page("Settings", table(["Setting", "Value", "Allowed"], V.settings.map(x => [`<code>${esc(x.key)}</code>`, esc(x.value === "" ? "" : JSON.stringify(x.value).replace(/^"|"$/g, "")), esc(x.allowed === null ? (x.type === "bool" ? "true or false" : x.type) : Array.isArray(x.allowed) ? (x.type === "str" ? x.allowed.join(", ") : x.allowed.join(" to ")) : "starts with " + x.allowed)]))),
    eval: () => { const pick = (m, s) => D.reports.find(r => r.mode === m && r.split === s), W = D.wseval, qs = pick("hybrid", "questions").rows.concat(pick("hybrid", "held_out").rows);
      return page("Accuracy", block("Finding the right article", table(["Search", "First, tuning set", "Top five, tuning set", "First, held out", "Top five, held out"], [["bm25", "Keywords"], ["dense", "Meaning"], ["hybrid", "Both, in use"]].map(([m, t]) => { const a = pick(m, "questions").summary, b = pick(m, "held_out").summary; return [t, pct(a["hit@1"]), pct(a["hit@5"]), pct(b["hit@1"]), pct(b["hit@5"])]; }), "nums")) + block("Your documents and team access", table(["Team", "Question", "Must", "Result"], W.rows.map(r => [esc(r.team), esc(r.question), r.expect ? `find ${esc(lab(r.expect))}` : `never show ${esc((D.docs.find(d => r.forbid && ("ws-" + d.id + "-").startsWith(r.forbid)) || { title: r.forbid }).title)}`, stat(r.ok ? "held" : "failed")]))) + block("Every question", table(["Question", "Expected", "Found", "Rank"], qs.map(r => [esc(r.question), r.expected.map(esc).join(", "), r.retrieved.slice(0, 3).map(esc).join(", "), r["hit@5"] ? r.rank : stat("miss")])))); },
    chunking: () => page("Chunking", block("The law", table(["Rule", "Example"], D.examples.map(([rule, id]) => [esc(rule), `${link(id)}<br><small>${esc(clip(ST.text(S, id), 150))}</small>`]))) + block("Your documents", table(["Rule", "Example"], [["One chunk per numbered clause, under its section heading", link("ws-retention-3-1")], ["A reference in a clause points to the provision", `${link("ws-ai-use-3-1")} to ${link("AIAct-article-26-2")}`]]))),
    api: () => page("API", `<pre tabindex="0">docker compose up --build

curl -s localhost:8000/api/questions \\
  -H 'Authorization: Bearer clk_…' \\
  -H 'content-type: application/json' \\
  -d '{"question": "How long do we keep CVs?"}'</pre>${table(["Endpoint", ""], D.api.map(([a, b]) => [`<code>${esc(a)}</code>`, esc(b)]))}<p><a href="${esc(D.repo)}" target="_blank" rel="noopener">Source on GitHub</a></p>`),
  };
  return { deep, left, right: views[key]() };
}

/* ------------------------------------------------------------ frame, routing */
const NAV = [["ask", "Questions"], ["map", "Obligations"], ["systems", "AI systems"], ["breaches", "Breaches"], ["docs", "Sources"], ["admin", "Admin"]];
const HOME = { ask: "ask", review: "ask", map: "map", systems: "systems", breaches: "breaches", docs: "docs", read: "docs", changes: "docs", admin: "admin", eval: "admin", chunking: "admin", api: "admin" };
const parts = () => (location.hash.slice(1) || "ask").split("/").map(x => { try { return decodeURIComponent(x); } catch (e) { return x; } });
let last = "", lastHash = null;
function render() {
  let [v, a, b, c] = parts(); if (!HOME[v]) v = "ask";
  const view = { ask: () => ask(a, b, c), review: () => review(a), map: () => mapView(a), systems: () => systems(a), breaches: () => breaches(a), docs: () => sources(null), read: () => sources(a), changes: () => changes(a),
    admin: () => admin("admin/" + (a || "access"), !!a), eval: () => admin("eval", true), chunking: () => admin("chunking", true), api: () => admin("api", true) }[v]();
  const home = HOME[v], L = $("left"), R = $("right"), group = v === "read" ? "docs" : v, same = last === group + "|" + who.id, moved = location.hash !== lastHash;
  const keep = [L.scrollTop, R.scrollTop, window.scrollY], act = document.activeElement, fid = act && act.id && L.parentElement.contains(act) ? act.id : null, sel = fid && act.selectionStart !== undefined && act.type !== "number" ? [act.selectionStart, act.selectionEnd] : null;
  const did = act && act.dataset.do, leaf = did && act.closest(".leaf") ? act.closest(".leaf").id : null;
  const href = act && act.tagName === "A" && L.contains(act) ? act.getAttribute("href") : null;
  L.innerHTML = view.left; R.innerHTML = (view.deep ? `<p class="back narrow"><a href="${{ ask: b || c ? "#ask/" + (a === "q" ? "q/" + encodeURIComponent(b) : a) : "#ask", review: "#review", map: "#map", read: "#docs", changes: "#changes" }[v] || "#admin"}">Back</a></p>` : "") + view.right;
  document.body.className = [view.deep ? "deep" : "", view.both ? "both" : "", view.flip ? "flip" : ""].join(" ").trim();
  document.title = `${NAV.find(n => n[0] === home)[1]} | Clause`;
  $("nav").innerHTML = NAV.map(([h, t]) => `<a href="#${h}"${h === home ? ' aria-current="page"' : ""}><span>${t}</span></a>`).join("");
  $("foot").innerHTML = `<label for="persona">Reading as</label><select id="persona">${["mira", "jonas", "ana"].map(p => `<option value="${p}"${p === who.id ? " selected" : ""}>${esc(D.personas[p].name)}, ${esc(D.personas[p].team)}</option>`).join("")}</select><span class="gap"></span><span>Not legal advice</span><span>Demo data, <a href="${esc(D.repo)}" target="_blank" rel="noopener">GitHub</a></span>${btn("reset", "Reset", "")}`;
  document.querySelectorAll("[data-x]").forEach(e => { e.style.left = e.dataset.x + "%"; }); document.querySelectorAll("[data-w]").forEach(e => { e.style.width = e.dataset.w + "%"; });
  L.scrollTop = same ? keep[0] : 0; R.scrollTop = same && !moved ? keep[1] : 0;
  if (moved) window.scrollTo(0, 0); else window.scrollTo(0, keep[2]);
  const back = (fid && $(fid)) || (href && [...L.querySelectorAll("a")].find(x => x.getAttribute("href") === href)) || (href && same && L.querySelector("[aria-current=true]"));
  if (!back && leaf) { const b = did && [...document.querySelectorAll("[data-do]")].find(x => x.dataset.do === did && !x.disabled); (b && $(leaf).contains(b) ? b : $(leaf)).focus({ preventScroll: true }); }
  if (back) { back.focus({ preventScroll: true }); if (sel && back.setSelectionRange) try { back.setSelectionRange(sel[0], sel[1]); } catch (e) { /* this input type has no caret */ } }
  if (view.focus && moved) { const mark = R.querySelector("mark, .here"), wide = matchMedia("(min-width: 821px)").matches; if (mark && (wide || view.deep)) { if (wide) { if (mark.getBoundingClientRect().bottom > R.getBoundingClientRect().bottom - 80) R.scrollTop = Math.max(0, mark.getBoundingClientRect().top - R.getBoundingClientRect().top - R.clientHeight / 3); } else if (mark.getBoundingClientRect().top > innerHeight * .8) mark.scrollIntoView({ block: "center" }); } }
  if (moved && same) { const on = L.querySelector(".row.on"); if (on && matchMedia("(min-width: 821px)").matches) on.scrollIntoView({ block: "nearest" }); }
  last = group + "|" + who.id; lastHash = location.hash;
}

/* ------------------------------------------------------------ actions */
function toast(text, back, bad) { $("toast").className = "toast on" + (bad ? " bad" : ""); $("toast").innerHTML = `<span>${esc(text)}</span>${back ? btn("undo", "Undo", "") : ""}${btn("dismiss", "Close", "")}`; }
const hush = () => { $("toast").className = "toast"; $("toast").innerHTML = ""; };
/* Run a change. If it can't be made nothing is kept and the reason is shown; if a message is given it can be undone. */
function change(fn, message, soon) {
  const before = JSON.stringify(S);
  try { fn(); } catch (e) { S = JSON.parse(before); toast(e.message, false, true); if (soon) setTimeout(paint, 0); else render(); return false; }
  save(); if (message) { undo = before; toast(message, true); } else { undo = null; hush(); }
  if (soon) setTimeout(paint, 0); else render();
  return true;
}
/* A field reports its change while the focus or a click is still on its way to the next control, so the
   page is redrawn after that has arrived. */
let held = false, waiting = false;
const paint = () => { if (held) waiting = true; else render(); };
const release = () => { held = false; if (waiting) { waiting = false; setTimeout(render, 0); } };
document.addEventListener("pointerdown", () => { held = true; });
document.addEventListener("pointerup", release); document.addEventListener("pointercancel", release);
function download(file, bytes, type) {
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([bytes], { type })); a.download = file; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
const DO = {
  skip: () => $("left").focus(),
  persona: d => { who.id = d.to; store.set("clause.persona", who.id); hush(); render(); },
  undo: () => { if (undo) { S = JSON.parse(undo); undo = null; save(); hush(); render(); $("left").focus({ preventScroll: true }); } },
  dismiss: hush,
  reset: () => { change(() => { S = ST.fresh(now()); }, "The demo is back to its first state."); },
  approve: d => { const n = $("note").value; change(() => ST.decide(S, who.id, d.key, true, n, now()), "Answer approved."); },
  reject: d => { const n = $("note").value; change(() => ST.decide(S, who.id, d.key, false, n, now()), "Answer rejected."); },
  accept: d => change(() => ST.accept(S, who.id, d.id, now()), "Change accepted."),
  edit: d => { editing = d.id || null; render(); if (editing) $("wording").focus(); },
  keep: d => change(() => ST.keepClause(S, who.id, d.p, now()), "Clause confirmed."),
  undoredline: d => change(() => ST.undoRedline(S, who.id, d.id, now()), "The old wording is back."),
  word: d => { const r = ST.map(S).find(x => x.id === d.id), e = ST.redline(S, r), doc = S.docs.find(x => x.id === e.document); download(`${doc.id}-redline.docx`, DOCX.build(doc, e, P().name, new Date().toISOString().slice(0, 19) + "Z"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"); },
  newsystem: () => { let id; if (change(() => { id = ST.addSystem(S, who.id, now()); })) { location.hash = "systems/" + id; setTimeout(() => { $("sname").focus(); $("sname").select(); }, 30); } },
  sign: d => change(() => ST.sign(S, who.id, d.id, now()), "Assessment signed."),
  newbreach: () => { let id; if (change(() => { id = ST.addBreach(S, who.id, now()); })) { location.hash = "breaches/" + id; setTimeout(() => { $("b-title").focus(); $("b-title").select(); }, 30); } },
  breach: d => change(() => ST.act(S, who.id, d.id, d.act, now()), { notify: "Recorded: authority notified.", complete: "Recorded: remaining information sent.", people: "Recorded: people told.", close: "Case closed." }[d.act]),
  draft: d => { draftOf = d.to; render(); const b = document.querySelector(`[data-do=draft][data-to=${d.to}]`); if (b) b.focus({ preventScroll: true }); },
  copy: d => { const v = ST.breach(S, ST.breachOf(S, d.id), now()), t = (draftOf === "letter" ? v.letter : v.notification).map(r => `${r[0]}\n${r[1] || "[missing]"}`).join("\n\n"); (navigator.clipboard ? navigator.clipboard.writeText(t) : Promise.reject()).then(() => toast("Text copied."), () => toast("The browser didn't allow copying.", false, true)); },
};
document.addEventListener("click", e => { const b = e.target.closest("[data-do]"); if (b) { e.preventDefault(); DO[b.dataset.do](b.dataset); } });
document.addEventListener("submit", e => {
  e.preventDefault(); const f = e.target;
  if (f.dataset.form === "ask") {
    const q = f.q.value.replace(/\s+/g, " ").trim(); if (q.length < 3) { toast("Type a question first.", false, true); f.q.focus(); return; }
    const i = D.asks.findIndex(a => ST.norm(a.question).toLowerCase() === q.toLowerCase());
    if (i < 0) { S.asked = [{ q, by: who.id }].concat(S.asked.filter(x => x.q !== q || x.by !== who.id)).slice(0, 10); save(); }
    hush(); location.hash = i < 0 ? "ask/q/" + encodeURIComponent(q) : "ask/" + (i + 1);
  }
  if (f.dataset.form === "redline") { const t = $("wording").value; if (change(() => ST.editRedline(S, who.id, f.dataset.id, t))) { editing = null; render(); } }
});
document.addEventListener("change", e => {
  const t = e.target, d = t.dataset, [v, id] = parts();
  if (t.id === "persona") return DO.persona({ to: t.value });
  if (v === "systems") {
    if (d.answer) change(() => ST.answer(S, who.id, id, d.answer, t.value, now()), null, true);
    if (d.evidence) change(() => ST.setEvidence(S, who.id, id, d.evidence, d.part, t.value, now()), null, true);
    if (d.system) change(() => ST.editSystem(S, who.id, id, { [d.system]: t.value.trim() }, now()), null, true);
  }
  if (v === "breaches" && d.fact) {
    const n = d.fact.endsWith("_n"), time = d.fact.endsWith("_at");
    change(() => ST.editBreach(S, who.id, id, d.fact, n ? (t.value === "" ? null : Number(t.value)) : time ? (t.value ? new Date(t.value).getTime() / 1000 : null) : t.value, now()), null, true);
  }
});
document.addEventListener("input", e => { if (e.target.id === "find") { filter = e.target.value; $("toc").innerHTML = contents(parts()[1]); } });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") return hush();
  if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest("input,textarea,select")) return;
  if (e.key === "/") { const f = $("q") || $("find"); if (f) { e.preventDefault(); f.focus(); } }
  if (e.key === "j" || e.key === "k") {
    const xs = [...$("left").querySelectorAll(".row, .qs > li")], i = xs.findIndex(x => x.classList.contains("on")), n = xs[i + (e.key === "j" ? 1 : -1)], a = n && (n.tagName === "A" ? n : n.querySelector("a"));
    if (a) location.hash = a.getAttribute("href").slice(1);
  }
});
window.addEventListener("hashchange", () => { editing = null; if (undo === null) hush(); render(); });
/* The clock moves by itself, but never under someone who is typing. */
setInterval(() => { if (parts()[0] === "breaches" && !document.hidden && !(document.activeElement && document.activeElement.closest(".leaf input, .leaf textarea, .leaf select"))) render(); }, 30000);
render();
