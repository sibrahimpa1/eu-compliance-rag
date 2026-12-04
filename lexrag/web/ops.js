/* Review and Admin pages. Built from the Python service run in lexrag/service.py (demo_run):
   questions, the review queue, the answer library, the corrigendum, jobs and the audit chain. */
const OPS = (function () {
  const ST = { "in review": ["p-no", "waiting for review"], stale: ["p-bad", "stale: text changed"], approved: ["p-ok", "approved"],
    rejected: ["p-bad", "rejected"], answered: ["p-ok", "answered"], "from library": ["p-ok", "reviewed answer reused"] };
  function review(D, esc, regPill) {
    const V = D.svc, U = V.users, who = u => U[u] ? `<b>${esc(U[u].name)}</b> <span class="note">${esc(U[u].role)}</span>` : esc(u);
    const open = V.answers.filter(a => a.status === "in review" || a.status === "stale");
    const card = a => {
      const s = ST[a.status] || ["p-no", a.status];
      return `<div class="panel rv"><div class="rvh"><span class="pill ${s[0]}">${esc(s[1])}</span><span class="note">${esc(a.at)} · asked by ${who(a.user)}</span></div>
      <p class="ask">${esc(a.question)}</p>
      ${a.reasons.length ? `<ul class="why">${a.reasons.map(r => `<li>${esc(r)}</li>`).join("")}</ul>` : ""}
      <div class="cits">${a.citations.map(c => `<span class="ct">${regPill(c.regulation)} ${esc(c.label)}</span>`).join("")}${a.rejected ? `<span class="ct bad">${a.rejected} quote${a.rejected > 1 ? "s" : ""} failed the check, dropped</span>` : ""}</div>
      ${a.reviewed_by ? `<p class="note">Reviewed by ${who(a.reviewed_by)}${a.note ? ": “" + esc(a.note) + "”" : ""}</p>` : ""}</div>`;
    };
    const ch = V.changes.map(c => {
      const a = c.before.split(" "), b = c.after.split(" ");
      let i = 0; while (i < a.length && a[i] === b[i]) i++;
      let j = 0; while (j < a.length - i && a[a.length - 1 - j] === b[b.length - 1 - j]) j++;
      const mid = (w, cls) => w.slice(i, w.length - j).join(" ");
      const show = (w, cls) => esc(w.slice(Math.max(0, i - 8), i).join(" ")) + ` <mark class="${cls}">${esc(mid(w))}</mark> ` + esc(w.slice(w.length - j, w.length - j + 8).join(" "));
      const hit = V.answers.filter(x => x.status === "stale" && x.citations.some(y => y.id === c.id));
      return `<div class="panel"><div class="rvh"><b>${esc(c.label)}</b><span class="note">${esc(c.title)}</span></div>
        <p class="diff">…${show(a, "del")}…</p><p class="diff">…${show(b, "ins")}…</p>
        <p class="note">${hit.length ? `Cited by ${hit.length} reviewed answer, now back in review: the quote it relied on is no longer in the text.` : "Re-indexed on its own job. No reviewed answer cites it, so nothing goes back for review."}</p></div>`;
    }).join("");
    return `<h1>Review</h1><p class="lede">Code decides what a person must check before an answer is relied on: not covered by the two regulations, a citation that failed the quote check, or a high-stakes provision (AI Act Article 5, Article 6 or Annex III; GDPR Article 9 or 22). Approved answers are reused for the same question with every quote checked again. When EUR-Lex changes a provision, every reviewed answer citing it comes back.</p>
    <div class="kpis"><div class="kpi"><b>${open.length}</b><span>waiting for the compliance lead</span></div><div class="kpi"><b>${V.answers.filter(a => a.status === "approved").length}</b><span>approved into the library</span></div>
    <div class="kpi"><b>${V.answers.filter(a => a.status === "from library").length}</b><span>answered from the library, no model call</span></div><div class="kpi"><b>${V.changes.length}</b><span>provisions changed on EUR-Lex this week</span></div></div>
    <div class="grid"><div><h2 style="margin-top:0">Queue and decisions</h2>${V.answers.map(card).join("")}</div>
    <div><h2 style="margin-top:0">Corrigendum, 2 December</h2>${ch}</div></div>`;
  }
  function admin(D, esc) {
    const V = D.svc, R = V.roles;
    const ref = V.audit.filter(e => e.action === "refused").length;
    return `<h1>Admin</h1><p class="lede">Every question, review notice, text check and re-index is a background job with an idempotency key. Failures retry with backoff; a job that can never succeed waits for an admin. Every action, and every refusal, is in a hash-chained audit log.</p>
    <div class="kpis five"><div class="kpi"><b>${V.counts.done || 0}</b><span>jobs done</span></div><div class="kpi"><b>${V.notable.filter(j => j.attempts > 1).length}</b><span>recovered on retry</span></div>
    <div class="kpi"><b>${V.counts.dead || 0}</b><span>in the error queue</span></div><div class="kpi"><b>${ref}</b><span>refused by role</span></div><div class="kpi"><b class="${V.verify.ok ? "okc" : "badc"}">${V.verify.ok ? "intact" : "broken"}</b><span>audit chain</span></div></div>
    <div class="grid2"><div class="panel"><h3>Jobs</h3><table class="tt"><thead><tr><th>Kind</th><th class="n">Done</th><th class="n">Retried</th></tr></thead><tbody>${V.kinds.map(k => `<tr><td><code>${esc(k.kind)}</code></td><td class="n">${k.done}</td><td class="n">${k.retried || "·"}</td></tr>`).join("")}</tbody></table>
      <h3 style="margin-top:14px">Retries</h3>${V.notable.map(j => `<div class="jr"><code>#${j.id} ${esc(j.kind)}</code> <span class="pill ${j.status === "done" ? "p-ok" : "p-bad"}">${j.status === "done" ? "done on attempt " + j.attempts : esc(j.status)}</span><div class="note">${esc(j.at)} · ${esc(j.error)}</div></div>`).join("")}</div>
    <div class="panel"><h3>Who may do what</h3><table class="tt"><thead><tr><th>Permission</th>${R.roles.map(r => `<th class="c">${esc(r)}</th>`).join("")}</tr></thead><tbody>${Object.keys(R.actions).map(p => `<tr><td><code>${esc(p)}</code></td>${R.actions[p].map(x => `<td class="c">${x ? '<span class="okc">●</span>' : '<span class="note">·</span>'}</td>`).join("")}</tr>`).join("")}</tbody></table>
      <p class="note">An approval also needs a reviewer other than the person who asked.</p>
      <h3 style="margin-top:14px">Integrations</h3><table class="tt"><tbody>${V.integrations.map(a => `<tr><td><b>${esc(a.name)}</b></td><td><span class="pill p-no">${esc(a.mode)}</span></td><td class="n">${a.calls}</td><td class="note">${esc(a.env.join(" "))}</td></tr>`).join("")}</tbody></table></div></div>
    <div class="panel"><h3>Audit log, newest first</h3>${V.audit.slice(0, 14).map(e => { const d = e.detail || {}; const x = d.why || d.note || d.question || (d.provision ? d.provision + (d.broken && d.broken.length ? ", quote broken" : "") : "") || (d.to != null ? JSON.stringify(d.to) : "");
      return `<div class="ar"><span class="note">${esc(e.at)}</span><code class="${e.action === "refused" ? "badc" : ""}">${esc(e.action)}</code><span>${esc(e.actor)} <span class="note">${esc(e.target || "")}</span>${x ? `<div class="note">${esc(String(x).slice(0, 130))}</div>` : ""}</span><code class="note">${esc(e.hash)}</code></div>`; }).join("")}</div>
    <div class="panel"><h3>Structured logs</h3><pre>${V.logs.map(l => esc(JSON.stringify(l))).join("\n")}</pre></div>`;
  }
  return { review, admin };
})();
