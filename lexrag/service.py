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

import csv
import dataclasses
import hashlib
import io
import json
import logging
import re

from .answer import Answerer, norm
from .corpus import load
from .llm import ReplayLLM
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs
from .platform.keys import ApiKeys
from .platform.ratelimit import RateLimiter
from .platform.store import Store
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
    "documents.ingest": ["Compliance lead", "Admin"],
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
WEBHOOK_EVENTS = ("answer.approved", "answer.stale", "clause.flagged", "obligation.changed", "document.updated")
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


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def qkey(question):
    return re.sub(r"[^a-z0-9]+", " ", question.lower()).strip()


class Service:
    def __init__(self, store=None, retriever=None, llm=None, workspace=None, docs_secret="whsec_docs_demo",
                 out_secret="whsec_out_demo", key_token=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60)
        self.roles = Roles(USERS, PERMISSIONS)
        self.retriever = retriever or Retriever(mode="bm25")
        self.llm = llm or ReplayLLM()
        self.answerer = Answerer(self.retriever, self.llm)
        self.ws = workspace or Workspace()
        self.keys = ApiKeys(self.s, self.audit, token=key_token)
        self.limiter = RateLimiter(lambda: self.s.setting("rate_limit_per_minute") or 60, self.s.clock)
        self.docs_secret, self.out_secret = docs_secret, out_secret
        self.adapters = {"EUR-Lex": Mock("EUR-Lex", {"fetch": lambda **k: self._official()}), "Claude": Mock("Claude (recorded answers)"),
                         "Qdrant": Mock("Qdrant"), "Slack": Mock("Slack"), "SharePoint / Drive / Confluence": Mock("SharePoint / Drive / Confluence"),
                         "Outbound webhooks": Mock("Outbound webhooks")}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.jobs.handler("question.answer")(lambda p, j: self._answer(p, j["created_at"]))
        self.jobs.handler("corpus.check")(lambda p, j: self._check())
        self.jobs.handler("chunk.reindex")(lambda p, j: self._reindex(p))
        self.jobs.handler("review.notify")(lambda p, j: self.adapters["Slack"].call("post", channel="#compliance-review", text=p["text"]))
        self.jobs.handler("doc.ingest")(lambda p, j: self._ingest(p))
        self.jobs.handler("webhook.deliver")(lambda p, j: self._deliver(p))
        for cid, text in (self.s.setting("amended") or {}).items():
            self._apply(cid, text)
        for rec in (self.s.setting("documents") or {}).values():
            doc = parse(rec["text"])
            doc.updated_at = rec["at"]
            self.ws.upsert(doc)
        self.ws.clause_at.update(self.s.setting("clause_at") or {})
        if self.s.setting("obligations") is None:
            self.s.set_setting("obligations", {r["id"]: r["status"] for r in self.obligations()})

    # ---------------------------------------------------------------- the texts
    def _official(self):
        return {c.id: AMENDED.get(c.id, c.text) for c in load()}

    def _label(self, cid):
        c = self.ws.by_id.get(cid) or self.retriever.by_id.get(cid)
        return c.label if c else cid

    def text(self, cid):
        return self.ws.by_id[cid].text if cid in self.ws.by_id else self.retriever.by_id[cid].text

    def _apply(self, cid, text):
        """Swap one provision's wording in the index and rebuild the keyword index."""
        chunks = [dataclasses.replace(c, text=text) if c.id == cid else c for c in self.retriever.chunks]
        self.retriever.chunks = chunks
        self.retriever.by_id = {c.id: c for c in chunks}
        self.retriever.bm25 = BM25(chunks)

    # ---------------------------------------------------------------- questions
    def _require(self, user, perm):
        try:
            self.roles.require(user, perm)
        except Forbidden as e:
            self.audit.record(user, "refused", perm, {"why": str(e)}, USERS.get(user, {}).get("role"))
            raise

    def ask(self, user, question, day):
        self._require(user, "ask")
        k = "ask:" + h(f"{user}|{qkey(question)}|{day}")
        return self.jobs.enqueue("question.answer", {"user": user, "question": question, "key": k}, key=k)

    @staticmethod
    def review_reasons(a):
        why = []
        if not a["covered"]:
            why.append("not covered by the two regulations")
        if a["rejected_citations"]:
            n = len(a["rejected_citations"])
            why.append(f"{n} citation{'s' if n > 1 else ''} failed the quote check")
        for c in a["citations"]:
            key = c["article"] if c["kind"] == "article" else f"{c['kind']}-{c['article']}"
            if key in HIGH_STAKES.get(c["regulation"], ()):
                why.append(f"cites {c['label']}, a high-stakes provision")
        return list(dict.fromkeys(why))

    def answers(self):
        return sorted(self.s.list("answers", limit=1000), key=lambda a: a["at"])

    def library_hit(self, question):
        rec = self.s.get("library", qkey(question))
        return rec if rec and rec["_status"] == "approved" else None

    def _answer(self, p, asked_at):
        user, q = p["user"], p["question"]
        lib = self.library_hit(q)
        if lib:
            broken = self.broken_quotes(lib["answer"]["citations"])
            if not broken:
                rec = dict(lib["answer"], source="library", reviewed_by=lib["reviewed_by"])
                self.s.put("answers", p["key"], {"key": p["key"], "user": user, "at": asked_at, "question": q, "answer": rec, "reasons": []}, status="from library")
                self.audit.record(user, "question.library", p["key"], {"question": q, "reviewed_by": lib["reviewed_by"]}, USERS[user]["role"])
                return {"from": "library"}
        self.adapters["Claude"].call("messages.create", question=q)
        a = self.answer_for(user, q)
        reasons = self.review_reasons(a) if self.s.setting("review_high_stakes") else []
        status = "in review" if reasons else "answered"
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
        scoped = ScopedRetriever(self.retriever, self.ws, self.collections_for(user))
        a = Answerer(scoped, self.llm).ask(question).to_dict()
        a["collections"] = self.collections_for(user)
        return a

    def similar(self, question, limit=3):
        """Approved answers to questions that mean the same thing (token overlap), best first, so a
        person sees the reviewed answer before asking again."""
        q = set(tokenize(question))
        out = []
        for lib in self.s.list("library", "approved"):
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
        return self.s.page("answers", status, keep, offset, limit)

    # ---------------------------------------------------------------- exports
    def export_answers_csv(self, user):
        self._require(user, "export")
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["key", "asked_at_utc", "asked_by", "team", "question", "status", "covered", "citations", "failed_quotes", "review_reasons", "reviewed_by", "note"])
        import time as _t
        for a in self.answers():
            x = a["answer"]
            w.writerow([a["key"], _t.strftime("%Y-%m-%d %H:%M", _t.gmtime(a["at"])), a["user"], USERS[a["user"]]["team"], a["question"], a["_status"],
                        x["covered"], "; ".join(c["label"] for c in x["citations"]), len(x.get("rejected_citations", [])), "; ".join(a["reasons"]),
                        a.get("reviewed_by") or x.get("reviewed_by") or "", a.get("note", "")])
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
            text = self.text(c["id"])
            cites.append({"label": c["label"], "id": c["id"], "quote": c["supporting_text"], "text_hash": h(text),
                          "quote_still_in_text": norm(c["supporting_text"]) in norm(text)})
        self.audit.record(user, "export.evidence", key, {}, USERS[user]["role"])
        return {"key": key, "question": a["question"], "status": a["_status"], "asked_by": a["user"], "answer": a["answer"]["answer"],
                "reasons": a["reasons"], "reviewed_by": a.get("reviewed_by"), "note": a.get("note", ""), "citations": cites,
                "audit": [e for e in self.audit.entries(target=key)]}

    # ---------------------------------------------------------------- documents and the obligation map
    def obligations(self, user=None):
        if user:
            self._require(user, "obligations.read")
        return evaluate_obligations(self.ws, changed_since=self.s.setting("recheck") or {})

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
        source, eid = p.get("source", "docs"), str(p.get("event_id", ""))
        if not eid:
            raise ValueError("event_id is required")
        row = self.s.x("SELECT job_id FROM webhook_events WHERE source=? AND event_id=?", (source, eid)).fetchone()
        if row:
            self.audit.record("webhook", "document.duplicate", f"webhook:{source}:{eid}", {"job": row["job_id"]})
            return {"duplicate": True, "job": row["job_id"]}
        text = p["document"]
        job = self.jobs.enqueue("doc.ingest", {"text": text, "source": source, "event_id": eid}, key=f"ingest:{h(text)}")
        self.s.x("INSERT INTO webhook_events VALUES (?,?,?,?)", (source, eid, self.s.clock(), job["id"]))
        self.audit.record("webhook", "document.received", f"webhook:{source}:{eid}", {"job": job["id"]})
        return {"duplicate": False, "job": job["id"]}

    def ingest(self, user, text):
        self._require(user, "documents.ingest")
        parse(text)   # refuse a malformed document now, not on the job
        return self.jobs.enqueue("doc.ingest", {"text": text, "source": "upload", "by": user}, key=f"ingest:{h(text)}")

    def _ingest(self, p):
        from .platform.jobs import Permanent
        try:
            doc = parse(p["text"])
        except ParseError as e:
            raise Permanent(f"document rejected: {e}")
        self.adapters["SharePoint / Drive / Confluence"].call("fetch", id=doc.id)
        before = {r["id"]: r["status"] for r in self.obligations()}
        doc.updated_at = self.s.clock()
        diff = self.ws.upsert(doc)
        self.s.set_setting("clause_at", self.ws.clause_at)
        self.s.set_setting("documents", dict(self.s.setting("documents") or {}, **{doc.id: {"text": p["text"], "at": doc.updated_at}}))
        self.audit.record(p.get("by", "system"), "document.updated", f"document:{doc.id}", {"version": doc.version, **{k: v for k, v in diff.items() if k != "new"}})
        self._event("document.updated", {"document": doc.id, "version": doc.version, **diff})
        self._obligations_changed(before)
        return diff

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
        return self.s.list("flags", limit=1000)

    def _event(self, event, data):
        """Queue a signed delivery to the client's endpoint; retried like any job."""
        if event not in WEBHOOK_EVENTS:
            raise ValueError(event)
        body = envelope(event, data, self.s.clock()).decode()
        self.jobs.enqueue("webhook.deliver", {"event": event, "body": body}, key=f"out:{event}:{h(body)}")

    def _deliver(self, p):
        body = p["body"].encode()
        sig = sign(self.out_secret, self.s.clock(), body)
        self.adapters["Outbound webhooks"].call("post", url=self.s.setting("webhook_url"), event=p["event"],
                                                headers={"X-Clause-Signature": sig}, body=p["body"])
        return {"event": p["event"]}

    # ---------------------------------------------------------------- review
    def decide(self, user, key, approve, note=""):
        self._require(user, "review.decide")
        rec = self.s.get("answers", key)
        if not rec:
            raise KeyError(key)
        if rec["_status"] not in ("in review", "stale"):
            raise ValueError("This answer isn't waiting for review.")
        if rec["user"] == user:
            self.audit.record(user, "refused", "review.decide", {"why": "own question"}, USERS[user]["role"])
            raise ValueError("You can't review the answer to your own question.")
        data = {k: rec[k] for k in ("key", "user", "at", "question", "answer", "reasons")}
        data.update(reviewed_by=user, note=note)
        self.s.put("answers", key, data, status="approved" if approve else "rejected")
        if approve:
            self.s.put("library", qkey(rec["question"]), {"question": rec["question"], "answer": rec["answer"], "reviewed_by": user,
                                                          "answer_key": key, "texts": {c["id"]: h(self.text(c["id"])) for c in rec["answer"]["citations"]}},
                       status="approved")
        self.audit.record(user, "review.approved" if approve else "review.rejected", key, {"note": note}, USERS[user]["role"])
        if approve:
            self._event("answer.approved", {"key": key, "question": rec["question"], "reviewed_by": user})

    # ---------------------------------------------------------------- the official texts
    def check_texts(self, user, day):
        self._require(user, "corpus.check")
        return self.jobs.enqueue("corpus.check", {}, key=f"check:{day}")

    def _check(self):
        official = self.adapters["EUR-Lex"].call("fetch")
        changed = [cid for cid, text in official.items() if cid in self.retriever.by_id and norm(text) != norm(self.text(cid))]
        for cid in changed:
            self.jobs.enqueue("chunk.reindex", {"id": cid, "text": official[cid]}, key=f"reindex:{cid}:{h(official[cid])}")
        log.info("texts compared", extra={"ctx": {"changed": changed}})
        return {"changed": changed}

    def broken_quotes(self, citations):
        return [c["id"] for c in citations if norm(c["supporting_text"]) not in norm(self.text(c["id"]))]

    def _reindex(self, p):
        cid, text = p["id"], p["text"]
        old = self.text(cid)
        self.adapters["Qdrant"].call("upsert", id=cid)
        self._apply(cid, text)
        self.s.set_setting("amended", dict(self.s.setting("amended") or {}, **{cid: text}))
        self.audit.record("system", "provision.changed", f"provision:{cid}", {"from": h(old), "to": h(text)})
        stale = []
        for lib in self.s.list("library", "approved"):
            if cid in {c["id"] for c in lib["answer"]["citations"]}:
                broken = self.broken_quotes(lib["answer"]["citations"])
                self.s.put("library", qkey(lib["question"]), {k: lib[k] for k in ("question", "answer", "reviewed_by", "answer_key", "texts")}, status="stale")
                ans = self.s.get("answers", lib["answer_key"])
                self.s.put("answers", lib["answer_key"], dict({k: ans[k] for k in ("key", "user", "at", "question", "answer", "reviewed_by", "note") if k in ans},
                           reasons=[f"{self._label(cid)} changed on EUR-Lex" + (f"; the quote is no longer in {', '.join(self._label(b) for b in broken)}" if broken else "; quotes still match")]),
                           status="stale")
                self.audit.record("system", "answer.stale", lib["answer_key"], {"provision": cid, "broken": broken})
                stale.append(lib["answer_key"])
        if stale:
            self.jobs.enqueue("review.notify", {"text": f"{cid} changed: {len(stale)} reviewed answer back in review"}, key=f"notify:stale:{cid}:{h(text)}")
            for k in stale:
                self._event("answer.stale", {"key": k, "provision": cid})
        # change impact: company clauses that rely on this provision go to their document's owner
        flagged = []
        for c in self.ws.citing(cid):
            doc = self.ws.doc_of[c.id]
            fid = f"{c.id}:{h(text)}"
            if not self.s.get("flags", fid):
                self.s.put("flags", fid, {"id": fid, "clause": c.id, "label": c.label, "clause_text": c.text, "provision": cid,
                                          "owner": doc.owner, "document": doc.id, "at": self.s.clock()}, status="open")
                self.audit.record("system", "clause.flagged", f"clause:{c.id}", {"provision": cid, "owner": doc.owner})
                self._event("clause.flagged", {"clause": c.id, "provision": cid, "owner": doc.owner})
                flagged.append(c.id)
        before = {r["id"]: r["status"] for r in self.obligations()}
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
        if rec["_status"] != "open":
            raise ValueError("This flag is already resolved.")
        self.s.put("flags", fid, {k: v for k, v in rec.items() if not k.startswith("_")} | {"resolved_by": user, "note": note}, status="resolved")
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
        if isinstance(rule, str) and not v.startswith(rule):
            raise ValueError(f"{k} must start with {rule}")
        old = self.s.setting(k)
        self.s.set_setting(k, v)
        self.audit.record(user, "setting.changed", f"setting:{k}", {"from": old, "to": v}, USERS[user]["role"])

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
