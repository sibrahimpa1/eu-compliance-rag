"""Build the static demo: one HTML file with the texts, the sample answers, a run of the service on the
sample company and the browser rules (web/). No CDN, no network calls, and a content policy that only
allows the page's own script and style.

  python -m lexrag.site --out site/index.html
  python -m lexrag.site --mode bm25            # no model download; accuracy from evals/report.json
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = Path(__file__).resolve().parent / "web"
REPO = "https://github.com/sibrahimpa1/eu-compliance-rag"
SHOWCASE = [
    "Can I use legitimate interest to send marketing emails to my existing customers?",
    "We want to use an AI tool to screen job applicants. Is it high-risk, and what do we have to do?",
    "Can our high-risk AI system process sensitive personal data to detect bias, and what does the GDPR say about it?",
    "What VAT rate applies to digital services sold to consumers in Germany?",
]
PERSONAS = ["mira", "jonas", "ana"]
CHUNK_EXAMPLES = [["One chunk per numbered paragraph", "AIAct-article-10-5"], ["A long paragraph is split at its points, with the lead-in kept", "AIAct-article-5-1-f"],
                  ["Definitions are split by term", "GDPR-article-4-11"], ["Annexes are split at their points", "AIAct-annex-III-4"], ["Recitals stay whole", "GDPR-recital-47"]]
API = [["POST /api/questions", "Ask, from the collections your team can read"], ["GET /api/answers", "The question log"], ["GET /api/answers/{key}/evidence", "Quotes, text hashes and audit trail of one answer"],
       ["POST /api/review/{key}/approve|reject", "Decide on an answer"], ["GET /api/obligations", "The obligation map"], ["GET /api/redlines", "The change that closes each open row"],
       ["PUT /api/redlines/{obligation}", "Save or edit a redline"], ["POST /api/redlines/{id}/accept|reject|undo", "The document owner decides"], ["GET /api/redlines/{id}/docx", "Word file with tracked changes"],
       ["GET|POST /api/assessments", "AI system assessments"], ["POST /api/assessments/{id}/sign", "Sign a revision"], ["GET|POST /api/breaches", "Breach cases"],
       ["POST /api/breaches/{id}/notify|complete|people|close", "Record a step"], ["POST /api/contracts/check|redline", "Check a processor's contract, or get it back with tracked changes"], ["POST /api/documents", "Add or update a document"], ["POST /api/webhooks/documents", "Signed change notice"],
       ["POST /api/texts/check", "Compare EUR-Lex with the index"], ["GET /api/audit", "The audit log"], ["GET /health, /ready", "Liveness and readiness"]]


def when(t):
    return time.strftime("%a %d %b %H:%M", time.gmtime(t))


def payload(mode: str = "hybrid") -> dict:
    os.environ.setdefault("LLM_PROVIDER", "replay")
    from . import webdata
    from .answer import Answerer
    from .corpus import by_id, sources
    from .evaluate import evaluate
    from .evaluate_workspace import run as workspace_eval
    from .llm import ReplayLLM
    from .retrieval import Retriever
    from .service import AMENDED, USERS, WORKSPACE_QUESTIONS, demo_run
    from .workspace import COLLECTIONS, WORKSPACE, ScopedRetriever, Workspace, parse

    retriever = Retriever(mode=mode)
    asks = []
    for q in SHOWCASE[:3] + WORKSPACE_QUESTIONS + SHOWCASE[3:]:
        by = {}
        for p in PERSONAS:
            a = Answerer(ScopedRetriever(retriever, Workspace(), Workspace.readable(USERS[p]["team"])), ReplayLLM()).ask(q).to_dict()
            by[p] = {"covered": a["covered"], "answer": a["answer"], "citations": [{k: c[k] for k in ("id", "supporting_text")} for c in a["citations"]]}
        asks.append({"question": q, "by": by})
    if mode == "hybrid":
        reports = []
        for m in ("bm25", "dense", "hybrid"):
            r = retriever if m == "hybrid" else Retriever(mode=m, embedder=retriever.embedder, store=retriever.store)
            reports += [evaluate(r, split="questions"), evaluate(r, split="held_out")]
    else:
        reports = json.loads((ROOT / "evals" / "report.json").read_text(encoding="utf-8"))

    svc = demo_run(retriever=Retriever(mode="bm25"))
    orig, law = by_id(), webdata.law()
    for c in law:
        c["text"] = svc.text(c["id"])
        c["anchor"] = c.pop("url").split("#", 1)[1] if "#" in c["url"] else ""
    changes = [{"id": cid, "label": orig[cid].label, "title": orig[cid].title, "at": "2 December", "what": "Corrected on EUR-Lex (sample)",
                "parts": [[orig[cid].text, svc.text(cid)]], "law": True, "open": cid} for cid in sorted(AMENDED)]
    old, new = parse((WORKSPACE / "ai-use-policy.md").read_text(encoding="utf-8")), svc.ws.docs["ai-use"]
    was = {c.id: c.text for c in old.chunks}
    parts = [[was.get(c.id, ""), c.text] for c in new.chunks if was.get(c.id) != c.text]
    changes.append({"id": "ai-use", "label": f"{new.title}, version {new.version}", "title": f"From {new.source}", "at": "3 December", "what": "New clauses",
                    "parts": parts, "law": False, "open": next(c.id for c in new.chunks if c.id not in was)})
    plain = lambda r: dict({k: v for k, v in r.items() if not k.startswith("_") and k != "texts"}, status=r["_status"])  # noqa: E731
    data = {
        "repo": REPO, "now": svc.s.clock(), "eurlex": {k: v["url"].split("#")[0] for k, v in sources().items()}, "law": law,
        "law_was": {cid: orig[cid].text for cid in AMENDED}, "docs": webdata.documents(svc.ws), "at": svc.ws.clause_at, "recheck": svc.s.setting("recheck") or {},
        "flags": [dict({k: f[k] for k in ("clause", "provision", "owner")}, status=f["_status"]) for f in svc.flags()], "rules": webdata.rules(),
        "asks": asks, "personas": USERS, "collections": COLLECTIONS, "changes": changes,
        "assessments": [plain(a) for a in svc.s.list("assessments")][::-1], "breaches": [plain(b) for b in svc.s.list("breaches")],
        "reports": [{"mode": r["mode"], "split": r["split"], "summary": r["summary"],
                     "rows": [{k: x[k] for k in ("question", "expected", "retrieved", "hit@5", "rank")} for x in r["rows"]] if r["mode"] == "hybrid" else []} for r in reports],
        "wseval": workspace_eval(Retriever(mode="bm25"), Workspace()), "examples": CHUNK_EXAMPLES, "api": API, "svc": service_run(svc),
        "sample": (WORKSPACE.parent / "samples" / "supplier-draft.md").read_text(encoding="utf-8")}
    data["build"] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:12]
    return data


def service_run(svc) -> dict:
    """What the sample week left behind: answers, jobs, deliveries, keys and the audit log."""
    from .service import DEFAULT_SETTINGS, SETTINGS_SPEC
    from .platform.logs import RECENT
    answers = []
    for a in svc.answers():
        x = a["answer"]
        answers.append({"key": a["key"], "user": a["user"], "at": when(a["at"]), "question": a["question"], "status": a["_status"], "reasons": a["reasons"],
                        "reviewed_by": a.get("reviewed_by") or x.get("reviewed_by"), "note": a.get("note", ""), "answer": x["answer"],
                        "citations": [{k: c[k] for k in ("id", "supporting_text")} for c in x["citations"]]})
    jobs, kinds = svc.jobs.list(limit=1000), {}
    failed = {r["job"]: r["error"] for r in RECENT if r.get("msg") == "job failed"}
    for j in jobs:
        k = kinds.setdefault(j["kind"], {"kind": j["kind"], "done": 0, "retried": 0, "dead": 0})
        k["done"] += j["status"] == "done"
        k["retried"] += j["attempts"] > 1
        k["dead"] += j["status"] == "dead"
    return {
        "answers": answers, "roles": svc.roles.matrix(), "library": [{"question": x["question"]} for x in svc.s.list("library")],
        "history": [dict(x, at=when(x["at"])) for x in svc.s.setting("obligation_history") or []], "kinds": sorted(kinds.values(), key=lambda k: k["kind"]),
        "notable": [{"kind": j["kind"], "attempts": j["attempts"], "status": j["status"], "error": j["last_error"] or failed.get(j["id"], ""), "at": when(j["created_at"])}
                    for j in reversed(jobs) if j["attempts"] > 1],
        "audit": [{"at": when(e["at"]), "actor": e["actor"], "action": e["action"], "target": e["target"], "hash": e["hash"][:10],
                   "detail": {"why": e["detail"]["why"]} if (e["detail"] or {}).get("why") else None} for e in svc.audit.entries(limit=200)],
        "verify": svc.audit.verify(), "integrations": [{"name": a["name"], "mode": a["mode"]} for a in svc.integrations()],
        "deliveries": [{"event": j["payload"]["event"], "status": j["status"], "at": when(j["created_at"])} for j in jobs if j["kind"] == "webhook.deliver"],
        "inbound": [{"at": when(e["at"]), "action": e["action"], "detail": {"why": (e["detail"] or {}).get("why")}} for e in svc.audit.entries(limit=1000)
                    if (e["target"] or "").startswith("webhook")],
        "keys": [{"id": k["id"], "user": k["user_id"], "label": k["label"], "revoked": bool(k["revoked_at"])} for k in svc.keys.list()],
        "settings": [{"key": k, "value": svc.s.setting(k), "type": SETTINGS_SPEC[k][0].__name__,
                      "allowed": list(SETTINGS_SPEC[k][1]) if isinstance(SETTINGS_SPEC[k][1], tuple) else SETTINGS_SPEC[k][1]} for k in DEFAULT_SETTINGS]}


def render(data: dict) -> str:
    """One page. The policy names the hash of its script and style, so nothing else can run in it."""
    read = lambda n: (WEB / n).read_text(encoding="utf-8")  # noqa: E731
    script = "\n".join(read(n) for n in ("rules.js", "search.js", "docx.js", "contract.js", "state.js", "icons.js", "app.js"))
    font = base64.b64encode((WEB / "fonts" / "figtree.woff2").read_bytes()).decode()
    style = read("style.css").replace("__FONT__", f"data:font/woff2;base64,{font}")
    sha = lambda t: "'sha256-" + base64.b64encode(hashlib.sha256(t.encode()).digest()).decode() + "'"  # noqa: E731
    csp = f"default-src 'none'; script-src {sha(script)}; style-src {sha(style)}; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"
    page = read("page.html")
    for name, text in (("CSP", csp), ("STYLE", style), ("DATA", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")), ("SCRIPT", script)):
        a, b = page.split(f"__{name}__")
        page = a + text + b
    return page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="lexrag.site")
    ap.add_argument("--out", default="site/index.html")
    ap.add_argument("--mode", default="hybrid", choices=["hybrid", "bm25"])
    args = ap.parse_args(argv)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(payload(args.mode)), encoding="utf-8")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
