"""FastAPI service.

POST /ask returns a grounded answer with citations, statelessly. The /api routes run the same
answers through the service: jobs, the review queue, the answer library, the watch on EUR-Lex,
workspace collections with team access, the obligation map, roles and the audit log.

Every /api route needs `Authorization: Bearer clk_...` (keys are issued by an admin, stored hashed,
revocable, and rate limited per key). Behind an SSO proxy, LEXRAG_TRUST_X_USER=1 accepts the
proxy's X-User header instead. The document webhook is signed instead of keyed. /ask is open, with a
rate limit per address, only while no paid model is configured; with one, it needs a key too.

Environment: LEXRAG_WORKER=0 turns the background worker off, LEXRAG_EURLEX=live compares with the real
EUR-Lex every night (otherwise the check replays a sample corrigendum), CLAUSE_WEBHOOK_SECRET turns on
outbound webhooks, SLACK_WEBHOOK_URL sends review notices to Slack.

    POST /api/questions                    {"question": ...}: answered, or held for review
    GET  /api/answers, /api/review, /api/library
    POST /api/review/{key}/approve|reject  {"note": ...}: compliance lead only, never your own question
    POST /api/texts/check                  compare EUR-Lex with the index; changed provisions re-index
    POST /api/contracts/check|redline      a .docx or text as the body; nothing of it is stored
    GET  /api/jobs, /api/errors, /api/audit, /api/logs; POST /api/errors/{job}/retry|drop
    PUT  /api/settings/{key}; POST /api/worker/run
"""
from __future__ import annotations

import json
import os
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, model_validator

from .answer import Answerer
from .contract import Unreadable
from .corpus import sources
from .platform.http import Guards
from .platform.worker import Worker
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
    live = os.environ.get("LEXRAG_EURLEX") == "live"
    svc = Service(Store(db), retriever, state["answerer"].llm,
                  docs_secret=os.environ.get("DOCS_WEBHOOK_SECRET") or None,
                  out_secret=os.environ.get("CLAUSE_WEBHOOK_SECRET") or None,     # no secret, no events
                  adapters=live_adapters(live))
    if os.environ.get("LEXRAG_BOOTSTRAP_ADMIN_KEY"):
        svc.keys.issue("ida", "bootstrap", actor="system", token=os.environ["LEXRAG_BOOTSTRAP_ADMIN_KEY"])
    state["svc"] = svc
    if os.environ.get("LEXRAG_WORKER", "1") != "0":
        state["worker"] = Worker(svc.jobs, svc.s.clock, nightly=svc.nightly_check if live else None,
                                 hour=lambda: svc.s.setting("check_hour_utc")).start()
    yield
    if state.get("worker"):
        state["worker"].stop()
    state.clear()


def live_adapters(eurlex: bool) -> dict:
    from .platform.adapters import Mock
    from .platform.outbound import LivePost
    out = {}
    if eurlex:
        from .ingest import fetch_texts
        out["EUR-Lex"] = Mock("EUR-Lex", {"fetch": lambda **k: fetch_texts()}, mode="live")
    if os.environ.get("CLAUSE_WEBHOOK_SECRET"):
        out["Outbound webhooks"] = LivePost("Outbound webhooks")
    if os.environ.get("SLACK_WEBHOOK_URL"):
        out["Slack"] = LivePost("Slack", url=os.environ["SLACK_WEBHOOK_URL"])
    return out


app = FastAPI(title="EU compliance assistant (GDPR + AI Act)", version="0.2.0", lifespan=lifespan)
app.add_middleware(Guards)


def whole(v):
    """JSON may carry half of a character pair (a cut emoji). It can't be stored or sent back, so it becomes the
    replacement character here, before anything keeps it."""
    if isinstance(v, str):
        return v.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    if isinstance(v, dict):
        return {whole(k): whole(x) for k, x in v.items()}
    return [whole(x) for x in v] if isinstance(v, list) else v


class Body(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _whole(cls, v):
        return whole(v)


class AskRequest(Body):
    question: str = Field(min_length=5, max_length=1000)


class Decision(Body):
    note: str = Field(default="", max_length=2000)
    version: Optional[int] = None


class DocumentIn(Body):
    text: str = Field(min_length=1, max_length=500_000)


class SettingIn(Body):
    value: Any = None


class RedlineIn(Body):
    text: Optional[str] = Field(default=None, max_length=4000)
    version: Optional[int] = None


class AssessmentIn(Body):
    name: Optional[str] = Field(default=None, max_length=200)
    purpose: Optional[str] = Field(default=None, max_length=1000)
    facts: Optional[Dict[str, Any]] = None
    evidence: Optional[Dict[str, Any]] = None
    version: Optional[int] = None


class BreachIn(Body):
    facts: Dict[str, Any]
    version: Optional[int] = None


class KeyIn(Body):
    user: str = Field(max_length=60)
    label: str = Field(default="", max_length=120)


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


@app.get("/health")
def health() -> dict:
    """The process is up. Says nothing about the inside: it needs no key."""
    return {"ok": True}


@app.get("/ready")
def ready() -> JSONResponse:
    """The database answers, the index is loaded and the worker is running."""
    try:
        s = _svc()
        s.s.x("SELECT 1").fetchone()
        ok = bool(s.retriever.chunks) and (state.get("worker") is None or state["worker"].alive())
    except Exception:  # noqa: BLE001 - any failure here means not ready
        ok = False
    return JSONResponse({"ready": ok}, 200 if ok else 503)


@app.get("/sources")
def list_sources() -> dict:
    return sources()


def _svc():
    return state["svc"]


def _guard(fn, *a):
    from .platform.auth import Forbidden
    from .platform.store import Conflict
    try:
        return fn(*a)
    except Forbidden as e:
        raise HTTPException(403, str(e))
    except KeyError:
        raise HTTPException(404, "Not found.")
    except Unreadable as e:
        raise HTTPException(422, str(e))
    except Conflict as e:
        raise HTTPException(409, str(e))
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
        if x_user not in s.roles.users:
            raise HTTPException(401, "Unknown user.")
        bucket, user = "user:" + x_user, x_user
    else:
        raise HTTPException(401, "Send Authorization: Bearer <API key>.")
    _spend(bucket)
    return user


def _spend(bucket):
    ok, wait = _svc().limiter.take(bucket)
    if not ok:
        raise HTTPException(429, "Rate limit reached.", headers={"Retry-After": str(wait)})


def _read(user):
    _guard(_svc()._require, user, "read")


def _ops(user):
    _guard(_svc()._require, user, "ops.read")


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, request: Request, authorization: str = Header(default=""), x_user: str = Header(default="")) -> dict:
    free = _svc().llm.name.split(":")[0] in ("extractive", "replay")
    if free and not authorization:
        _spend("ip:" + (request.client.host if request.client else "?"))
    else:
        _guard(_svc()._require, actor(authorization, x_user), "ask")
    return Answerer(_svc().retriever, _svc().llm).ask(req.question.strip()).to_dict()


@app.get("/api/status")
def api_status(user: str = Depends(actor)) -> dict:
    _ops(user)
    s, r = _svc(), state["retriever"]
    return {"mode": r.mode, "chunks": len(r.chunks), "provider": s.llm.name, "store": type(r.store).__name__ if r.store else None,
            "jobs": s.jobs.counts(), "audit": s.audit.verify(), "integrations": s.integrations(), "schema_version": s.s.schema_version()}


@app.post("/api/questions")
def api_question(body: AskRequest, user: str = Depends(actor)) -> dict:
    s = _svc()
    q = body.question.strip()
    job = _guard(s.ask, user, q, time.strftime("%Y-%m-%d"))
    s.jobs.run_due(limit=1, only=job["id"])     # answer this one now; the worker takes the rest
    rec = s.s.get("answers", s.jobs.get(job["id"])["payload"]["key"])
    return {"job": job, "answer": rec and s.redact(user, rec), "asked_before": s.similar(q, user=user)}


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
    return _guard(_svc().review_queue, user)


@app.post("/api/review/{key}/{what}")
def api_decide(key: str, what: str, body: Decision = Decision(), user: str = Depends(actor)) -> dict:
    if what not in ("approve", "reject"):
        raise HTTPException(404, "Use approve or reject.")
    _guard(_svc().decide, user, key, what == "approve", body.note, body.version)
    return _svc().redact(user, _svc().s.get("answers", key))


@app.get("/api/library")
def api_library(user: str = Depends(actor)) -> list:
    return _guard(_svc().library, user)


@app.get("/api/library/similar")
def api_similar(q: str = Query(max_length=1000), user: str = Depends(actor)) -> list:
    _read(user)
    return _svc().similar(q, user=user)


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
def api_ingest(body: DocumentIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().ingest, user, body.text)


@app.post("/api/webhooks/documents", status_code=202)
async def api_doc_webhook(request: Request, x_clause_signature: str = Header(default="")) -> dict:
    from .platform.webhooks import BadSignature
    body = await request.body()
    try:
        return _svc().document_webhook(body, x_clause_signature)
    except BadSignature as e:
        raise HTTPException(401, str(e))
    except ValueError as e:
        raise HTTPException(400, "The body isn't valid JSON." if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)) else str(e))


@app.get("/api/obligations")
def api_obligations(user: str = Depends(actor)) -> dict:
    from .obligations import summary
    rows = _guard(_svc().obligations, user)
    return {"summary": summary(rows), "rows": rows, "history": _svc().s.setting("obligation_history") or []}


@app.get("/api/flags")
def api_flags(user: str = Depends(actor)) -> list:
    return _guard(_svc().flags_for, user)


@app.post("/api/flags/{fid}/resolve")
def api_resolve(fid: str, body: Decision = Decision(), user: str = Depends(actor)) -> dict:
    _guard(_svc().resolve_flag, user, fid, body.note)
    return _svc().s.get("flags", fid)


@app.get("/api/redlines")
def api_redlines(user: str = Depends(actor)) -> list:
    """For each open row of the map, the clause change that would close it and its effect on every other row."""
    return _guard(_svc().redlines, user)


@app.put("/api/redlines/{obligation}")
def api_save_redline(obligation: str, body: RedlineIn = RedlineIn(), user: str = Depends(actor)) -> dict:
    return _guard(_svc().save_redline, user, obligation, body.text, body.version)


@app.post("/api/redlines/{rid}/{what}")
def api_decide_redline(rid: str, what: str, body: Decision = Decision(), user: str = Depends(actor)) -> dict:
    if what not in ("accept", "reject", "undo"):
        raise HTTPException(404, "Use accept, reject or undo.")
    if what == "undo":
        _guard(_svc().undo_redline, user, rid)
        return {"id": rid, "status": "undone"}
    return {"id": rid, "status": _guard(_svc().decide_redline, user, rid, what == "accept", body.note, body.version)}


@app.get("/api/redlines/{rid}/docx")
def api_redline_docx(rid: str, user: str = Depends(actor)) -> Response:
    data = _guard(_svc().redline_docx, user, rid)
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": "attachment; filename=redline.docx"})


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


async def _contract(request: Request, only: Optional[str]):
    from .contract import ITEMS
    body = await request.body()
    picked = None if only is None else [x for x in only.split(",") if x]
    if picked and set(picked) - {i["id"] for i in ITEMS}:
        raise HTTPException(422, "only takes: " + ", ".join(i["id"] for i in ITEMS))
    return (body if body[:2] == b"PK" else body.decode("utf-8", "replace")), picked


@app.post("/api/contracts/check")
async def api_check_contract(request: Request, only: Optional[str] = Query(default=None, max_length=200), user: str = Depends(actor)) -> dict:
    """The body is the contract itself: a .docx, or text. What Article 28(3) and 33(2) of the GDPR ask of it, clause by
    clause, and the changes that would close the gaps. Nothing of it is kept."""
    data, picked = await _contract(request, only)
    return await run_in_threadpool(_guard, _svc().check_contract, user, data, picked)


@app.post("/api/contracts/redline")
async def api_redline_contract(request: Request, only: Optional[str] = Query(default=None, max_length=200), user: str = Depends(actor)) -> Response:
    """The same body back as a Word file with those changes tracked."""
    data, picked = await _contract(request, only)
    out = await run_in_threadpool(_guard, _svc().redline_contract, user, data, picked)
    return Response(out, media_type=DOCX, headers={"Content-Disposition": "attachment; filename=contract-redline.docx"})


@app.get("/api/assessments/questions")
def api_questions(user: str = Depends(actor)) -> dict:
    from .assess import CLASSES, QUESTIONS
    _read(user)
    return {"questions": QUESTIONS, "classes": CLASSES}


@app.get("/api/assessments")
def api_assessments(user: str = Depends(actor)) -> list:
    return _guard(_svc().assessments, user)


@app.post("/api/assessments", status_code=201)
def api_new_assessment(body: AssessmentIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().save_assessment, user, None, body.name, body.purpose, body.facts, body.evidence)


@app.patch("/api/assessments/{aid}")
def api_change_assessment(aid: str, body: AssessmentIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().save_assessment, user, aid, body.name, body.purpose, body.facts, body.evidence, body.version)


@app.post("/api/assessments/{aid}/sign")
def api_sign(aid: str, body: Decision = Decision(), user: str = Depends(actor)) -> dict:
    return _guard(_svc().sign_assessment, user, aid, body.version)


@app.get("/api/breaches")
def api_breaches(user: str = Depends(actor)) -> list:
    return _guard(_svc().breaches, user)


@app.post("/api/breaches", status_code=201)
def api_report_breach(body: BreachIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().save_breach, user, None, body.facts)


@app.patch("/api/breaches/{bid}")
def api_change_breach(bid: str, body: BreachIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().save_breach, user, bid, body.facts, body.version)


@app.post("/api/breaches/{bid}/{action}")
def api_breach_action(bid: str, action: str, body: Decision = Decision(), user: str = Depends(actor)) -> dict:
    """notify, complete, people or close: records the step as taken now, or says what it still needs."""
    return _guard(_svc().breach_action, user, bid, action, body.version)


@app.post("/api/texts/check", status_code=202)
def api_check(user: str = Depends(actor)) -> dict:
    return _guard(_svc().check_texts, user, time.strftime("%Y-%m-%d"))


@app.post("/api/worker/run")
def api_worker(user: str = Depends(actor)) -> list:
    _guard(_svc()._require, user, "worker.run")
    return _svc().jobs.run_due()


@app.get("/api/jobs")
def api_jobs(user: str = Depends(actor)) -> list:
    _ops(user)
    return _svc().jobs.list(limit=200)


@app.get("/api/errors")
def api_errors(user: str = Depends(actor)) -> list:
    _ops(user)
    return _svc().jobs.list("dead")


@app.post("/api/errors/{job_id}/{what}")
def api_error_action(what: str, job_id: int = Path(ge=1, le=2**63 - 1), user: str = Depends(actor)) -> dict:
    if what not in ("retry", "drop"):
        raise HTTPException(404, "Use retry or drop.")
    _guard(_svc().error_action, user, job_id, what)
    return _svc().jobs.get(job_id)


@app.get("/api/settings")
def api_settings(user: str = Depends(actor)) -> dict:
    from .service import DEFAULT_SETTINGS, SETTINGS_SPEC
    _ops(user)
    spec = {k: {"type": t.__name__, "allowed": list(r) if isinstance(r, tuple) else r} for k, (t, r) in SETTINGS_SPEC.items()}
    return {"values": {k: _svc().s.setting(k) for k in DEFAULT_SETTINGS}, "spec": spec, "schema_version": _svc().s.schema_version()}


@app.put("/api/settings/{key}")
def api_setting(key: str, body: SettingIn, user: str = Depends(actor)) -> dict:
    _guard(_svc().update_setting, user, key, body.value)
    return {"key": key, "value": _svc().s.setting(key)}


@app.get("/api/keys")
def api_keys(user: str = Depends(actor)) -> list:
    _guard(_svc()._require, user, "keys.manage")
    return _svc().keys.list()


@app.post("/api/keys", status_code=201)
def api_issue_key(body: KeyIn, user: str = Depends(actor)) -> dict:
    return _guard(_svc().issue_key, user, body.user, body.label)


@app.delete("/api/keys/{key_id}")
def api_revoke_key(key_id: str, user: str = Depends(actor)) -> dict:
    _guard(_svc().revoke_key, user, key_id)
    return {"revoked": key_id}


@app.get("/api/audit")
def api_audit(action: str = Query(default=None), offset: int = 0, limit: int = 50, user: str = Depends(actor)) -> dict:
    _ops(user)
    rows = _svc().audit.entries(limit=100000)
    if action:
        rows = [r for r in rows if r["action"] == action]
    offset, limit = max(0, offset), max(1, min(limit, 200))
    return {"entries": rows[offset:offset + limit], "total": len(rows), "next": offset + limit if offset + limit < len(rows) else None,
            "verify": _svc().audit.verify()}


@app.get("/api/logs")
def api_logs(user: str = Depends(actor)) -> list:
    from .platform.logs import RECENT
    _ops(user)
    return list(RECENT)
