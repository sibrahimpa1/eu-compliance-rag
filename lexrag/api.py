"""FastAPI service: POST /ask returns a grounded answer with citations."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI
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
            "store": type(r.store).__name__ if r.store else None}


@app.get("/sources")
def list_sources() -> dict:
    return sources()
