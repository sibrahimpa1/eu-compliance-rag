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
    from .evaluate_workspace import run as workspace_eval
    from .llm import ReplayLLM
    from .retrieval import Retriever
    from .service import USERS, WORKSPACE_QUESTIONS
    from .workspace import COLLECTIONS, ScopedRetriever, Workspace

    retriever = Retriever(mode="hybrid")
    ws = Workspace()
    asks = []
    for q in SHOWCASE[:3] + WORKSPACE_QUESTIONS + SHOWCASE[3:]:
        by = {}
        for p in PERSONAS:
            scoped = ScopedRetriever(retriever, ws, Workspace.readable(USERS[p]["team"]))
            by[p] = Answerer(scoped, ReplayLLM()).ask(q).to_dict()
        asks.append({"question": q, "by": by})
    reports = []
    for mode in ("bm25", "dense", "hybrid"):
        r = retriever if mode == "hybrid" else Retriever(mode=mode, embedder=retriever.embedder, store=retriever.store)
        reports += [evaluate(r, split="questions"), evaluate(r, split="held_out")]
    b = by_id()
    chunks = load()
    examples = [{"id": i, "label": b[i].label, "title": b[i].title, "chapter": b[i].chapter, "text": b[i].text[:700],
                 "refs": [dict(r) for r in b[i].refs], "url": b[i].url} for i in CHUNK_EXAMPLES]
    stats = {"chunks": len(chunks), "sources": sources(), "clauses": len(ws.chunks), "documents": len(ws.docs),
             "kinds": {k: sum(1 for c in chunks if c.kind == k) for k in ("article", "recital", "annex")}}
    svc = svc_payload()
    wanted = {c["id"] for a in asks for x in a["by"].values() for c in x["citations"]}
    wanted |= {c["id"] for a in svc["answers"] for c in a["citations"]}
    wanted |= {r["provision"] for r in svc["obligations"]} | {c["id"] for c in svc["changes"]} | set(CHUNK_EXAMPLES)
    wanted |= {dict(r)["id"] for c in ws.chunks for r in c.refs} | {f["provision"] for f in svc["flags"]}
    data = {"asks": asks, "reports": reports, "examples": examples, "stats": stats, "svc": svc,
            "personas": {p: USERS[p] for p in USERS}, "collections": COLLECTIONS, "law": law_pages(wanted, b, ws),
            "docs": [{"id": d.id, "title": d.title, "collection": d.collection, "owner": d.owner, "version": d.version, "effective": d.effective,
                      "source": d.source, "clauses": [{"id": c.id, "label": c.label, "section": c.title, "number": c.number, "paragraph": c.paragraph,
                                                      "text": c.text, "refs": [dict(r)["id"] for r in c.refs]} for c in d.chunks]}
                     for d in sorted(ws.docs.values(), key=lambda d: (list(COLLECTIONS).index(d.collection), d.title))],
            "wseval": workspace_eval(Retriever(mode="bm25"), ws)}
    data = json.dumps(data, ensure_ascii=False)
    html = TEMPLATE.replace("/*__DATA__*/null", data.replace("</", "<\\/"))
    for name in ("style.css", "ops.js", "app.js"):
        html = html.replace(f"/*__{name}__*/", (ROOT / "lexrag" / "web" / name).read_text(encoding="utf-8"))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


PERSONAS = ["mira", "jonas", "ana"]


def law_pages(ids, b, ws) -> dict:
    """Each cited provision with the provisions around it in the same article, and the company clauses
    that rely on it, for reading a citation in context."""
    from .corpus import load
    from .service import AMENDED
    order = list(load())
    pos = {c.id: i for i, c in enumerate(order)}
    out = {}
    for cid in sorted(i for i in ids if i in b):
        c = b[cid]
        i = pos[cid]
        near = [x for x in order[max(0, i - 3): i + 4] if x.regulation == c.regulation and x.kind == c.kind and x.number == c.number]
        out[cid] = {"id": cid, "label": c.label, "title": c.title, "chapter": c.chapter, "regulation": c.regulation, "url": c.url,
                    "text": c.text, "amended": AMENDED.get(cid), "context": [{"id": x.id, "label": x.label, "text": x.text[:900]} for x in near],
                    "relied_on_by": [x.id for x in ws.citing(cid)]}
    return out


def svc_payload() -> dict:
    """The service run (questions, review, library, the corrigendum, jobs, audit) for the Review and
    Admin pages. Runs on keyword retrieval with sample answers, so it is the same on every build."""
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
        **round_two(svc, when),
    }


def round_two(svc, when) -> dict:
    """Workspace, obligation map, change impact, keys, settings and webhooks from the same run."""
    from .platform.store import MIGRATIONS
    from .service import DEFAULT_SETTINGS, SETTINGS_SPEC, USERS
    out_calls = svc.adapters["Outbound webhooks"].calls
    inbound = [{"at": when(e["at"]), "action": e["action"], "target": e["target"], "detail": e["detail"]}
               for e in reversed(svc.audit.entries(limit=1000)) if e["target"] and e["target"].startswith("webhook")]
    sample = "Can we rely on legitimate interest for marketing emails to existing customers?"
    return {
        "obligations": svc.obligations(), "history": [dict(h, at=when(h["at"])) for h in svc.s.setting("obligation_history") or []],
        "flags": [{k: f[k] for k in ("id", "clause", "label", "clause_text", "provision", "owner", "document")} | {"status": f["_status"], "at": when(f["at"])}
                  for f in svc.flags()],
        "keys": [{"id": k["id"], "user": k["user_id"], "label": k["label"], "created": when(k["created_at"]),
                  "revoked": when(k["revoked_at"]) if k["revoked_at"] else None} for k in svc.keys.list()],
        "settings": [{"key": k, "value": svc.s.setting(k), "type": SETTINGS_SPEC[k][0].__name__,
                      "allowed": list(SETTINGS_SPEC[k][1]) if isinstance(SETTINGS_SPEC[k][1], tuple) else SETTINGS_SPEC[k][1]} for k in DEFAULT_SETTINGS],
        "deliveries": [{"id": j["id"], "event": j["payload"]["event"], "attempts": j["attempts"], "status": j["status"], "at": when(j["created_at"])}
                       for j in svc.jobs.list(limit=1000) if j["kind"] == "webhook.deliver"][::-1],
        "signed_example": {"header": out_calls[-1]["headers"]["X-Clause-Signature"], "body": out_calls[-1]["body"]} if out_calls else None,
        "inbound": inbound, "schema": {"version": svc.s.schema_version(), "migrations": [v for v, _ in MIGRATIONS]},
        "asked_before": {"question": sample, "matches": svc.similar(sample)},
        "teams": {u: USERS[u]["team"] for u in USERS},
    }


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Clause: compliance answers from the law and your own documents</title>
<style>/*__style.css__*/</style></head><body>
<div class="banner">Demo on synthetic data: a fictional company's policies and contracts next to the official GDPR and AI Act texts. Answers are samples written for the demo; retrieval, quote checks, team access and the obligation map are real runs.</div>
<div class="book"><aside class="toc" id="toc" aria-label="Contents"></aside><main class="page" id="page"></main></div>
<div id="coach"></div>
<script>const D=/*__DATA__*/null;</script>
<script>/*__ops.js__*/</script>
<script>/*__app.js__*/</script>
</body></html>
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.site")
    ap.add_argument("--out", default="site/index.html")
    args = ap.parse_args(argv)
    print(build(Path(args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
