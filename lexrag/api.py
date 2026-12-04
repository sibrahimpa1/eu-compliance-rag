"""FastAPI service.

POST /ask returns a grounded answer with citations, statelessly. The /api routes run the same
answers through the service: jobs, the review queue, the answer library, the watch on EUR-Lex,
roles and the audit log. X-User stands in for your SSO.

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

from fastapi import Body, FastAPI, Header, HTTPException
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
    state["svc"] = Service(Store(db), retriever, state["answerer"].llm)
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
            "audit": state["svc"].audit.verify(), "integrations": state["svc"].integrations()}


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


def _read(user):
    _guard(_svc().roles.require, user, "read")


@app.post("/api/questions")
def api_question(body: dict = Body(...), x_user: str = Header(...)) -> dict:
    s = _svc()
    job = _guard(s.ask, x_user, str(body.get("question", "")).strip(), time.strftime("%Y-%m-%d"))
    s.jobs.run_due()
    return {"job": job, "answer": s.s.get("answers", s.jobs.get(job["id"])["payload"]["key"])}


@app.get("/api/answers")
def api_answers(x_user: str = Header(...)) -> list:
    _read(x_user)
    return _svc().answers()


@app.get("/api/review")
def api_review(x_user: str = Header(...)) -> list:
    _read(x_user)
    return [a for a in _svc().answers() if a["_status"] in ("in review", "stale")]


@app.post("/api/review/{key}/{what}")
def api_decide(key: str, what: str, body: dict = Body(default={}), x_user: str = Header(...)) -> dict:
    if what not in ("approve", "reject"):
        raise HTTPException(404, "Use approve or reject.")
    _guard(_svc().decide, x_user, key, what == "approve", body.get("note", ""))
    return _svc().s.get("answers", key)


@app.get("/api/library")
def api_library(x_user: str = Header(...)) -> list:
    _read(x_user)
    return _svc().s.list("library", limit=1000)


@app.post("/api/texts/check", status_code=202)
def api_check(x_user: str = Header(...)) -> dict:
    return _guard(_svc().check_texts, x_user, time.strftime("%Y-%m-%d"))


@app.post("/api/worker/run")
def api_worker(x_user: str = Header(...)) -> list:
    _read(x_user)
    return _svc().jobs.run_due()


@app.get("/api/jobs")
def api_jobs(x_user: str = Header(...)) -> list:
    _read(x_user)
    return _svc().jobs.list(limit=200)


@app.get("/api/errors")
def api_errors(x_user: str = Header(...)) -> list:
    _read(x_user)
    return _svc().jobs.list("dead")


@app.post("/api/errors/{job_id}/{what}")
def api_error_action(job_id: int, what: str, x_user: str = Header(...)) -> dict:
    if what not in ("retry", "drop"):
        raise HTTPException(404, "Use retry or drop.")
    _guard(_svc().error_action, x_user, job_id, what)
    return _svc().jobs.get(job_id)


@app.put("/api/settings/{key}")
def api_setting(key: str, body: dict = Body(...), x_user: str = Header(...)) -> dict:
    _guard(_svc().update_setting, x_user, key, body.get("value"))
    return {"key": key, "value": _svc().s.setting(key)}


@app.get("/api/audit")
def api_audit(x_user: str = Header(...)) -> dict:
    _read(x_user)
    return {"entries": _svc().audit.entries(limit=200), "verify": _svc().audit.verify()}


@app.get("/api/logs")
def api_logs(x_user: str = Header(...)) -> list:
    from .platform.logs import RECENT
    _read(x_user)
    return list(RECENT)
