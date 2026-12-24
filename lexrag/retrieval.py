"""Hybrid retrieval over legal chunks: BM25 + dense vectors, fused, routed by regulation.

- Explicit references in the question ("Article 22 GDPR", "Annex III") are looked up directly.
- A router decides which regulation(s) a question is about. When it spans both, each
  regulation is searched separately and the results are interleaved, so one text cannot
  crowd out the other.
- Cross-references inside a hit (an AI Act provision that points to the GDPR) pull in the
  provision it points to.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .corpus import REGULATIONS, Chunk, load
from .embeddings import Embedder, get_embedder
from .store import VectorStore, get_store

STOP = set("""a an and are as at be by can do does for from has have how i if in is it its may must my of on or our
shall should that the their there these this to under was we what when where which who will with without you your
under about any into than then them they such also other""".split())

GDPR_TERMS = ["gdpr", "personal data", "data subject", "controller", "processor", "data protection", "dpo",
              "consent", "lawful basis", "legitimate interest", "erasure", "right to be forgotten", "data breach",
              "dpia", "impact assessment", "cookies", "privacy", "special categor", "transfer", "supervisory authority",
              "2016/679", "data portability", "profiling"]
AI_TERMS = ["ai act", "ai system", "artificial intelligence", "high-risk", "high risk", "provider", "deployer",
            "general-purpose", "general purpose", "gpai", "foundation model", "prohibited", "conformity", "ce marking",
            "chatbot", "deepfake", "emotion recognition", "biometric", "ai literacy", "transparency obligation",
            "2024/1689", "model", "machine learning", "algorithm"]

ART_REF = re.compile(r"\b(?:article|art\.?)\s*(\d+)(?:\s*\((\d+)\))?", re.I)
ANNEX_REF = re.compile(r"\bannex\s+([IVX]+)\b", re.I)


# Plain words people use -> the words the regulations use. Appended to the query, never replacing it.
GLOSSARY = {
    "chatbot": "AI systems intended to interact directly with natural persons informed interacting with an AI system",
    "talk to": "interact directly with natural persons",
    "delete": "erasure right to erasure",
    "deleted": "erasure right to erasure",
    "forgotten": "erasure",
    "copy of": "right of access by the data subject",
    "fine": "administrative fines penalties",
    "fines": "administrative fines penalties",
    "privacy notice": "information to be provided where personal data are collected from the data subject",
    "privacy policy": "information to be provided to the data subject",
    "health": "special categories of personal data data concerning health",
    "sensitive": "special categories of personal data",
    "banned": "prohibited AI practices",
    "transfer": "transfers of personal data to third countries",
    "united states": "third country adequacy decision appropriate safeguards",
    "us cloud": "third country",
    "job applicants": "recruitment or selection of natural persons employment",
    "hiring": "recruitment or selection of natural persons employment",
    "breach": "personal data breach notification",
    "chatgpt": "general-purpose AI model",
    "bias": "bias detection and correction",
    "marketing": "direct marketing legitimate interests",
    "legitimate interest": "lawfulness of processing necessary for the purposes of the legitimate interests pursued by the controller",
    "have to do": "obligations of deployers of high-risk AI systems",
    "how long do we keep": "personal data kept in a form which permits identification for no longer than is necessary",
    "what do we need to do": "obligations of deployers of high-risk AI systems",
}


def expand(question: str) -> str:
    q = question.lower()
    extra = [v for k, v in GLOSSARY.items() if re.search(rf"\b{re.escape(k)}\b", q)]
    return question + ("\n" + "; ".join(extra) if extra else "")


def tokenize(text: str) -> list:
    return [t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower()) if t not in STOP and len(t) > 1]


class BM25:
    def __init__(self, chunks, k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.docs = [Counter(tokenize(c.embed_text())) for c in chunks]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = sum(self.lens) / max(len(self.lens), 1)
        df = Counter(t for d in self.docs for t in d)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def search(self, query: str, k: int = 20, regulation: str | None = None) -> list:
        q = tokenize(query)
        scores = []
        for i, d in enumerate(self.docs):
            if regulation and self.chunks[i].regulation != regulation:
                continue
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avg))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return [(self.chunks[i], s) for s, i in scores[:k]]


def route(question: str) -> list:
    """Which regulation(s) the question is about. Both when it names both or names neither clearly."""
    q = question.lower()
    g = sum(1 for t in GDPR_TERMS if t in q)
    a = sum(1 for t in AI_TERMS if t in q)
    named_g = "gdpr" in q or "2016/679" in q or "data protection regulation" in q
    named_a = "ai act" in q or "2024/1689" in q
    if named_g and named_a:
        return list(REGULATIONS)
    if named_g and not named_a:
        return ["GDPR"] if a < 2 else list(REGULATIONS)
    if named_a and not named_g:
        return ["AI Act"] if g < 2 else list(REGULATIONS)
    if g and a:
        return list(REGULATIONS)
    if g:
        return ["GDPR"]
    if a:
        return ["AI Act"]
    return list(REGULATIONS)


def explicit_refs(question: str, regs: list, chunks) -> list:
    hits = []
    for m in ART_REF.finditer(question):
        art, para = m.group(1), m.group(2)
        for c in chunks:
            if c.kind == "article" and c.number == art and c.regulation in regs and (not para or c.paragraph == para):
                hits.append(c)
    for m in ANNEX_REF.finditer(question):
        hits.extend(c for c in chunks if c.kind == "annex" and c.number == m.group(1).upper())
    return hits


@dataclass
class Hit:
    chunk: Chunk
    score: float
    via: list = field(default_factory=list)   # "explicit", "bm25", "dense", "cross-ref"
    dense: float = 0.0


def cached_vectors(embedder: Embedder, chunks):
    """Chunk vectors, cached on disk per model and corpus version so restarts are fast."""
    import hashlib

    import numpy as np

    from .corpus import CORPUS

    key = hashlib.sha1((embedder.name + CORPUS.read_text(encoding="utf-8")).encode()).hexdigest()[:16]
    path = Path(os.environ.get("LEXRAG_CACHE") or CORPUS.parent / "cache") / f"vectors-{key}.npy"
    if path.exists():
        return np.load(path)
    vectors = embedder.embed([c.embed_text() for c in chunks])
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, vectors)
    except OSError:
        pass   # a read-only disk only costs the next start some time
    return vectors


class Retriever:
    def __init__(self, embedder: Embedder | None = None, store: VectorStore | None = None, mode: str | None = None):
        self.chunks = load()
        self.mode = mode or os.environ.get("RETRIEVAL_MODE", "hybrid")
        self.bm25 = BM25(self.chunks)
        self.embedder = None
        self.store = store
        if self.mode != "bm25":
            self.embedder = embedder or get_embedder()
            self.store = store or get_store(self.embedder.dim)
            if self.store.count() != len(self.chunks):
                self.store.index(self.chunks, cached_vectors(self.embedder, self.chunks))
        self.by_id = {c.id: c for c in self.chunks}

    WEIGHTS = {"bm25": 0.6, "dense": 1.0}
    RECITAL_PRIOR = 0.85   # recitals explain; articles are what you cite

    def _search_one(self, question: str, regulation: str, k: int) -> dict:
        question = expand(question)
        fused: dict = defaultdict(lambda: Hit(None, 0.0))
        rank_lists = []
        if self.mode in ("bm25", "hybrid"):
            rank_lists.append(("bm25", self.bm25.search(question, k=k * 3, regulation=regulation)))
        if self.mode in ("dense", "hybrid"):
            qv = self.embedder.embed([question], query=True)[0]
            rank_lists.append(("dense", [(self.by_id[cid], s) for cid, s in self.store.search(qv, k * 3, regulation)]))
        for name, ranked in rank_lists:
            for rank, (chunk, s) in enumerate(ranked):
                h = fused[chunk.id]
                h.chunk = chunk
                prior = self.RECITAL_PRIOR if chunk.kind == "recital" else 1.0
                h.score += self.WEIGHTS[name] * prior / (60 + rank + 1)   # weighted reciprocal rank fusion
                h.via.append(name)
                if name == "dense":
                    h.dense = s
        return fused

    def search(self, question: str, k: int = 6) -> dict:
        regs = route(question)
        per_reg = {}
        for reg in regs:
            fused = self._search_one(question, reg, k)
            per_reg[reg] = sorted(fused.values(), key=lambda h: -h.score)
        # explicit references go first
        explicit = explicit_refs(question, regs, self.chunks)
        hits, seen = [], set()
        for c in explicit:
            if c.id not in seen:
                hits.append(Hit(c, 1.0, ["explicit"]))
                seen.add(c.id)
        # interleave regulations so a cross-regulation question gets both
        quota = k if len(regs) == 1 else max(2, k // len(regs))
        lists = [[h for h in per_reg[r] if h.chunk.id not in seen][:quota] for r in regs]
        for i in range(max((len(x) for x in lists), default=0)):
            for lst in lists:
                if i < len(lst) and lst[i].chunk.id not in seen:
                    hits.append(lst[i])
                    seen.add(lst[i].chunk.id)
        # follow cross-references from the top hits into the other regulation
        for h in list(hits[:k]):
            for ref in h.chunk.refs:
                r = dict(ref)
                if r["article"] and r["regulation"] in REGULATIONS:
                    for c in self.chunks:
                        if (c.regulation == r["regulation"] and c.kind == "article" and c.number == r["article"]
                                and (not r["paragraph"] or c.paragraph == r["paragraph"]) and c.id not in seen):
                            hits.append(Hit(c, h.score * 0.5, ["cross-ref"]))
                            seen.add(c.id)
                            break
        # follow references the top hit makes inside its own regulation ("referred to in Article 6(2)")
        if hits:
            top = hits[0].chunk
            for m in re.finditer(r"Article (\d+)\((\d+)\)", f"{top.title} {top.text[:300]}"):
                for c in self.chunks:
                    if (c.regulation == top.regulation and c.kind == "article" and c.number == m.group(1)
                            and c.paragraph == m.group(2) and c.id not in seen and c.id != top.id):
                        hits.insert(min(len(hits), 2), Hit(c, hits[0].score * 0.5, ["reference"]))
                        seen.add(c.id)
                        break
        best_dense = max((h.dense for lst in per_reg.values() for h in lst), default=0.0)
        return {"regulations": regs, "hits": hits[: k + 2], "best_dense": best_dense}
