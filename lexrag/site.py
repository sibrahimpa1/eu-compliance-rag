"""Build the static live demo: real /ask responses for the showcase questions, the eval report
and the chunking walkthrough, in one self-contained HTML file (inline CSS and JS, no CDNs).

  python -m lexrag.site --out site/index.html
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOWCASE = [
    "Can I use legitimate interest to send marketing emails to my existing customers?",
    "We want to use an AI tool to screen job applicants. Is it high-risk, and what do we have to do?",
    "Can our high-risk AI system process sensitive personal data to detect bias, and what does the GDPR say about it?",
    "What VAT rate applies to digital services sold to consumers in Germany?",
]
CHUNK_EXAMPLES = ["GDPR-article-6-1", "GDPR-article-4-11", "AIAct-article-5-1-f", "AIAct-annex-III-4", "AIAct-article-10-5", "GDPR-recital-47"]


def build(out: Path) -> Path:
    os.environ.setdefault("LLM_PROVIDER", "replay")
    from .answer import Answerer
    from .corpus import by_id, load, sources
    from .evaluate import evaluate
    from .llm import ReplayLLM
    from .retrieval import Retriever

    retriever = Retriever(mode="hybrid")
    answerer = Answerer(retriever, ReplayLLM())
    asks = [answerer.ask(q).to_dict() for q in SHOWCASE]
    reports = []
    for mode in ("bm25", "dense", "hybrid"):
        r = retriever if mode == "hybrid" else Retriever(mode=mode, embedder=retriever.embedder, store=retriever.store)
        reports += [evaluate(r, split="questions"), evaluate(r, split="held_out")]
    b = by_id()
    chunks = load()
    examples = [{"id": i, "label": b[i].label, "title": b[i].title, "chapter": b[i].chapter, "text": b[i].text[:700],
                 "refs": [dict(r) for r in b[i].refs], "url": b[i].url} for i in CHUNK_EXAMPLES]
    stats = {"chunks": len(chunks), "sources": sources(),
             "kinds": {k: sum(1 for c in chunks if c.kind == k) for k in ("article", "recital", "annex")}}
    data = json.dumps({"asks": asks, "reports": reports, "examples": examples, "stats": stats, "svc": svc_payload()}, ensure_ascii=False)
    html = TEMPLATE.replace("/*__DATA__*/null", data.replace("</", "<\\/"))
    html = html.replace("/*__OPS__*/", (ROOT / "lexrag" / "web" / "ops.js").read_text(encoding="utf-8"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


def svc_payload() -> dict:
    """The service run (questions, review, library, the corrigendum, jobs, audit) for the Review and
    Admin pages. Runs on keyword retrieval with recorded answers, so it is the same on every build."""
    import time as _t

    from .corpus import by_id
    from .platform.logs import RECENT
    from .retrieval import Retriever
    from .service import AMENDED, USERS, demo_run
    RECENT.clear()
    svc = demo_run(retriever=Retriever(mode="bm25"))
    when = lambda t: _t.strftime("%a %d %b %H:%M", _t.gmtime(t))  # noqa: E731
    orig = by_id()
    answers = []
    for a in svc.answers():
        x = a["answer"]
        answers.append({"key": a["key"], "user": a["user"], "at": when(a["at"]), "question": a["question"], "status": a["_status"],
                        "reasons": a["reasons"], "covered": x["covered"], "reviewed_by": a.get("reviewed_by") or x.get("reviewed_by"),
                        "note": a.get("note", ""), "rejected": len(x.get("rejected_citations", [])),
                        "citations": [{k: c[k] for k in ("id", "label", "regulation", "supporting_text")} for c in x["citations"]]})
    jobs = svc.jobs.list(limit=1000)
    failed = {r["job"]: r["error"] for r in RECENT if r.get("msg") == "job failed"}
    kinds = {}
    for j in jobs:
        k = kinds.setdefault(j["kind"], {"kind": j["kind"], "done": 0, "retried": 0, "dead": 0})
        k["done"] += j["status"] == "done"
        k["retried"] += j["attempts"] > 1
        k["dead"] += j["status"] == "dead"
    return {
        "answers": answers, "users": USERS, "roles": svc.roles.matrix(), "integrations": svc.integrations(),
        "changes": [{"id": cid, "label": orig[cid].label, "title": orig[cid].title, "before": orig[cid].text, "after": AMENDED[cid]} for cid in sorted(AMENDED)],
        "library": [{"question": l["question"], "status": l["_status"], "reviewed_by": l["reviewed_by"]} for l in svc.s.list("library")],
        "kinds": sorted(kinds.values(), key=lambda k: k["kind"]), "counts": svc.jobs.counts(),
        "notable": [{"id": j["id"], "kind": j["kind"], "attempts": j["attempts"], "status": j["status"], "error": j["last_error"] or failed.get(j["id"]),
                     "at": when(j["created_at"])} for j in reversed(jobs) if j["attempts"] > 1 or j["status"] != "done"],
        "audit": [{"at": when(e["at"]), "actor": e["actor"], "action": e["action"], "target": e["target"], "detail": e["detail"], "hash": e["hash"][:10]}
                  for e in svc.audit.entries(limit=200)],
        "verify": svc.audit.verify(), "logs": [{k: v for k, v in r.items() if k != "ts"} for r in RECENT][-16:],
    }


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clause: GDPR and AI Act compliance assistant</title>
<style>
:root{--bg:#f5f4f0;--panel:#fff;--ink:#16171d;--muted:#666359;--line:#e4e1d8;--accent:#1d4ed8;--accent-soft:#e8eefc;
--ok:#15803d;--ok-soft:#e7f5ec;--warn:#a16207;--warn-soft:#fdf4dc;--bad:#b91c1c;--bad-soft:#fdeaea;--code:#f2f1ec;--gdpr:#0f766e;--gdpr-soft:#e3f4f1;--ai:#7c3aed;--ai-soft:#f0eafd}
*{box-sizing:border-box}html,body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.55 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.banner{background:#16171d;color:#f5f4f0;font-size:13px;text-align:center;padding:7px 12px}
header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;padding:16px 28px;background:var(--panel);border-bottom:1px solid var(--line)}
.brand{font-weight:800;font-size:18px}.brand small{display:block;font-weight:500;font-size:13px;color:var(--muted)}
nav a{display:inline-block;padding:7px 13px;border-radius:9px;color:var(--ink);font-weight:600;font-size:14px}nav a.on{background:var(--accent-soft);color:var(--accent)}
main{max-width:1180px;margin:0 auto;padding:26px 28px 60px}
h1{font-size:26px;margin:0 0 6px;letter-spacing:-.02em}h2{font-size:18px;margin:26px 0 10px}.lede{color:var(--muted);max-width:820px;margin:0 0 18px}
.qs{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 20px}.qs a{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:8px 12px;color:var(--ink);font-size:14px;max-width:360px}
.qs a.on{border-color:var(--accent);background:var(--accent-soft)}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:20px;align-items:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:16px}.panel h3{margin:0 0 10px;font-size:15px}
.ask{font-size:17px;font-weight:650;margin:0 0 10px}.answer{white-space:pre-wrap;font-size:15.5px}
.cite{border:1px solid var(--line);border-radius:12px;padding:12px 14px;margin-bottom:10px;background:#fcfcfa}
.cite .lbl{display:flex;justify-content:space-between;gap:8px;font-weight:700;font-size:14px}.cite .t{color:var(--muted);font-size:13px;margin:2px 0 8px}
.cite blockquote{margin:0;padding:8px 12px;border-left:3px solid var(--accent);background:var(--code);border-radius:0 8px 8px 0;font-size:14px}
.pill{display:inline-block;font-size:12px;font-weight:650;padding:2px 9px;border-radius:999px;white-space:nowrap}
.p-GDPR{background:var(--gdpr-soft);color:var(--gdpr)}.p-AI{background:var(--ai-soft);color:var(--ai)}.p-ok{background:var(--ok-soft);color:var(--ok)}.p-no{background:var(--warn-soft);color:var(--warn)}.p-bad{background:var(--bad-soft);color:var(--bad)}
.note{font-size:13px;color:var(--muted)}.disc{font-size:13px;color:var(--muted);border-top:1px dashed var(--line);margin-top:12px;padding-top:10px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
th,td{text-align:left;padding:9px 12px;border-top:1px solid var(--line);font-size:14px;vertical-align:top}th{background:#faf9f6;border-top:0;font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.04em}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:16px 0 22px}.kpi{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:14px 16px}
.kpi b{display:block;font-size:26px}.kpi span{font-size:13px;color:var(--muted)}
pre{background:var(--code);border-radius:10px;padding:12px;overflow:auto;font:12.5px/1.45 ui-monospace,Menlo,monospace;white-space:pre-wrap}
code{font:13px ui-monospace,Menlo,monospace;background:var(--code);padding:1px 5px;border-radius:5px}
.chain{display:flex;flex-wrap:wrap;gap:8px;margin:8px 0}.chain span{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:8px 12px;font-size:13.5px}.chain i{font-style:normal;color:var(--muted);align-self:center}
.retr li{font-size:13.5px}
@media (max-width:900px){.grid{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}main{padding:18px 16px 40px}header{padding:12px 16px}}
.rv .rvh,.panel .rvh{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:6px}
.why{margin:4px 0 8px;padding-left:18px;font-size:13.5px;color:var(--warn)}.cits{display:flex;flex-wrap:wrap;gap:6px}.ct{font-size:12.5px;border:1px solid var(--line);border-radius:8px;padding:3px 8px;background:#fcfcfa}.ct.bad{color:var(--bad);border-color:var(--bad-soft)}
.diff{font-size:13.5px;background:var(--code);border-radius:8px;padding:8px 10px;margin:6px 0}mark.del{background:var(--bad-soft);color:var(--bad);text-decoration:line-through}mark.ins{background:var(--ok-soft);color:var(--ok)}
.kpis.five{grid-template-columns:repeat(5,minmax(0,1fr))}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}.grid2>*{min-width:0}
table.tt{border:0;border-radius:0}table.tt th.c,table.tt td.c{text-align:center}.okc{color:var(--ok)}.badc{color:var(--bad)}
.jr{padding:7px 0;border-top:1px solid var(--line);font-size:13.5px}.ar{display:grid;grid-template-columns:130px 150px 1fr 96px;gap:10px;padding:7px 0;border-top:1px solid var(--line);font-size:13.5px}
@media (max-width:900px){.grid2{grid-template-columns:1fr}.kpis.five{grid-template-columns:repeat(2,1fr)}}
</style></head><body>
<div class="banner">Demo on the official EUR-Lex texts of the GDPR and the EU AI Act. Answers shown are recorded; retrieval, citation checks and the eval are real.</div>
<header><div class="brand">Clause<small>EU compliance assistant: GDPR and AI Act answers with verified citations</small></div>
<nav id="nav"><a href="#ask">Ask</a><a href="#review">Review</a><a href="#eval">Accuracy</a><a href="#chunking">Chunking</a><a href="#admin">Admin</a><a href="#api">API</a></nav></header>
<main id="app"></main>
<script>/*__OPS__*/</script>
<script>
const D=/*__DATA__*/null;
const esc=s=>String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const regPill=r=>`<span class="pill ${r==="GDPR"?"p-GDPR":"p-AI"}">${esc(r)}</span>`;
function ask(i){
  i=Math.min(Math.max(parseInt(i||"1",10)||1,1),D.asks.length);const a=D.asks[i-1];
  const qs=D.asks.map((x,j)=>`<a href="#ask/${j+1}" class="${j+1===i?"on":""}">${esc(x.question)}</a>`).join("");
  const cites=a.citations.map(c=>`<div class="cite"><div class="lbl"><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.label)}</a>${regPill(c.regulation)}</div>
    <div class="t">${esc(c.title)}</div><blockquote>${esc(c.supporting_text)}</blockquote></div>`).join("");
  return `<h1>Ask about the GDPR and the AI Act</h1><p class="lede">Every answer cites the regulation, the article and the exact supporting text. Code checks each quote against the official text before the answer is shown, and questions the two regulations don't cover get a clear "not covered".</p>
  <div class="qs">${qs}</div>
  <div class="grid"><div><div class="panel"><p class="ask">${esc(a.question)}</p>
  <p>${a.covered?'<span class="pill p-ok">answered from the regulations</span>':'<span class="pill p-no">not covered by these regulations</span>'} ${a.regulations.map(regPill).join(" ")}</p>
  <div class="answer">${esc(a.answer)}</div><div class="disc">${esc(a.disclaimer)}</div></div>
  <div class="panel"><h3>Retrieved, in order</h3><ol class="retr">${a.retrieved.map(r=>`<li>${esc(r)}</li>`).join("")}</ol>
  <p class="note">${a.note?esc(a.note):a.regulations.length>1?"The question spans both regulations, so each one was searched separately and the results were interleaved.":"Routed to "+esc(a.regulations[0])+"."}</p></div></div>
  <div><div class="panel"><h3>Citations (${a.citations.length})</h3>${cites||'<p class="note">No citation: the question was stopped before any model call because no provision came close.</p>'}</div></div></div>`;
}
function evalv(){
  const pick=(m,s)=>D.reports.find(r=>r.mode===m&&r.split===s);
  const h=pick("hybrid","questions"),ho=pick("hybrid","held_out");const pct=x=>Math.round(x*100)+"%";
  const rows=["bm25","dense","hybrid"].map(m=>{const a=pick(m,"questions").summary,b=pick(m,"held_out").summary;
    return `<tr><td>${m==="bm25"?"BM25 only":m==="dense"?"Dense only (bge-small)":"<b>Hybrid (used)</b>"}</td><td class="n">${pct(a["hit@1"])}</td><td class="n">${pct(a["hit@5"])}</td><td class="n">${a.mrr}</td><td class="n">${pct(b["hit@1"])}</td><td class="n">${pct(b["hit@5"])}</td><td class="n">${b.mrr}</td></tr>`}).join("");
  const qrows=[...h.rows,...ho.rows].map(r=>`<tr><td>${r.id}</td><td>${esc(r.question)}</td><td>${r.expected.map(esc).join(", ")}${r.also_ok&&r.also_ok.length?'<div class="note">also accepted: '+r.also_ok.map(esc).join(", ")+'</div>':""}</td><td>${r.retrieved.slice(0,3).map(esc).join(", ")}</td><td>${r["hit@5"]?'<span class="pill p-ok">rank '+r.rank+'</span>':'<span class="pill p-bad">miss</span>'}</td></tr>`).join("");
  const oos=h.out_of_scope.map(o=>`<tr><td>${o.id}</td><td>${esc(o.question)}</td><td class="n">${o.best_dense}</td><td>${o.refused?'<span class="pill p-ok">refused</span>':'<span class="pill p-bad">answered</span>'}</td></tr>`).join("");
  return `<h1>Retrieval accuracy</h1><p class="lede">20 questions with the articles a lawyer would expect, scored at article level. The query glossary and fusion weights were tuned on these 20, so 12 more questions were written afterwards and never used for tuning. Both numbers are shown.</p>
  <div class="kpis"><div class="kpi"><b>${pct(h.summary["hit@5"])}</b><span>expected article in top 5, tuning set (20)</span></div>
  <div class="kpi"><b>${pct(ho.summary["hit@5"])}</b><span>expected article in top 5, held-out set (12)</span></div>
  <div class="kpi"><b>${pct(ho.summary["hit@1"])}</b><span>held-out, right article first</span></div>
  <div class="kpi"><b>${h.summary.out_of_scope_refused}</b><span>out-of-scope questions refused</span></div></div>
  <table><thead><tr><th>Retrieval</th><th class="n">Tuning hit@1</th><th class="n">Tuning hit@5</th><th class="n">Tuning MRR</th><th class="n">Held-out hit@1</th><th class="n">Held-out hit@5</th><th class="n">Held-out MRR</th></tr></thead><tbody>${rows}</tbody></table>
  <h2>Every question</h2><table><thead><tr><th>ID</th><th>Question</th><th>Expected</th><th>Top 3 retrieved</th><th>Result</th></tr></thead><tbody>${qrows}</tbody></table>
  <h2>Out of scope</h2><p class="note">Stopped before any model call when the closest provision scores below the calibrated cosine threshold.</p>
  <table><thead><tr><th>ID</th><th>Question</th><th class="n">Best score</th><th>Result</th></tr></thead><tbody>${oos}</tbody></table>`;
}
function chunking(){
  const s=D.stats;const ex=D.examples.map(e=>`<div class="cite"><div class="lbl"><a href="${esc(e.url)}" target="_blank" rel="noopener">${esc(e.label)}</a><code>${esc(e.id)}</code></div>
    <div class="t">${esc(e.chapter)}${e.title?" · "+esc(e.title):""}${e.refs.length?" · points to "+e.refs.map(r=>esc(r.regulation+(r.article?" Article "+r.article:""))).join(", "):""}</div><blockquote>${esc(e.text)}${e.text.length>=700?"…":""}</blockquote></div>`).join("");
  return `<h1>Chunking by legal structure</h1><p class="lede">The official EUR-Lex HTML marks every article, paragraph, recital and annex. Chunks follow those marks, never a token window, so every chunk is something you can cite.</p>
  <div class="kpis"><div class="kpi"><b>${s.chunks}</b><span>chunks in the index</span></div><div class="kpi"><b>${s.kinds.article}</b><span>article paragraphs and points</span></div><div class="kpi"><b>${s.kinds.recital}</b><span>recitals</span></div><div class="kpi"><b>${s.kinds.annex}</b><span>annex points</span></div></div>
  <div class="chain"><span>One chunk per numbered paragraph</span><i>·</i><span>Long paragraphs split at their points (a), (b)… with the lead-in kept</span><i>·</i><span>Definitions split per term: Article 4(11)</span><i>·</i><span>Annexes split at their numbered points</span><i>·</i><span>Each chunk keeps regulation, article, paragraph, title, chapter, EUR-Lex link and cross-references</span></div>
  <h2>Examples from the index</h2>${ex}`;
}
function api(){
  const a=D.asks[2];
  return `<h1>API</h1><p class="lede"><code>docker compose up --build</code> starts Qdrant and the FastAPI service. Set <code>LLM_PROVIDER</code> to <code>anthropic</code> or <code>openai</code> with the matching key; without a key it runs offline.</p>
  <div class="panel"><h3>Request</h3><pre>curl -s localhost:8000/ask -H 'content-type: application/json' \\
  -d '{"question": "${esc(a.question)}"}'</pre></div>
  <div class="panel"><h3>Response</h3><pre>${esc(JSON.stringify({question:a.question,covered:a.covered,answer:a.answer,citations:a.citations.slice(0,2),regulations:a.regulations,disclaimer:a.disclaimer},null,2))}</pre></div>`;
}
function render(){const h=decodeURIComponent(location.hash.slice(1))||"ask";const [v,arg]=h.split("/");
  const views={ask:()=>ask(arg),review:()=>OPS.review(D,esc,regPill),eval:evalv,chunking,admin:()=>OPS.admin(D,esc),api};document.getElementById("app").innerHTML=(views[v]||views.ask)();
  document.querySelectorAll("#nav a").forEach(a=>a.classList.toggle("on",a.getAttribute("href")==="#"+(views[v]?v:"ask")));window.scrollTo(0,0)}
window.addEventListener("hashchange",render);render();
</script></body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.site")
    ap.add_argument("--out", default="site/index.html")
    args = ap.parse_args(argv)
    print(build(Path(args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
