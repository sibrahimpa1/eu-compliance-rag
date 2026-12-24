"""The service around the assistant: questions, a review queue, an answer library and a watch on
the official texts, as background jobs with roles and a hash-chained audit log.

- A question is a job keyed by asker, question and day, so a double submit is answered once and a
  model outage retries with backoff. Every answer is audited with its citations and any quote
  that failed the check.
- Code decides what a person must review: an answer that isn't covered, one with a citation that
  failed the quote check, or one citing a high-stakes provision (AI Act Article 5, Article 6 or
  Annex III; GDPR Article 9 or 22). The compliance lead approves or rejects; nobody approves an
  answer to their own question.
- Approved answers go into the library. The same question later gets the reviewed answer, with
  every quote checked again against the current text.
- A nightly job compares the official texts on EUR-Lex with the index, provision by provision. A
  changed provision is re-indexed on its own job; every library answer citing it is marked stale,
  its quotes are checked against the new wording, and it goes back for review.
- Round 2: the company's own policies, contracts and procedures sit in collections next to the law,
  and each user only searches the collections their team may read. A changed provision also flags
  every company clause that relies on it, for that document's owner. A signed webhook from the
  document source re-ingests a changed document as a job, and the obligation map runs again.
  Outbound events (approved, stale, flagged) go to the client's endpoint, signed.
"""
from __future__ import annotations

import copy
import csv
import dataclasses
import hashlib
import io
import json
import logging
import re
from contextlib import contextmanager

from .answer import Answerer, norm
from .casework import Casework, demo_breaches, demo_cases
from .corpus import load
from .llm import ReplayLLM, get_llm
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs, Permanent
from .platform.keys import ApiKeys
from .platform.ratelimit import RateLimiter
from .platform.outbound import check_url
from .platform.store import Conflict, Store
from .platform.webhooks import BadSignature, envelope, sign, verify
from .obligations import evaluate as evaluate_obligations, summary as obligation_summary
from .retrieval import BM25, Retriever, tokenize
from .workspace import COLLECTIONS, ParseError, ScopedRetriever, Workspace, parse

log = logging.getLogger("lexrag")

USERS = {"ana": {"name": "Ana Lindqvist", "role": "Employee", "team": "Sales"},
         "jonas": {"name": "Jonas Weber", "role": "Employee", "team": "HR"},
         "mira": {"name": "Mira Costa", "role": "Compliance lead", "team": "Legal"},
         "ida": {"name": "Ida Novak", "role": "Admin", "team": "IT"},
         "paul": {"name": "Paul Grant", "role": "Auditor", "team": "Audit"}}
PERMISSIONS = {
    "ask": ["Employee", "Compliance lead"], "review.decide": ["Compliance lead"],
    "corpus.check": ["Compliance lead", "Admin"], "errors.manage": ["Admin"], "settings.edit": ["Admin"],
    "read": ["Employee", "Compliance lead", "Admin", "Auditor"], "keys.manage": ["Admin"],
    "obligations.read": ["Compliance lead", "Admin", "Auditor"], "export": ["Compliance lead", "Auditor"],
    "documents.ingest": ["Compliance lead", "Admin"], "review.read": ["Compliance lead", "Admin", "Auditor"],
    "ops.read": ["Compliance lead", "Admin", "Auditor"], "worker.run": ["Admin"],
}
HIGH_STAKES = {"AI Act": {"5", "6", "annex-III"}, "GDPR": {"9", "22"}}
DEFAULT_SETTINGS = {"review_high_stakes": True, "check_hour_utc": 2, "llm_provider": "replay", "max_attempts": 4,
                    "rate_limit_per_minute": 60, "similar_threshold": 0.6, "webhook_url": "https://hooks.example.com/clause"}
# type, and the allowed range or values; update_setting refuses anything else
SETTINGS_SPEC = {"review_high_stakes": (bool, None), "check_hour_utc": (int, (0, 23)),
                 "llm_provider": (str, ("replay", "anthropic", "openai", "extractive")), "max_attempts": (int, (1, 10)),
                 "rate_limit_per_minute": (int, (5, 600)), "similar_threshold": (float, (0.3, 0.95)), "webhook_url": (str, "https://")}
ENV = {"EUR-Lex": ["(public, no key)"], "Claude": ["ANTHROPIC_API_KEY", "LLM_MODEL"], "Qdrant": ["QDRANT_URL"],
       "Slack": ["SLACK_WEBHOOK_URL"], "SharePoint / Drive / Confluence": ["DOCS_WEBHOOK_SECRET"],
       "Outbound webhooks": ["CLAUSE_WEBHOOK_SECRET"]}
WEBHOOK_EVENTS = ("answer.approved", "answer.stale", "clause.flagged", "obligation.changed", "document.updated",
                  "assessment.reopened")
# What EUR-Lex serves tonight: a corrigendum to two AI Act provisions.
AMENDED = {
    "AIAct-article-26-2": "2. Deployers shall assign human oversight to natural persons who have the necessary competence, "
                          "training, authority and resources, as well as the necessary support.",
    "AIAct-article-4": "Providers and deployers of AI systems shall take measures to ensure, to their best extent, a sufficient "
                       "level of AI literacy of their staff and other persons dealing with the operation and use of AI systems on "
                       "their behalf, taking into account their technical knowledge, experience, education and training and the "
                       "context the AI systems are to be used in, and considering the persons or groups of persons on whom the AI "
                       "systems are to be used, including through documented training records.",
}


MAX_CHANGED = 60   # more provisions than this in one night isn't a corrigendum


class OwnQuestion(ValueError):
    """The reviewer asked this question."""


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def csv_safe(v):
    """A cell a spreadsheet would run as a formula is stored as text."""
    return "'" + v if isinstance(v, str) and v.lstrip()[:1] in ("=", "+", "-", "@", "|") or isinstance(v, str) and v[:1] in ("\t", "\r", "\n") else v


def qkey(question):
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


class Service(Casework):
    def __init__(self, store=None, retriever=None, llm=None, workspace=None, docs_secret="whsec_docs_demo",
                 out_secret="whsec_out_demo", key_token=None, adapters=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60, max_attempts=lambda: self.s.setting("max_attempts") or 4)
        self.roles = Roles(USERS, PERMISSIONS)
        self.retriever = retriever or Retriever(mode="bm25")
        self.llm = llm or ReplayLLM()
        self.answerer = Answerer(self.retriever, self.llm)
        self.ws = workspace or Workspace()
        self.keys = ApiKeys(self.s, self.audit, token=key_token)
        self.limiter = RateLimiter(lambda: self.s.setting("rate_limit_per_minute") or 60, self.s.clock)
        self.docs_secret, self.out_secret = docs_secret, out_secret
        self.adapters = {"EUR-Lex": Mock("EUR-Lex", {"fetch": lambda **k: self._official()}), "Claude": Mock("Claude"),
                         "Qdrant": Mock("Qdrant"), "Slack": Mock("Slack"), "SharePoint / Drive / Confluence": Mock("SharePoint / Drive / Confluence"),
                         "Outbound webhooks": Mock("Outbound webhooks")}
        self.adapters.update(adapters or {})
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.s.set_setting("llm_provider", self.llm.name.split(":")[0])   # what is running wins over what was saved
        self.jobs.handler("question.answer")(lambda p, j: self._answer(p, j["created_at"]))
        self.jobs.handler("corpus.check")(lambda p, j: self._check(j["id"]))
        self.jobs.handler("chunk.reindex")(lambda p, j: self._reindex(p))
        self.jobs.handler("review.notify")(lambda p, j: self.adapters["Slack"].call("post", channel="#compliance-review", text=p["text"]))
        self.jobs.handler("breach.remind")(lambda p, j: self._remind(p))
        self.jobs.handler("doc.ingest")(lambda p, j: self._ingest(p))
        self.jobs.handler("webhook.deliver")(lambda p, j: self._deliver(p))
        for cid, text in (self.s.setting("amended") or {}).items():
            self._apply(cid, text)
        for rec in (self.s.setting("documents") or {}).values():
            doc = parse(rec["text"])
            doc.updated_at = rec["at"]
            self.ws.upsert(doc)
        self.ws.clause_at = {**self.ws.clause_at, **(self.s.setting("clause_at") or {})}
        if self.s.setting("obligations") is None:
            self.s.set_setting("obligations", {r["id"]: r["status"] for r in self.obligations()})

    # ---------------------------------------------------------------- the texts
    def _official(self):
        return {c.id: AMENDED.get(c.id, c.text) for c in load()}

    def _label(self, cid):
        c = self.ws.by_id.get(cid) or self.retriever.by_id.get(cid)
        return c.label if c else cid

    def text_or_none(self, cid):
        c = self.ws.by_id.get(cid) or self.retriever.by_id.get(cid)
        return c.text if c else None

    def text(self, cid):
        return self.ws.by_id[cid].text if cid in self.ws.by_id else self.retriever.by_id[cid].text

    def _apply(self, cid, text):
        """Swap one provision's wording in both indexes: keywords and vectors."""
        chunks = [dataclasses.replace(c, text=text) if c.id == cid else c for c in self.retriever.chunks]
        by_id, bm25 = {c.id: c for c in chunks}, BM25(chunks)
        if self.retriever.embedder:
            self.retriever.store.replace(by_id[cid], self.retriever.embedder.embed([by_id[cid].embed_text()])[0])
        with self.s.lock:
            self.retriever.chunks, self.retriever.by_id, self.retriever.bm25 = chunks, by_id, bm25

    # ---------------------------------------------------------------- questions
    def _require(self, user, perm):
        try:
            self.roles.require(user, perm)
        except Forbidden as e:
            self.s.always(lambda why=str(e): self.audit.record(user, "refused", perm, {"why": why}, USERS.get(user, {}).get("role")))
            raise

    def ask(self, user, question, day):
        self._require(user, "ask")
        question = question.strip() if isinstance(question, str) else ""
        if not 5 <= len(question) <= 1000 or not qkey(question):
            raise ValueError("A question has 5 to 1000 characters.")
        k = "ask:" + h(f"{user}|{qkey(question)}|{day}|{self.revision()}")
        return self.jobs.enqueue("question.answer", {"user": user, "question": question, "key": k}, key=k)

    def revision(self):
        """Changes whenever the law or a document does, so the same question is answered again after."""
        return h(json.dumps([self.s.setting("amended") or {}, sorted((d.id, d.digest) for d in self.ws.docs.values())], sort_keys=True))

    @staticmethod
    def review_reasons(a, high_stakes=True):
        why = []
        if not a["covered"]:
            why.append("not covered by the two regulations")
        if a["rejected_citations"]:
            n = len(a["rejected_citations"])
            why.append(f"{n} citation{'s' if n > 1 else ''} failed the quote check")
        for c in a["citations"]:
            key = c["article"] if c["kind"] == "article" else f"{c['kind']}-{c['article']}"
            if high_stakes and key in HIGH_STAKES.get(c["regulation"], ()):
                why.append(f"cites {c['label']}, a high-stakes provision")
        return list(dict.fromkeys(why))

    def answers(self):
        return sorted(self.s.list("answers", limit=100000), key=lambda a: a["at"])

    # ---------------------------------------------------------------- who may see what
    def sources_of(self, a):
        """The collections an answer drew on: everything the model was given, not only what it cited."""
        ids = {c["id"] for c in a["citations"]} | set(a.get("retrieved_ids") or [])
        cols = {self.ws.doc_of[i].collection if i in self.ws.doc_of else ("eu-law" if i in self.retriever.by_id else None) for i in ids}
        if None in cols or not a.get("retrieved_ids"):   # a clause since removed, or an older record: assume the asker's whole scope
            cols |= set(a.get("collections") or COLLECTIONS)
        return sorted(c for c in cols if c)

    def may_read_answer(self, user, a):
        return set(a.get("sources_from") or self.sources_of(a)) <= set(self.collections_for(user))

    def redact(self, user, rec):
        """An answer as this user may see it. Text built on a collection their team can't read is withheld."""
        a = rec["answer"]
        if self.may_read_answer(user, a):
            return rec
        mine = self.collections_for(user)
        closed = [c for c in (a.get("sources_from") or self.sources_of(a)) if c not in mine]
        kept = [c for c in a["citations"] if self.ws.can_read(USERS[user]["team"], c["id"])
                and (c["id"] in self.ws.by_id or c["id"] in self.retriever.by_id)]
        return dict(rec, answer={"covered": a["covered"], "answer": None, "citations": kept, "rejected_citations": [],
                                 "withheld": [COLLECTIONS[c]["title"] for c in closed]})

    def library_hit(self, question, user=None):
        """The approved answer to this question that this user may read; the one with most sources wins."""
        found = [r for r in self.s.list("library", "approved", limit=100000) if qkey(r["question"]) == qkey(question)
                 and (user is None or self.may_read_answer(user, r["answer"]))]
        return max(found, key=lambda r: (len(r["answer"].get("sources_from") or []), r["answer_key"])) if found else None

    def _answer(self, p, asked_at):
        user, q = p["user"], p["question"]
        lib = self.library_hit(q, user)
        if lib:
            broken = self.broken_quotes(lib["answer"]["citations"])
            if not broken:
                rec = dict(lib["answer"], source="library", reviewed_by=lib["reviewed_by"])
                with self.s.tx():
                    self.s.put("answers", p["key"], {"key": p["key"], "user": user, "at": asked_at, "question": q, "answer": rec, "reasons": []}, status="from library")
                    self.audit.record(user, "question.library", p["key"], {"question": q, "reviewed_by": lib["reviewed_by"]}, USERS[user]["role"])
                return {"from": "library"}
        self.adapters["Claude"].call("messages.create", question=q)
        a = self.answer_for(user, q)
        reasons = self.review_reasons(a, self.s.setting("review_high_stakes") is not False)
        status = "in review" if reasons else "answered"
        with self.s.tx():
            self.s.put("answers", p["key"], {"key": p["key"], "user": user, "at": asked_at, "question": q, "answer": a, "reasons": reasons}, status=status)
            self.audit.record(user, "question.answered", p["key"], {"question": q, "covered": a["covered"], "cited": [c["id"] for c in a["citations"]],
                                                                    "rejected": len(a["rejected_citations"]), "review": reasons}, USERS[user]["role"])
            if reasons:
                self.jobs.enqueue("review.notify", {"text": f"Review needed: {q} ({'; '.join(reasons)})"}, key=f"notify:{p['key']}")
        log.info("question answered", extra={"ctx": {"user": user, "covered": a["covered"], "review": bool(reasons)}})
        return {"status": status}

    def collections_for(self, user):
        return Workspace.readable(USERS[user]["team"])

    def answer_for(self, user, question):
        """Answer from the collections this user's team may read, and nothing else."""
        with self.s.lock:   # one consistent view of the law and the documents, even while a job replaces them
            scoped = ScopedRetriever(copy.copy(self.retriever), copy.copy(self.ws), self.collections_for(user))
        a = Answerer(scoped, self.llm).ask(question).to_dict()
        a["collections"] = self.collections_for(user)
        a["sources_from"] = self.sources_of(a)
        return a

    def similar(self, question, limit=3, user=None):
        """Approved answers to questions that mean the same thing (token overlap), best first, so a
        person sees the reviewed answer before asking again."""
        q = set(tokenize(question))
        out = []
        for lib in self.s.list("library", "approved", limit=100000):
            if user and not self.may_read_answer(user, lib["answer"]):
                continue
            t = set(tokenize(lib["question"]))
            score = len(q & t) / max(1, len(q | t))
            if score >= (self.s.setting("similar_threshold") or 0.6) and qkey(lib["question"]) != qkey(question):
                out.append({"question": lib["question"], "reviewed_by": lib["reviewed_by"], "score": round(score, 2), "answer_key": lib["answer_key"]})
        return sorted(out, key=lambda x: -x["score"])[:limit]

    def page_answers(self, user, status=None, asker=None, q=None, offset=0, limit=25):
        self._require(user, "read")
        words = [w for w in (q or "").lower().split() if w]
        own_only = USERS[user]["role"] == "Employee"
        def keep(a):
            return ((not asker or a["user"] == asker) and (not own_only or a["user"] == user)
                    and all(w in a["question"].lower() for w in words))
        page = self.s.page("answers", status, keep, offset, limit)
        return dict(page, items=[self.redact(user, a) for a in page["items"]])

    def review_queue(self, user):
        self._require(user, "review.read")
        return [self.redact(user, a) for a in self.answers() if a["_status"] in ("in review", "stale")]

    def library(self, user):
        self._require(user, "read")
        return [r for r in self.s.list("library", limit=100000) if self.may_read_answer(user, r["answer"])]

    # ---------------------------------------------------------------- exports
    def export_answers_csv(self, user):
        self._require(user, "export")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["key", "asked_at_utc", "asked_by", "team", "question", "status", "covered", "citations", "failed_quotes", "review_reasons", "reviewed_by", "note"])
        import time as _t
        for a in self.answers():
            x = a["answer"]
            w.writerow([csv_safe(v) for v in (a["key"], _t.strftime("%Y-%m-%d %H:%M", _t.gmtime(a["at"])), a["user"], USERS[a["user"]]["team"], a["question"], a["_status"],
                        x["covered"], "; ".join(c["label"] for c in x["citations"]), len(x.get("rejected_citations", [])), "; ".join(a["reasons"]),
                        a.get("reviewed_by") or x.get("reviewed_by") or "", a.get("note", ""))])
        self.audit.record(user, "export.answers", "answers.csv", {"rows": len(self.answers())}, USERS[user]["role"])
        return buf.getvalue()

    def evidence(self, user, key):
        """Everything behind one answer, with every quote checked again against today's text."""
        self._require(user, "export")
        a = self.s.get("answers", key)
        if not a:
            raise KeyError(key)
        cites = []
        for c in a["answer"]["citations"]:
            text = self.text_or_none(c["id"])     # None: the clause was removed from its document
            open_ = self.ws.can_read(USERS[user]["team"], c["id"]) and not (text is None and c["id"].startswith("ws-"))
            cites.append({"label": c["label"], "id": c["id"], "quote": c["supporting_text"] if open_ else None,
                          "text_hash": h(text) if text is not None else None,
                          "quote_still_in_text": text is not None and norm(c["supporting_text"]) in norm(text)})
        a = self.redact(user, a)
        self.audit.record(user, "export.evidence", key, {}, USERS[user]["role"])
        return {"key": key, "question": a["question"], "status": a["_status"], "asked_by": a["user"], "answer": a["answer"]["answer"],
                "reasons": a["reasons"], "reviewed_by": a.get("reviewed_by"), "note": a.get("note", ""), "citations": cites,
                "audit": [e for e in self.audit.entries(target=key)]}

    # ---------------------------------------------------------------- documents and the obligation map
    def obligations(self, user=None):
        if user:
            self._require(user, "obligations.read")
        rows = evaluate_obligations(self.ws, changed_since=self.s.setting("recheck") or {})
        if user:   # the status is for everyone who may open the map; a clause's words only for teams that may read it
            for row in rows:
                for c in row["clauses"]:
                    if not self.ws.can_read(USERS[user]["team"], c["id"]):
                        c.update(text=None, withheld=True)
        return rows

    def document_webhook(self, body: bytes, signature: str):
        """Signed change notice from the document source. Valid signature, five-minute window, each
        event once; the document is re-ingested on its own job."""
        try:
            if not self.docs_secret:
                raise BadSignature("the document webhook has no secret configured (DOCS_WEBHOOK_SECRET)")
            verify(signature, body, self.docs_secret, self.s.clock())
        except BadSignature as e:
            self.audit.record("webhook", "refused", "webhook:documents", {"why": str(e)})
            raise
        p = json.loads(body)
        if not isinstance(p, dict) or not isinstance(p.get("document"), str):
            raise ValueError("document is required")
        source, eid, text = str(p.get("source") or "docs")[:60], str(p.get("event_id") or "")[:200], p["document"]
        if not eid:
            raise ValueError("event_id is required")
        with self.s.tx():      # two deliveries of one event at the same moment still queue one job
            row = self.s.x("SELECT job_id FROM webhook_events WHERE source=? AND event_id=?", (source, eid)).fetchone()
            if row:
                self.audit.record("webhook", "document.duplicate", f"webhook:{source}:{eid}", {"job": row["job_id"]})
                return {"duplicate": True, "job": row["job_id"]}
            job = self.jobs.enqueue("doc.ingest", {"text": text, "source": source, "event_id": eid}, key=f"ingest:{source}:{eid}")
            self.s.x("INSERT INTO webhook_events VALUES (?,?,?,?)", (source, eid, self.s.clock(), job["id"]))
            self.audit.record("webhook", "document.received", f"webhook:{source}:{eid}", {"job": job["id"]})
        return {"duplicate": False, "job": job["id"]}

    def ingest(self, user, text):
        self._require(user, "documents.ingest")
        doc = parse(text)   # refuse a document that can't be taken now, not on the job
        self._acceptable(doc)
        self.ws.check(doc)
        old = self.ws.docs.get(doc.id)
        if old and doc.version < old.version:
            raise ValueError(f"{old.title} is already at version {old.version}.")
        return self.jobs.enqueue("doc.ingest", {"text": text, "source": "upload", "by": user}, key=f"ingest:{doc.id}:{old.updated_at if old else 'new'}:{h(text)}")

    def _acceptable(self, doc):
        if doc.owner not in USERS:
            raise ParseError(f"the owner {doc.owner!r} isn't a user here")
        old = self.ws.docs.get(doc.id)
        if old and old.collection != doc.collection:
            raise ParseError(f"{old.title} is in {old.collection}; moving it to {doc.collection} would change who can read it")

    def _ingest(self, p):
        try:
            doc = parse(p["text"])
            self._acceptable(doc)
            self.ws.check(doc)
        except ParseError as e:
            raise Permanent(f"document rejected: {e}")
        old = self.ws.docs.get(doc.id)
        if old and doc.version < old.version:      # notices can arrive out of order; an old one never wins
            self.audit.record("system", "document.skipped", f"document:{doc.id}", {"version": doc.version, "current": old.version})
            return {"skipped": f"version {doc.version} is older than {old.version}"}
        self.adapters["SharePoint / Drive / Confluence"].call("fetch", id=doc.id)
        with self._changing():
            before = {r["id"]: r["status"] for r in self.obligations()}
            doc.updated_at = self.s.clock()
            diff = self.ws.upsert(doc)
            self.s.set_setting("clause_at", self.ws.clause_at)
            self.s.set_setting("documents", dict(self.s.setting("documents") or {}, **{doc.id: {"text": p["text"], "at": doc.updated_at}}))
            self.audit.record(p.get("by", "system"), "document.updated", f"document:{doc.id}", {"version": doc.version, **{k: v for k, v in diff.items() if k != "new"}})
            self._event("document.updated", {"document": doc.id, "version": doc.version, **diff})
            self._obligations_changed(before)
            for cid in diff["changed"] + diff["removed"]:
                what = "was removed from its document" if cid in diff["removed"] else "changed in its document"
                self._reopen_answers(cid, what)
                self._reopen_assessments(cid, what)
        return diff

    @contextmanager
    def _changing(self):
        """A change to the law or a document: the database commits as one, and if it can't, the copies
        in memory go back to what they were."""
        with self.s.tx():
            ws, r = dict(self.ws.__dict__), (self.retriever.chunks, self.retriever.by_id, self.retriever.bm25)
            try:
                yield
            except BaseException:
                self.ws.__dict__.update(ws)
                self.retriever.chunks, self.retriever.by_id, self.retriever.bm25 = r
                raise

    def _reopen_answers(self, cid, what):
        """Every approved answer citing this text goes back for review, saying whether its quote survived."""
        keys = []
        for lib in self.s.list("library", "approved", limit=100000):
            if cid not in {c["id"] for c in lib["answer"]["citations"]}:
                continue
            broken = self.broken_quotes(lib["answer"]["citations"])
            label = next(c["label"] for c in lib["answer"]["citations"] if c["id"] == cid)
            self.s.put("library", lib.get("id") or qkey(lib["question"]), {k: v for k, v in lib.items() if not k.startswith("_")}, status="stale")
            ans = self.s.get("answers", lib["answer_key"])
            gone = f"; the quote is no longer in {', '.join(self._label(b) for b in broken)}" if broken else "; quotes still match"
            self.s.put("answers", lib["answer_key"], dict({k: v for k, v in ans.items() if not k.startswith("_")}, reasons=[f"{label} {what}{gone}"]), status="stale")
            self.audit.record("system", "answer.stale", lib["answer_key"], {"provision": cid, "broken": broken})
            self._event("answer.stale", {"key": lib["answer_key"], "provision": cid})
            keys.append(lib["answer_key"])
        if keys:
            self.jobs.enqueue("review.notify", {"text": f"{cid} changed: {len(keys)} reviewed answer{'s' if len(keys) > 1 else ''} back in review"},
                              key=f"notify:stale:{cid}:{h(self.text_or_none(cid) or 'removed')}:{int(self.s.clock())}")
        return keys

    def _obligations_changed(self, before):
        after = {r["id"]: r["status"] for r in self.obligations()}
        moved = {k: [before.get(k), v] for k, v in after.items() if before.get(k) != v}
        history = self.s.setting("obligation_history") or []
        for k, (a, b) in moved.items():
            history.append({"at": self.s.clock(), "id": k, "from": a, "to": b})
            self.audit.record("system", "obligation.changed", f"obligation:{k}", {"from": a, "to": b})
            self._event("obligation.changed", {"obligation": k, "from": a, "to": b})
        self.s.set_setting("obligation_history", history)
        self.s.set_setting("obligations", after)
        return moved

    def flags(self):
        return self.s.list("flags", limit=100000)

    def flags_for(self, user):
        self._require(user, "read")
        return [f for f in self.flags() if self.ws.can_read(USERS[user]["team"], f["clause"]) and f["document"] in self.ws.docs
                and self.ws.docs[f["document"]].collection in self.collections_for(user)]

    def _event(self, event, data):
        """Queue a signed delivery to the client's endpoint; retried like any job."""
        if event not in WEBHOOK_EVENTS:
            raise ValueError(event)
        if not self.out_secret:      # unsigned events would teach the receiver to trust anyone
            return
        body = envelope(event, data, self.s.clock()).decode()
        self.jobs.enqueue("webhook.deliver", {"event": event, "body": body}, key=f"out:{event}:{h(body)}")

    def _deliver(self, p):
        body = p["body"].encode()
        sig = sign(self.out_secret, self.s.clock(), body)
        self.adapters["Outbound webhooks"].call("post", url=self.s.setting("webhook_url"), event=p["event"],
                                                headers={"X-Clause-Signature": sig}, body=p["body"])
        return {"event": p["event"]}

    # ---------------------------------------------------------------- review
    def decide(self, user, key, approve, note="", version=None):
        """version: the record version the reviewer was looking at; if it moved since, nothing is saved."""
        self._require(user, "review.decide")
        try:
            with self.s.tx():
                self._decide(user, key, approve, note, version)
        except OwnQuestion:
            self.audit.record(user, "refused", "review.decide", {"why": "own question"}, USERS[user]["role"])
            raise

    def _decide(self, user, key, approve, note, version):
        rec = self.s.get("answers", key)
        if not rec:
            raise KeyError(key)
        if rec["_status"] not in ("in review", "stale"):
            raise ValueError("This answer isn't waiting for review.")
        if rec["user"] == user:
            raise OwnQuestion("You can't review the answer to your own question.")
        if version is not None and version != rec["_version"]:
            raise Conflict("This answer changed while you were reading it. Open it again.")
        broken = self.broken_quotes(rec["answer"]["citations"]) if approve else []
        if broken:
            raise ValueError(f"The quote is no longer in {', '.join(self._label(b) for b in broken)}. Send it back and ask again.")
        data = {k: rec[k] for k in ("key", "user", "at", "question", "answer", "reasons")}
        data.update(reviewed_by=user, note=note)
        self.s.put("answers", key, data, status="approved" if approve else "rejected")
        if approve:
            sources = rec["answer"].get("sources_from") or self.sources_of(rec["answer"])
            lid = qkey(rec["question"]) + "#" + "+".join(sources)     # one approved answer per question and set of sources
            self.s.put("library", lid, {"id": lid, "question": rec["question"], "answer": rec["answer"], "reviewed_by": user,
                                                          "answer_key": key, "texts": {c["id"]: h(self.text(c["id"])) for c in rec["answer"]["citations"]}},
                       status="approved")
        self.audit.record(user, "review.approved" if approve else "review.rejected", key, {"note": note}, USERS[user]["role"])
        if approve:
            self._event("answer.approved", {"key": key, "question": rec["question"], "reviewed_by": user})

    # ---------------------------------------------------------------- a contract from outside
    def check_contract(self, user, data, picked=None):
        """Checked and forgotten: the audit log gets the hash and the result, never the text."""
        from . import contract
        self._require(user, "ask")
        c, results, planned = contract.report(data, picked)
        self.audit.record(user, "contract.checked", f"contract:{hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()[:12]}",
                          {r["id"]: r["status"] for r in results}, USERS[user]["role"])
        return {"title": c["title"], "paragraphs": [b["text"] for b in c["blocks"]], "results": results, "changes": planned,
                "covered": sum(r["status"] == "covered" for r in results), "of": len(results)}

    def redline_contract(self, user, data, picked=None):
        import time as _t

        from . import contract
        self._require(user, "ask")
        out = contract.redlined(data, USERS[user]["name"], _t.strftime("%Y-%m-%dT%H:%M:%SZ", _t.gmtime(self.s.clock())), picked)
        self.audit.record(user, "contract.redlined", f"contract:{hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()[:12]}", {}, USERS[user]["role"])
        return out

    # ---------------------------------------------------------------- the official texts
    def check_texts(self, user, day):
        self._require(user, "corpus.check")
        return self.jobs.enqueue("corpus.check", {}, key=f"check:{day}")

    def nightly_check(self, day):
        return self.jobs.enqueue("corpus.check", {}, key=f"check:{day}")

    def _check(self, run):
        official = self.adapters["EUR-Lex"].call("fetch")
        missing = [cid for cid in self.retriever.by_id if cid not in official]
        changed = [cid for cid, text in official.items() if cid in self.retriever.by_id and norm(text) != norm(self.text(cid))]
        # a corrigendum touches a few provisions; hundreds at once means the page itself changed
        if len(missing) + len(changed) > MAX_CHANGED:
            raise Permanent(f"{len(changed)} provisions differ and {len(missing)} are missing: the EUR-Lex page looks different, nothing was applied")
        for cid in changed:
            self.jobs.enqueue("chunk.reindex", {"id": cid, "text": official[cid]}, key=f"reindex:{run}:{cid}")
        log.info("texts compared", extra={"ctx": {"changed": changed}})
        return {"changed": changed}

    def broken_quotes(self, citations):
        return [c["id"] for c in citations if norm(c["supporting_text"]) not in norm(self.text_or_none(c["id"]) or "")]

    def _reindex(self, p):
        cid, text = p["id"], p["text"]
        self.adapters["Qdrant"].call("upsert", id=cid)
        with self._changing():
            return self._reindexed(cid, text)

    def _reindexed(self, cid, text):
        old = self.text(cid)
        before = {r["id"]: r["status"] for r in self.obligations()}
        self._apply(cid, text)
        self.s.set_setting("amended", dict(self.s.setting("amended") or {}, **{cid: text}))
        self.audit.record("system", "provision.changed", f"provision:{cid}", {"from": h(old), "to": h(text)})
        self.s.set_setting("law_was", dict(self.s.setting("law_was") or {}, **{cid: old}))
        stale = self._reopen_answers(cid, "changed on EUR-Lex")
        self._reopen_assessments(cid, "changed on EUR-Lex")
        # change impact: company clauses that rely on this provision go to their document's owner
        flagged = []
        for c in self.ws.citing(cid):
            doc = self.ws.doc_of[c.id]
            fid = f"{c.id}:{h(text)}"
            known = self.s.get("flags", fid)
            if not known or known["_status"] != "open":     # the law can go back to an earlier wording: flag again
                self.s.put("flags", fid, {"id": fid, "clause": c.id, "label": c.label, "clause_text": c.text, "provision": cid,
                                          "owner": doc.owner, "document": doc.id, "at": self.s.clock()}, status="open")
                self.audit.record("system", "clause.flagged", f"clause:{c.id}", {"provision": cid, "owner": doc.owner})
                self._event("clause.flagged", {"clause": c.id, "provision": cid, "owner": doc.owner})
                flagged.append(c.id)
        self.s.set_setting("recheck", dict(self.s.setting("recheck") or {}, **{cid: self.s.clock()}))
        self._obligations_changed(before)
        return {"stale": stale, "flagged": flagged}

    def resolve_flag(self, user, fid, note=""):
        """The owner (or the compliance lead) confirms the clause still holds or has been updated."""
        rec = self.s.get("flags", fid)
        if not rec:
            raise KeyError(fid)
        if user != rec["owner"]:
            self._require(user, "review.decide")
        with self.s.tx():
            self._resolve_flag(user, fid, note)

    def _resolve_flag(self, user, fid, note):
        rec = self.s.get("flags", fid)
        if rec["_status"] != "open":
            raise ValueError("This flag is already resolved.")
        self.s.put("flags", fid, dict({k: v for k, v in rec.items() if not k.startswith("_")}, resolved_by=user, note=note), status="resolved")
        still = [f for f in self.s.list("flags", "open") if f["provision"] == rec["provision"]]
        if not still:
            before = {r["id"]: r["status"] for r in self.obligations()}
            self.s.set_setting("recheck", {p: t for p, t in (self.s.setting("recheck") or {}).items() if p != rec["provision"]})
            self._obligations_changed(before)
        self.audit.record(user, "clause.resolved", f"clause:{rec['clause']}", {"note": note}, USERS[user]["role"])

    # ---------------------------------------------------------------- admin
    def error_action(self, user, job_id, what):
        self._require(user, "errors.manage")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, user)

    def update_setting(self, user, k, v):
        self._require(user, "settings.edit")
        if k not in DEFAULT_SETTINGS:
            raise KeyError(k)
        typ, rule = SETTINGS_SPEC[k]
        if typ is float and isinstance(v, int) and not isinstance(v, bool):
            v = float(v)
        if not isinstance(v, typ) or (typ is not bool and isinstance(v, bool)):
            raise ValueError(f"{k} must be a {typ.__name__}")
        if isinstance(rule, tuple) and typ in (int, float) and not rule[0] <= v <= rule[1]:
            raise ValueError(f"{k} must be between {rule[0]} and {rule[1]}")
        if isinstance(rule, tuple) and typ is str and v not in rule:
            raise ValueError(f"{k} must be one of {', '.join(rule)}")
        if k == "webhook_url":
            check_url(v)
        if k == "llm_provider" and v != self.llm.name.split(":")[0]:
            self.llm = self._provider(v)
        old = self.s.setting(k)
        self.s.set_setting(k, v)
        self.audit.record(user, "setting.changed", f"setting:{k}", {"from": old, "to": v}, USERS[user]["role"])

    @staticmethod
    def _provider(kind):
        try:
            return get_llm(kind)
        except Exception:  # noqa: BLE001 - the SDKs raise their own types when the key or the package is missing
            raise ValueError(f"{kind} can't start: check its package and API key") from None

    def issue_key(self, user, for_user, label=""):
        self._require(user, "keys.manage")
        if for_user not in USERS:
            raise KeyError(for_user)
        return self.keys.issue(for_user, label, actor=user)

    def revoke_key(self, user, key_id):
        self._require(user, "keys.manage")
        self.keys.revoke(key_id, user)

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]


def demo_run(path=":memory:", retriever=None):
    """A week at a small company: Ana asks about screening applicants with AI (high-risk, so it waits
    for Mira) and about marketing emails (a citation failed the check, so it waits too); Jonas asks
    the first question again and gets the reviewed answer. The first question waits out a model
    outage. Then EUR-Lex publishes a corrigendum: AI Act Article 26(2) changes, the reviewed answer
    citing it loses a quote and goes back to Mira, and Article 4 is re-indexed with nothing to redo."""
    import calendar

    import random

    from .platform import logs
    logs.setup()
    clock = [float(calendar.timegm((2026, 11, 30, 9, 0, 0)))]
    rnd = random.Random(1712)
    svc = Service(Store(path, clock=lambda: clock[0]), retriever=retriever,
                  key_token=lambda: "".join(rnd.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(32)))
    tick = lambda s: clock.__setitem__(0, clock[0] + s)  # noqa: E731

    def attempt(fn, *a):
        try:
            return fn(*a)
        except (Forbidden, ValueError, KeyError) as e:
            log.info("refused", extra={"ctx": {"action": fn.__name__, "why": str(e)}})

    def drain():
        for _ in range(6):
            svc.jobs.run_due()
            tick(120)

    from .site import SHOWCASE
    hire, mail, bias = SHOWCASE[1], SHOWCASE[0], SHOWCASE[2]
    svc.adapters["Claude"].fail_next(1, ConnectionError("Claude 529: overloaded"))
    svc.ask("ana", hire, "2026-11-30")
    svc.ask("ana", hire, "2026-11-30")                      # double submit: answered once
    tick(300)
    svc.ask("ana", mail, "2026-11-30")
    tick(300)
    svc.ask("mira", bias, "2026-11-30")
    attempt(svc.ask, "paul", hire, "2026-11-30")             # auditors read, they don't ask
    drain()
    by_q = {(a["user"], a["question"]): a for a in svc.answers()}
    tick(3600)
    attempt(svc.decide, "ana", by_q[("ana", hire)]["key"], True)
    attempt(svc.decide, "mira", by_q[("mira", bias)]["key"], True, "")   # her own question
    svc.decide("mira", by_q[("ana", hire)]["key"], True, "Checked Annex III point 4 and Article 26.")
    svc.decide("mira", by_q[("ana", mail)]["key"], True, "Article 21(2) is the right basis; the dropped quote isn't needed.")
    demo_cases(svc)
    tick(86400)
    svc.ask("jonas", hire, "2026-12-01")
    drain()
    tick(15 * 3600)
    attempt(svc.check_texts, "jonas", "2026-12-02")
    svc.check_texts("ida", "2026-12-02")
    svc.adapters["Qdrant"].fail_next(1, ConnectionError("Qdrant 503: collection is being optimized"))
    drain()
    attempt(svc.update_setting, "mira", "check_hour_utc", 3)
    svc.update_setting("ida", "check_hour_utc", 3)
    attempt(svc.update_setting, "ida", "check_hour_utc", 27)              # out of range
    # round 2: the company's own documents, team access, the obligation map and signed webhooks
    tick(3600)
    for who, label in (("ana", "sales laptop"), ("jonas", "HR tools"), ("mira", "compliance desk"), ("paul", "audit export")):
        svc.issue_key("ida", who, label)
    old = svc.issue_key("ida", "jonas", "old script")
    svc.revoke_key("ida", old["id"])
    attempt(svc.issue_key, "mira", "ana", "")                           # only admins issue keys
    svc.ask("jonas", WORKSPACE_QUESTIONS[0], "2026-12-02")
    svc.ask("mira", WORKSPACE_QUESTIONS[1], "2026-12-02")
    svc.ask("ana", WORKSPACE_QUESTIONS[1], "2026-12-02")                 # Sales can't read the vendor contract
    drain()
    tick(86400)
    body = json.dumps({"event_id": "sp-20261203-0042", "source": "sharepoint", "document": AI_POLICY_V2}).encode()
    attempt(svc.document_webhook, body, "t=1,v1=00")                       # forged: refused
    svc.document_webhook(body, sign(svc.docs_secret, clock[0], body))
    svc.document_webhook(body, sign(svc.docs_secret, clock[0], body))       # redelivered: handled once
    svc.adapters["Outbound webhooks"].fail_next(1, ConnectionError("hooks.example.com 502"))
    drain()
    svc.ask("jonas", bias, "2026-12-03")                                 # cites a high-stakes provision: a person decides
    drain()
    demo_breaches(svc, svc.s.clock)
    return svc


WORKSPACE_QUESTIONS = [
    "How long do we keep CVs of candidates we don't hire?",
    "How quickly must our analytics vendor tell us about a data breach, and how fast do we have to notify the authority?",
]
def _ai_policy_v2():
    """The AI Use Policy as its owner updates it in SharePoint: a training section is added."""
    from .workspace import WORKSPACE
    text = (WORKSPACE / "ai-use-policy.md").read_text(encoding="utf-8")
    return text.replace("version: 1", "version: 2") + (
        "\n## 4. Training\n4.1 Everyone who uses an AI tool at work completes AI literacy training before access is granted, "
        "and again every 12 months.\n4.2 The training record is kept by HR.\n")


AI_POLICY_V2 = _ai_policy_v2()
