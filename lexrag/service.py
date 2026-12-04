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
"""
from __future__ import annotations

import dataclasses
import hashlib
import logging
import re

from .answer import Answerer, norm
from .corpus import load
from .llm import ReplayLLM
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs
from .platform.store import Store
from .retrieval import BM25, Retriever

log = logging.getLogger("lexrag")

USERS = {"ana": {"name": "Ana Lindqvist", "role": "Employee"}, "jonas": {"name": "Jonas Weber", "role": "Employee"},
         "mira": {"name": "Mira Costa", "role": "Compliance lead"}, "ida": {"name": "Ida Novak", "role": "Admin"},
         "paul": {"name": "Paul Grant", "role": "Auditor"}}
PERMISSIONS = {
    "ask": ["Employee", "Compliance lead"], "review.decide": ["Compliance lead"],
    "corpus.check": ["Compliance lead", "Admin"], "errors.manage": ["Admin"], "settings.edit": ["Admin"],
    "read": ["Employee", "Compliance lead", "Admin", "Auditor"],
}
HIGH_STAKES = {"AI Act": {"5", "6", "annex-III"}, "GDPR": {"9", "22"}}
DEFAULT_SETTINGS = {"review_high_stakes": True, "check_hour_utc": 2, "llm_provider": "replay", "max_attempts": 4}
ENV = {"EUR-Lex": ["(public, no key)"], "Claude": ["ANTHROPIC_API_KEY", "LLM_MODEL"], "Qdrant": ["QDRANT_URL"],
       "Slack": ["SLACK_WEBHOOK_URL"]}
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
    def __init__(self, store=None, retriever=None, llm=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60)
        self.roles = Roles(USERS, PERMISSIONS)
        self.retriever = retriever or Retriever(mode="bm25")
        self.answerer = Answerer(self.retriever, llm or ReplayLLM())
        self.adapters = {"EUR-Lex": Mock("EUR-Lex", {"fetch": lambda **k: self._official()}), "Claude": Mock("Claude (recorded answers)"),
                         "Qdrant": Mock("Qdrant"), "Slack": Mock("Slack")}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.jobs.handler("question.answer")(lambda p, j: self._answer(p, j["created_at"]))
        self.jobs.handler("corpus.check")(lambda p, j: self._check())
        self.jobs.handler("chunk.reindex")(lambda p, j: self._reindex(p))
        self.jobs.handler("review.notify")(lambda p, j: self.adapters["Slack"].call("post", channel="#compliance-review", text=p["text"]))
        for cid, text in (self.s.setting("amended") or {}).items():
            self._apply(cid, text)

    # ---------------------------------------------------------------- the texts
    def _official(self):
        return {c.id: AMENDED.get(c.id, c.text) for c in load()}

    def text(self, cid):
        return self.retriever.by_id[cid].text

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
        a = self.answerer.ask(q).to_dict()
        reasons = self.review_reasons(a) if self.s.setting("review_high_stakes") else []
        status = "in review" if reasons else "answered"
        self.s.put("answers", p["key"], {"key": p["key"], "user": user, "at": asked_at, "question": q, "answer": a, "reasons": reasons}, status=status)
        self.audit.record(user, "question.answered", p["key"], {"question": q, "covered": a["covered"], "cited": [c["id"] for c in a["citations"]],
                                                                "rejected": len(a["rejected_citations"]), "review": reasons}, USERS[user]["role"])
        if reasons:
            self.jobs.enqueue("review.notify", {"text": f"Review needed: {q} ({'; '.join(reasons)})"}, key=f"notify:{p['key']}")
        log.info("question answered", extra={"ctx": {"user": user, "covered": a["covered"], "review": bool(reasons)}})
        return {"status": status}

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
                           reasons=[f"{cid} changed on EUR-Lex" + (f"; quote no longer in {', '.join(broken)}" if broken else "; quotes still match")]),
                           status="stale")
                self.audit.record("system", "answer.stale", lib["answer_key"], {"provision": cid, "broken": broken})
                stale.append(lib["answer_key"])
        if stale:
            self.jobs.enqueue("review.notify", {"text": f"{cid} changed: {len(stale)} reviewed answer back in review"}, key=f"notify:stale:{cid}:{h(text)}")
        return {"stale": stale}

    # ---------------------------------------------------------------- admin
    def error_action(self, user, job_id, what):
        self._require(user, "errors.manage")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, user)

    def update_setting(self, user, k, v):
        self._require(user, "settings.edit")
        if k not in DEFAULT_SETTINGS:
            raise KeyError(k)
        old = self.s.setting(k)
        self.s.set_setting(k, v)
        self.audit.record(user, "setting.changed", f"setting:{k}", {"from": old, "to": v}, USERS[user]["role"])

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]


def demo_run(path=":memory:", retriever=None):
    """A week at a small company: Ana asks about screening applicants with AI (high-risk, so it waits
    for Mira) and about marketing emails (a citation failed the check, so it waits too); Jonas asks
    the first question again and gets the reviewed answer. The first question waits out a model
    outage. Then EUR-Lex publishes a corrigendum: AI Act Article 26(2) changes, the reviewed answer
    citing it loses a quote and goes back to Mira, and Article 4 is re-indexed with nothing to redo."""
    import calendar

    from .platform import logs
    logs.setup()
    clock = [float(calendar.timegm((2026, 11, 30, 9, 0, 0)))]
    svc = Service(Store(path, clock=lambda: clock[0]), retriever=retriever)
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
    return svc
