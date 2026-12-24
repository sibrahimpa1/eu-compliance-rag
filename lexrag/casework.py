"""The work that follows from the map: redlines, AI system assessments and breach cases, as records with
owners, versions and an audit trail. The rules are in redline.py, assess.py and breach.py; this file says
who may do what, and keeps each change atomic."""
from __future__ import annotations

import hashlib
import re
import time

from . import assess, breach, redline
from .obligations import BY_ID
from .platform.auth import Forbidden
from .platform.store import Conflict


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def bare(rec):
    return {k: v for k, v in rec.items() if not k.startswith("_")}


class Casework:
    """Mixed into Service, which has the store, the audit log, the jobs, the law and the documents."""

    def _refuse(self, user, what, why):
        self.s.always(lambda: self.audit.record(user, "refused", what, {"why": why}, self.roles.users.get(user, {}).get("role")))
        raise Forbidden(why)

    def _team(self, user):
        return self.roles.user(user)["team"]

    @staticmethod
    def _same(rec, version):
        if version is not None and version != rec["_version"]:
            raise Conflict("Someone changed this while you had it open. Open it again.")

    # ---------------------------------------------------------------- redlines
    def _redline_access(self, user, doc_id, write=False):
        """Whoever can read the document and works with the map, and the document's owner. An auditor or an
        admin reads; the wording is for the owner and compliance."""
        doc = self.ws.docs.get(doc_id)
        if not doc:
            raise KeyError(doc_id)
        if doc.collection not in self.collections_for(user) or not (self.roles.can(user, "review.decide" if write else "obligations.read") or doc.owner == user):
            self._refuse(user, f"document:{doc_id}", "Only its owner and compliance can work on this document.")
        return doc

    def _law_change(self, cid):
        was = (self.s.setting("law_was") or {}).get(cid)
        return (was, self.text(cid)) if was else ()

    def redlines(self, user):
        """One redline per open row of the map that this user may see, saved or freshly drafted."""
        self._require(user, "read")
        saved = {}
        for r in self.s.list("redlines", limit=100000):
            if r["_status"] in ("open", "accepted"):
                saved[r["obligation"]] = r
        out = []
        for row in self.obligations():
            r = saved.get(row["id"])
            if r and r["_status"] == "open" and r["base"] != self._digest(r["document"]) and not self._still_fits(r):
                r = None
            edit = None if r else redline.propose(self.ws, row, self._law_change(row["provision"]))
            if not (r or edit):
                continue
            doc = self.ws.docs.get((r or edit)["document"])
            if not doc or doc.collection not in self.collections_for(user) or not (self.roles.can(user, "obligations.read") or doc.owner == user):
                continue
            view = dict(bare(r), status=r["_status"], version=r["_version"]) if r else dict(edit, id=None, status="draft")
            if view["status"] != "accepted":
                view["effect"] = self._effect(view)
            out.append(dict(view, owner=doc.owner, title=doc.title))
        return out

    def _digest(self, doc_id):
        doc = self.ws.docs.get(doc_id)
        return doc.digest if doc else ""

    def _still_fits(self, r):
        """The document moved on, but the clause the redline touches did not."""
        if r["kind"] == "replace":
            return r["clause"] in self.ws.by_id and self.ws.by_id[r["clause"]].text == r["before"]
        return r["clause"] not in self.ws.by_id

    def _effect(self, edit):
        return redline.preview(self.ws, edit, self.s.setting("recheck") or {}, self.s.clock())

    def save_redline(self, user, obligation, text=None, version=None):
        """Turn a draft into a saved redline, or change the wording of an open one."""
        if obligation not in BY_ID:
            raise KeyError(obligation)
        with self.s.lock:
            row = next(r for r in self.obligations() if r["id"] == obligation)
            edit = redline.propose(self.ws, row, self._law_change(row["provision"]))
            if not edit:
                raise ValueError("Nothing to change: this obligation is met.")
            doc = self._redline_access(user, edit["document"], write=True)
            rid = f"{obligation}:{h(edit['clause'] + edit['before'] + doc.digest)}"
            old = self.s.get("redlines", rid)
            if old and old["_status"] != "open":
                raise ValueError("This redline is already decided.")
            if old:
                self._same(old, version)
                edit["after"] = old["after"]
            if text is not None:
                edit["after"] = redline.clean(text, edit["clause"], edit["before"])
            with self.s.tx():
                self.s.put("redlines", rid, dict(edit, id=rid, base=doc.digest, by=user, at=self.s.clock()), status="open")
                self.audit.record(user, "redline.saved", f"redline:{rid}", {"clause": edit["clause"], "after": edit["after"]}, self.roles.users[user]["role"])
        rec = self.s.get("redlines", rid)
        return dict(bare(rec), status="open", version=rec["_version"], effect=self._effect(rec))

    def _redline(self, user, rid, owner=False):
        rec = self.s.get("redlines", rid)
        if not rec:
            raise KeyError(rid)
        doc = self._redline_access(user, rec["document"])
        if owner and doc.owner != user:
            self._refuse(user, f"redline:{rid}", f"Only the owner of {doc.title} decides on it.")
        return rec, doc

    def decide_redline(self, user, rid, accept, note="", version=None):
        rec, doc = self._redline(user, rid, owner=True)
        with self.s.tx():
            rec = self.s.get("redlines", rid)
            self._same(rec, version)
            if rec["_status"] != "open":
                raise ValueError("This redline is already decided.")
            doc = self.ws.docs[rec["document"]]
            data = dict(bare(rec), decided_by=user, note=note, decided_at=self.s.clock())
            if not accept:
                self.s.put("redlines", rid, data, status="rejected")
                self.audit.record(user, "redline.rejected", f"redline:{rid}", {"note": note}, self.roles.users[user]["role"])
                return "rejected"
            if not self._still_fits(rec):
                raise Conflict(f"{doc.title} changed in this clause since the redline was written.")
            effect = self._effect(rec)
            if effect["worse"]:
                raise ValueError("Accepting this would break: " + ", ".join(BY_ID[w].title for w in effect["worse"]) + ".")
            previous = doc.text
            data["was"] = {"recheck": self.s.setting("recheck") or {}, "clause_at": self.ws.clause_at.get(rec["clause"], 0.0),
                           "flags": [f["id"] for f in self.flags() if f["_status"] == "open" and f["clause"] == rec["clause"]]}
            with self._changing():
                self._ingest({"text": redline.apply(doc, rec), "by": user})
                self.s.put("redlines", rid, dict(data, previous=previous, result=self._digest(doc.id), moves=effect["moves"]), status="accepted")
                self.audit.record(user, "redline.accepted", f"redline:{rid}", {"clause": rec["clause"], "document": doc.id}, self.roles.users[user]["role"])
                for fid in data["was"]["flags"]:       # changing the clause is the answer to the flag on it
                    self._resolve_flag(user, fid, "Clause updated")
        return "accepted"

    def undo_redline(self, user, rid):
        """Put the document back as it was before the redline, as a new version, if nothing changed since."""
        rec, doc = self._redline(user, rid, owner=True)
        if rec["_status"] != "accepted":
            raise ValueError("Only an accepted redline can be undone.")
        with self._changing():
            if self._digest(doc.id) != rec["result"]:
                raise Conflict(f"{doc.title} has changed again since.")
            self._ingest({"text": re.sub(r"(?m)^version:.*$", f"version: {doc.version + 1}", rec["previous"], count=1), "by": user})
            # the old wording is as old as it was: whatever was waiting on it waits again
            before, was = self._map(), rec["was"]
            self.ws.clause_at = {**self.ws.clause_at, rec["clause"]: was["clause_at"]}
            self.s.set_setting("clause_at", self.ws.clause_at)
            self.s.set_setting("recheck", {**was["recheck"], **(self.s.setting("recheck") or {})})
            for fid in was["flags"]:
                f = {k: v for k, v in bare(self.s.get("flags", fid)).items() if k not in ("resolved_by", "note")}
                self.s.put("flags", fid, f, status="open")
            self._obligations_changed(before)
            self.s.put("redlines", rid, bare(rec), status="undone")
            self.audit.record(user, "redline.undone", f"redline:{rid}", {"document": doc.id}, self.roles.users[user]["role"])

    def redline_docx(self, user, rid):
        from .docx import tracked
        rec, doc = self._redline(user, rid)
        if rec["_status"] != "open":
            raise ValueError("Only an open redline can be exported.")
        self.audit.record(user, "redline.exported", f"redline:{rid}", {}, self.roles.users[user]["role"])
        return tracked(doc, rec, self.roles.users[user]["name"], time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.s.clock())))

    # ---------------------------------------------------------------- AI systems
    def _map(self):
        return {r["id"]: r["status"] for r in self.obligations()}

    def _assessment(self, user, aid, write=False):
        rec = self.s.get("assessments", aid)
        if not rec:
            raise KeyError(aid)
        lead = self.roles.can(user, "review.decide")
        if not (rec["owner"] == user or lead or (not write and self.roles.can(user, "ops.read"))):
            self._refuse(user, f"assessment:{aid}", "This assessment belongs to someone else.")
        return rec

    def _assessment_view(self, rec):
        return dict(bare(rec), status=rec["_status"], version=rec["_version"], result=assess.result(rec["facts"], self._map()))

    def assessments(self, user):
        self._require(user, "read")
        wide = self.roles.can(user, "ops.read")
        return [self._assessment_view(r) for r in self.s.list("assessments", limit=100000) if wide or r["owner"] == user]

    def save_assessment(self, user, aid=None, name=None, purpose=None, facts=None, evidence=None, version=None):
        """Create or change an assessment. Changing a signed one starts the next revision; the signed one is kept."""
        self._require(user, "ask")
        with self.s.tx():
            old = self._assessment(user, aid, write=True) if aid else None
            if old:
                self._same(old, version)
            rec = bare(old) if old else {"owner": user, "purpose": "", "facts": {}, "evidence": {}, "revision": 1, "history": [], "at": self.s.clock()}
            if name is not None or not old:
                name = " ".join((name or "").split())
                if not 2 <= len(name) <= 120:
                    raise ValueError("A system needs a name of 2 to 120 characters.")
                rec["name"] = name
            if purpose is not None:
                rec["purpose"] = purpose.strip()[:1000]
            if facts is not None:
                rec["facts"] = assess.check(facts)
            if evidence is not None:
                rec["evidence"] = self._evidence(user, evidence, rec.get("evidence") or {})
            if old and rec == bare(old):      # nothing changed: a signature stays where it is
                return self._assessment_view(old)
            self._next_revision(rec)
            rec.update(changed_by=user, changed_at=self.s.clock())
            aid = aid or "sys-" + h(f"{user}|{rec['name']}|{self.s.clock()}|{len(self.s.list('assessments', limit=100000))}")[:8]
            rec["id"] = aid
            self.s.put("assessments", aid, rec, status="draft")
            self.audit.record(user, "assessment.saved", f"assessment:{aid}", {"revision": rec["revision"], "class": assess.result(rec["facts"])["class"]},
                              self.roles.users[user]["role"])
        return self._assessment_view(self.s.get("assessments", aid))

    @staticmethod
    def _next_revision(rec):
        """Move a signature that is being replaced into the history."""
        if rec.get("signed_by"):
            rec["history"] = rec["history"] + [{k: rec.get(k) for k in ("revision", "signed_by", "signed_at", "signed_class", "texts")}]
            rec["revision"] += 1
            for k in ("signed_by", "signed_at", "signed_class", "texts", "relied"):
                rec.pop(k, None)

    def _evidence(self, user, evidence, before):
        out = {}
        for qid, e in evidence.items():
            if qid not in assess.Q or not isinstance(e, dict):
                raise ValueError(f"unknown question {qid}")
            clause, note = str(e.get("clause") or ""), str(e.get("note") or "").strip()[:1000]
            if clause and e != before.get(qid) and (clause not in self.ws.by_id or not self.ws.can_read(self._team(user), clause)):
                raise ValueError("Point to a clause you can read.")
            if clause or note:
                out[qid] = {"clause": clause, "note": note}
        return out

    def sign_assessment(self, user, aid, version=None):
        """A second person signs. Every answer that decides the class needs evidence behind it."""
        self._require(user, "review.decide")
        with self.s.tx():
            rec = self._assessment(user, aid, write=True)
            self._same(rec, version)
            if rec["_status"] == "signed":
                raise ValueError("This revision is already signed.")
            if rec["changed_by"] == user:
                raise ValueError("Someone other than the last editor signs.")
            res = assess.result(rec["facts"], self._map())
            if res["class"] == "open" or res["unanswered"]:
                raise ValueError(f"Still open: {assess.Q[(res['unanswered'] or [res['open_on']])[0]]['q']}")
            bare_answers = [r["id"] for r in res["rests_on"] if r["id"] not in rec["evidence"]]
            if bare_answers:
                raise ValueError(f"Needs evidence: {assess.Q[bare_answers[0]]['q']}")
            self._next_revision(rec)
            data = dict(bare(rec), signed_by=user, signed_at=self.s.clock(), signed_class=res["class"], relied=res["refs"],
                        texts={c: h(t) for c in res["refs"] + self._evidence_clauses(rec) for t in [self.text_or_none(c)] if t})
            data.pop("reopened", None)
            self.s.put("assessments", aid, data, status="signed")
            self.audit.record(user, "assessment.signed", f"assessment:{aid}", {"revision": rec["revision"], "class": res["class"], "texts": data["texts"]},
                              self.roles.users[user]["role"])
        return self._assessment_view(self.s.get("assessments", aid))

    @staticmethod
    def _evidence_clauses(rec):
        return [e["clause"] for e in rec["evidence"].values() if e.get("clause")]

    def _reopen_assessments(self, cid, what):
        """A signed assessment that rests on a text goes back to draft when that text changes."""
        out = []
        for rec in self.s.list("assessments", limit=100000):
            if rec["_status"] not in ("signed", "reopened") or cid not in rec.get("texts", {}) or rec["texts"][cid] == h(self.text_or_none(cid) or ""):
                continue
            self.s.put("assessments", rec["id"], dict(bare(rec), reopened=(rec.get("reopened") or []) + [
                {"ref": cid, "label": self._label(cid), "what": what, "at": self.s.clock()}]), status="reopened")
            self.audit.record("system", "assessment.reopened", f"assessment:{rec['id']}", {"provision": cid, "why": what})
            self._event("assessment.reopened", {"id": rec["id"], "provision": cid})
            out.append(rec["id"])
        return out

    # ---------------------------------------------------------------- breaches
    def _hours(self, obligation, doc_id=None):
        """The period the company's own clause gives, in hours, read by the obligation map."""
        row = next(r for r in self.obligations() if r["id"] == obligation)
        for c in row["clauses"]:
            if c["hours"] and (doc_id is None or self.ws.doc_of[c["id"]].id == doc_id):
                return c["hours"], c["id"]
        return None, None

    def _breach(self, user, bid, write=False):
        rec = self.s.get("breaches", bid)
        if not rec:
            raise KeyError(bid)
        lead = self.roles.can(user, "review.decide")
        if not (lead or rec["by"] == user or (not write and self.roles.can(user, "ops.read"))):
            self._refuse(user, f"breach:{bid}", "Only compliance and the person who reported it can open this case.")
        return rec

    def _breach_view(self, rec):
        now, f, done = self.s.clock(), rec["facts"], rec["done"]
        policy, policy_clause = self._hours("breach-authority")
        contract, _ = self._hours("breach-processor", f.get("processor")) if f.get("processor") else (None, None)
        return dict(bare(rec), status=rec["_status"], version=rec["_version"], now=now, steps=breach.steps(f, done, now, policy, contract),
                    missing=breach.missing(f), blocked={a: breach.blocked(a, f, done, now) for a in breach.ACTIONS},
                    policy_clause=policy_clause, notification=breach.notification(f, now), letter=breach.letter(f))

    def breaches(self, user):
        self._require(user, "read")
        wide = self.roles.can(user, "ops.read")
        return [self._breach_view(r) for r in self.s.list("breaches", limit=100000) if wide or r["by"] == user]

    def save_breach(self, user, bid=None, facts=None, version=None):
        """Report a breach, or add to what is known. The clock starts at aware_at, whenever it is recorded."""
        self._require(user, "ask")
        now = self.s.clock()
        with self.s.tx():
            old = self._breach(user, bid, write=True) if bid else None
            new = breach.check(facts or {}, now)
            if old:
                self._same(old, version)
                if old["done"].get("close") is not None:
                    raise ValueError("This case is closed.")
                if "aware_at" in new and new["aware_at"] != old["facts"]["aware_at"] and old["done"].get("notify") is not None:
                    raise ValueError("The authority has this time already. It can't change now.")
                if any((new.get(k, old["facts"].get(k)) or "") != (old["facts"].get(k) or "") for k in breach.CHOICE) and not self.roles.can(user, "review.decide"):
                    self._refuse(user, f"breach:{bid}", "The compliance lead assesses the risk.")
                rec = bare(old)
            else:
                if not new.get("title") or not new.get("aware_at"):
                    raise ValueError("A case needs a title and the time you became aware.")
                if any(new.get(k) for k in breach.CHOICE) and not self.roles.can(user, "review.decide"):
                    self._refuse(user, "breach:new", "The compliance lead assesses the risk.")
                bid = "br-" + h(f"{user}|{new['title']}|{now}|{len(self.s.list('breaches', limit=100000))}")[:8]
                rec = {"id": bid, "by": user, "at": now, "facts": {}, "done": {}, "log": []}
            if new.get("processor") and (new["processor"] not in self.ws.docs or self.ws.docs[new["processor"]].collection != "contracts"):
                raise ValueError("Pick a contract that exists.")
            if ("title" in new and not new["title"]) or ("aware_at" in new and not new["aware_at"]):
                raise ValueError("A case needs a title and the time you became aware.")
            changed = [k for k, v in new.items() if rec["facts"].get(k) != v]
            rec["facts"] = {**rec["facts"], **new}
            if rec["facts"].get("processor_aware_at") and rec["facts"]["processor_aware_at"] > rec["facts"]["aware_at"]:
                raise ValueError("The processor knew before you did, not after.")
            if rec["facts"].get("risk") and rec["done"].get("assess") is None:
                rec["done"]["assess"] = now
            if changed:
                rec["log"] = rec["log"] + [{"at": now, "by": user, "what": "reported" if not old else "changed", "fields": changed}]
            self.s.put("breaches", bid, rec, status="open")
            self.audit.record(user, "breach.reported" if not old else "breach.changed", f"breach:{bid}", {"fields": changed}, self.roles.users[user]["role"])
            for hours in (24, 48, 66):
                at = rec["facts"]["aware_at"] + hours * breach.HOUR
                if at > now:
                    self.jobs.enqueue("breach.remind", {"id": bid, "hours": hours, "aware_at": rec["facts"]["aware_at"]},
                                      key=f"remind:{bid}:{hours}:{int(rec['facts']['aware_at'])}", delay=at - now)
        return self._breach_view(self.s.get("breaches", bid))

    def breach_action(self, user, bid, action, version=None):
        """Record a step as taken now. The text that went out is kept with its hash."""
        self._require(user, "review.decide")
        if action not in breach.ACTIONS:
            raise KeyError(action)
        with self.s.tx():
            rec = self._breach(user, bid, write=True)
            self._same(rec, version)
            now, data = self.s.clock(), bare(rec)
            why = breach.blocked(action, rec["facts"], rec["done"], now)
            if why:
                raise ValueError(why)
            data["done"] = {**data["done"], action: now}
            if action == "notify":
                data["done"]["gaps"] = breach.missing(rec["facts"])
            sent = {"notify": breach.notification, "complete": breach.notification}.get(action)
            entry = {"at": now, "by": user, "what": action, "fields": []}
            if sent or action == "people":
                entry["sent"] = sent(rec["facts"], now) if sent else breach.letter(rec["facts"])
                entry["hash"] = h(repr(entry["sent"]))
            data["log"] = data["log"] + [entry]
            self.s.put("breaches", bid, data, status="closed" if action == "close" else "open")
            self.audit.record(user, f"breach.{action}", f"breach:{bid}", {"hash": entry.get("hash")}, self.roles.users[user]["role"])
        return self._breach_view(self.s.get("breaches", bid))

    def _remind(self, p):
        rec = self.s.get("breaches", p["id"])
        if not rec or rec["done"].get("notify") is not None or rec["facts"].get("risk") == "none" or rec["done"].get("close") is not None \
                or rec["facts"]["aware_at"] != p["aware_at"]:
            return {"sent": False}
        left = 72 - p["hours"]
        self.adapters["Slack"].call("post", channel="#compliance-review", text=f"{rec['facts']['title']}: {left} hours left to notify the authority")
        return {"sent": True}


# ---------------------------------------------------------------- the demo company's cases
def demo_cases(svc):
    """Fernhill Logistics' register, before the corrigendum: one signed high-risk system, one draft that is
    open on a question, one with transparency duties."""
    base = {"is_ai": "yes", "practice": ["none"], "product": "no"}
    cv = svc.save_assessment("jonas", name="CV ranking tool", purpose="Scores applications against the role profile and suggests a shortlist.", facts={
        **base, "role": "deployer", "area": "4", "profiling": "yes", "rebrand": "no", "workplace": "no", "people": "yes", "public": "no",
        "shows": ["none"], "personal": "yes", "solely": "no", "scale": ["a"]},
        evidence={"is_ai": {"clause": "ws-screening-2-1"}, "practice": {"note": "Checked against the vendor's product sheet."},
                  "area": {"clause": "ws-screening-2-1"}, "product": {"note": "Software only, not part of a product."},
                  "profiling": {"note": "Scores each applicant's experience and skills."}})
    svc.sign_assessment("mira", cv["id"])
    svc.save_assessment("mira", name="Route planner", purpose="Assigns deliveries to drivers from location, hours and past delivery times.", facts={
        **base, "role": "deployer", "area": "unsure"}, evidence={"is_ai": {"note": "Learns travel times from past routes."}})
    svc.save_assessment("ana", name="Support chat", purpose="Answers customers' delivery questions on the website.", facts={
        **base, "role": "both", "area": "none", "shows": ["chat"], "personal": "yes", "solely": "no", "scale": ["none"]},
        evidence={"is_ai": {"note": "Language model."}, "area": {"note": "Customer service only."}, "shows": {"note": "Opens with a chat window."},
                  "practice": {"note": "None apply."}, "product": {"note": "Website."}})


def demo_breaches(svc, clock):
    hour = breach.HOUR
    now = clock()
    lost = svc.save_breach("jonas", facts={
        "title": "Depot tablet lost", "aware_at": now - 6 * hour, "nature": "A shift tablet was left on a train. It was locked and encrypted, and wiped remotely.",
        "subjects": "Drivers", "subjects_n": 14, "records": "Shift rota", "records_n": 14})
    svc.save_breach("mira", lost["id"], {"risk": "none", "risk_reason": "Encrypted device, wiped the same day, no copy of the key at risk."})
    svc.breach_action("mira", lost["id"], "close")
    svc.save_breach("mira", facts={
        "title": "Delivery export open to other customers", "aware_at": now - 20 * hour, "processor": "dpa-brightline", "processor_aware_at": now - 75 * hour,
        "nature": "A Brightline report link worked without signing in. It showed recipients' names, addresses and delivery notes.",
        "subjects": "Recipients of parcels", "records": "Names, addresses, delivery notes",
        "measures": "Brightline switched the link off and is checking its access logs."})
