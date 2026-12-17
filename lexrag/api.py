"""FastAPI service.

POST /ask returns a grounded answer with citations, statelessly. The /api routes run the same
answers through the service: jobs, the review queue, the answer library, the watch on EUR-Lex,
workspace collections with team access, the obligation map, roles and the audit log.

Every /api route needs `Authorization: Bearer clk_...` (keys are issued by an admin, stored hashed,
revocable, and rate limited per key). Behind an SSO proxy, LEXRAG_TRUST_X_USER=1 accepts the
proxy's X-User header instead. The document webhook is signed instead of keyed.

    POST /api/questions                    {"question": ...}: answered, or held for review
    GET  /api/answers, /api/review, /api/library
    POST /api/review/{key}/approve|reject  {"note": ...}: compliance lead only, never your own question
    POST /api/texts/check                  compare EUR-Lex with the index; changed provisions re-index
    GET  /api/jobs, /api/errors, /api/audit, /api/logs; POST /api/errors/{job}/retry|drop
    PUT  /api/settings/{key}; POST /api/worker/run
"""
from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from typing import List

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .answer import Answerer
from .corpus import sources
from .retrieval import Retriever

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    retriever = Retriever()
    state["answerer"] = Answerer(retriever)
    state["retriever"] = retriever
    from .platform.logs import setup
    from .platform.store import Store
    from .service import Service
    setup()
    db = os.environ.get("LEXRAG_DB", ":memory:")
    if db != ":memory:":
        os.makedirs(os.path.dirname(db) or ".", exist_ok=True)
    svc = Service(Store(db), retriever, state["answerer"].llm,
                  docs_secret=os.environ.get("DOCS_WEBHOOK_SECRET") or "whsec_docs_demo",
                  out_secret=os.environ.get("CLAUSE_WEBHOOK_SECRET") or "whsec_out_demo")
    if os.environ.get("LEXRAG_BOOTSTRAP_ADMIN_KEY"):
        svc.keys.issue("ida", "bootstrap", actor="system", token=os.environ["LEXRAG_BOOTSTRAP_ADMIN_KEY"])
    state["svc"] = svc
    yield
    state.clear()


app = FastAPI(title="EU compliance assistant (GDPR + AI Act)", version="0.1.0", lifespan=lifespan)


class AskRequest(BaseModel):
    question: str = Field(min_length=5, max_length=1000)


class Citation(BaseModel):
    regulation: str
    kind: str
    article: str
    paragraph: str
    point: str
    label: str
    title: str
    url: str
    supporting_text: str
    id: str


class AskResponse(BaseModel):
    question: str
    covered: bool
    answer: str
    citations: List[Citation]
    regulations: List[str]
    disclaimer: str
    provider: str
    retrieved: List[str]
    rejected_citations: List[dict]
    note: str


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> dict:
    return state["answerer"].ask(req.question.strip()).to_dict()


@app.get("/health")
def health() -> dict:
    r = state["retriever"]
    return {"ok": True, "mode": r.mode, "chunks": len(r.chunks), "provider": state["answerer"].llm.name,
            "store": type(r.store).__name__ if r.store else None, "jobs": state["svc"].jobs.counts(),
            "audit": state["svc"].audit.verify(), "integrations": state["svc"].integrations(),
            "schema_version": state["svc"].s.schema_version()}


@app.get("/sources")
def list_sources() -> dict:
    return sources()


def _svc():
    return state["svc"]


def _guard(fn, *a):
    from .platform.auth import Forbidden
    try:
        return fn(*a)
    except Forbidden as e:
        raise HTTPException(403, str(e))
    except KeyError:
        raise HTTPException(404, "Not found.")
    except ValueError as e:
        raise HTTPException(409, str(e))


def actor(authorization: str = Header(default=""), x_user: str = Header(default="")) -> str:
    """The user behind the request: an API key, or the SSO proxy's X-User when it is trusted."""
    s = _svc()
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    if token:
        who = s.keys.resolve(token)
        if not who:
            raise HTTPException(401, "Unknown or revoked API key.")
        bucket, user = who["key_id"], who["user"]
    elif x_user and os.environ.get("LEXRAG_TRUST_X_USER") == "1":
        bucket, user = "user:" + x_user, x_user
    else:
        raise HTTPException(401, "Send Authorization: Bearer <API key>.")
    ok, wait = s.limiter.take(bucket)
    if not ok:
        raise HTTPException(429, "Rate limit reached for this key.", headers={"Retry-After": str(wait)})
    return user


def _read(user):
    _guard(_svc().roles.require, user, "read")


@app.post("/api/questions")
def api_question(body: dict = Body(...), user: str = Depends(actor)) -> dict:
    s = _svc()
    q = str(body.get("question", "")).strip()
    job = _guard(s.ask, user, q, time.strftime("%Y-%m-%d"))
    s.jobs.run_due()
    return {"job": job, "answer": s.s.get("answers", s.jobs.get(job["id"])["payload"]["key"]), "asked_before": s.similar(q)}


@app.get("/api/answers")
def api_answers(status: str = Query(default=None), asker: str = Query(default=None), q: str = Query(default=None),
                offset: int = 0, limit: int = 25, user: str = Depends(actor)) -> dict:
    return _guard(_svc().page_answers, user, status, asker, q, offset, limit)


@app.get("/api/answers/{key}/evidence")
def api_evidence(key: str, user: str = Depends(actor)) -> dict:
    return _guard(_svc().evidence, user, key)


@app.get("/api/export/answers.csv", response_class=PlainTextResponse)
def api_export(user: str = Depends(actor)):
    csv_text = _guard(_svc().export_answers_csv, user)
    return PlainTextResponse(csv_text, media_type="text/csv", headers={"Content-Disposition": "attachment; filename=answers.csv"})


@app.get("/api/review")
def api_review(user: str = Depends(actor)) -> list:
    _read(user)
    return [a for a in _svc().answers() if a["_status"] in ("in review", "stale")]


@app.post("/api/review/{key}/{what}")
def api_decide(key: str, what: str, body: dict = Body(default={}), user: str = Depends(actor)) -> dict:
    if what not in ("approve", "reject"):
        raise HTTPException(404, "Use approve or reject.")
    _guard(_svc().decide, user, key, what == "approve", body.get("note", ""))
    return _svc().s.get("answers", key)


@app.get("/api/library")
def api_library(user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().s.list("library", limit=1000)


@app.get("/api/library/similar")
def api_similar(q: str, user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().similar(q)


@app.get("/api/collections")
def api_collections(user: str = Depends(actor)) -> list:
    from .workspace import COLLECTIONS
    s = _svc()
    _read(user)
    mine = s.collections_for(user)
    return [{"id": k, **v, "readable": k in mine,
             "documents": [{"id": d.id, "title": d.title, "version": d.version, "owner": d.owner, "clauses": len(d.chunks)}
                           for d in s.ws.docs.values() if d.collection == k] if k in mine else []}
            for k, v in COLLECTIONS.items()]


@app.get("/api/clauses/{chunk_id}")
def api_clause(chunk_id: str, user: str = Depends(actor)) -> dict:
    """One provision or clause with its neighbours, for reading a citation in context."""
    from .platform.auth import Forbidden
    from .service import USERS
    s = _svc()
    _read(user)
    if not s.ws.can_read(USERS[user]["team"], chunk_id):
        s.audit.record(user, "refused", f"clause:{chunk_id}", {"why": "collection not readable by team"}, USERS[user]["role"])
        raise HTTPException(403, "Your team can't read this collection.")
    pool = s.ws.chunks if chunk_id in s.ws.by_id else s.retriever.chunks
    i = next((n for n, c in enumerate(pool) if c.id == chunk_id), None)
    if i is None:
        raise HTTPException(404, "Not found.")
    c = pool[i]
    near = [x for x in pool[max(0, i - 2): i + 3] if x.regulation == c.regulation]
    return {"id": c.id, "label": c.label, "title": c.title, "text": c.text, "url": c.url,
            "context": [{"id": x.id, "label": x.label, "text": x.text} for x in near]}


@app.post("/api/documents", status_code=202)
def api_ingest(body: dict = Body(...), user: str = Depends(actor)) -> dict:
    return _guard(_svc().ingest, user, str(body.get("text", "")))


@app.post("/api/webhooks/documents", status_code=202)
async def api_doc_webhook(request: Request, x_clause_signature: str = Header(default="")) -> dict:
    from .platform.webhooks import BadSignature
    body = await request.body()
    try:
        return _svc().document_webhook(body, x_clause_signature)
    except BadSignature as e:
        raise HTTPException(401, str(e))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, f"Bad payload: {e}")


@app.get("/api/obligations")
def api_obligations(user: str = Depends(actor)) -> dict:
    from .obligations import summary
    rows = _guard(_svc().obligations, user)
    return {"summary": summary(rows), "rows": rows, "history": _svc().s.setting("obligation_history") or []}


@app.get("/api/flags")
def api_flags(user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().flags()


@app.post("/api/flags/{fid}/resolve")
def api_resolve(fid: str, body: dict = Body(default={}), user: str = Depends(actor)) -> dict:
    _guard(_svc().resolve_flag, user, fid, body.get("note", ""))
    return _svc().s.get("flags", fid)


@app.post("/api/texts/check", status_code=202)
def api_check(user: str = Depends(actor)) -> dict:
    return _guard(_svc().check_texts, user, time.strftime("%Y-%m-%d"))


@app.post("/api/worker/run")
def api_worker(user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().jobs.run_due()


@app.get("/api/jobs")
def api_jobs(user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().jobs.list(limit=200)


@app.get("/api/errors")
def api_errors(user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().jobs.list("dead")


@app.post("/api/errors/{job_id}/{what}")
def api_error_action(job_id: int, what: str, user: str = Depends(actor)) -> dict:
    if what not in ("retry", "drop"):
        raise HTTPException(404, "Use retry or drop.")
    _guard(_svc().error_action, user, job_id, what)
    return _svc().jobs.get(job_id)


@app.get("/api/settings")
def api_settings(user: str = Depends(actor)) -> dict:
    from .service import DEFAULT_SETTINGS, SETTINGS_SPEC
    _read(user)
    spec = {k: {"type": t.__name__, "allowed": list(r) if isinstance(r, tuple) else r} for k, (t, r) in SETTINGS_SPEC.items()}
    return {"values": {k: _svc().s.setting(k) for k in DEFAULT_SETTINGS}, "spec": spec, "schema_version": _svc().s.schema_version()}


@app.put("/api/settings/{key}")
def api_setting(key: str, body: dict = Body(...), user: str = Depends(actor)) -> dict:
    _guard(_svc().update_setting, user, key, body.get("value"))
    return {"key": key, "value": _svc().s.setting(key)}


@app.get("/api/keys")
def api_keys(user: str = Depends(actor)) -> list:
    _guard(_svc().roles.require, user, "keys.manage")
    return _svc().keys.list()


@app.post("/api/keys", status_code=201)
def api_issue_key(body: dict = Body(...), user: str = Depends(actor)) -> dict:
    return _guard(_svc().issue_key, user, str(body.get("user", "")), str(body.get("label", "")))


@app.delete("/api/keys/{key_id}")
def api_revoke_key(key_id: str, user: str = Depends(actor)) -> dict:
    _guard(_svc().revoke_key, user, key_id)
    return {"revoked": key_id}


@app.get("/api/audit")
def api_audit(action: str = Query(default=None), offset: int = 0, limit: int = 50, user: str = Depends(actor)) -> dict:
    _read(user)
    rows = _svc().audit.entries(limit=100000)
    if action:
        rows = [r for r in rows if r["action"] == action]
    limit = max(1, min(limit, 200))
    return {"entries": rows[offset:offset + limit], "total": len(rows), "next": offset + limit if offset + limit < len(rows) else None,
            "verify": _svc().audit.verify()}


@app.get("/api/logs")
def api_logs(user: str = Depends(actor)) -> list:
    from .platform.logs import RECENT
    _read(user)
    return list(RECENT)
