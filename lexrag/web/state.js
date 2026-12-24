/* What a visitor can change in the demo, and who may change it. The same steps as casework.py, on a plain
   object that is saved in the browser. No DOM here; tests/test_parity.py runs these flows against the service. */
const makeStore = function (D, R) {
  const law = Object.assign(Object.create(null), Object.fromEntries(D.law.map(c => [c.id, c]))), lawIds = new Set(Object.keys(law));
  const as = R.assessor(D.rules.questions), Q = Object.fromEntries(D.rules.questions.map(q => [q.id, q]));
  const copy = x => JSON.parse(JSON.stringify(x));
  const user = u => D.personas[u];
  const can = (u, p) => D.svc.roles.actions[p][D.svc.roles.roles.indexOf(user(u).role)];
  const need = (u, p, why) => { if (!can(u, p)) throw new Error(why || "Your role can't do this."); };
  const reads = (u, col) => { const t = D.collections[col].teams; return t.includes("*") || t.includes(user(u).team); };

  function fresh(now) {
    const by = now - D.now, move = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, typeof v === "number" ? v + by : v]));
    const breaches = copy(D.breaches).map(b => {
      ["aware_at", "processor_aware_at"].forEach(k => { if (b.facts[k]) b.facts[k] += by; });
      return Object.assign(b, { at: b.at + by, done: move(b.done), log: b.log.map(e => Object.assign(e, { at: e.at + by })) });
    });
    return { v: D.build, docs: copy(D.docs), at: copy(D.at), recheck: copy(D.recheck), flags: copy(D.flags), redlines: {}, assessments: copy(D.assessments), breaches,
      answers: Object.fromEntries(D.svc.answers.map(a => [a.key, { status: a.status, by: a.reviewed_by, note: a.note, reasons: a.reasons }])), asked: [], log: [], moves: [] };
  }
  const clause = (S, id) => { for (const d of S.docs) for (const c of d.clauses) if (c.id === id) return Object.assign({ doc: d }, c); return null; };
  const label = (S, id) => law[id] ? law[id].label : (clause(S, id) || { label: id }).label;
  const text = (S, id) => law[id] ? law[id].text : (clause(S, id) || { text: null }).text;
  const collection = (S, id) => law[id] ? "eu-law" : (clause(S, id) || { doc: { collection: "eu-law" } }).doc.collection;
  const note = (S, u, action, target, now) => S.log.unshift({ at: now, actor: u, action, target });

  /* the map and redlines */
  const map = S => R.evaluate(D.rules, S, S.recheck, id => label(S, id));
  const statuses = S => Object.fromEntries(map(S).map(r => [r.id, r.status]));
  function redline(S, row) {
    const saved = S.redlines[row.id], edit = R.propose(D.rules, S, row, D.law_was[row.provision] && [D.law_was[row.provision], law[row.provision].text]);
    if (!edit) return null;
    if (saved && saved.status === "open" && saved.edit.before === edit.before && saved.edit.clause === edit.clause) edit.after = saved.edit.after;
    return Object.assign({ effect: R.preview(D.rules, S, edit, S.recheck, now1(), lawIds) }, edit);
  }
  const now1 = () => Number.MAX_SAFE_INTEGER;
  function moved(S, before, now) {
    const after = statuses(S);
    Object.keys(after).forEach(k => { if (before[k] !== after[k]) S.moves.unshift({ at: now, id: k, from: before[k], to: after[k] }); });
  }
  function resolve(S, flag, u, why, now) {
    Object.assign(flag, { status: "resolved", resolved_by: u, note: why });
    if (!S.flags.some(f => f.status === "open" && f.provision === flag.provision)) delete S.recheck[flag.provision];
    note(S, u, "clause.resolved", "clause:" + flag.clause, now);
  }
  function editRedline(S, u, id, wording) {
    const row = map(S).find(r => r.id === id), e = redline(S, row);
    if (!e) throw new Error("Nothing to change: this obligation is met.");
    e.after = R.clean(wording, e.clause, e.before); delete e.effect;
    S.redlines[id] = { status: "open", edit: e };
  }
  function accept(S, u, id, now) {
    const row = map(S).find(r => r.id === id), e = redline(S, row);
    const doc = S.docs.find(d => d.id === e.document);
    if (doc.owner !== u) throw new Error(`Only ${user(doc.owner).name} decides on this document.`);
    if (e.effect.worse.length) throw new Error("This wording breaks another obligation.");
    const before = statuses(S), was = { doc: copy(doc), clause_at: S.at[e.clause] || 0, recheck: copy(S.recheck), flags: S.flags.filter(f => f.status === "open" && f.clause === e.clause).map(f => f.clause + f.provision) };
    Object.assign(S, R.applyEdit(S, e, now, lawIds));
    S.flags.filter(f => f.status === "open" && f.clause === e.clause).forEach(f => resolve(S, f, u, "Clause updated", now));
    delete e.effect;
    S.redlines[id] = { status: "accepted", edit: e, by: u, at: now, was, result: S.docs.find(d => d.id === e.document).version };
    moved(S, before, now); reopen(S, e.clause, "changed in its document", now);
    note(S, u, "redline.accepted", "clause:" + e.clause, now);
  }
  const undoable = (S, id) => { const r = S.redlines[id]; return !!r && r.status === "accepted" && S.docs.find(d => d.id === r.edit.document).version === r.result; };
  function undoRedline(S, u, id, now) {
    const r = S.redlines[id];
    if (!undoable(S, id)) throw new Error("The document has changed again since.");
    if (r.was.doc.owner !== u) throw new Error(`Only ${user(r.was.doc.owner).name} decides on this document.`);
    const before = statuses(S);
    S.docs = S.docs.map(d => d.id === r.edit.document ? Object.assign(copy(r.was.doc), { version: d.version + 1 }) : d);
    S.at[r.edit.clause] = r.was.clause_at; S.recheck = Object.assign({}, r.was.recheck, S.recheck);
    S.flags.forEach(f => { if (r.was.flags.includes(f.clause + f.provision)) { f.status = "open"; delete f.resolved_by; delete f.note; } });
    delete S.redlines[id]; moved(S, before, now); reopen(S, r.edit.clause, "changed in its document", now);
    note(S, u, "redline.undone", "clause:" + r.edit.clause, now);
  }
  function keepClause(S, u, provision, now) {
    const fl = S.flags.filter(f => f.status === "open" && f.provision === provision);
    if (!fl.length) throw new Error("This flag is already resolved.");
    if (fl.some(f => f.owner !== u) && !can(u, "review.decide")) throw new Error("Only the owner or compliance can confirm the clause.");
    const before = statuses(S); fl.forEach(f => resolve(S, f, u, "Clause still right", now)); moved(S, before, now);
  }

  /* AI systems */
  const result = (S, a) => as.result(a.facts, statuses(S));
  const sees = (u, own) => own === u || can(u, "ops.read");
  const mayEdit = (u, own) => own === u || can(u, "review.decide");
  const system = (S, id) => S.assessments.find(a => a.id === id);
  function nextRevision(a) {
    if (!a.signed_by) return;
    a.history = a.history.concat({ revision: a.revision, signed_by: a.signed_by, signed_at: a.signed_at, signed_class: a.signed_class });
    a.revision++; ["signed_by", "signed_at", "signed_class", "relied", "texts"].forEach(k => delete a[k]);
  }
  function editSystem(S, u, id, change, now) {
    const a = system(S, id);
    if (!mayEdit(u, a.owner)) throw new Error("This assessment belongs to someone else.");
    if (change.name !== undefined && (change.name.trim().length < 2 || change.name.length > 120)) throw new Error("A system needs a name of 2 to 120 characters.");
    change = Object.assign({}, change); ["name", "purpose"].forEach(k => { if (change[k] !== undefined) change[k] = change[k].trim(); });
    if (Object.keys(change).every(k => JSON.stringify(change[k]) === JSON.stringify(a[k]))) return;
    nextRevision(a); Object.assign(a, change, { changed_by: u, changed_at: now, status: "draft" });
  }
  function addSystem(S, u, now) {
    const id = "sys-" + Math.floor(now * 1000).toString(36);
    S.assessments.push({ id, owner: u, name: "New system", purpose: "", facts: {}, evidence: {}, revision: 1, history: [], at: now, changed_by: u, changed_at: now, status: "draft" });
    return id;
  }
  function answer(S, u, id, qid, value, now) {
    const a = system(S, id), facts = Object.assign({}, a.facts);
    if (Q[qid].many) {
      const had = Array.isArray(facts[qid]) ? facts[qid] : [], alone = value === "none" || value === "unsure";
      const next = had.includes(value) ? had.filter(x => x !== value) : alone ? [value] : had.filter(x => x !== "none" && x !== "unsure").concat(value);
      const order = Q[qid].options.map(o => o[0]).concat("unsure");
      if (next.length) facts[qid] = next.sort((x, y) => order.indexOf(x) - order.indexOf(y)); else delete facts[qid];
    } else facts[qid] = value;
    editSystem(S, u, id, { facts }, now);
  }
  function setEvidence(S, u, id, qid, part, value, now) {
    const a = system(S, id), ev = Object.assign({}, a.evidence), e = Object.assign({ clause: "", note: "" }, ev[qid], { [part]: value.trim() });
    if (part === "clause" && value && !reads(u, collection(S, value))) throw new Error("Point to a clause you can read.");
    if (e.clause || e.note) ev[qid] = e; else delete ev[qid];
    editSystem(S, u, id, { evidence: ev }, now);
  }
  function signBlock(S, u, a) {
    const r = result(S, a);
    if (a.status === "signed") return "This revision is signed.";
    if (r.class === "open" || r.unanswered.length) return "Still open: " + Q[r.unanswered[0] || r.open_on].q;
    const bare = r.rests_on.find(x => !a.evidence[x.id]);
    if (bare) return "Needs evidence: " + Q[bare.id].q;
    if (!can(u, "review.decide")) return "The compliance lead signs.";
    return a.changed_by === u ? "Someone other than the last editor signs." : "";
  }
  function sign(S, u, id, now) {
    const a = system(S, id), why = signBlock(S, u, a);
    if (why) throw new Error(why);
    const r = result(S, a); nextRevision(a); delete a.reopened;
    const texts = {}; r.refs.concat(Object.values(a.evidence).map(e => e.clause).filter(Boolean)).forEach(c => { const t = text(S, c); if (t) texts[c] = t; });
    Object.assign(a, { signed_by: u, signed_at: now, signed_class: r.class, relied: r.refs, texts, status: "signed" });
    note(S, u, "assessment.signed", "assessment:" + a.name, now);
  }
  function reopen(S, id, what, now) {
    S.assessments.forEach(a => {
      if (!["signed", "reopened"].includes(a.status) || !a.texts || a.texts[id] === undefined || a.texts[id] === text(S, id)) return;
      a.status = "reopened"; a.reopened = (a.reopened || []).concat({ ref: id, label: label(S, id), what, at: now });
    });
  }

  /* breaches */
  const breachOf = (S, id) => S.breaches.find(b => b.id === id);
  function hours(S, obligation, doc) {
    for (const c of map(S).find(r => r.id === obligation).clauses) if (c.hours && (!doc || clause(S, c.id).doc.id === doc)) return [c.hours, c.id];
    return [null, null];
  }
  function breach(S, b, now) {
    const f = b.facts, [policy, policy_clause] = hours(S, "breach-authority"), contract = f.processor ? hours(S, "breach-processor", f.processor)[0] : null;
    return { steps: R.steps(f, b.done, now, policy, contract), missing: R.missing(f), blocked: Object.fromEntries(["notify", "complete", "people", "close"].map(a => [a, R.blocked(a, f, b.done, now)])),
      policy, policy_clause, notification: R.notification(f, now), letter: R.letter(f) };
  }
  function addBreach(S, u, now) {
    const id = "br-" + Math.floor(now * 1000).toString(36);
    S.breaches.unshift({ id, by: u, at: now, facts: { title: "New breach", aware_at: now }, done: {}, log: [{ at: now, by: u, what: "reported", fields: [] }], status: "open" });
    note(S, u, "breach.reported", "breach:" + id, now);
    return id;
  }
  function editBreach(S, u, id, key, value, now) {
    const b = breachOf(S, id), f = b.facts;
    if (!mayEdit(u, b.by)) throw new Error("Only compliance and the person who reported it can change this case.");
    if (b.done.close !== undefined) throw new Error("This case is closed.");
    if (key === "risk" || key === "exempt") need(u, "review.decide", "The compliance lead assesses the risk.");
    if (key === "title" && !value.trim()) throw new Error("A case needs a title.");
    if (key === "aware_at" || key === "processor_aware_at") {
      if (key === "aware_at" && !value) throw new Error("A case needs the time you became aware.");
      if (value > now + 60) throw new Error("This time is in the future.");
      if (key === "aware_at" && b.done.notify !== undefined) throw new Error("The authority has this time already. It can't change now.");
      const t = Object.assign({}, f, { [key]: value }); if (t.processor_aware_at && t.processor_aware_at > t.aware_at) throw new Error("The processor knew before you did, not after.");
    }
    if (key === "subjects_n" || key === "records_n") { if (value !== null && !(Number.isInteger(value) && value >= 0 && value <= 1e9)) throw new Error("Enter a whole number."); }
    if (f[key] === value) return;
    f[key] = typeof value === "string" ? value.trim() : value;
    if (f.risk && b.done.assess === undefined) b.done.assess = now;
    b.log.push({ at: now, by: u, what: "changed", fields: [key] });
  }
  function act(S, u, id, action, now) {
    need(u, "review.decide", "The compliance lead does this.");
    const b = breachOf(S, id), why = R.blocked(action, b.facts, b.done, now);
    if (why) throw new Error(why);
    b.done[action] = now; if (action === "notify") b.done.gaps = R.missing(b.facts);
    const e = { at: now, by: u, what: action, fields: [] };
    if (action !== "close") e.sent = action === "people" ? R.letter(b.facts) : R.notification(b.facts, now); else b.status = "closed";
    b.log.push(e); note(S, u, "breach." + action, "breach:" + b.id, now);
  }

  /* answers */
  const norm = t => String(t).replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/\s+/g, " ").trim();
  const holds = (S, c) => { const t = text(S, c.id); return !!t && norm(t).toLowerCase().includes(norm(c.supporting_text).toLowerCase()); };
  function decide(S, u, key, ok, why, now) {
    const a = D.svc.answers.find(x => x.key === key), s = S.answers[key], block = decideBlock(S, u, a);
    if (block && (ok || block.hard)) throw new Error(block.why);
    Object.assign(s, { status: ok ? "approved" : "rejected", by: u, note: why });
    note(S, u, ok ? "answer.approved" : "answer.rejected", "answer:" + key.slice(4), now);
  }
  function decideBlock(S, u, a) {
    if (!can(u, "review.decide")) return { hard: true, why: "The compliance lead decides." };
    if (a.user === u) return { hard: true, why: "You asked this. Someone else decides." };
    return a.citations.some(c => !holds(S, c)) ? { why: "A quote is no longer in the text, so this can only be rejected." } : null;
  }
  return { fresh, law, Q, user, can, reads, clause, label, text, collection, map, statuses, redline, editRedline, accept, undoable, undoRedline, keepClause, result, sees, mayEdit, system, editSystem,
    addSystem, answer, setEvidence, signBlock, sign, breachOf, breach, addBreach, editBreach, act, norm, holds, decide, decideBlock, known: as.known };
};
if (typeof module !== "undefined") module.exports = makeStore;
