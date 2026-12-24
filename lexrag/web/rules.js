/* The rules of obligations.py, redline.py, assess.py and breach.py for the browser demo. Pure functions
   over plain data; tests/test_parity.py runs both sides on the same generated cases. */
const RULES = (function () {
  const reEsc = s => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const words = t => t.split(/\s+/).filter(Boolean);

  /* ---------------------------------------------------- obligation map */
  const NUM = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, ten: 10, twelve: 12, thirty: 30 };
  const HOURS = { hour: 1, day: 24, "working day": 24 * 7 / 5, week: 168, month: 24 * 31, year: 24 * 366 };
  function periods(text) {
    const re = new RegExp("\\b(\\d+|" + Object.keys(NUM).join("|") + ")\\s+(working days?|hours?|days?|weeks?|months?|years?)\\b", "gi");
    return [...text.matchAll(re)].map(m => {
      const n = m[1].toLowerCase(), v = /^\d+$/.test(n) ? parseInt(n, 10) : NUM[n];
      return [m[0], v * HOURS[m[2].toLowerCase().replace(/s+$/, "")]];
    });
  }
  const LATE = /\b(?:of|after|from) (?:the|a) (?:personal data )?breach (?:being|is|has been) confirmed\b/i;
  const LATE_ALL = new RegExp(LATE.source, "gi");
  const has = (w, t) => new RegExp("\\b" + reEsc(w) + (w.length <= 4 ? "\\b" : "")).test(t);
  function matches(o, text) {
    const t = text.toLowerCase();
    return o.all_of.every(w => has(w, t)) && (!o.any_of.length || o.any_of.some(w => has(w, t)));
  }
  /* ws: {docs: [{id, title, collection, owner, version, clauses: [...]}], at: {clause id: when it last changed}} */
  function evaluate(R, ws, recheck, labelOf) {
    recheck = recheck || {};
    return R.obligations.map(o => {
      const row = { id: o.id, title: o.title, provision: o.provision, limit: o.limit_text, clauses: [] };
      ws.docs.forEach(d => { if (o.collections.includes(d.collection)) d.clauses.forEach(c => {
        if (!matches(o, c.text)) return;
        const stated = periods(c.text), hs = stated.map(x => x[1]);
        const worst = hs.length ? (o.min_hours ? Math.min(...hs) : Math.max(...hs)) : null;
        const ok = worst === null || ((o.max_hours === null || worst <= o.max_hours) && (o.min_hours === null || worst >= o.min_hours));
        row.clauses.push({ id: c.id, label: c.label, text: c.text, stated: stated.map(x => x[0]), hours: worst, ok, late_start: o.max_hours !== null && LATE.test(c.text), owner: d.owner });
      }); });
      row.status = !row.clauses.length ? "missing" : row.clauses.every(c => c.ok) ? "met" : "conflict";
      const bad = row.clauses.find(c => !c.ok);
      if (bad) row.why = `${bad.label} ${o.min_hours ? "states" : "allows"} ${bad.stated.join(", ")}; the law ${o.min_hours ? "asks for" : "allows"} ${o.limit_text}`;
      const when = recheck[o.provision];
      if (when !== undefined && row.status !== "missing" && row.clauses.some(c => (ws.at[c.id] || 0) < when)) {
        row.status = "recheck"; row.why = `${labelOf(o.provision)} changed on EUR-Lex after the clause was written`;
      }
      if (row.status === "missing") row.why = "no clause in the policies, contracts or procedures covers this";
      return row;
    });
  }

  /* ---------------------------------------------------- redlines */
  const SMALL = new Set("a an and as at by for in including of on or that the their them they this to well with".split(" "));
  const RANK = { met: 0, recheck: 1, missing: 2, conflict: 3 };
  const diff = (a, b) => lcs(words(a), words(b), " ");
  function marks(a, b) {
    const split = t => t.match(/[ \n\t]+|[.,;:()]|[^ \n\t.,;:()]+/g) || [], out = []; let gone = "", fresh = "";
    const parts = a ? lcs(split(a), split(b), "") : b ? [["ins", b]] : [];
    const put = (op, t) => { const l = out[out.length - 1]; if (t && l && l[0] === op) l[1] += t; else if (t) out.push([op, t]); };
    const flush = () => {
      let lead = "", tail = "";
      if (/^\s/.test(gone) && gone[0] === fresh[0]) { lead = gone[0]; gone = gone.slice(1); fresh = fresh.slice(1); }
      if (/\s$/.test(gone) && gone.slice(-1) === fresh.slice(-1)) { tail = gone.slice(-1); gone = gone.slice(0, -1); fresh = fresh.slice(0, -1); }
      put("same", lead); put("del", gone); put("ins", fresh); put("same", tail); gone = fresh = "";
    };
    parts.forEach(([op, t], i) => {
      if (op === "del") gone += t; else if (op === "ins") fresh += t;
      else if ((gone || fresh) && !t.trim() && i + 1 < parts.length) { gone += t; fresh += t; }
      else { flush(); put("same", t); }
    });
    flush();
    return out;
  }
  function lcs(x, y, glue) {
    const n = x.length, m = y.length;
    const best = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) best[i][j] = x[i] === y[j] ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
    const out = []; let i = 0, j = 0;
    const add = (op, w) => { const l = out[out.length - 1]; if (l && l[0] === op) l[1] += glue + w; else out.push([op, w]); };
    while (i < n || j < m) {
      if (i < n && j < m && x[i] === y[j]) { add("same", x[i]); i++; j++; }
      else if (i < n && (j === m || best[i + 1][j] >= best[i][j + 1])) add("del", x[i++]);
      else add("ins", y[j++]);
    }
    return out;
  }
  function hunks(a, b) {
    const out = []; let o = [], n = [], gap = [];
    diff(a, b).forEach(([op, t]) => {
      const ws = words(t);
      if (op === "same") {
        if ((o.length || n.length) && ws.length > 2) { out.push([o.join(" "), n.join(" ")]); o = []; n = []; gap = []; }
        else if (o.length || n.length) gap = ws;
      } else {
        o = o.concat(gap); n = n.concat(gap); gap = [];
        if (op === "del") o = o.concat(ws); else n = n.concat(ws);
      }
    });
    if (o.length || n.length) out.push([o.join(" "), n.join(" ")]);
    return out;
  }
  function carry(was, now, clause) {
    let text = clause;
    hunks(was, now).forEach(([a, b]) => {
      a = a.replace(/[.,;:]+$/, ""); b = b.replace(/[.,;:]+$/, "");
      if (words(a).length >= 2) { const i = text.toLowerCase().indexOf(a.toLowerCase()); if (i >= 0) text = text.slice(0, i) + b + text.slice(i + a.length); }
    });
    const letters = t => t.toLowerCase().match(/[a-z]+/g) || [];
    const have = new Set(letters(text)), old = new Set(letters(was));
    return [text, [...new Set(letters(now))].filter(w => !old.has(w) && !SMALL.has(w) && !have.has(w))];
  }
  function place(doc, heading) {
    const here = doc.clauses.filter(c => c.section.toLowerCase() === heading.toLowerCase());
    if (here.length) return [here[0].number, Math.max(...here.map(c => parseInt(c.paragraph || "0", 10))) + 1];
    return [String(Math.max(...doc.clauses.map(c => parseInt(c.number, 10))) + 1), 1];
  }
  function propose(R, ws, row, law) {
    const o = R.obligations.find(x => x.id === row.id), out = { obligation: o.id, provision: o.provision, why: [] };
    if (row.status === "missing") {
      const doc = o.home.length && ws.docs.find(d => d.id === o.home[0]);
      if (!doc || !o.wording) return null;
      const [n, p] = place(doc, o.home[1]);
      return Object.assign(out, { kind: "insert", document: doc.id, clause: `ws-${doc.id}-${n}-${p}`, heading: o.home[1], before: "", after: `${n}.${p} ${o.wording}`, why: ["no clause covers this"] });
    }
    let c, text;
    if (row.status === "conflict") {
      c = row.clauses.find(x => !x.ok); text = c.text;
      periods(text).forEach(([phrase, hours]) => {
        if ((o.max_hours !== null && hours > o.max_hours) || (o.min_hours !== null && hours < o.min_hours)) {
          text = text.split(phrase).join(o.fix);
          out.why.push(`${phrase} is ${o.max_hours !== null ? "longer" : "shorter"} than ${o.fix}`);
        }
      });
      if (LATE.test(text)) { text = text.replace(LATE_ALL, "of becoming aware of the breach"); out.why.push("the period in the law starts when you become aware, not when the breach is confirmed"); }
    } else if (row.status === "recheck" && law) {
      c = row.clauses[0];
      const [t, fresh] = carry(law[0], law[1], c.text); text = t;
      out.why.push(t !== c.text ? "carries over the change in the law" : fresh.length ? "the law gained words this clause doesn't have: " + fresh.join(", ") : "the law changed; the clause still says the same");
    } else return null;
    const doc = ws.docs.find(d => d.clauses.some(x => x.id === c.id));
    return Object.assign(out, { kind: "replace", document: doc.id, clause: c.id, heading: "", before: c.text, after: text });
  }
  function clean(text, clause) {
    const [n, p] = clause.split("-").slice(-2), body = text.replace(/\s+/g, " ").trim().replace(/^\d+\.\d+\s+/, "");
    if (body.length < 10 || body.length > 2000) throw new Error("A clause has 10 to 2000 characters.");
    return `${n}.${p} ${body}`;
  }
  function refsIn(text, lawIds) {
    const out = [];
    for (const m of text.matchAll(/Article (\d+)((?:\(\w+\))*)\s+(?:of\s+)?(?:the\s+)?(GDPR|AI Act)/g)) {
      const parts = [...m[2].matchAll(/\((\w+)\)/g)].map(x => x[1]), pre = (m[3] === "GDPR" ? "GDPR" : "AIAct") + "-article-" + m[1];
      let id = null;
      for (let n = parts.length; n >= 0 && !id; n--) { const k = [pre].concat(parts.slice(0, n)).join("-"); if (lawIds.has(k)) id = k; }
      if (!id) id = [...lawIds].find(k => k === pre || k.startsWith(pre + "-"));
      if (id && !out.includes(id)) out.push(id);
    }
    return out;
  }
  /* A new workspace with the edit made; the old one is untouched, so undo is keeping it. */
  function applyEdit(ws, edit, now, lawIds) {
    const [n, p] = edit.clause.split("-").slice(-2);
    const docs = ws.docs.map(d => {
      if (d.id !== edit.document) return d;
      let cl;
      if (edit.kind === "replace") {
        if (!d.clauses.some(c => c.id === edit.clause && c.text === edit.before)) throw new Error("The clause changed since this redline was written.");
        cl = d.clauses.map(c => c.id === edit.clause ? Object.assign({}, c, { text: edit.after, refs: refsIn(edit.after, lawIds) }) : c);
      } else {
        const c = { id: edit.clause, label: `${d.title} §${n}.${p}`, section: edit.heading, number: n, paragraph: p, text: edit.after, refs: refsIn(edit.after, lawIds) };
        let at = -1; d.clauses.forEach((x, i) => { if (x.number === n) at = i; });
        cl = d.clauses.slice(); cl.splice(at < 0 ? cl.length : at + 1, 0, c);
      }
      return Object.assign({}, d, { version: d.version + 1, clauses: cl });
    });
    return { docs, at: Object.assign({}, ws.at, { [edit.clause]: now }) };
  }
  function preview(R, ws, edit, recheck, now, lawIds) {
    const st = w => Object.fromEntries(evaluate(R, w, recheck, x => x).map(r => [r.id, r.status]));
    const a = st(ws), b = st(applyEdit(ws, edit, now, lawIds));
    const moves = Object.keys(b).filter(k => a[k] !== b[k]).map(k => ({ id: k, from: a[k], to: b[k] }));
    return { moves, worse: moves.filter(m => RANK[m.to] > RANK[m.from]).map(m => m.id), closes: b[edit.obligation] === "met" };
  }

  /* ---------------------------------------------------- AI Act classification */
  const A = "AIAct-article-", G = "GDPR-article-", SHOW = { chat: A + "50-1", synth: A + "50-2", emotion: A + "50-3", fake: A + "50-4" };
  const CLASSES = ["outside", "prohibited", "high", "exempt", "transparency", "minimal", "open"];
  function assessor(questions) {
    const Q = Object.fromEntries(questions.map(q => [q.id, q]));
    const known = (f, id) => {
      const v = f[id];
      if (Q[id].many) return !Array.isArray(v) || !v.length || v.includes("unsure") ? null : v.filter(x => x !== "none");
      return v === undefined || v === null || v === "" || v === "unsure" ? null : v;
    };
    function walk(f) {
      const seen = [], refs = [];
      const get = (id, ref) => { seen.push(id); const v = known(f, id); if (v !== null) refs.push(ref || Q[id].ref); return v; };
      const out = (cls, ask) => ({ cls, ask: ask || null, seen, refs });
      const last = xs => refs.splice(-1, 1, ...xs);
      const ai = get("is_ai"); if (ai !== "yes") return ai === null ? out("open", "is_ai") : out("outside");
      const p = get("practice"); if (p === null) return out("open", "practice");
      if (p.length === 1 && p[0] === "f") {
        last([A + "5-1-f"]);
        const m = get("medical", A + "5-1-f"); if (m === null) return out("open", "medical"); if (m === "no") return out("prohibited");
      } else if (p.length) { last(p.map(x => A + "5-1-" + x)); return out("prohibited"); }
      const product = get("product"); if (product === "yes") return out("high"); if (product === null) return out("open", "product");
      const area = get("area"); if (area === null) return out("open", "area");
      if (area !== "none") {
        last(["AIAct-annex-III-" + area, A + "6-2"]);
        const prof = get("profiling"); if (prof !== "no") return prof === null ? out("open", "profiling") : out("high");
        const narrow = get("narrow"); if (narrow === null) return out("open", "narrow"); if (!narrow.length) return out("high");
        const inf = get("influence"); if (inf === null) return out("open", "influence");
        return out(inf === "yes" ? "high" : "exempt");
      }
      const shows = get("shows", A + "50-1"); if (shows === null) return out("open", "shows");
      last(shows.map(x => SHOW[x]));
      return out(shows.length ? "transparency" : "minimal");
    }
    const tries = id => Q[id].options.map(o => Q[id].many ? [o[0]] : o[0]);
    const order = set => CLASSES.filter(c => set.has(c));
    function possible(f) {
      const w = walk(f); if (w.cls !== "open") return [w.cls];
      const s = new Set(); tries(w.ask).forEach(v => possible(Object.assign({}, f, { [w.ask]: v })).forEach(c => s.add(c)));
      return order(s);
    }
    function restsOn(f) {
      const w = walk(f), out = []; if (w.cls === "open") return out;
      w.seen.forEach(id => {
        const s = new Set(); tries(id).forEach(v => { if (JSON.stringify(v) !== JSON.stringify(f[id])) possible(Object.assign({}, f, { [id]: v })).forEach(c => s.add(c)); });
        s.delete(w.cls); if (s.size) out.push({ id, leads: order(s) });
      });
      return out;
    }
    function visible(f) {
      const w = walk(f), ids = new Set(w.seen), role = known(f, "role"), area = known(f, "area");
      if (known(f, "is_ai") === "yes") ids.add("role");
      if (w.cls === "high") {
        if (role === "deployer") ids.add("rebrand");
        if (role === "deployer" || role === "both") {
          ids.add("workplace");
          if (area !== null && area !== "none") { ids.add("people"); if (area !== "2") ids.add("public"); if (area === "5") ids.add("credit"); }
        }
      }
      if (["high", "exempt", "transparency", "minimal"].includes(w.cls)) ids.add("shows");
      if (!["open", "outside", "prohibited"].includes(w.cls)) { ids.add("personal"); if (known(f, "personal") === "yes") { ids.add("solely"); ids.add("scale"); } }
      return questions.map(q => q.id).filter(id => ids.has(id));
    }
    function duties(f, cls) {
      const yes = q => known(f, q) === "yes", role = known(f, "role"), area = known(f, "area"), uses = role === "deployer" || role === "both", builds = role === "provider" || role === "both";
      const out = [], add = (text, ref, obligation) => out.push({ text, ref, obligation: obligation || null });
      if (cls === "outside") return out;
      if (cls === "prohibited") { const r = walk(f).refs; add("Stop, or do not start, using it", r[r.length - 1], (known(f, "practice") || []).includes("f") ? "emotion-recognition" : null); return out; }
      if (role) add("Make sure the people working with it are AI literate", A + "4", "ai-literacy");
      if (cls === "high") {
        if (builds || yes("rebrand")) {
          add("Meet the provider obligations", A + "16");
          add("Complete the conformity assessment", A + (area === "1" ? "43-1" : area !== null && area !== "none" ? "43-2" : "43-3"));
          if (area !== null && area !== "none" && area !== "2") add("Register it in the EU database", A + "49-1");
        }
        if (uses) {
          add("Use it according to the provider's instructions", A + "26-1");
          add("Assign human oversight to competent people", A + "26-2", "human-oversight");
          add("Check that input data is relevant and representative", A + "26-4");
          add("Monitor it and report risks and serious incidents", A + "26-5");
          add("Keep its logs for at least six months", A + "26-6", "ai-logs");
          if (yes("workplace")) add("Tell workers and their representatives first", A + "26-7", "worker-notice");
          if (yes("people")) add("Tell people that it helps decide about them", A + "26-11", "inform-candidates");
          if (yes("public") || yes("credit")) add("Carry out a fundamental rights impact assessment", A + "27-1");
        }
      }
      if (cls === "exempt" && builds) { add("Document why it is not high risk", A + "6-4"); add("Register it in the EU database", A + "49-2"); }
      (known(f, "shows") || []).forEach(s => {
        const prov = s === "chat" || s === "synth";
        if ((prov && builds) || (!prov && uses)) add({ chat: "Make clear that people are talking to an AI system", synth: "Mark its output as artificially generated", emotion: "Tell the people exposed to it", fake: "Disclose that the content is artificial" }[s], SHOW[s]);
      });
      if (yes("personal")) {
        if (yes("solely")) add("Offer human intervention and a way to contest the decision", G + "22-3");
        if ((known(f, "scale") || []).length) add("Carry out a data protection impact assessment", G + "35-3", "dpia");
        else if (cls === "high") add("Decide whether a data protection impact assessment is needed", G + "35-1", "dpia");
      }
      return out;
    }
    function result(f, map) {
      const w = walk(f), show = visible(f), ds = w.cls === "open" ? [] : duties(f, w.cls);
      ds.forEach(d => { d.status = d.obligation ? ((map || {})[d.obligation] || null) : null; });
      return { class: w.cls, open_on: w.ask, possible: possible(f), rests_on: restsOn(f), visible: show, unanswered: show.filter(q => known(f, q) === null), duties: ds, refs: [...new Set(w.refs.concat(ds.map(d => d.ref)))] };
    }
    return { result, known };
  }

  /* ---------------------------------------------------- the breach clock (seconds) */
  const HOUR = 3600, LIMIT = 72 * HOUR, none = v => v === undefined || v === null, blank = v => none(v) || v === "";
  const ITEMS = [["nature", "What happened"], ["subjects", "Who is affected"], ["subjects_n", "How many people"], ["records", "Which data"], ["records_n", "How many records"],
    ["contact", "Contact point"], ["consequences", "Likely consequences"], ["measures", "Measures taken or planned"]];
  const missing = f => ITEMS.filter(([k]) => blank(f[k])).map(([k]) => k);
  const spared = f => f.exempt === "a" || f.exempt === "b";
  function steps(f, done, now, policy, contract) {
    const aware = f.aware_at, risk = f.risk || "", out = [];
    const add = (id, title, ref, due, at, need) => {
      at = none(at) ? null : at;
      const state = need === "no" ? "not needed" : at !== null ? (due !== null && at > due ? "late" : "done") : need === "wait" ? "waiting" : due !== null && now > due ? "overdue" : "due";
      out.push({ id, title, ref, due, at, state });
    };
    if (f.processor && f.processor_aware_at) add("processor", "Processor told us", "GDPR-article-33-2", contract ? f.processor_aware_at + contract * HOUR : null, aware);
    add("assess", "Assess the risk", "GDPR-article-33-1", aware + LIMIT, done.assess);
    add("notify", "Notify the authority", "GDPR-article-33-1", aware + LIMIT, done.notify, risk === "none" ? "no" : "yes");
    const gaps = missing(f), sentGaps = (done.gaps || []).length > 0;
    add("complete", "Send the remaining information", "GDPR-article-33-4", null, done.complete,
      risk === "none" || (!none(done.notify) && !gaps.length && none(done.complete) && !sentGaps) ? "no" : none(done.notify) ? "wait" : "yes");
    add("people", "Tell the people affected", "GDPR-article-34-1", null, done.people, !risk ? "wait" : risk !== "high" || spared(f) ? "no" : "yes");
    add("record", "Keep the record", "GDPR-article-33-5", null, done.close, risk === "none" || out.every(s => ["done", "late", "not needed"].includes(s.state)) ? "yes" : "wait");
    if (!none(policy) && policy * HOUR > LIMIT && risk !== "none") out.splice(-1, 0, { id: "policy", title: "Your policy's deadline", ref: null, due: aware + policy * HOUR, at: null, state: "too late" });
    return out;
  }
  function blocked(action, f, done, now) {
    const risk = f.risk || "", gone = k => !none(done[k]), gaps = (done.gaps || []).length > 0;
    if (gone("close")) return "This case is closed.";
    if (action === "notify") {
      if (gone("notify")) return "The authority has been notified.";
      if (risk === "none") return "No notification is needed when a risk is unlikely.";
      if (!f.nature || !f.contact) return "Say what happened and who the contact point is.";
      return now > f.aware_at + LIMIT && !f.delay_reason ? "After 72 hours the notification needs the reasons for the delay." : "";
    }
    if (action === "complete") {
      if (!gone("notify")) return "Notify the authority first.";
      if (gone("complete") || !gaps) return "Nothing is left to send.";
      const m = missing(f); return m.length ? "Still missing: " + ITEMS.filter(([k]) => m.includes(k)).map(x => x[1].toLowerCase()).join(", ") + "." : "";
    }
    if (action === "people") {
      if (gone("people")) return "The people affected have been told.";
      if (risk !== "high" || spared(f)) return "This is needed only for a high risk.";
      return ["nature", "contact", "consequences", "measures"].some(k => !f[k]) ? "Fill in what happened, the contact point, the consequences and the measures." : "";
    }
    if (!risk) return "Assess the risk first.";
    if (risk === "none") return f.risk_reason && f.nature ? "" : "Record what happened and why a risk is unlikely.";
    if (!gone("notify")) return "Notify the authority first.";
    if (gaps && !gone("complete")) return "Send the remaining information first.";
    return risk === "high" && !spared(f) && !gone("people") ? "Tell the people affected first." : "";
  }
  function notification(f, now) {
    const count = (n, w) => none(n) ? null : `about ${n.toLocaleString("en-US")} ${w}`, a = "GDPR-article-33-3";
    const rows = [["Nature of the breach", f.nature || null, a], ["People concerned", f.subjects || null, a], ["Number of people", count(f.subjects_n, "people"), a], ["Data concerned", f.records || null, a],
      ["Number of records", count(f.records_n, "records"), a], ["Contact point", f.contact || null, a], ["Likely consequences", f.consequences || null, a], ["Measures taken or proposed", f.measures || null, a]];
    if (now > f.aware_at + LIMIT || f.delay_reason) rows.push(["Reasons for the delay", f.delay_reason || null, "GDPR-article-33-1"]);
    return rows;
  }
  const letter = f => [["What happened", f.nature || null], ["What it could mean for you", f.consequences || null], ["What we are doing", f.measures || null], ["Who to contact", f.contact || null]].map(r => r.concat("GDPR-article-34-2"));

  return { periods, evaluate, diff, marks, carry, propose, clean, applyEdit, preview, assessor, steps, blocked, missing, notification, letter, ITEMS, HOUR };
})();
if (typeof module !== "undefined") module.exports = RULES;
