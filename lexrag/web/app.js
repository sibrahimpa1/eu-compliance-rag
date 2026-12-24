/* The page. A menu, a main area, and beside most lists or forms a second pane with what they lead to. Every view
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
const ico = n => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n]}</svg>`;
const face = (u, s) => `<span class="avatar${s ? " s" : ""}" aria-hidden="true">${esc(name(u).split(" ").map(x => x[0]).join("").slice(0, 2))}</span>`;
const show = l => String(l).replace(/ §/g, " ");
const lab = id => show(ST.label(S, id));
const link = (id, t) => `<a href="#read/${esc(id)}">${esc(t || lab(id))}</a>`;
const day = t => new Date(t * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
const stamp = t => `${day(t)}, ${new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
const body = t => t.replace(/^\d+\.\d+\s+/, "");
const span = h => { const m = Math.max(0, Math.round(Math.abs(h) * 60)); return m >= 60 ? `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`; };
const hrs = h => Math.floor(Math.round(Math.abs(h) * 60) / 60);
const many = (n, one, more) => `${n} ${n === 1 ? one : more || one + "s"}`;
const cap = t => t.charAt(0).toUpperCase() + t.slice(1);
const clip = (t, n) => t.length > n ? t.slice(0, t.lastIndexOf(" ", n)) + " …" : t;
const WORD = { met: "Met", conflict: "Conflict", missing: "Missing", recheck: "Recheck", stale: "Outdated" };
const TONE = { met: "good", conflict: "bad", missing: "warn", recheck: "info", approved: "good", signed: "good", stale: "warn", reopened: "warn", rejected: "bad", "in review": "info", open: "accent", done: "good", late: "warn", due: "info", overdue: "bad", held: "good", failed: "bad", miss: "bad", delivered: "good", active: "good", resolved: "good", dead: "bad" };
const GLYPH = { met: "check", conflict: "x", missing: "plus", recheck: "refresh-cw" };
const stat = (s, big) => `<span class="badge ${TONE[s] || ""}">${GLYPH[s] || big ? ico(GLYPH[s] || big) : ""}${esc(WORD[s] || cap(s))}</span>`;
const flow = (a, b) => `<span class="flow">${stat(a)}${ico("arrow-right")}<span class="sr">to</span>${stat(b)}</span>`;
const btn = (act, label, cls, off, data, icon) => `<button type="button" class="btn ${cls || ""}" data-do="${act}"${off ? " disabled" : ""}${Object.entries(data || {}).map(([k, v]) => ` data-${k}="${esc(v)}"`).join("")}>${icon ? ico(icon) : ""}<span>${esc(label)}</span></button>`;
const go = (href, label, cls) => `<a class="btn ${cls || ""}" href="${href}"><span>${esc(label)}</span>${ico("arrow-right")}</a>`;
const tile = (icon, tone) => `<span class="tile${tone ? " t-" + tone : ""}">${ico(icon)}</span>`;
const note = (html, tone) => `<div class="note ${tone || ""}">${ico(tone === "info" ? "circle-alert" : "triangle-alert")}<div>${html}</div></div>`;
const empty = (t, more, icon) => `<div class="empty">${tile(icon || "check")}<b>${esc(t)}</b>${more || ""}</div>`;
const asMira = () => btn("persona", "Read as Mira Costa", "", false, { to: "mira" });
const chip = (icon, title) => `<span class="chip"><span class="ico">${ico(icon)}</span><h2>${title}</h2></span>`;
const card = (icon, title, inner, end, cls) => `<section class="card ${cls || ""}"><header class="card-head">${chip(icon, title)}${end ? `<span class="end">${end}</span>` : ""}</header>${inner}</section>`;
const head = (title, sub, end) => `<header class="head"><div class="grow"><h1>${title}</h1>${sub ? `<p>${sub}</p>` : ""}</div>${end || ""}</header>`;
const seg = (label, xs) => `<nav class="seg" aria-label="${label}">${xs.map(([h, t, on, n]) => `<a href="${h}"${on ? ' aria-current="page"' : ""}>${esc(t)}${n === undefined ? "" : ` <span class="n">${n}</span>`}</a>`).join("")}</nav>`;
const row = (href, on, main, side, sub, lead) => `<a class="row${on ? " on" : ""}" href="${href}"${on ? ' aria-current="true"' : ""}>${lead || ""}<span class="rm">${main}${sub ? `<small>${sub}</small>` : ""}</span>${side || ""}</a>`;
const field = (id, label, control, hint) => `<div class="field"><label for="${id}">${esc(label)}</label>${control}${hint ? `<small>${hint}</small>` : ""}</div>`;
const meter = (w, tone, label) => `<div class="bar ${tone || ""}"${label ? ` role="img" aria-label="${esc(label)}"` : ' aria-hidden="true"'}><i data-w="${w}"></i></div>`;
const ring = (part, big, small, cls, then) => `<div class="ring ${cls || ""}"><svg viewBox="0 0 36 36" aria-hidden="true"><circle class="bg" cx="18" cy="18" r="15.915"/>${then > part ? `<circle class="fg then" cx="18" cy="18" r="15.915" stroke-dasharray="${then.toFixed(1)} 100"/>` : ""}${part > 0 ? `<circle class="fg" cx="18" cy="18" r="15.915" stroke-dasharray="${Math.min(100, Math.max(1, part)).toFixed(1)} 100"/>` : ""}</svg><div class="mid"><b>${big}</b><span>${small}</span></div></div>`;
const split = (left, right, o) => `<div class="split ${o && o.cls || ""}"><section class="stack${o && o.pane === "left" ? " pane" : ""}" id="left" tabindex="-1" aria-label="${o && o.l || "List"}">${left}</section><section class="stack${o && o.pane === "left" ? "" : " pane"}" id="right" tabindex="-1" aria-label="${o && o.r || "Details"}">${right}</section></div>`;
const listed = (o, left, right) => split(left, `<a class="back only-narrow" href="${o.back}">${ico("arrow-left")}Back</a>${right}`, { cls: `list pick${o.deep ? " deep" : ""}`, pane: "left" });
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

/* ------------------------------------------------------------ overview */
const openAnswers = () => D.svc.answers.filter(a => ["in review", "stale"].includes(S.answers[a.key].status));
const notifyOf = (b, t) => ST.breach(S, b, t).steps.find(s => s.id === "notify");
const needsNotice = b => b.status === "open" && ["due", "overdue"].includes(notifyOf(b, now()).state);
/* What waits for this person, most urgent first: [icon, tone, title, detail, badge, link, action]. */
function todo() {
  const t = now(), out = [], maps = ST.can(who.id, "obligations.read");
  S.breaches.filter(b => b.status === "open" && ST.sees(who.id, b.by)).forEach(b => {
    const n = notifyOf(b, t), next = ST.breach(S, b, t).steps.find(s => ["due", "overdue"].includes(s.state));
    out.push(["siren", n.state === "overdue" ? "bad" : "warn", next ? next.title : "Close the case", esc(b.facts.title), n.state === "due" ? `<span class="badge warn num">${span((n.due - t) / 3600)} left</span>` : n.state === "overdue" ? stat("overdue") : "", `#breaches/${b.id}`, "Open"]);
  });
  if (maps) ST.map(S).filter(r => r.status !== "met").sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)).forEach(r => {
    const e = ST.redline(S, r), doc = e && S.docs.find(d => d.id === e.document);
    if (!doc || doc.owner === who.id) out.push([GLYPH[r.status], TONE[r.status], r.title, esc(doc ? doc.title : cap(show(r.why || ""))), stat(r.status), `#map/${r.id}`, "Review"]);
  });
  openAnswers().filter(a => { const x = ST.decideBlock(S, who.id, a); return !x || !x.hard; }).forEach(a => out.push(["message-circle-question-mark", "info", a.question, esc(`Answer for ${name(a.user)}`), stat(S.answers[a.key].status), `#review/${a.key}`, "Decide"]));
  S.assessments.forEach(a => {
    if (a.status === "signed") return;
    if (!ST.signBlock(S, who.id, a)) out.push(["bot", "good", a.name, "Ready to sign", stat(a.status), `#systems/${a.id}`, "Sign"]);
    else if (a.owner === who.id && /^(Still open|Needs evidence)/.test(ST.signBlock(S, who.id, a))) out.push(["bot", "info", a.name, esc(ST.signBlock(S, who.id, a)), stat(a.status), `#systems/${a.id}`, "Open"]);
  });
  return out;
}
const kpi = (href, dot, label, value, of, badge) => `<a class="card kpi" href="${href}"><span class="label"><span class="dot ${dot}"></span>${label}</span><span class="row2"><span class="value">${value}${of ? `<small> / ${of}</small>` : ""}</span>${badge || ""}</span></a>`;
function donut(rows) {
  const n = rows.length, met = rows.filter(r => r.status === "met").length; let at = 0;
  const arcs = ["met", "conflict", "missing", "recheck"].map(s => {
    const k = rows.filter(r => r.status === s).length, w = 100 * k / n, from = at; at += w;
    return k ? `<circle class="arc a-${s}" cx="21" cy="21" r="15.915" stroke-dasharray="${Math.max(0, w - (k < n ? 1.4 : 0)).toFixed(2)} 100" stroke-dashoffset="${(-from).toFixed(2)}" data-tip="${WORD[s]}: ${k} of ${n}"/>` : "";
  }).join("");
  return `<div class="donut"><svg viewBox="0 0 42 42" role="img" aria-label="${met} of ${n} obligations met"><circle class="a-base" cx="21" cy="21" r="15.915"/>${arcs}</svg><div class="mid"><b class="value">${Math.round(100 * met / n)}%</b><span>${met} of ${n} met</span></div></div>`;
}
function heroBreach(b) {
  const t = now(), n = notifyOf(b, t), left = (n.due - t) / 3600, over = left < 0;
  return `<section class="card hero herocard"><div><span class="badge">${ico("clock")}${over ? "Overdue" : "Clock running"}</span></div><div class="hero-body">${ring(over ? 100 : 100 * (72 - left) / 72, `${hrs(left)} h`, over ? "late" : "left")}<div><h2 class="title">${esc(b.facts.title)}</h2><p class="muted">Tell the authority by ${stamp(n.due)}</p></div></div>${go(`#breaches/${b.id}`, "Open case")}</section>`;
}
function home() {
  const maps = ST.can(who.id, "obligations.read"), rows = maps ? ST.map(S) : [], jobs = todo(), mineB = S.breaches.filter(b => ST.sees(who.id, b.by)), mineS = S.assessments.filter(a => ST.sees(who.id, a.owner));
  const live = mineB.filter(needsNotice).sort((a, b) => a.facts.aware_at - b.facts.aware_at)[0], count = s => rows.filter(r => r.status === s).length;
  const waits = openAnswers(), old = waits.filter(a => S.answers[a.key].status === "stale").length, asked = D.svc.answers.filter(a => a.user === who.id), signed = mineS.filter(a => a.status === "signed").length, again = mineS.filter(a => a.status === "reopened").length;
  const openB = mineB.filter(b => b.status === "open").length;
  const kpis = [maps ? kpi("#map", count("conflict") ? "bad" : "good", "Obligations met", count("met"), rows.length, count("conflict") ? `<span class="badge bad">${many(count("conflict"), "conflict")}</span>` : count("met") === rows.length ? `<span class="badge good">All met</span>` : `<span class="badge warn">${rows.length - count("met")} open</span>`) : kpi("#docs", "good", "Documents you can read", S.docs.filter(d => ST.reads(who.id, d.collection)).length, S.docs.length),
    ST.can(who.id, "review.read") ? kpi("#review", waits.length ? "info" : "good", "Answers to review", waits.length, "", old ? `<span class="badge warn">${old} outdated</span>` : "") : kpi("#review", "info", "Your questions", asked.length, "", asked.some(a => ["in review", "stale"].includes(S.answers[a.key].status)) ? `<span class="badge info">${asked.filter(a => ["in review", "stale"].includes(S.answers[a.key].status)).length} in review</span>` : ""),
    kpi("#systems", again ? "warn" : "", "AI systems signed", signed, mineS.length, again ? `<span class="badge warn">${again} reopened</span>` : ""),
    kpi("#breaches", openB ? "bad" : "good", "Open breaches", openB, "", mineB.length > openB ? `<span class="badge good">${mineB.length - openB} closed</span>` : "")].join("");
  const law = ["GDPR", "AI Act"].map(reg => { const xs = rows.filter(r => ST.law[r.provision].regulation === reg).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)); return `<div class="law-row"><span>${reg}<small>${xs.filter(r => r.status === "met").length} of ${xs.length} met</small></span><div class="cells">${xs.map(r => `<a class="cell c-${r.status}" href="#map/${r.id}" aria-label="${esc(r.title)}: ${WORD[r.status]}" data-tip="${esc(r.title)}: ${WORD[r.status].toLowerCase()}">${ico(GLYPH[r.status])}</a>`).join("")}</div></div>`; }).join("");
  const main = maps ? card("shield-check", "Obligations", `<div class="board">${donut(rows)}<div class="laws">${law}</div></div><div class="legend">${["conflict", "missing", "recheck", "met"].map(s => `<a href="#map/only/${s}"><span class="dot ${{ met: "good", conflict: "bad", missing: "warn", recheck: "info" }[s]}"></span>${WORD[s]} <b>${count(s)}</b></a>`).join("")}</div>`)
    : card("library", "Documents you can read", S.docs.filter(d => ST.reads(who.id, d.collection)).map(d => row(`#read/${d.clauses[0].id}`, false, esc(d.title), `<span class="badge">Version ${d.version}</span>`, esc(D.collections[d.collection].title), tile("file-text"))).join(""), go("#docs", "All sources", "sm"), "flush");
  const hero = live ? heroBreach(live) : `<section class="card hero herocard"><div><span class="badge">${ico("scale")}GDPR and AI Act</span></div><div class="hero-body"><div><h2 class="title">Ask before you decide</h2><p class="muted">Every answer opens its source.</p></div></div>${go("#ask", "Ask a question")}</section>`;
  const list = jobs.length ? jobs.map(([i, tone, t, sub, b, href]) => row(href, false, esc(t), b, sub, tile(i, tone))).join("") : empty("Nothing waits for you.", "", "check");
  const news = D.changes.map(c => row(`#changes/${c.id}`, false, esc(c.label), "", `${esc(c.at)}, ${esc(c.what.charAt(0).toLowerCase() + c.what.slice(1))}`, tile(c.law ? "landmark" : "file-pen-line"))).join("");
  return head("Overview", `${esc(P().team)}, Fernhill Logistics`, `${checkLink()}<form class="askbar" data-form="ask"><label class="sr" for="q">Ask about the law or your documents</label>${ico("search")}<input id="q" name="q" maxlength="500" autocomplete="off" placeholder="Ask about the law or your documents"></form>`)
    + `<div class="grid g4">${kpis}</div><div class="grid g-side">${main}${hero}</div><div class="grid g-side free">${card("list-checks", "Needs you", list, jobs.length ? `<span class="badge accent">${jobs.length}</span>` : "", "flush")}<div class="stack">${card("git-compare-arrows", "Latest changes", news, "", "flush")}${mineS.length ? card("bot", "AI systems", mineS.map(a => { const r = ST.result(S, a); return `<a class="row" href="#systems/${a.id}"><span class="rm">${esc(a.name)}<small>${esc(className(r))}</small></span><span class="mini">${ladder(r)}</span></a>`; }).join(""), "", "flush") : ""}</div></div>`;
}

/* ------------------------------------------------------------ the text of a provision or a clause */
const from = id => ST.law[id] ? "landmark" : { contracts: "briefcase", hr: "users" }[ST.collection(S, id)] || "file-text";
function reader(id, quote) {
  const L = ST.law[id];
  if (L) {
    const same = D.law.filter(c => c.regulation === L.regulation && c.kind === L.kind && c.number === L.number), was = D.law_was[id];
    const by = S.docs.flatMap(d => ST.reads(who.id, d.collection) ? d.clauses.filter(c => c.refs.includes(id)) : []);
    const gone = quote && !ST.norm(L.text).toLowerCase().includes(ST.norm(quote).toLowerCase());
    const several = same.length > 1;
    return `<article class="card"><header class="rhead">${tile("landmark")}<div><h2 class="title">${esc(several ? L.label.replace(/(\(\w+\)|point \S+)+$/, "").trim() : L.label)}</h2><p>${esc([L.title, L.chapter].filter(Boolean).join(", "))}</p></div><a class="btn sm" href="${esc(L.url)}" target="_blank" rel="noopener"><span>EUR-Lex</span>${ico("external-link")}</a></header>
      ${gone ? note("The quoted words are no longer in this text.") : ""}
      ${was ? `<div class="quote"><p class="small muted">Corrected on 2 December (sample)</p><p>${tracked(was, L.text, true)}</p></div>` : ""}
      <div class="legal">${same.map(c => `<p${c.id === id && several ? ' class="here"' : ""} id="p-${esc(c.id)}">${c.id === id ? marked(c.text, quote) : esc(c.text)}</p>`).join("")}</div>
      ${by.length ? `<p class="foot-line">${ico("file-text")}<span>Used by ${by.map(c => link(c.id)).join(", ")}</span></p>` : ""}</article>`;
  }
  const c = ST.clause(S, id);
  if (!c) return `<div class="card">${empty("This text isn't in the index.", `<a class="btn" href="#docs">Open the sources</a>`, "file-search")}</div>`;
  if (!ST.reads(who.id, c.doc.collection)) return closed(c.doc.collection);
  return docPage(c.doc, id, quote);
}
const closed = col => `<div class="card">${empty(`${P().team} can't read ${D.collections[col].title.toLowerCase()}`, `<p>${esc(D.collections[col].teams.join(" and "))} can.</p>${asMira()}`, "lock")}</div>`;
function docPage(d, id, quote) {
  let sec = "";
  const gone = quote && !ST.holds(S, { id, supporting_text: quote });
  return `<article class="card"><header class="rhead">${tile(from(id))}<div><h2 class="title">${esc(d.title)}</h2><p>Version ${d.version}, ${esc(name(d.owner))}, ${esc(d.source)}</p></div>${d.collection === "contracts" ? `<a class="btn sm" href="#check/doc/${esc(d.id)}">${ico("file-search")}<span>Check</span></a>` : ""}</header>${gone ? note("The quoted words are no longer in this text.") : ""}
    <div class="legal doc">${d.clauses.map(c => { const h = c.number !== sec ? `<h3>${esc(c.number)}. ${esc(c.section)}</h3>` : ""; sec = c.number;
      return `${h}<div class="cl${c.id === id ? " here" : ""}" id="p-${esc(c.id)}"><a href="#read/${esc(c.id)}">${esc(c.number)}.${esc(c.paragraph)}</a><div><p>${c.id === id ? marked(body(c.text), quote && body(quote)) : esc(body(c.text))}</p>${c.refs.length ? `<small>${c.refs.map(r => link(r)).join(", ")}</small>` : ""}</div></div>`; }).join("")}</div></article>`;
}

/* ------------------------------------------------------------ questions */
const qTabs = on => seg("Questions", [["#ask", "Ask", on === "ask"], ST.can(who.id, "review.read") ? ["#review", "Review", on === "review", openAnswers().length] : ["#review", "My questions", on === "review"]]);
const cols = () => Object.keys(D.collections).filter(c => ST.reads(who.id, c));
function free(q) {
  const flat = S.docs.flatMap(d => d.clauses.map(c => ({ id: c.id, label: c.label, title: c.section, text: c.text, collection: d.collection })));
  return FIND.searchDocs(q, flat, cols()).map(c => c.id).concat(FIND.searchLaw(q, 5).map(c => c.id));
}
const approved = () => D.svc.library.filter(l => { const a = D.svc.answers.find(x => x.question === l.question && S.answers[x.key].status === "approved"); return a && a.citations.every(c => ST.reads(who.id, ST.collection(S, c.id))); });
const source = (id, text, n, href, on, held) => `<li><a class="source${on ? " on" : ""}" href="${href}"${on ? ' aria-current="true"' : ""}><span class="top"><span class="no">${n}</span><b>${esc(lab(id))}</b>${held ? "" : `<span class="badge warn">Changed</span>`}</span><q>${esc(text)}</q><span class="from">${ico(from(id))}${esc(ST.law[id] ? ST.law[id].title || "EU law" : D.collections[ST.collection(S, id)].title)}</span></a></li>`;
function ask(n, k, deep) {
  const custom = n === "q" && !!k, q = custom ? k : null;
  const i = custom ? -1 : Math.min(Math.max(parseInt(n || "5", 10) || 1, 1), D.asks.length);
  const ci = Math.max(parseInt(custom ? deep : k, 10) || 1, 1);
  let right, main;
  if (custom) {
    const ids = free(q), like = FIND.similar(q, approved(), 0.35)[0], id = ids[Math.min(ci, ids.length) - 1];
    main = `<div class="qhead"><h2 class="title">${esc(q)}</h2></div>${ids.length ? `${like ? note(`Asked before: <a href="#ask/${D.asks.findIndex(a => a.question === like.a.question) + 1}">${esc(like.a.question)}</a>`, "info") : ""}<p class="muted">Closest passages. This demo runs no model, so only the listed questions have a sample answer.</p><ol class="sources">${ids.map((x, j) => source(x, clip(body(ST.text(S, x)), 220), j + 1, `#ask/q/${encodeURIComponent(q)}/${j + 1}`, x === id, true)).join("")}</ol>` : empty("Nothing in the law or your documents matches these words.", "", "file-search")}`;
    right = id ? reader(id) : `<div class="card">${empty("No source to show.", "", "quote")}</div>`;
  } else {
    const a = D.asks[i - 1].by[who.id], c = a.citations[Math.min(ci, a.citations.length) - 1], broken = a.citations.filter(x => !ST.holds(S, x));
    main = `<div class="qhead"><h2 class="title">${esc(D.asks[i - 1].question)}</h2>${a.covered ? `<span class="badge">Sample answer</span>` : `<span class="badge warn">Not covered</span>`}</div>
      ${broken.length ? note(`${esc(lab(broken[0].id))} has changed since this answer.`) : ""}
      <div class="answer">${a.covered ? esc(show(a.answer)) : "The texts don't answer this, so there is no answer. These are the closest passages."}</div>
      ${a.citations.length ? `<ol class="sources">${a.citations.map((x, j) => source(x.id, x.supporting_text, j + 1, `#ask/${i}/${j + 1}`, x === c, ST.holds(S, x))).join("")}</ol>` : ""}`;
    right = c ? reader(c.id, c.supporting_text) : `<div class="card">${empty("No source to show.", "", "quote")}</div>`;
  }
  const mine = S.asked.filter(x => x.by === who.id), item = (href, text, on, icon) => row(href, on, esc(text), "", "", tile(icon));
  const back = custom ? `#ask/q/${encodeURIComponent(q)}` : `#ask/${i}`;
  return { deep: custom ? !!deep : !!k, focus: true, html: head("Ask", "", qTabs("ask")) + split(`<section class="card askcard"><form data-form="ask"><div class="field-in"><label class="sr" for="q">Ask about the law or your documents</label>${ico("search")}<input id="q" name="q" maxlength="500" autocomplete="off" placeholder="How long can we keep payroll records?"></div><button class="btn primary"><span>Ask</span>${ico("send")}</button></form></section>
    <section class="card" aria-label="Answer">${main}</section>${card("history", "Questions", mine.map(x => item("#ask/q/" + encodeURIComponent(x.q), x.q, x.q === q, "user-round")).join("") + D.asks.map((x, j) => item(`#ask/${j + 1}`, x.question, j + 1 === i, "message-circle-question-mark")).join(""), "", "flush")}`,
    `<a class="back only-narrow" href="${back}">${ico("arrow-left")}Back to the answer</a>${right}`, { cls: `pick${(custom ? deep : k) ? " deep" : ""}`, l: "Answer", r: "Source" }) };
}
function review(key) {
  const all = D.svc.answers.filter(a => ST.can(who.id, "review.read") || a.user === who.id), rank = a => ["stale", "in review"].indexOf(S.answers[a.key].status) < 0 ? 1 : 0;
  all.sort((a, b) => rank(a) - rank(b));
  const a = all.find(x => x.key === key) || all[0], top = head("Ask", "", qTabs("review"));
  if (!a) return { html: `${top}<div class="card">${empty("You haven't asked anything yet.", go("#ask", "Ask a question", "primary"), "message-circle-question-mark")}</div>` };
  const left = `<section class="card flush">${all.map(x => row(`#review/${esc(x.key)}`, x === a, esc(x.question), stat(S.answers[x.key].status), `${esc(name(x.user))}, ${esc(x.at)}`)).join("")}</section>`;
  const s = S.answers[a.key], waits = ["in review", "stale"].includes(s.status), block = ST.decideBlock(S, who.id, a);
  const right = `<section class="card"><div class="qhead">${face(a.user)}<div class="title"><h2 class="title">${esc(a.question)}</h2><p class="muted small">${esc(name(a.user))}, ${esc(a.at)}</p></div>${stat(s.status)}</div>
    ${s.reasons.length ? note(s.reasons.map(r => esc(cap(show(r)))).join("<br>"), s.status === "stale" ? "" : "info") : ""}
    <p class="answer">${esc(show(a.answer))}</p>
    ${s.by ? `<p class="foot-line">${face(s.by, true)}<span>${esc(name(s.by))}: ${esc(s.note || "no note")}</span></p>` : ""}
    ${waits && ST.can(who.id, "review.read") ? `<div class="well">${block && block.hard ? `<p class="muted">${esc(block.why)}</p>` : `${field("note", "Note", `<input id="note" maxlength="300">`)}<div class="acts">${btn("approve", "Approve", "primary", !!block, { key: a.key }, "check")}${btn("reject", "Reject", "", false, { key: a.key }, "x")}${block ? `<span class="muted">${esc(block.why)}</span>` : ""}</div>`}</div>` : ""}</section>
    ${card("quote", "Sources", `<div class="stack">${a.citations.map(c => { const col = ST.collection(S, c.id); if (!ST.reads(who.id, col)) return `<div class="quote muted">A source your team can't read.</div>`;
      const ok = ST.holds(S, c); return `<div class="quote"><p class="srcline">${link(c.id)}${ok ? `<span class="badge good">${ico("check")}In the text</span>` : `<span class="badge bad">${ico("x")}No longer in the text</span>`}</p><p>${ok ? esc(c.supporting_text) : D.law_was[c.id] ? tracked(D.law_was[c.id], ST.text(S, c.id), true) : `<del>${esc(c.supporting_text)}</del>`}</p></div>`; }).join("")}</div>`)}`;
  return { deep: !!key, html: top + listed({ back: "#review", deep: !!key }, left, right) };
}

/* ------------------------------------------------------------ obligations */
const ORDER = ["conflict", "recheck", "missing", "met"];
let editing = null, only = "";
function mapView(id, sub) {
  if (!ST.can(who.id, "obligations.read")) return { html: `${head("Obligations", "", checkLink())}<div class="card">${empty("Compliance, admins and auditors work with this map.", asMira(), "lock")}</div>` };
  if (id === "only") { only = ORDER.includes(sub) ? sub : ""; id = null; }
  const all = ST.map(S).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)), picked = all.find(x => x.id === id);
  if (picked && only && picked.status !== only) only = "";
  const rows = all.filter(x => !only || x.status === only), r = picked || rows[0], n = s => all.filter(x => x.status === s).length;
  const top = head("Obligations", "", `${checkLink()}<div class="seg" role="group" aria-label="Status">${[["", "All", all.length]].concat(ORDER.map(s => [s, WORD[s], n(s)])).map(([s, t, k]) => `<button type="button" data-do="only" data-to="${s}" aria-pressed="${s === only}">${t} <span class="n">${k}</span></button>`).join("")}</div>`);
  const left = `<section class="card flush">${rows.length ? rows.map(x => row(`#map/${x.id}`, x === r, esc(x.title), "", esc(ST.label(S, x.provision)), tile(GLYPH[x.status], TONE[x.status]))).join("") : empty("Nothing here.")}</section>`;
  if (!r) return { html: top + left };
  const e = ST.redline(S, r), done = S.redlines[r.id] && S.redlines[r.id].status === "accepted" ? S.redlines[r.id] : null, o = D.rules.obligations.find(x => x.id === r.id);
  const doc = e && S.docs.find(d => d.id === e.document), own = doc && doc.owner === who.id;
  const titles = Object.fromEntries(all.map(x => [x.id, x.title]));
  const moves = S.moves.filter(m => m.id === r.id).map(m => [stamp(m.at), m.from, m.to]).concat(D.svc.history.filter(h => h.id === r.id).map(h => [h.at, h.from, h.to]).reverse());
  const limit = o.max_hours === null ? o.min_hours : o.max_hours, timed = limit !== null && (r.clauses.find(c => !c.ok) || r.clauses.find(c => c.hours !== null));
  const compare = timed && timed.hours !== null ? `<div class="compare">${[["Your clause", timed.stated.join(", "), timed.hours, timed.ok ? "good" : "bad"], ["The law", r.limit, limit, ""]].map(([l, t, h, tone]) => `<div class="ln"><span><b>${l}</b>${esc(t)}</span>${meter(100 * h / Math.max(timed.hours, limit), tone || "law")}</div>`).join("")}</div>` : r.why && r.status !== "missing" ? note(`${esc(cap(show(r.why)))}.`, r.status === "recheck" ? "info" : "bad") : "";
  let work = "";
  if (e) work = card("file-pen-line", e.kind === "insert" ? "Clause to add" : "Proposed change", editing === r.id ? `<form data-form="redline" data-id="${r.id}">${field("wording", "Wording", `<textarea id="wording" rows="5" maxlength="2000">${esc(body(e.after))}</textarea>`)}<div class="acts"><button class="btn primary">${ico("check")}<span>Save wording</span></button>${btn("edit", "Cancel", "", false, { id: "" })}</div></form>`
      : `<div class="quote">${tracked(e.before, e.after)}</div><p class="muted small">${esc(cap(e.why.join("; ")))}.</p>
      <div>${e.effect.moves.length ? e.effect.moves.map(m => `<div class="effect"><span>${esc(titles[m.id])}</span>${flow(m.from, m.to)}</div>`).join("") : `<div class="effect"><span>No obligation changes.</span></div>`}</div>
      ${own && e.effect.worse.length ? note(`This wording breaks ${esc(e.effect.worse.map(w => titles[w].toLowerCase()).join(", "))}.`, "bad") : ""}
      <div class="acts">${btn("accept", "Accept change", "primary", !own || e.effect.worse.length > 0, { id: r.id }, "check")}${btn("edit", "Edit wording", "", !own, { id: r.id }, "pencil")}${r.status === "recheck" ? btn("keep", "Clause is still right", "", false, { p: r.provision }) : ""}${btn("word", "Word", "", false, { id: r.id }, "download")}${own ? "" : `<span class="muted">${esc(name(doc.owner))} owns this document and decides.</span>`}</div>`,
      e.kind === "insert" ? link(doc.clauses[0].id, doc.title) : link(e.clause));
  else if (done) work = card("file-pen-line", "Changed", `<div class="quote">${tracked(done.edit.before, done.edit.after)}</div><p class="foot-line">${face(done.by, true)}<span>${esc(name(done.by))}, ${stamp(done.at)}</span>${btn("undoredline", "Undo change", "sm push", !ST.undoable(S, r.id), { id: r.id }, "undo-2")}</p>`, link(done.edit.clause));
  const hit = c => { let t = esc(body(c.text)); [...new Set(c.stated)].forEach(p => { t = t.split(esc(p)).join(`<mark>${esc(p)}</mark>`); }); return t; };
  const right = `<section class="card"><div class="rhead">${tile(GLYPH[r.status], TONE[r.status])}<div><h2 class="title">${esc(r.title)}</h2><p>${link(r.provision)}</p></div>${stat(r.status)}</div>${compare || `<p class="muted">${r.status === "missing" ? "No clause in your documents covers this." : "A clause in your documents covers this."}</p>`}</section>
    ${work}${r.clauses.length && !done ? card("file-text", r.clauses.length > 1 ? "Your clauses" : "Your clause", r.clauses.map(c => ST.reads(who.id, ST.collection(S, c.id)) ? `<div class="legal"><p>${link(c.id)}<br>${hit(c)}</p></div>` : `<p class="muted">${esc(show(c.label))}, which your team can't read.</p>`).join("")) : ""}
    ${card("landmark", D.law_was[r.provision] ? "The law, with a sample correction" : "The law", `<div class="legal"><p>${esc(clip(ST.text(S, r.provision), 700))}</p></div>`, link(r.provision, "Open"))}
    ${moves.length ? card("history", "History", `<ol class="when">${moves.map(m => `<li>${flow(m[1], m[2])}<small>${esc(m[0])}</small></li>`).join("")}</ol>`) : ""}`;
  return { deep: !!picked, html: top + listed({ back: "#map", deep: !!picked }, left, right) };
}

/* ------------------------------------------------------------ check a contract */
/* The contract being checked: {src, results, picked, seen}. It lives in this variable only and is never saved. */
let deal = null, draft = "";
const HELD = { covered: ["check", "good", "Covered"], partial: ["circle-dashed", "warn", "Incomplete"], missing: ["plus", "warn", "Missing"], conflict: ["x", "bad", "Conflict"] };
const checkLink = cls => `<a class="btn ${cls || ""}" href="#check">${ico("file-search")}<span>Check a contract</span></a>`;
function take(src) { const results = CONTRACT.check(D.rules, src.contract); deal = { src, results, picked: results.filter(r => r.status !== "covered").map(r => r.id), seen: null }; }
async function takeFile(file) {
  if (!file) return;
  try {
    if (file.size > 20e6) throw new Error("This file is too large.");
    const b = new Uint8Array(await file.arrayBuffer()), is = t => [...t].every((c, i) => b[i] === c.charCodeAt(0));
    if (is("%PDF")) throw new Error("A PDF can't carry changes. Use the Word file, or paste the text.");
    if (!is("PK") && b.subarray(0, 4000).includes(0)) throw new Error("Use a Word file (.docx) or text.");
    take(is("PK") ? await CONTRACT.open(b) : { contract: CONTRACT.fromText(new TextDecoder().decode(b)) }); deal.file = file.name; if (deal.src.contract.title === "Contract") deal.src.contract.title = file.name.replace(/\.\w+$/, "");
  } catch (e) { toast(e.message, false, true); return; }
  showDeal();
}
const showDeal = () => { hush(); if (location.hash === "#check/result") render(); else location.hash = "check/result"; };
const asText = d => { let s = ""; return `# ${d.title}\n\n` + d.clauses.map(c => { const h = c.number !== s ? `## ${c.number}. ${c.section}\n` : ""; s = c.number; return `${h}${c.text}\n`; }).join("\n"); };
function checkView(kind, id) {
  const mine = S.docs.filter(d => d.collection === "contracts" && ST.reads(who.id, d.collection)), doc = kind === "doc" && mine.find(d => d.id === id), key = kind === "sample" ? "sample" : doc ? `${id}:${doc.version}` : "";
  if (key && (!deal || deal.key !== key)) { take({ contract: CONTRACT.fromText(doc ? asText(doc) : D.sample) }); deal.key = key; }
  if (deal && (key || (kind === "result" && (!deal.key || deal.key === "sample")))) return { html: checked() };
  const top = `<div><a class="back" href="#map">${ico("arrow-left")}Obligations</a>${head("Check a contract", "It stays in this browser.")}</div>`;
  return { html: `${top}<div class="split"><section class="stack" id="left"><form class="card" data-form="check"><label class="drop" for="file">${tile("upload")}<b>Drop a Word file here</b><span class="muted">or choose one: .docx, .txt, .md</span><input id="file" type="file" accept=".docx,.txt,.md"></label>
    ${field("paste", "Or paste the text", `<textarea id="paste" rows="8">${esc(draft)}</textarea>`)}<div class="acts"><button class="btn primary">${ico("file-search")}<span>Check</span></button></div></form></section>
    <section class="stack" id="right"><section class="card flush"><header class="card-head">${chip("briefcase", "Open one")}</header>${row("#check/sample", false, "Harbour Route Software", "", "A supplier's draft (sample)", tile("file-pen-line"))}${mine.map(d => row(`#check/doc/${d.id}`, false, esc(d.title), "", `Version ${d.version}`, tile("briefcase"))).join("")}</section></section></div>` };
}
function checked() {
  const { src, results, picked, seen } = deal, blocks = src.contract.blocks, plan = CONTRACT.plan(D.rules, src.contract, results, picked), edit = new Map(plan.edits.map(e => [e.at, e.cuts]));
  const ok = results.filter(r => r.status === "covered").length, after = ok + results.filter(r => picked.includes(r.id)).length, tags = i => results.filter(r => r.clauses.includes(i));
  const added = plan.section.map((t, i) => `<div class="pl${i ? "" : " h"} new"><ins>${esc(t)}</ins></div>`).join("");
  const cutUp = (t, cuts) => { let at = 0; return cuts.map(([a, b, n]) => { const x = `${esc(t.slice(at, a))}<del>${esc(t.slice(a, b))}</del>${n ? ` <ins>${esc(n)}</ins>` : ""}`; at = b; return x; }).join("") + esc(t.slice(at)); };
  const paper = blocks.map((b, i) => {
    const t = tags(i), worst = t.find(r => r.status === "conflict") || t.find(r => r.status === "partial") || t[0], on = seen && t.some(r => r.id === seen);
    return `<div class="pl${b.head ? " h" : ""}${t.length ? " hit s-" + worst.status : ""}${on ? " on" : ""}" id="pl-${i}"><p>${edit.has(i) ? cutUp(b.text, edit.get(i)) : esc(b.text)}</p>${t.length ? `<small>${esc(t.map(r => r.title).join(", "))}</small>` : ""}</div>${i === plan.after ? added : ""}`;
  }).join("");
  const list = results.map(r => { const [i, tone, word] = HELD[r.status], can = r.status !== "covered"; return `<li class="${r.id === seen ? "on" : ""}">${can ? `<input type="checkbox" id="fix-${r.id}" data-fix="${r.id}"${picked.includes(r.id) ? " checked" : ""} aria-label="Change: ${esc(r.title)}">` : `<span class="okay">${ico("check")}</span>`}<button type="button" class="see" id="see-${r.id}" data-do="see" data-id="${r.id}" aria-pressed="${r.id === seen}"><b>${esc(r.title)}</b><small>${esc(r.lacks.length ? "Lacks " + r.lacks.join(" and ") : r.label)}</small></button><span class="badge ${tone}">${ico(i)}${word}</span></li>`; }).join("");
  return `<div><a class="back" href="#check">${ico("arrow-left")}Check another</a>${head(esc(src.contract.title), deal.file ? esc(deal.file) : "", "")}</div>
    ${split(`<article class="card paper">${paper}</article>`, `<section class="card hero"><div class="hero-body">${ring(100 * ok / results.length, `${ok}<small>/${results.length}</small>`, "covered", "", 100 * after / results.length)}<div><h2 class="title">${ok === results.length ? "Nothing to change" : picked.length ? `${after} of ${results.length} with ${many(picked.length, "change")}` : `${ok} of ${results.length} covered`}</h2><p class="muted">GDPR Articles 28(3) and 33(2)</p></div></div>
      ${ok === results.length ? "" : `<div class="acts">${btn("contractword", "Word with tracked changes", "", !picked.length, {}, "download")}</div>`}</section>
      <section class="card"><header class="card-head">${chip("list-checks", "What it must contain")}<span class="end">${link("GDPR-article-28-3", "The law")}</span></header><ul class="musts">${list}</ul></section>`, { cls: "flip", l: "The contract", r: "Result" })}`;
}

/* ------------------------------------------------------------ AI systems */
const CLASS = D.rules.classes, LEVEL = { outside: 0, minimal: 1, exempt: 1, transparency: 2, high: 3, prohibited: 4 };
const answerText = (q, v) => (Array.isArray(v) ? v : [v]).map(x => x === "unsure" ? "Not sure" : (ST.Q[q].options.find(o => o[0] === x) || ["", x])[1]).join(", ");
const className = r => r.class === "open" ? "Not decided yet" : CLASS[r.class];
function ladder(r) {
  const maybe = r.class === "open" ? r.possible.map(c => LEVEL[c]) : [];
  return `<div class="ladder l${LEVEL[r.class] || 0}" role="img" aria-label="${esc(r.class === "open" ? "Could still be: " + r.possible.map(c => CLASS[c]).join(", ") : CLASS[r.class])}">${[1, 2, 3, 4].map(n => `<i${maybe.includes(n) ? ' class="maybe"' : ""} data-tip="${["Minimal risk", "Transparency duties", "High risk", "Prohibited"][n - 1]}"></i>`).join("")}</div>`;
}
function systems(id) {
  const mine = S.assessments.filter(a => ST.sees(who.id, a.owner)), a = mine.find(x => x.id === id);
  if (a) return { html: `<div><a class="back" href="#systems">${ico("arrow-left")}AI systems</a>${head(esc(a.name), "", stat(a.status))}</div>` + split(`<div class="only-narrow">${ruling(a)}</div>${questionnaire(a)}`, `<div class="only-wide">${ruling(a)}</div>${verdict(a)}`, { l: "Questions", r: "Result" }) };
  const cards = mine.map(x => { const r = ST.result(S, x), done = r.visible.length - r.unanswered.length, own = r.duties.filter(d => d.status === "met").length;
    return `<a class="card sys" href="#systems/${x.id}"><span class="top">${tile("bot")}<span><h2>${esc(x.name)}</h2></span>${stat(x.status)}</span><p>${esc(x.purpose || "No description yet")}</p><span class="lad"><span>${esc(className(r))}</span>${ladder(r)}</span><span class="foot-line">${face(x.owner, true)}${esc(name(x.owner))}<span class="push">${r.class === "open" || r.unanswered.length ? `${done} of ${r.visible.length} answered` : `${own} of ${many(r.duties.length, "duty", "duties")} covered`}</span></span></a>`; }).join("");
  const all = new Map();
  mine.forEach(x => ST.result(S, x).duties.forEach(d => { const k = d.text + d.ref; if (!all.has(k)) all.set(k, Object.assign({ of: [] }, d)); all.get(k).of.push(x); }));
  const weight = d => d.status === null ? 3 : d.status === "met" ? 4 : ORDER.indexOf(d.status);
  const duties = [...all.values()].sort((x, y) => weight(x) - weight(y)).map(d => [`<b>${esc(d.text)}</b><small><a href="#read/${ref(d.ref)}">${esc(refLabel(d.ref))}</a></small>`, d.of.map(x => `<a class="badge" href="#systems/${x.id}">${esc(x.name)}</a>`).join(" "), d.status ? ST.can(who.id, "obligations.read") ? `<a href="#map/${d.obligation}">${stat(d.status)}</a>` : stat(d.status) : `<span class="badge">Not tracked</span>`]);
  return { html: `${head("AI systems", "", btn("newsystem", "Add a system", "primary", false, {}, "plus"))}${id ? note("That system isn't here, or your role can't open it.") : ""}${mine.length ? `<div class="grid g3">${cards}</div>${duties.length ? tcard("list-checks", "Duties", ["Duty", "Because of", "In your documents"], duties) : ""}` : `<div class="card">${empty("You have no AI systems yet.", "", "bot")}</div>`}` };
}
const PART = ["bot", "sliders-horizontal", "users", "lock"];
function questionnaire(a) {
  const r = ST.result(S, a), edit = ST.mayEdit(who.id, a.owner), off = edit ? "" : " disabled", rests = new Set(r.rests_on.map(x => x.id));
  const clauses = S.docs.filter(d => ST.reads(who.id, d.collection)).flatMap(d => d.clauses), groups = [];
  r.visible.forEach(id => {
    const q = ST.Q[id], v = a.facts[id], ev = a.evidence[id];
    const has = x => Array.isArray(v) ? v.includes(x) : v === x, long = q.options.length > 4;
    const opts = q.options.concat([["unsure", "Not sure"]]).map(([x, t]) => `<label class="opt"><input type="${q.many ? "checkbox" : "radio"}" name="f-${id}" id="f-${id}-${x}" data-answer="${id}" value="${x}"${has(x) ? " checked" : ""}${off}><span>${esc(t)}</span></label>`).join("");
    const held = ev && ev.clause && !ST.reads(who.id, ST.collection(S, ev.clause)), need = rests.has(id) && !ev;
    const evid = v === undefined || (!ev && !edit) ? "" : `<details class="evid${need ? " need" : ""}"${need ? " open" : ""}><summary>${ico(need ? "circle-alert" : ev ? "circle-check" : "circle-dashed")}${need ? "Evidence needed to sign" : ev ? `Evidence: ${esc(held ? "a clause your team can't read" : clip(ev.clause ? lab(ev.clause) : ev.note, 60))}` : "Add evidence"}</summary><div class="two">${field(`e-${id}-c`, "Clause", `<select id="e-${id}-c" data-evidence="${id}" data-part="clause"${off}><option value="">None</option>${held ? `<option selected value="${esc(ev.clause)}">A clause your team can't read</option>` : ""}${clauses.map(c => `<option value="${c.id}"${ev && ev.clause === c.id ? " selected" : ""}>${esc(show(c.label))} ${esc(clip(body(c.text), 60))}</option>`).join("")}</select>`)}${field(`e-${id}-n`, "Note", `<input id="e-${id}-n" data-evidence="${id}" data-part="note" maxlength="1000" value="${esc(ev ? ev.note : "")}"${off}>`)}</div></details>`;
    const html = `<fieldset${r.open_on === id ? ' class="next"' : ""}><legend>${esc(q.q)} <a href="#read/${ref(q.ref)}" class="prov">${esc(refLabel(q.ref))}</a></legend><div class="opts${long ? " long" : ""}">${opts}</div>${evid}</fieldset>`;
    if (!groups.length || groups[groups.length - 1][0] !== q.part) groups.push([q.part, ""]);
    groups[groups.length - 1][1] += html;
  });
  const done = r.visible.length - r.unanswered.length;
  return card("bot", "The system", `<div class="fields">${field("sname", "Name", `<input id="sname" data-system="name" maxlength="120" value="${esc(a.name)}"${off}>`)}${field("spurpose", "What it does", `<input id="spurpose" data-system="purpose" maxlength="1000" value="${esc(a.purpose)}"${off}>`)}${meter(100 * done / r.visible.length, "", `${done} of ${r.visible.length} questions answered`)}</div>`, `<span class="muted small num">${done} of ${r.visible.length} answered</span>`)
    + groups.map(([t, inner], i) => card(PART[i] || "list-checks", esc(t), inner)).join("");
}
/* A question may name a whole article or annex; its first provision is the one to open. */
const ref = r => ST.law[r] ? r : (D.law.find(c => c.id.startsWith(r + "-")) || { id: r }).id;
const refLabel = r => ST.law[r] ? ST.law[r].label : r === "AIAct-annex-III" ? "AI Act Annex III" : ST.law[ref(r)] ? ST.law[ref(r)].label.replace(/\([^)]*\)$/, "") : r;
function ruling(a) {
  const r = ST.result(S, a), why = ST.signBlock(S, who.id, a), rows = r.duties, covered = rows.filter(d => d.status === "met").length;
  return `<section class="card hero"><span class="badge">${a.signed_by && a.status === "signed" ? `${ico("check")}Signed by ${esc(name(a.signed_by))}, ${day(a.signed_at)}` : `Revision ${a.revision}`}</span><h2 class="title">${esc(className(r))}</h2>${r.class === "open" ? `<p class="muted">Could still be</p><p class="maybes">${r.possible.map(c => `<span class="badge">${esc(CLASS[c])}</span>`).join("")}</p>` : rows.length ? `<p class="muted">${covered} of ${many(rows.length, "duty", "duties")} covered by your documents</p>` : ""}
    <div class="acts">${btn("sign", "Sign", "", !!why, { id: a.id }, "clipboard-check")}${why ? `<span class="muted">${esc(why)}</span>` : ""}</div></section>`;
}
function verdict(a) {
  const r = ST.result(S, a), rows = r.duties;
  return `${a.reopened && a.status !== "signed" ? note(a.reopened.map(x => `<p>${link(x.ref, show(x.label))} ${esc(x.what)}${D.law_was[x.ref] ? " (sample correction)" : ""} after ${a.signed_by ? esc(name(a.signed_by)) + " signed" : "this was signed"}.</p>`).join("")) : ""}
    ${rows.length ? card("list-checks", "Duties", rows.map(d => `<div class="duty"><span>${esc(d.text)}<small><a href="#read/${ref(d.ref)}">${esc(refLabel(d.ref))}</a></small></span>${d.status ? ST.can(who.id, "obligations.read") ? `<a href="#map/${d.obligation}">${stat(d.status)}</a>` : stat(d.status) : `<span class="badge">Not tracked</span>`}</div>`).join("") + `<p class="muted small">Not legal advice. Dates of application aren't tracked.</p>`) : ""}
    ${r.rests_on.length ? card("split", "Rests on", r.rests_on.map(x => `<div class="duty"><span>${esc(ST.Q[x.id].q)}<b class="sub">${esc(answerText(x.id, a.facts[x.id]))}</b><small class="muted">Otherwise: ${x.leads.map(c => esc(CLASS[c])).join("; ")}</small></span></div>`).join("")) : ""}
    ${a.history.length || (a.signed_by && a.status !== "signed") ? card("history", "Signed before", `<ol class="when">${(a.signed_by && a.status !== "signed" ? [a] : []).concat(a.history.slice().reverse()).map(h => `<li>${esc(CLASS[h.signed_class])}<small>Revision ${h.revision}, ${esc(name(h.signed_by))}, ${day(h.signed_at)}</small></li>`).join("")}</ol>`) : ""}`;
}

/* ------------------------------------------------------------ breaches */
const DID = { reported: "Reported", changed: "Updated", notify: "Authority notified", complete: "Remaining information sent", people: "People told", close: "Closed" };
const FIELD = { title: "title", aware_at: "time of awareness", processor: "processor", processor_aware_at: "processor's time", nature: "what happened", subjects: "who is affected", subjects_n: "number of people", records: "data", records_n: "number of records", contact: "contact point", consequences: "consequences", measures: "measures", risk: "risk", exempt: "exception", risk_reason: "reason", delay_reason: "reasons for the delay" };
const RISK = { none: ["Risk unlikely", "good"], risk: ["Risk", "warn"], high: ["High risk", "bad"] };
function breaches(id) {
  const mine = S.breaches.filter(b => ST.sees(who.id, b.by)).sort((x, y) => (x.status === "closed") - (y.status === "closed") || x.facts.aware_at - y.facts.aware_at), b = mine.find(x => x.id === id), t = now();
  if (b) return { html: `<div><a class="back" href="#breaches">${ico("arrow-left")}Breaches</a>${head(esc(b.facts.title), "", stat(b.status))}</div>` + split(facts(b), clock(b), { cls: "flip", l: "Facts", r: "Clock" }) };
  const cards = mine.map(x => { const v = ST.breach(S, x, t), n = v.steps.find(s => s.id === "notify"), left = (n.due - t) / 3600, over = n.state === "overdue", gaps = v.missing.length, risk = RISK[x.facts.risk], done = v.steps.filter(s => ["done", "late", "not needed"].includes(s.state)).length, all = v.steps.filter(s => s.id !== "policy").length;
    const dial = x.status === "closed" ? ring(100, ico("check"), "closed", "light ok") : n.state === "due" ? ring(100 * (72 - left) / 72, `${hrs(left)} h`, "left", "light") : over ? ring(100, `${hrs(left)} h`, "late", "light over") : ring(100 * done / all, `${done}/${all}`, "steps", "light ok");
    return `<a class="card sys" href="#breaches/${x.id}"><span class="case">${dial}<span class="grow"><h2>${esc(x.facts.title)}</h2><p>Aware ${stamp(x.facts.aware_at)}</p></span></span><span class="foot-line">${face(x.by, true)}${esc(name(x.by))}<span class="flow push">${risk ? `<span class="badge ${risk[1]}">${risk[0]}</span>` : `<span class="badge">Risk not assessed</span>`}${x.status !== "closed" && gaps ? `<span class="badge warn">${many(gaps, "gap")}</span>` : ""}</span></span></a>`; }).join("");
  const lanes = mine.map(x => { const n = notifyOf(x, t), stop = x.done.notify || x.done.close || t, h = Math.max(0, (stop - x.facts.aware_at) / 3600); return [x, h, n.state === "overdue" || n.state === "late" ? "bad" : x.done.notify || x.done.close ? "good" : ""]; }), top = Math.max(84, Math.min(400, ...lanes.map(l => l[1] + 12)));
  const race = `<div class="race"><div class="ln axis"><span></span><span class="lane"><em data-x="${(7200 / top).toFixed(2)}">72 h</em></span><span></span></div>${lanes.map(([x, h, tone]) => `<div class="ln"><b>${esc(x.facts.title)}</b><span class="lane">${meter(Math.min(100, 100 * h / top), tone, `${x.facts.title}: ${span(h)}`)}<span class="lim" data-x="${(7200 / top).toFixed(2)}"></span></span><span class="muted num">${x.done.notify ? "notified after " : x.done.close ? "closed after " : ""}${span(h)}</span></div>`).join("")}</div>`;
  return { html: `${head("Breaches", "", btn("newbreach", "Report a breach", "primary", false, {}, "plus"))}${id ? note("That case isn't here, or your role can't open it.") : ""}${mine.length ? `<div class="grid g3">${cards}</div>${card("gauge", "Time since you became aware", race)}` : `<div class="card">${empty("You haven't reported a breach.", "", "siren")}</div>`}` };
}
const local = t => { if (!t) return ""; const d = new Date(t * 1000); return new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); };
function facts(b) {
  const f = b.facts, shut = b.status === "closed" || !ST.mayEdit(who.id, b.by), off = shut ? " disabled" : "", lead = ST.can(who.id, "review.decide") && !shut;
  const line = (k, l, extra) => field("b-" + k, l, `<input id="b-${k}" data-fact="${k}" value="${esc(f[k])}" maxlength="4000"${extra || ""}${off}>`), area = (k, l) => field("b-" + k, l, `<textarea id="b-${k}" data-fact="${k}" rows="3" maxlength="4000"${off}>${esc(f[k])}</textarea>`);
  const count = (k, l) => line(k, l, ' type="number" min="0" step="1" inputmode="numeric"'), time = (k, l) => field("b-" + k, l, `<input type="datetime-local" id="b-${k}" data-fact="${k}" value="${local(f[k])}" max="${local(now())}"${k === "aware_at" && b.done.notify !== undefined ? " disabled" : off}>`);
  const radio = (k, xs, ok, long) => `<div class="opts${long ? " long" : ""}">${xs.map(([v, t]) => `<label class="opt"><input type="radio" name="b-${k}" id="b-${k}-${v || "none"}" data-fact="${k}" value="${v}"${(f[k] || "") === v ? " checked" : ""}${ok ? "" : " disabled"}><span>${esc(t)}</span></label>`).join("")}</div>`;
  const contracts = S.docs.filter(d => d.collection === "contracts"), late = now() > f.aware_at + 72 * 3600;
  return card("clock", "When", `<div class="fields">${field("b-title", "Title", `<input id="b-title" data-fact="title" maxlength="200" value="${esc(f.title)}"${off}>`)}
    <div class="two">${time("aware_at", "We became aware")}${field("b-processor", "Processor", `<select id="b-processor" data-fact="processor"${off}><option value="">None</option>${contracts.map(d => `<option value="${d.id}"${f.processor === d.id ? " selected" : ""}>${esc(ST.reads(who.id, "contracts") ? d.title : "Vendor contract")}</option>`).join("")}</select>`)}</div>
    ${f.processor ? time("processor_aware_at", "The processor became aware") : ""}</div>`)
    + card("scroll-text", "What happened", `<div class="fields">${area("nature", "What happened")}<div class="two">${line("subjects", "Who is affected")}${count("subjects_n", "How many people")}${line("records", "Which data")}${count("records_n", "How many records")}</div>${area("consequences", "Likely consequences")}${area("measures", "Measures taken or planned")}${line("contact", "Contact point")}</div>`)
    + card("gauge", "Risk", `<fieldset><legend>Risk to the people affected <a class="prov" href="#read/GDPR-article-33-1">GDPR Article 33(1)</a></legend>${radio("risk", [["", "Not assessed"], ["none", "Unlikely"], ["risk", "A risk"], ["high", "A high risk"]], lead)}${lead || shut ? "" : `<p class="muted small">The compliance lead assesses the risk.</p>`}</fieldset>
    ${f.risk === "none" ? area("risk_reason", "Why a risk is unlikely") : ""}
    ${f.risk === "high" ? `<fieldset><legend>An exception applies <a class="prov" href="#read/${ref("GDPR-article-34-3")}">GDPR Article 34(3)</a></legend>${radio("exempt", [["", "No"], ["a", "The data was unreadable, such as encrypted"], ["b", "Later measures removed the high risk"], ["c", "Telling each person takes disproportionate effort, so a public notice instead"]], lead, true)}</fieldset>` : ""}
    ${late && f.risk !== "none" && b.done.notify === undefined || f.delay_reason ? area("delay_reason", "Reasons for the delay") : ""}`);
}
let draftOf = "notification";
const STEP = { done: ["check", "good"], late: ["check", "warn"], due: ["clock", "info"], overdue: ["triangle-alert", "bad"], waiting: ["circle-dashed", "off"], "not needed": ["x", "off"] };
function clock(b) {
  const t = now(), v = ST.breach(S, b, t), f = b.facts, n = v.steps.find(s => s.id === "notify"), lead = ST.can(who.id, "review.decide");
  const H = x => (x - f.aware_at) / 3600, end = Math.max(84, Math.min(H(t) + 12, 400), v.policy && f.risk !== "none" ? v.policy + 14 : 0), at = h => Math.max(0, Math.min(100, 100 * h / end)).toFixed(2);
  const big = b.status === "closed" ? "Closed" : n.state === "not needed" ? "No notification needed" : n.state === "due" ? `${span((n.due - t) / 3600)} left` : n.state === "overdue" ? `Overdue by ${span((t - n.due) / 3600)}` : `Notified ${n.state === "late" ? "late, " : ""}after ${span(H(n.at))}`;
  const marks = [["first", 0, "Aware"], ["", 72, "72 h"]].concat(v.policy && v.policy > 72 && f.risk !== "none" ? [["", v.policy, "Your policy"]] : []);
  const doing = { notify: "Record as notified", complete: "Record as sent", people: "Record as told", record: "Close the case" };
  const next = v.steps.find(s => ["due", "overdue"].includes(s.state) && doing[s.id]), act = next && (next.id === "record" ? "close" : next.id);
  const drafts = { notification: ["For the authority", v.notification], letter: ["For the people affected", v.letter], log: ["Log", null] }, rows = drafts[draftOf][1];
  return `<section class="card hero"><span class="badge">${ico("clock")}${n.state === "due" || n.state === "overdue" ? `Tell the authority by ${stamp(n.due)}` : `Aware ${stamp(f.aware_at)}`}</span><h2 class="value num">${esc(big)}</h2>
    <div class="track" role="img" aria-label="${esc(`${span(H(t))} since you became aware; the limit is 72 hours${marks[2] ? `; your policy says ${Math.round(v.policy)}` : ""}`)}"><div class="bar"><i data-w="${at(n.at ? H(n.at) : H(t))}"></i></div>${marks.map(([k, h, l]) => `<span class="mk ${k}${at(h) > 80 ? " end" : ""}" data-x="${at(h)}"><em>${esc(l)}</em></span>`).join("")}</div>
    ${act && b.status !== "closed" ? `<div class="acts">${btn("breach", doing[next.id], "", !lead || !!v.blocked[act], { id: b.id, act }, "check")}<span class="muted">${esc(lead ? v.blocked[act] : "The compliance lead does this.")}</span></div>` : ""}</section>
    ${marks[2] ? note(`Your policy allows ${Math.round(v.policy)} hours, which is later than the law. ${ST.can(who.id, "obligations.read") ? `<a href="#map/breach-authority">See the change</a>` : ""}`) : ""}
    ${card("list-checks", "Steps", `<ol class="steps">${v.steps.filter(s => s.id !== "policy").map(s => `<li>${tile(...STEP[s.state])}<div><b>${esc(s.title)}</b>${s.ref ? `<small><a href="#read/${ref(s.ref)}">${esc(refLabel(s.ref))}</a>${s.at ? `, ${stamp(s.at)}` : s.due ? `, by ${stamp(s.due)}` : s.id === "people" && s.state === "due" ? ", without undue delay" : ""}</small>` : ""}</div>${stat(s.state)}</li>`).join("")}</ol>`)}
    ${card("send", "Drafts", `<div class="seg" role="group" aria-label="Drafts">${Object.entries(drafts).map(([k, [l]]) => `<button type="button" data-do="draft" data-to="${k}" aria-pressed="${k === draftOf}">${l}</button>`).join("")}</div>
    ${rows ? `<dl class="draft">${rows.map(([l, x]) => `<div><dt>${esc(l)}</dt><dd class="${x ? "" : "gap"}">${x ? esc(x) : "Missing"}</dd></div>`).join("")}</dl><div class="acts">${btn("copy", "Copy text", "", false, { id: b.id }, "copy")}</div>`
      : `<ol class="when">${b.log.slice().reverse().map(e => `<li>${esc(DID[e.what])}${e.fields.length ? `: ${esc(e.fields.map(x => FIELD[x]).join(", "))}` : ""}<small>${esc(name(e.by))}, ${stamp(e.at)}</small></li>`).join("")}</ol>`}`, "", "drafts")}`;
}

/* ------------------------------------------------------------ sources */
const sTabs = on => seg("Sources", [["#docs", "Library", on === "docs"], ["#changes", "Changes", on === "changes", D.changes.length]]);
function contents(id) {
  const cur = id && ST.law[id], q = filter.trim();
  if (q.length > 1) {
    const flat = S.docs.filter(d => ST.reads(who.id, d.collection)).flatMap(d => d.clauses), t = q.toLowerCase();
    const xs = flat.filter(c => (show(c.label) + c.text).toLowerCase().includes(t)).concat(D.law.filter(c => (c.label + " " + c.title + " " + c.text).toLowerCase().includes(t))), part = x => { const i = x.text.toLowerCase().indexOf(t); return i < 0 ? esc(clip(x.text, 110)) : `${i > 40 ? "…" : ""}${esc(x.text.slice(Math.max(0, i - 40), i))}<mark>${esc(x.text.slice(i, i + t.length))}</mark>${esc(x.text.slice(i + t.length, i + t.length + 70))}…`; };
    return xs.length ? `<p class="group" role="status">${many(xs.length, "passage")}</p>${xs.slice(0, 60).map(c => row(`#read/${c.id}`, c.id === id, esc(show(c.label)), "", part(c))).join("")}${xs.length > 60 ? `<p class="group">The first 60 are shown.</p>` : ""}` : empty("No passage has these words.", "", "file-search");
  }
  const docs = Object.entries(D.collections).filter(([k]) => k !== "eu-law").map(([k, c]) => `<h2 class="group">${esc(c.title)}</h2>${ST.reads(who.id, k) ? S.docs.filter(d => d.collection === k).map(d => row(`#read/${d.clauses[0].id}`, d.clauses.some(x => x.id === id), esc(d.title), "", `Version ${d.version}, ${esc(name(d.owner))}`, tile(from(d.clauses[0].id)))).join("") : `<div class="row">${tile("lock")}<span class="rm"><small>${esc(P().team)} can't read these.</small></span></div>`}`).join("");
  const law = ["GDPR", "AI Act"].map(reg => {
    const groups = new Map();
    D.law.filter(c => c.regulation === reg).forEach(c => { const g = c.kind === "recital" ? "Recitals" : c.kind === "annex" ? "Annexes" : c.chapter.split(" / ")[0], k = c.kind + c.number; if (!groups.has(g)) groups.set(g, new Map()); if (!groups.get(g).has(k)) groups.get(g).set(k, c); });
    const on = c => cur && cur.regulation === reg && cur.kind === c.kind && cur.number === c.number;
    return `<h2 class="group">${reg}</h2>${[...groups].map(([g, m]) => { const xs = [...m.values()]; return `<details class="toc"${xs.some(on) ? " open" : ""}><summary>${esc(g)}${ico("chevron-down")}</summary>${g === "Recitals" ? `<p class="nums-list">${xs.map(c => `<a href="#read/${c.id}"${on(c) ? ' aria-current="true"' : ""}>${esc(c.number)}</a>`).join("")}</p>` : xs.map(c => row(`#read/${c.id}`, on(c), `${c.kind === "annex" ? "Annex" : "Article"} ${esc(c.number)}`, "", esc(c.title))).join("")}</details>`; }).join("")}`;
  }).join("");
  return docs + law;
}
function sources(id) {
  const at = id || S.docs.find(d => ST.reads(who.id, d.collection)).clauses[0].id;
  return { deep: !!id, focus: true, html: head("Sources", "", sTabs("docs")) + listed({ back: "#docs", deep: !!id }, `<section class="card flush"><div class="pad"><label class="sr" for="find">Find in the texts</label><div class="search">${ico("search")}<input id="find" type="search" autocomplete="off" placeholder="Find in the texts" value="${esc(filter)}"></div></div><div id="toc">${contents(at)}</div></section>`, reader(at)) };
}
function changes(id) {
  const xs = D.changes, c = xs.find(x => x.id === id) || xs[0];
  const hit = D.svc.answers.filter(a => a.citations.some(x => x.id === c.id) && ["stale", "rejected"].includes(S.answers[a.key].status)), fl = S.flags.filter(f => f.provision === c.id), sy = S.assessments.filter(a => ST.sees(who.id, a.owner) && (a.reopened || []).some(x => x.ref === c.id)), ob = D.rules.obligations.filter(o => o.provision === c.id);
  const reopened = hit.filter(a => ST.can(who.id, "review.read") || a.user === who.id).map(a => [`#review/${a.key}`, a.question, S.answers[a.key].status, "message-circle-question-mark", "Answer"]).concat(fl.filter(f => ST.reads(who.id, ST.collection(S, f.clause))).map(f => [`#read/${f.clause}`, lab(f.clause), f.status === "open" ? "recheck" : "resolved", "file-text", "Clause"]), sy.map(a => [`#systems/${a.id}`, a.name, a.status, "bot", "AI system"]), ST.can(who.id, "obligations.read") ? ob.map(o => [`#map/${o.id}`, o.title, ST.statuses(S)[o.id], "shield-check", "Obligation"]) : []);
  return { deep: !!id, html: head("Sources", "", sTabs("changes")) + listed({ back: "#changes", deep: !!id }, `<section class="card flush">${xs.map(x => row(`#changes/${x.id}`, x === c, esc(x.label), "", `${esc(x.at)}, ${esc(x.what)}`, tile(x.law ? "landmark" : "file-pen-line"))).join("")}</section>`,
    `<section class="card"><header class="rhead">${tile(c.law ? "landmark" : "file-pen-line")}<div><h2 class="title">${esc(c.label)}</h2><p>${esc(c.title)}</p></div><a class="btn sm" href="#read/${esc(c.open)}"><span>Open the text</span>${ico("arrow-right")}</a></header><div class="stack">${c.parts.map(([a, b]) => `<div class="quote">${tracked(a, b, true)}</div>`).join("")}</div><p class="foot-line">${ico("clock")}${esc(c.what)}, ${esc(c.at)}</p></section>
      ${c.law ? card("refresh-cw", "What it reopened", reopened.length ? reopened.map(([h, l, s, i, k]) => row(h, false, esc(l), stat(s), k, tile(i))).join("") : empty("Nothing you can see rests on it."), "", "flush") : ""}`) };
}

/* ------------------------------------------------------------ admin */
const ADMIN = [["admin/access", "Access", 1], ["admin/audit", "Audit log", 1], ["admin/jobs", "Jobs", 1], ["admin/settings", "Settings", 1], ["eval", "Accuracy"], ["chunking", "Chunking"], ["api", "API"]];
const CAN = { ask: "Ask", read: "Read", "review.read": "Read the review queue", "review.decide": "Decide on answers and sign", "corpus.check": "Check EUR-Lex", "documents.ingest": "Add documents", "obligations.read": "Open the obligation map", "ops.read": "Read jobs and audit log",
  "errors.manage": "Handle failed jobs", "settings.edit": "Change settings", "keys.manage": "Issue API keys", export: "Export", "worker.run": "Run jobs now" };
const table = (head, rows, cls) => `<div class="scroll" tabindex="0"><table class="${cls || ""}">${head ? `<thead><tr>${head.map(h => `<th>${esc(h)}</th>`).join("")}</tr></thead>` : ""}<tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
const tcard = (icon, title, ...t) => card(icon, title, table(...t), "", "flush");
function admin(sec) {
  const V = D.svc, key = ADMIN.some(a => a[0] === sec) ? sec : "admin/access", locked = ADMIN.find(a => a[0] === key)[2] && !ST.can(who.id, "ops.read");
  const top = head("Admin", "", btn("reset", "Reset demo", "", false, {}, "rotate-ccw")) + `<div>${seg("Admin", ADMIN.map(([h, t]) => ["#" + h, t, h === key]))}</div>`;
  if (locked) return { html: `${top}<div class="card">${empty("Your role can't open this.", asMira(), "lock")}</div>` };
  const where = x => esc(x.replace(":", " ").replace("recital-", "recital ").replace("annex-", "Annex "));
  const pct = x => Math.round(x * 100) + "%", yes = `<span class="badge good">${ico("check")}<span class="sr">yes</span></span>`, no = `<span class="muted" aria-label="no">–</span>`;
  const views = {
    "admin/access": () => `<div class="grid g2">${tcard("lock", "Who can read what", ["Collection", "Teams"], Object.values(D.collections).map(c => [`<b>${esc(c.title)}</b>`, c.teams.includes("*") ? `<span class="badge good">Everyone</span>` : c.teams.map(t => `<span class="badge">${esc(t)}</span>`).join(" ")]))}${tcard("key-round", "API keys", ["Person", "Key", "State"], V.keys.map(k => [`<b>${esc(name(k.user))}</b><small>${esc(k.label)}</small>`, `<code>${esc(k.id)}</code>`, stat(k.revoked ? "revoked" : "active")]))}</div>${tcard("users", "Who can do what", ["Action"].concat(V.roles.roles), Object.entries(V.roles.actions).map(([a, r]) => [`<b>${esc(CAN[a] || a)}</b>`].concat(r.map(x => x ? yes : no))))}`,
    "admin/audit": () => `${S.log.length ? tcard("history", "In this browser", ["When", "Who", "Action"], S.log.slice(0, 40).map(e => [`<span class="num">${stamp(e.at)}</span>`, `<b>${esc(name(e.actor))}</b>`, `<code>${esc(e.action)}</code>`, esc(lab(e.target.replace(/^clause:/, "")))])) : ""}${card("scroll-text", "Sample week", table(["When", "Who", "Action", "On", "Hash"], V.audit.map(e => [`<span class="num">${esc(e.at)}</span>`, `<b>${esc(name(e.actor))}</b>`, `<code>${esc(e.action)}</code>${e.detail && e.detail.why ? `<small>${esc(e.detail.why)}</small>` : ""}`, esc(e.target || ""), `<code class="nb">${esc(e.hash)}</code>`])), V.verify.ok ? `<span class="badge good">${ico("check")}Chain intact</span>` : `<span class="badge bad">Chain broken</span>`, "flush")}`,
    "admin/jobs": () => `<div class="grid g2">${tcard("activity", "Jobs", ["Kind", "Done", "Retried"], V.kinds.map(k => [`<code>${esc(k.kind)}</code>`, k.done, k.retried, k.dead]), "nums")}${tcard("refresh-cw", "Retried", ["Job", "Error", "Outcome"], V.notable.filter(j => j.attempts > 1).map(j => [`<code>${esc(j.kind)}</code><small>${esc(j.at)}</small>`, esc(j.error), `${stat(j.status)}<small>attempt ${j.attempts}</small>`]))}${tcard("send", "Webhooks sent", ["Event", "When", "State"], V.deliveries.map(d => [`<code>${esc(d.event)}</code>`, esc(d.at), stat(d.status === "done" ? "delivered" : d.status)]))}<div class="stack">${tcard("webhook", "Webhooks received", ["Event", "When", "Note"], V.inbound.map(e => [`<code>${esc(e.action)}</code>`, esc(e.at), esc((e.detail && e.detail.why) || (e.action === "document.duplicate" ? "same event, handled once" : ""))]))}${tcard("plug", "Connections", ["System", "Mode"], V.integrations.map(a => [`<b>${esc(a.name)}</b>`, `<span class="badge">${esc(a.mode)}</span>`]))}</div></div>`,
    "admin/settings": () => tcard("sliders-horizontal", "Settings", ["Setting", "Value", "Allowed"], V.settings.map(x => [`<code>${esc(x.key)}</code>`, `<b>${esc(x.value === "" ? "" : JSON.stringify(x.value).replace(/^"|"$/g, ""))}</b>`, `<span class="muted">${esc(x.allowed === null ? (x.type === "bool" ? "true or false" : x.type) : Array.isArray(x.allowed) ? (x.type === "str" ? x.allowed.join(", ") : x.allowed.join(" to ")) : "starts with " + x.allowed)}</span>`])),
    eval: () => { const pick = (m, s) => D.reports.find(r => r.mode === m && r.split === s), W = D.wseval, qs = pick("hybrid", "questions").rows.concat(pick("hybrid", "held_out").rows);
      const chart = (split, title) => card("gauge", title, `<div class="meters">${[["bm25", "Keywords"], ["dense", "Meaning"], ["hybrid", "Both, in use"]].map(([m, t]) => { const s = pick(m, split).summary; return `<div><h3>${t}</h3>${[["hit@5", "Top five", ""], ["hit@1", "First", "good"]].map(([k, l, tone]) => `<div class="meter"><span class="muted">${l}</span>${meter(100 * s[k], tone, `${t}, ${l.toLowerCase()}: ${pct(s[k])}`)}<b>${pct(s[k])}</b></div>`).join("")}</div>`; }).join("")}</div>`);
      return `<div class="grid g2">${chart("held_out", "Held-out questions")}${chart("questions", "Tuning questions")}</div>${tcard("lock", "Your documents and team access", ["Team", "Question", "Must"], W.rows.map(r => [`<b>${esc(r.team)}</b>`, esc(r.question), r.expect ? `find ${esc(lab(r.expect))}` : `never show ${esc((D.docs.find(d => r.forbid && ("ws-" + d.id + "-").startsWith(r.forbid)) || { title: r.forbid }).title)}`, stat(r.ok ? "held" : "failed")]))}${tcard("list-checks", "Every question", ["Question", "Expected", "Found"], qs.map(r => [`<b>${esc(r.question)}</b>`, r.expected.map(where).join(", "), r.retrieved.slice(0, 3).map(where).join(", "), r["hit@5"] ? r.rank : stat("miss")]))}`; },
    chunking: () => `${tcard("landmark", "The law", ["Rule", "Example"], D.examples.map(([rule, id]) => [`<b>${esc(rule)}</b>`, `${link(id)}<small>${esc(clip(ST.text(S, id), 150))}</small>`]))}${tcard("file-text", "Your documents", ["Rule", "Example"], [["<b>One chunk per numbered clause, under its section heading</b>", link("ws-retention-3-1")], ["<b>A reference in a clause points to the provision</b>", `${link("ws-ai-use-3-1")} to ${link("AIAct-article-26-2")}`]])}`,
    api: () => `${card("code", "Run it", `<pre tabindex="0">docker compose up --build

curl -s localhost:8000/api/questions \\
  -H 'Authorization: Bearer clk_…' \\
  -H 'content-type: application/json' \\
  -d '{"question": "How long do we keep CVs?"}'</pre>`, `<a class="btn sm" href="${esc(D.repo)}" target="_blank" rel="noopener"><span>GitHub</span>${ico("external-link")}</a>`)}${tcard("webhook", "Endpoints", ["Endpoint", ""], D.api.map(([a, b]) => [`<code>${esc(a)}</code>`, esc(b)]))}`,
  };
  return { html: top + views[key]() };
}

/* ------------------------------------------------------------ frame, routing */
const NAV = [["home", "Overview", "layout-dashboard"], ["ask", "Ask", "message-circle-question-mark"], ["map", "Obligations", "shield-check"], ["systems", "AI systems", "bot"], ["breaches", "Breaches", "siren"], ["docs", "Sources", "library"]];
const HOME = { home: "home", ask: "ask", review: "ask", map: "map", check: "map", systems: "systems", breaches: "breaches", docs: "docs", read: "docs", changes: "docs", admin: "admin", eval: "admin", chunking: "admin", api: "admin" };
const parts = () => (location.hash.slice(1) || "home").split("/").map(x => { try { return decodeURIComponent(x); } catch (e) { return x; } });
$("logo").innerHTML = `<span class="mark">${ico("scale")}</span><span>Clause<small>Fernhill Logistics</small></span>`;
let last = "", lastHash = null;
function frame(home) {
  const n = { ask: ST.can(who.id, "review.read") ? openAnswers().length : 0, map: ST.can(who.id, "obligations.read") ? ST.map(S).filter(r => r.status !== "met").length : 0, breaches: S.breaches.filter(b => b.status === "open" && ST.sees(who.id, b.by)).length };
  $("nav").innerHTML = NAV.map(([h, t, i]) => `<a href="#${h}"${h === home ? ' aria-current="page"' : ""}><span class="ico">${ico(i)}</span><span>${t}</span>${n[h] ? `<span class="count">${n[h]}<span class="sr"> open</span></span>` : ""}</a>`).join("");
  $("foot").innerHTML = `<div class="persona">${face(who.id)}<span><b>${esc(P().name.split(" ")[0])}<span class="lg"> ${esc(P().name.split(" ").slice(1).join(" "))}</span></b><small>${esc(P().role)}, ${esc(P().team)}</small></span>${ico("chevron-down")}<select id="persona" aria-label="Reading as">${["mira", "jonas", "ana"].map(p => `<option value="${p}"${p === who.id ? " selected" : ""}>${esc(D.personas[p].name)}, ${esc(D.personas[p].team)}</option>`).join("")}</select></div><a class="gear" href="#admin" aria-label="Admin"${home === "admin" ? ' aria-current="page"' : ""}><span class="ico">${ico("settings")}</span><span class="tx">Admin</span></a><div class="meta"><span>Demo data, not legal advice</span><a href="${esc(D.repo)}" target="_blank" rel="noopener">GitHub</a></div>`;
}
function render() {
  let [v, a, b, c] = parts(); if (!Object.keys(HOME).includes(v)) v = "home";
  const view = { home: () => ({ html: home() }), ask: () => ask(a, b, c), review: () => review(a), map: () => mapView(a, b), check: () => checkView(a, b), systems: () => systems(a), breaches: () => breaches(a), docs: () => sources(null), read: () => sources(a), changes: () => changes(a),
    admin: () => admin("admin/" + (a || "access")), eval: () => admin("eval"), chunking: () => admin("chunking"), api: () => admin("api") }[v]();
  const at = HOME[v], M = $("main"), group = v === "read" ? "docs" : v, same = last === group + "|" + who.id, moved = location.hash !== lastHash, pane = () => document.querySelector(".pane");
  const keep = [pane() ? pane().scrollTop : 0, window.scrollY], act = document.activeElement, inside = act && M.contains(act) && act !== M, fid = act && act.id && (inside || act.id === "persona") ? act.id : null, sel = fid && act.selectionStart !== undefined && act.type !== "number" ? [act.selectionStart, act.selectionEnd] : null;
  const did = inside && act.dataset.do, href = act && act.tagName === "A" && document.querySelector(".app").contains(act) ? act.getAttribute("href") : null;
  $("tip").hidden = true;
  M.innerHTML = view.html; frame(at);
  M.classList.toggle("enter", !same);
  document.title = `${at === "admin" ? "Admin" : NAV.find(n => n[0] === at)[1]} | Clause`;
  document.querySelectorAll("[data-x]").forEach(e => { e.style.left = e.dataset.x + "%"; }); document.querySelectorAll("[data-w]").forEach(e => { e.style.width = e.dataset.w + "%"; });
  const L = $("left"), R = $("right"), wide = matchMedia("(min-width: 1101px)").matches, box = pane();
  if (box) box.scrollTop = same && (box === L || !moved) ? keep[0] : 0;
  window.scrollTo(0, moved ? 0 : keep[1]);
  const back = (fid && $(fid)) || (href && [...document.querySelectorAll(".app a")].find(x => x.getAttribute("href") === href)) || null;
  if (back) { back.focus({ preventScroll: true }); if (sel && back.setSelectionRange) try { back.setSelectionRange(sel[0], sel[1]); } catch (e) { /* this input type has no caret */ } }
  else if (inside) { const x = did && [...M.querySelectorAll("[data-do]")].find(y => y.dataset.do === did && !y.disabled); (x || M).focus({ preventScroll: true }); }
  document.querySelectorAll(".seg [aria-current], .seg [aria-pressed=true]").forEach(x => { const g = x.parentElement; if (x.offsetLeft + x.offsetWidth > g.clientWidth) g.scrollLeft = x.offsetLeft - g.clientWidth / 2 + x.offsetWidth / 2; });
  if (view.focus && moved && R && (wide || view.deep)) {
    const mark = R.querySelector("mark, .here");
    if (mark) { const r = mark.getBoundingClientRect(); if (box === R && wide) { if (r.bottom > R.getBoundingClientRect().bottom - 60) R.scrollTop += r.top - R.getBoundingClientRect().top - R.clientHeight / 3; } else if (r.bottom > innerHeight * .85) window.scrollTo(0, r.top - innerHeight / 3); }
  }
  if (moved && box === L && L && wide) { const on = L.querySelector(".row.on"); if (on) { const r = on.getBoundingClientRect(), p = L.getBoundingClientRect(); if (r.top < p.top || r.bottom > p.bottom) L.scrollTop += r.top - p.top - L.clientHeight / 3; } }
  last = group + "|" + who.id; lastHash = location.hash;
}

/* ------------------------------------------------------------ actions */
function toast(text, back, bad) { $("toast").className = "toast on" + (bad ? " bad" : ""); $("toast").innerHTML = `<span>${esc(text)}</span>${back ? btn("undo", "Undo", "") : ""}<button type="button" class="btn" data-do="dismiss" aria-label="Close">${ico("x")}</button>`; }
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
  skip: () => $("main").focus(),
  persona: d => { who.id = d.to; store.set("clause.persona", who.id); hush(); render(); },
  undo: () => { if (undo) { S = JSON.parse(undo); undo = null; save(); hush(); render(); $("main").focus({ preventScroll: true }); } },
  dismiss: hush,
  only: d => { only = d.to; const [, id] = parts(), row = id && ST.map(S).find(x => x.id === id); if (location.hash !== "#map" && (id === "only" || (only && (!row || row.status !== only)))) location.hash = "map"; else render(); },
  reset: () => { change(() => { S = ST.fresh(now()); }, "The demo is back to its first state."); },
  approve: d => { const n = $("note").value; change(() => ST.decide(S, who.id, d.key, true, n, now()), "Answer approved."); },
  reject: d => { const n = $("note").value; change(() => ST.decide(S, who.id, d.key, false, n, now()), "Answer rejected."); },
  accept: d => change(() => ST.accept(S, who.id, d.id, now()), "Change accepted."),
  edit: d => { editing = d.id || null; render(); if (editing) $("wording").focus(); },
  keep: d => change(() => ST.keepClause(S, who.id, d.p, now()), "Clause confirmed."),
  undoredline: d => change(() => ST.undoRedline(S, who.id, d.id, now()), "The old wording is back."),
  word: d => { const r = ST.map(S).find(x => x.id === d.id), e = ST.redline(S, r), doc = S.docs.find(x => x.id === e.document); download(`${doc.id}-redline.docx`, DOCX.build(doc, e, P().name, new Date().toISOString().slice(0, 19) + "Z"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"); },
  see: d => { deal.seen = deal.seen === d.id ? null : d.id; render(); const r = deal.results.find(x => x.id === deal.seen), at = r && (r.clauses.length ? $("pl-" + r.clauses[0]) : document.querySelector(".pl.new")); if (at) at.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); },
  contractword: () => { const c = deal.src.contract, plan = CONTRACT.plan(D.rules, c, deal.results, deal.picked); download(`${c.title.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "").slice(0, 60) || "contract"}-redline.docx`, CONTRACT.build(deal.src, plan, P().name, new Date().toISOString().slice(0, 19) + "Z"), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"); toast("Word file saved."); },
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
  if (f.dataset.form === "check") {
    draft = $("paste").value; if (draft.trim().length < 40) { toast("Choose a file or paste the contract first.", false, true); $("paste").focus(); return; }
    try { take({ contract: CONTRACT.fromText(draft) }); } catch (x) { toast(x.message, false, true); return; }
    showDeal();
  }
  if (f.dataset.form === "redline") { const t = $("wording").value; if (change(() => ST.editRedline(S, who.id, f.dataset.id, t))) { editing = null; render(); } }
});
document.addEventListener("change", e => {
  const t = e.target, d = t.dataset, [v, id] = parts();
  if (t.id === "file") { takeFile(t.files[0]); t.value = ""; return; }
  if (d.fix) { deal.picked = t.checked ? deal.results.map(r => r.id).filter(x => x === d.fix || deal.picked.includes(x)) : deal.picked.filter(x => x !== d.fix); return setTimeout(paint, 0); }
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
/* A file can be dropped anywhere on the check page; anywhere else a dropped file must not replace the app. */
["dragover", "drop"].forEach(k => document.addEventListener(k, e => {
  if (!e.dataTransfer || ![...e.dataTransfer.types].includes("Files")) return;
  e.preventDefault(); const here = parts()[0] === "check", box = document.querySelector(".drop");
  if (box) box.classList.toggle("over", k === "dragover"); if (!here) e.dataTransfer.dropEffect = "none"; else if (k === "drop") takeFile(e.dataTransfer.files[0]);
}));
document.addEventListener("dragleave", e => { const box = document.querySelector(".drop"); if (box && !e.relatedTarget) box.classList.remove("over"); });
document.addEventListener("input", e => { if (e.target.id === "find") { filter = e.target.value; $("toc").innerHTML = contents(parts()[1]); } });
document.addEventListener("keydown", e => {
  if (e.key === "Escape") return hush();
  if (e.metaKey || e.ctrlKey || e.altKey || e.target.closest("input,textarea,select")) return;
  if (e.key === "/") { const f = $("q") || $("find"); if (f) { e.preventDefault(); f.focus(); } }
  if (e.key === "j" || e.key === "k") {
    const xs = !$("left") ? [] : [...$("left").querySelectorAll(".row")], i = xs.findIndex(x => x.classList.contains("on")), n = xs[i + (e.key === "j" ? 1 : -1)], a = n && (n.tagName === "A" ? n : n.querySelector("a"));
    if (a) location.hash = a.getAttribute("href").slice(1);
  }
});
window.addEventListener("hashchange", () => { editing = null; if (undo === null) hush(); render(); });
/* A second tab saved: go on from its state, so neither one overwrites what the other did. */
window.addEventListener("storage", e => {
  if (e.key !== KEY || !e.newValue) return;
  let next; try { next = JSON.parse(e.newValue); } catch (x) { return; }
  if (next.v !== D.build) return;
  S = next; undo = null; hush();
  if (!(document.activeElement && document.activeElement.closest(".main input, .main textarea"))) paint();
});
/* The clock moves by itself, but never under someone who is typing. */
setInterval(() => { if (["breaches", "home"].includes(parts()[0]) && !document.hidden && !(document.activeElement && document.activeElement.closest(".main input, .main textarea, .main select"))) render(); }, 30000);
/* Values on charts, on hover and on focus. */
function tip(e) {
  const t = e.target.closest && e.target.closest("[data-tip]"), box = $("tip"); if (!t) { box.hidden = true; return; }
  box.textContent = t.dataset.tip; box.hidden = false;
  const r = t.getBoundingClientRect(), w = box.offsetWidth, x = r.width > 90 && e.clientX ? e.clientX : r.left + r.width / 2, y = r.width > 90 && e.clientY ? e.clientY : r.top;
  box.style.left = Math.max(8, Math.min(innerWidth - w - 8, x - w / 2)) + "px"; box.style.top = Math.max(8, y - box.offsetHeight - 8) + "px";
}
document.addEventListener("pointermove", e => { if (e.pointerType !== "touch") tip(e); }); document.addEventListener("focusin", tip); document.addEventListener("scroll", () => { $("tip").hidden = true; }, true);
render();
