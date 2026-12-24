"""Workspace collections: the client's own policies, contracts and procedures next to the law.

- Documents arrive as Markdown (from SharePoint, Google Drive or Confluence through an adapter, or
  the signed document webhook). Front matter names the collection, the owner and the version.
- Chunking follows the document's own structure: one chunk per numbered clause ("3.1"), with the
  section heading kept as the title, so every hit is citable as "Data Retention Policy §3.1".
  Unnumbered paragraphs under a section become one chunk for that section.
- References to the law ("Article 26(2) of the AI Act", "Article 28(2) GDPR") are resolved to the
  provision ids in the index. That is what lets a change on EUR-Lex flag the clauses relying on it.
- Each collection lists the teams that may read it. Retrieval only ever searches the collections
  the asking user's team may read, so a clause from a contract can't reach someone outside Legal,
  whatever the question.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .corpus import Chunk, by_id as law_by_id
from .retrieval import BM25, Hit

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "data" / "workspace"
LAW = "eu-law"
COLLECTIONS = {
    LAW: {"title": "EU law: GDPR and AI Act", "teams": ["*"], "source": "EUR-Lex"},
    "policies": {"title": "Company policies", "teams": ["*"], "source": "SharePoint"},
    "contracts": {"title": "Vendor contracts", "teams": ["Legal", "Procurement"], "source": "Google Drive"},
    "hr": {"title": "HR procedures", "teams": ["HR", "Legal"], "source": "Confluence"},
}
REF = re.compile(r"Article (\d+)((?:\(\w+\))*)\s+(?:of\s+)?(?:the\s+)?(GDPR|AI Act)")
HEAD = re.compile(r"^##\s+(\d+)\.\s+(.+)$")
DOC_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CLAUSE = re.compile(r"^(\d+)\.(\d+)\s+(.+)$")


# Company wording to the wording contracts and policies use. Appended, never replacing the question.
SYNONYMS = {"vendor": "processor", "supplier": "processor", "sub-processor": "another processor engage",
            "sub-processors": "another processor engage", "cv": "application data candidates", "cvs": "application data candidates"}


def expand_company(question: str) -> str:
    words = re.findall(r"[a-z0-9-]+", question.lower())
    extra = [SYNONYMS[w] for w in words if w in SYNONYMS]
    return question + ("\n" + " ".join(extra) if extra else "")


class ParseError(ValueError):
    pass


@dataclass
class Document:
    id: str
    title: str
    collection: str
    owner: str
    version: int
    effective: str
    source: str
    text: str
    chunks: list = field(default_factory=list)
    updated_at: float = 0.0   # when the service last ingested it (0: shipped with the workspace)

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()[:12]


def resolve_ref(number: str, parens: str, regulation: str):
    """'26', '(2)', 'AI Act' -> 'AIAct-article-26-2' if that provision is in the index (else the article)."""
    parts = re.findall(r"\((\w+)\)", parens)
    prefix = ("GDPR" if regulation == "GDPR" else "AIAct") + f"-article-{number}"
    law = law_by_id()
    for n in range(len(parts), -1, -1):
        cid = "-".join([prefix] + parts[:n])
        if cid in law:
            return cid
    return next((cid for cid in law if cid.startswith(prefix + "-") or cid == prefix), None)


def parse(text: str) -> Document:
    """Markdown with front matter -> a Document with one chunk per numbered clause."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")      # saved on Windows
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        raise ParseError("missing front matter (id, title, collection, owner, version)")
    meta = dict(line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)
    meta = {k.strip(): v.strip() for k, v in meta.items()}
    for key in ("id", "title", "collection", "owner", "version"):
        if not meta.get(key):
            raise ParseError(f"front matter needs {key}")
    if meta["collection"] not in COLLECTIONS or meta["collection"] == LAW:
        raise ParseError(f"unknown collection {meta['collection']!r}")
    if not DOC_ID.match(meta["id"]) or len(meta["id"]) > 60:
        raise ParseError("id may use lower-case letters, digits and single hyphens, up to 60 characters")
    if not re.match(r"^[1-9]\d{0,5}$", meta["version"]):
        raise ParseError("version must be a whole number from 1")
    doc = Document(id=meta["id"], title=meta["title"], collection=meta["collection"], owner=meta["owner"],
                   version=int(meta["version"]), effective=meta.get("effective", ""), source=meta.get("source", "upload"), text=text)
    section, heading, loose = None, "", []

    def add(number, para, body):
        refs = []
        for r in REF.finditer(body):
            cid = resolve_ref(r.group(1), r.group(2), r.group(3))
            if cid and cid not in refs:
                refs.append(cid)
        cid = f"ws-{doc.id}-{number}" + (f"-{para}" if para else "")
        doc.chunks.append(Chunk(id=cid, regulation=doc.title, kind="clause", number=number, paragraph=para, point="",
                                title=heading, chapter=COLLECTIONS[doc.collection]["title"], text=body.strip(),
                                url=f"#read/{cid}", refs=tuple(tuple(sorted({"id": x}.items())) for x in refs)))

    def flush():
        if section and loose:
            add(section, "", " ".join(loose))
        loose.clear()

    for line in m.group(2).splitlines():
        line = line.strip()
        if not line or line.startswith("# "):
            continue
        h = HEAD.match(line)
        if h:
            flush()
            section, heading = h.group(1), h.group(2)
            continue
        c = CLAUSE.match(line)
        if c and section and c.group(1) == section:
            flush()
            add(c.group(1), c.group(2), line)
        elif section:
            loose.append(line)
    flush()
    if not doc.chunks:
        raise ParseError("no numbered sections or clauses found")
    ids = [c.id for c in doc.chunks]
    if len(ids) != len(set(ids)):
        raise ParseError("a clause number appears twice")
    return doc


def law_refs(chunk) -> list:
    return [dict(r)["id"] for r in chunk.refs if "id" in dict(r)]


class Workspace:
    def __init__(self, docs=None):
        self.docs, self.clause_at = {}, {}   # clause_at: when each clause's wording last changed
        for d in docs if docs is not None else load_dir():
            self.docs[d.id] = d
        self._index()

    def _index(self):
        self.chunks = [c for d in self.docs.values() for c in d.chunks]
        self.by_id = {c.id: c for c in self.chunks}
        self.doc_of = {c.id: d for d in self.docs.values() for c in d.chunks}
        self.bm25 = BM25(self.chunks) if self.chunks else None

    def check(self, doc: Document) -> None:
        """Refuse a document whose clause ids belong to another document. Access is decided per clause
        id, so a clash could show a contract clause under a policy's access rules."""
        for c in doc.chunks:
            other = self.doc_of.get(c.id)
            if other and other.id != doc.id:
                raise ParseError(f"clause id {c.id} already belongs to {other.title}")

    def upsert(self, doc: Document) -> dict:
        """Replace a document. Returns which clauses were added, changed or removed."""
        self.check(doc)
        old = self.docs.get(doc.id)
        before = {c.id: c.text for c in old.chunks} if old else {}
        after = {c.id: c.text for c in doc.chunks}
        # new objects, never edits in place: a search holding the old ones keeps a consistent view
        self.docs = {**self.docs, doc.id: doc}
        self.clause_at = {**self.clause_at, **{cid: doc.updated_at for cid in after if after[cid] != before.get(cid)}}
        self._index()
        return {"added": sorted(set(after) - set(before)), "removed": sorted(set(before) - set(after)),
                "changed": sorted(k for k in set(after) & set(before) if after[k] != before[k]), "new": old is None}

    @staticmethod
    def readable(team: str) -> list:
        return [k for k, c in COLLECTIONS.items() if "*" in c["teams"] or team in c["teams"]]

    def can_read(self, team: str, chunk_id: str) -> bool:
        if chunk_id in self.by_id:
            return self.doc_of[chunk_id].collection in self.readable(team)
        return LAW in self.readable(team)

    def search(self, question: str, collections: list, k: int = 3, min_score: float = 4.0) -> list:
        if not self.bm25:
            return []
        allowed = [c for c in self.bm25.search(expand_company(question), k=40) if self.doc_of[c[0].id].collection in collections]
        return [(c, s) for c, s in allowed[:k] if s >= min_score]

    def citing(self, provision_id: str) -> list:
        """Clauses that rely on a provision, directly or at article level."""
        art = re.sub(r"^((?:GDPR|AIAct)-article-\d+).*$", r"\1", provision_id)
        out = []
        for c in self.chunks:
            for ref in law_refs(c):
                if ref == provision_id or ref.startswith(provision_id + "-") or (ref == art):
                    out.append(c)
                    break
        return out


def load_dir(path: Path = WORKSPACE) -> list:
    return [parse(p.read_text(encoding="utf-8")) for p in sorted(path.glob("*.md"))]


class ScopedRetriever:
    """Wraps the law retriever. Searches only the collections a user may read: company clauses that
    match the question go first, then the law, so an answer can say what the policy says and what
    the law requires."""

    STRONG = 5.0

    def __init__(self, law, workspace: Workspace, collections: list):
        self.law, self.ws, self.collections = law, workspace, collections
        self.mode = law.mode
        self.by_id = {**law.by_id, **{c.id: c for c in workspace.chunks if workspace.doc_of[c.id].collection in collections}}

    def search(self, question: str, k: int = 6) -> dict:
        found = self.law.search(question, k=k) if LAW in self.collections else {"regulations": [], "hits": [], "best_dense": 0.0}
        ws = self.ws.search(question, [c for c in self.collections if c != LAW])
        hits = [Hit(c, s, ["workspace"]) for c, s in ws] + list(found["hits"])
        regs = ([d for d in dict.fromkeys(self.ws.doc_of[c.id].title for c, _ in ws)]) + list(found["regulations"])
        # a strong match in the client's own documents is enough to send the question to the model;
        # a weaker one only rides along with a question the law covers
        best = max(found["best_dense"], 1.0 if any(s >= self.STRONG for _, s in ws) else 0.0)
        return {"regulations": regs, "hits": hits, "best_dense": best}
