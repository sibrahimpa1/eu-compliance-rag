"""Redlines, AI system assessments and breach cases: the rules, who may do what, and what a change
in the law or in a document does to work that was already finished."""
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest
from fastapi.testclient import TestClient

from lexrag import assess, breach, redline
from lexrag.obligations import evaluate
from lexrag.platform.auth import Forbidden
from lexrag.platform.store import Conflict
from lexrag.retrieval import Retriever
from lexrag.service import AMENDED, demo_run
from lexrag.workspace import WORKSPACE, Workspace, parse
from test_security import Clock, drain, svc

H = breach.HOUR
P26 = "AIAct-article-26-2"


def row(s, oid):
    return next(r for r in s.obligations() if r["id"] == oid)


def draft(s, oid, user="mira"):
    return next((r for r in s.redlines(user) if r["obligation"] == oid), None)


@pytest.fixture
def demo():
    return demo_run(retriever=Retriever(mode="bm25"))


# ---------------------------------------------------------------- redlines
def test_every_open_row_has_a_redline_that_closes_it_and_breaks_nothing(demo):
    open_rows = {r["id"] for r in demo.obligations() if r["status"] != "met"}
    lines = demo.redlines("mira")
    assert {r["obligation"] for r in lines} == open_rows and len(open_rows) == 5
    assert all(r["effect"]["closes"] and not r["effect"]["worse"] for r in lines)


def test_a_conflict_gets_the_legal_period_and_the_legal_start(demo):
    r = draft(demo, "breach-authority")
    assert "5 working days" in r["before"] and "being confirmed" in r["before"]
    assert "within 72 hours of becoming aware of the breach" in r["after"]


def test_the_change_in_the_law_is_carried_over_word_for_word(demo):
    assert "competence, training, authority and resources, as required by" in draft(demo, "human-oversight")["after"]


def test_new_words_in_the_law_are_listed_when_the_clause_cannot_take_them():
    text, fresh = redline.carry("Keep a record.", "Keep a written and dated record.", "Files are archived.")
    assert text == "Files are archived." and fresh == ["written", "dated"]


def test_only_the_owner_accepts_and_the_map_then_agrees(demo):
    s = demo
    r = s.save_redline("mira", "human-oversight")
    owner = s.ws.docs["ai-use"].owner
    other = next(u for u in ("ana", "jonas", "ida", "paul") if u != owner)
    with pytest.raises(Forbidden):
        s.decide_redline(other, r["id"], True)
    version = s.ws.docs["ai-use"].version
    assert s.decide_redline(owner, r["id"], True) == "accepted"
    assert row(s, "human-oversight")["status"] == "met" and s.ws.docs["ai-use"].version == version + 1
    assert not [f for f in s.flags() if f["_status"] == "open" and f["clause"] == r["clause"]]
    assert s.audit.verify()["ok"]


def test_undo_puts_back_the_text_the_flag_and_the_recheck(demo):
    s = demo
    r = s.save_redline("mira", "human-oversight")
    owner = s.ws.docs["ai-use"].owner
    flags = sorted((f["id"], f["_status"]) for f in s.flags())
    s.decide_redline(owner, r["id"], True)
    s.undo_redline(owner, r["id"])
    assert s.ws.by_id[r["clause"]].text == r["before"] and row(s, "human-oversight")["status"] == "recheck"
    assert sorted((f["id"], f["_status"]) for f in s.flags()) == flags
    with pytest.raises(ValueError):
        s.undo_redline(owner, r["id"])
    r = s.save_redline("mira", "human-oversight")       # and it can be proposed and accepted again
    assert s.decide_redline(owner, r["id"], True) == "accepted" and row(s, "human-oversight")["status"] == "met"


def test_undo_is_refused_once_the_document_moved_on(demo):
    s = demo
    r = s.save_redline("mira", "human-oversight")
    owner = s.ws.docs["ai-use"].owner
    s.decide_redline(owner, r["id"], True)
    doc = s.ws.docs["ai-use"]
    s._ingest({"text": doc.text.replace(f"version: {doc.version}", f"version: {doc.version + 1}")})
    with pytest.raises(Conflict):
        s.undo_redline(owner, r["id"])


def test_a_redline_on_a_clause_that_changed_is_refused(demo):
    s = demo
    r = s.save_redline("mira", "breach-authority")
    doc = s.ws.docs["retention"]
    s._ingest({"text": doc.text.replace("5 working days", "6 working days").replace(f"version: {doc.version}", f"version: {doc.version + 1}")})
    with pytest.raises(Conflict):
        s.decide_redline(doc.owner, r["id"], True)
    assert "6 working days" in draft(s, "breach-authority")["before"]


def test_an_edit_that_breaks_the_map_cannot_be_accepted(demo):
    s = demo
    r = s.save_redline("mira", "breach-authority", "A personal data breach is notified to the supervisory authority within 9 days.")
    assert not r["effect"]["closes"]
    r = s.save_redline("mira", "breach-authority", "A personal data breach is notified to the supervisory authority within 72 hours.", r["version"])
    s.decide_redline(s.ws.docs["retention"].owner, r["id"], True)
    r = s.save_redline("mira", "human-oversight", "A personal data breach is notified to the supervisory authority within 9 days.")
    assert "breach-authority" in r["effect"]["worse"]
    with pytest.raises(ValueError, match="would break"):
        s.decide_redline(s.ws.docs["ai-use"].owner, r["id"], True)


def test_a_clause_keeps_its_number_and_stays_one_line():
    assert redline.clean("9.9  Kept for\nsix months, always.", "ws-retention-1-5") == "1.5 Kept for six months, always."
    with pytest.raises(ValueError):
        redline.clean("short", "ws-retention-1-5")


def test_a_team_that_cannot_read_a_document_never_sees_its_redline(demo):
    for r in demo.redlines("ana"):
        assert demo.ws.docs[r["document"]].collection in demo.collections_for("ana") and demo.ws.docs[r["document"]].owner == "ana"
    with pytest.raises(Forbidden):
        demo.save_redline("ana", "breach-authority")


def test_the_word_file_carries_tracked_changes(demo):
    s = demo
    r = s.save_redline("mira", "breach-authority", '3.1 Tell the authority of a breach <within> 72 hours & "record" it.')
    z = zipfile.ZipFile(io.BytesIO(s.redline_docx("mira", r["id"])))
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    body = ET.fromstring(z.read("word/document.xml"))
    assert ET.fromstring(z.read("[Content_Types].xml")) is not None and ET.fromstring(z.read("_rels/.rels")) is not None
    ins, dele = "".join(t.text for x in body.iter(w + "ins") for t in x.iter(w + "t")), "".join(t.text for t in body.iter(w + "delText"))
    assert "<within>" in ins and "working days" in dele
    assert {x.get(w + "author") for x in body.iter(w + "ins")} == {s.roles.users["mira"]["name"]}
    kept = "".join(t.text for p in body.iter(w + "p") for r_ in p.findall(w + "r") for t in r_.findall(w + "t"))
    for c in s.ws.docs["retention"].chunks:
        if c.id != r["clause"]:
            assert c.text in kept


def test_a_new_clause_goes_after_the_last_one_in_its_section():
    ws = Workspace()
    rows = {r["id"]: r for r in evaluate(ws)}
    e = redline.propose(ws, rows["worker-notice"])
    doc = parse(redline.apply(ws.docs[e["document"]], e))
    ids = [c.id for c in doc.chunks]
    assert ids.index(e["clause"]) == max(i for i, c in enumerate(doc.chunks) if c.number == doc.chunks[ids.index(e["clause"])].number)
    assert len(ids) == len(ws.docs[e["document"]].chunks) + 1


# ---------------------------------------------------------------- AI systems
HIGH = {"is_ai": "yes", "role": "deployer", "practice": ["none"], "product": "no", "area": "4", "profiling": "yes", "rebrand": "no", "workplace": "yes",
        "people": "yes", "public": "no", "shows": ["none"], "personal": "yes", "solely": "no", "scale": ["none"]}


@pytest.mark.parametrize("change,cls", [
    ({}, "high"), ({"is_ai": "no"}, "outside"), ({"practice": ["c"]}, "prohibited"), ({"practice": ["f"], "medical": "no"}, "prohibited"),
    ({"practice": ["f"], "medical": "yes"}, "high"), ({"practice": ["f", "a"], "medical": "yes"}, "prohibited"), ({"product": "yes", "area": "none"}, "high"),
    ({"profiling": "no", "narrow": ["none"]}, "high"), ({"profiling": "no", "narrow": ["a"], "influence": "yes"}, "high"),
    ({"profiling": "no", "narrow": ["a"], "influence": "no"}, "exempt"), ({"area": "none", "shows": ["chat"]}, "transparency"),
    ({"area": "none"}, "minimal"), ({"area": "unsure"}, "open"), ({"practice": ["f"]}, "open")])
def test_classes(change, cls):
    assert assess.result({**HIGH, **change})["class"] == cls


def test_an_open_question_leaves_the_classes_it_can_still_lead_to():
    assert assess.result({**HIGH, "area": "unsure"})["possible"] == ["high", "minimal"]
    assert assess.result({})["possible"] == ["outside", "prohibited", "high", "exempt", "transparency", "minimal"]


def test_profiling_is_always_high_risk_in_an_annex_iii_area():
    r = assess.result({**HIGH, "narrow": ["a"], "influence": "no"})
    assert r["class"] == "high" and {"id": "profiling", "leads": ["exempt"]} in r["rests_on"]


def test_every_provision_a_result_can_name_is_in_the_corpus():
    from lexrag.corpus import by_id
    import itertools
    law = by_id()
    known = lambda ref: ref in law or any(k.startswith(ref + "-") for k in law)     # noqa: E731
    refs = {q["ref"] for q in assess.QUESTIONS}
    for role, area, prac, prod, extra in itertools.product(("deployer", "provider", "both"), [a[0] for a in assess.AREAS], ("none", "a", "h", "f"), ("yes", "no"),
                                                           ({}, {"profiling": "no", "narrow": ["a"], "influence": "no", "solely": "yes", "scale": ["a"], "public": "yes",
                                                                 "shows": ["chat", "synth", "emotion", "fake"], "rebrand": "yes", "medical": "no", "credit": "yes"})):
        refs |= set(assess.result({**HIGH, "role": role, "area": area, "practice": [prac], "product": prod, **extra})["refs"])
    assert not [r for r in refs if not known(r)]


def test_answers_are_checked_before_they_are_stored():
    for bad in ({"area": "9"}, {"nope": "yes"}, {"practice": "a"}, {"practice": ["none", "a"]}, {"is_ai": ["yes"]}, {"practice": ["a", "a"]}):
        with pytest.raises(ValueError):
            assess.check(bad)


def signed(s):
    ev = {q: {"note": "checked"} for q in ("is_ai", "practice", "area", "profiling")}
    ev["area"] = {"clause": "ws-screening-2-1", "note": ""}
    a = s.save_assessment("jonas", name="Ranking", facts=HIGH, evidence=ev)
    return s.sign_assessment("mira", a["id"], a["version"])


def test_signing_needs_a_second_person_every_answer_and_evidence():
    s = svc()
    a = s.save_assessment("mira", name="Ranking", facts=HIGH)
    with pytest.raises(ValueError, match="other than the last editor"):
        s.sign_assessment("mira", a["id"])
    a = s.save_assessment("jonas", name="Ranking", facts={k: v for k, v in HIGH.items() if k != "personal"})
    with pytest.raises(ValueError, match="Still open"):
        s.sign_assessment("mira", a["id"])
    a = s.save_assessment("jonas", a["id"], facts=HIGH)
    with pytest.raises(ValueError, match="Needs evidence"):
        s.sign_assessment("mira", a["id"])
    with pytest.raises(Forbidden):
        s.sign_assessment("jonas", a["id"])
    assert signed(s)["status"] == "signed"


def test_a_signed_assessment_reopens_when_a_text_it_rests_on_changes():
    c = Clock()
    s = svc(c)
    a = signed(s)
    s._reindexed(P26, AMENDED[P26])
    got = next(x for x in s.assessments("jonas") if x["id"] == a["id"])
    assert got["status"] == "reopened" and got["reopened"][0]["ref"] == P26
    doc = s.ws.docs["screening"]
    s._ingest({"text": doc.text.replace(s.ws.by_id["ws-screening-2-1"].text, s.ws.by_id["ws-screening-2-1"].text + " Always.").replace(
        f"version: {doc.version}", f"version: {doc.version + 1}")})
    got = next(x for x in s.assessments("jonas") if x["id"] == a["id"])
    assert [r["ref"] for r in got["reopened"]] == [P26, "ws-screening-2-1"]      # both reasons are shown
    again = s.sign_assessment("mira", a["id"])
    assert again["status"] == "signed" and again["revision"] == 2 and again["history"][0]["revision"] == 1 and "reopened" not in again


def test_a_change_to_something_else_leaves_it_signed():
    s = svc()
    signed(s)
    s._reindexed("GDPR-article-33-1", "Changed text.")
    assert s.assessments("jonas")[0]["status"] == "signed"


def test_changing_a_signed_assessment_starts_the_next_revision_and_keeps_the_old_one():
    s = svc()
    a = signed(s)
    b = s.save_assessment("jonas", a["id"], facts={**HIGH, "workplace": "no"}, version=a["version"])
    assert b["status"] == "draft" and b["revision"] == 2 and b["history"][0]["signed_by"] == "mira" and "signed_by" not in b
    with pytest.raises(Conflict):
        s.save_assessment("jonas", a["id"], facts=HIGH, version=a["version"])


def test_assessments_are_private_to_their_owner_and_compliance():
    s = svc()
    a = signed(s)
    assert s.assessments("ana") == [] and len(s.assessments("mira")) == 1
    with pytest.raises(Forbidden):
        s.save_assessment("ana", a["id"], name="Mine")
    with pytest.raises(ValueError):       # evidence can't point at a clause the author may not read
        s.save_assessment("ana", name="Chat", evidence={"is_ai": {"clause": "ws-screening-2-1"}})


# ---------------------------------------------------------------- breaches
FULL = {"title": "Lost laptop", "nature": "Stolen.", "subjects": "Staff", "subjects_n": 3, "records": "Names", "records_n": 3, "contact": "dpo@fernhill.example",
        "consequences": "Spam.", "measures": "Wiped."}


def state(view, sid):
    return next(x for x in view["steps"] if x["id"] == sid)["state"]


def test_the_clock_is_72_elapsed_hours_from_awareness():
    f = {"aware_at": 1000.0}
    due = lambda now: next(x for x in breach.steps(f, {}, now) if x["id"] == "notify")      # noqa: E731
    assert due(1000 + 72 * H)["state"] == "due" and due(1001 + 72 * H)["state"] == "overdue" and due(0)["due"] == 1000 + 72 * H


def test_recording_a_breach_late_does_not_restart_the_clock():
    c = Clock()
    s = svc(c)
    b = s.save_breach("jonas", facts=dict(FULL, aware_at=c.t - 70 * H))
    c.t += 3 * H
    assert state(s.breaches("jonas")[0], "notify") == "overdue"
    with pytest.raises(ValueError, match="reasons for the delay"):
        s.breach_action("mira", b["id"], "notify")
    s.save_breach("jonas", b["id"], {"delay_reason": "Found late."})
    assert state(s.breach_action("mira", b["id"], "notify"), "notify") == "late"


def test_a_notification_with_gaps_keeps_the_case_open_until_they_are_filled():
    c = Clock()
    s = svc(c)
    b = s.save_breach("mira", facts={"title": "Leak", "nature": "Link open.", "contact": "dpo", "risk": "risk", "aware_at": c.t - H})
    v = s.breach_action("mira", b["id"], "notify")
    assert v["done"]["gaps"] and state(v, "complete") == "due" and v["blocked"]["close"].startswith("Send the remaining")
    with pytest.raises(ValueError, match="Still missing"):
        s.breach_action("mira", b["id"], "complete")
    s.save_breach("mira", b["id"], {k: v for k, v in FULL.items() if k != "title"})
    s.breach_action("mira", b["id"], "complete")
    v = s.breach_action("mira", b["id"], "close")
    assert v["status"] == "closed" and [e["what"] for e in v["log"]] == ["reported", "notify", "changed", "complete", "close"]
    assert v["log"][1]["sent"][0] == ["Nature of the breach", "Link open.", "GDPR-article-33-3"] and v["log"][1]["hash"]
    with pytest.raises(ValueError, match="closed"):
        s.save_breach("mira", b["id"], {"nature": "Other"})


def test_a_high_risk_needs_the_people_told_unless_the_law_spares_it():
    c = Clock()
    s = svc(c)
    b = s.save_breach("mira", facts=dict(FULL, risk="high", aware_at=c.t))
    s.breach_action("mira", b["id"], "notify")
    with pytest.raises(ValueError, match="Tell the people"):
        s.breach_action("mira", b["id"], "close")
    s.save_breach("mira", b["id"], {"exempt": "c"})       # a public notice still has to go out
    with pytest.raises(ValueError, match="Tell the people"):
        s.breach_action("mira", b["id"], "close")
    s.save_breach("mira", b["id"], {"exempt": "a"})
    assert s.breach_action("mira", b["id"], "close")["status"] == "closed"


def test_an_unlikely_risk_closes_with_its_reason_and_no_notification():
    c = Clock()
    s = svc(c)
    b = s.save_breach("mira", facts=dict(FULL, risk="none", aware_at=c.t))
    with pytest.raises(ValueError, match="why a risk is unlikely"):
        s.breach_action("mira", b["id"], "close")
    with pytest.raises(ValueError):
        s.breach_action("mira", b["id"], "notify")
    s.save_breach("mira", b["id"], {"risk_reason": "Encrypted."})
    assert s.breach_action("mira", b["id"], "close")["status"] == "closed"


def test_who_may_do_what_with_a_breach():
    c = Clock()
    s = svc(c)
    b = s.save_breach("jonas", facts=dict(FULL, aware_at=c.t))
    assert s.breaches("ana") == [] and len(s.breaches("mira")) == 1
    for bad in (lambda: s.save_breach("ana", b["id"], {"nature": "x"}), lambda: s.save_breach("jonas", b["id"], {"risk": "none"}),
                lambda: s.breach_action("jonas", b["id"], "notify")):
        with pytest.raises(Forbidden):
            bad()


def test_the_processor_deadline_and_the_policy_deadline_come_from_the_documents(demo):
    v = next(b for b in demo.breaches("mira") if b["facts"].get("processor"))
    assert state(v, "processor") == "late" and state(v, "policy") == "too late" and v["policy_clause"] == "ws-retention-3-1"
    r = demo.save_redline("mira", "breach-authority")
    demo.decide_redline(demo.ws.docs["retention"].owner, r["id"], True)
    v = next(b for b in demo.breaches("mira") if b["facts"].get("processor"))
    assert not [x for x in v["steps"] if x["id"] == "policy"]


def test_reminders_stop_when_the_authority_has_been_told():
    c = Clock()
    s = svc(c)
    b = s.save_breach("mira", facts=dict(FULL, risk="risk", aware_at=c.t))
    c.t += 25 * H
    s.jobs.run_due()
    sent = [x for x in s.adapters["Slack"].calls if "hours left" in str(x)]
    assert len(sent) == 1 and "48 hours left" in str(sent[0])
    s.breach_action("mira", b["id"], "notify")
    c.t += 47 * H
    drain(s, c)
    assert len([x for x in s.adapters["Slack"].calls if "hours left" in str(x)]) == 1


def test_breach_fields_are_checked():
    now = 1000.0 * H
    for bad in ({"aware_at": now + 999}, {"aware_at": "yesterday"}, {"risk": "low"}, {"subjects_n": -1}, {"subjects_n": True}, {"x": 1}, {"nature": 5}):
        with pytest.raises(ValueError):
            breach.check(bad, now)


# ---------------------------------------------------------------- over HTTP
def test_the_api_runs_the_same_flows(monkeypatch, demo):
    from lexrag import api
    monkeypatch.setattr(api, "_svc", lambda: demo)
    c = TestClient(api.app)
    who = {u: {"Authorization": "Bearer " + demo.keys.issue(u, "t")["token"]} for u in ("ana", "jonas", "mira")}
    assert c.get("/api/redlines").status_code == 401
    lines = c.get("/api/redlines", headers=who["mira"]).json()
    r = c.put("/api/redlines/breach-authority", json={}, headers=who["mira"]).json()
    assert len(lines) == 5 and r["status"] == "open"
    assert c.get(f"/api/redlines/{r['id']}/docx", headers=who["mira"]).content[:2] == b"PK"
    assert c.post(f"/api/redlines/{r['id']}/accept", json={}, headers=who["ana"]).status_code == 403
    assert c.post("/api/redlines/nope/accept", json={}, headers=who["mira"]).status_code == 404
    assert len(c.get("/api/assessments/questions", headers=who["ana"]).json()["questions"]) == len(assess.QUESTIONS)
    a = c.post("/api/assessments", json={"name": "Chat", "facts": {"is_ai": "yes"}}, headers=who["ana"]).json()
    assert a["result"]["open_on"] == "practice"
    assert c.patch(f"/api/assessments/{a['id']}", json={"facts": {"area": "99"}}, headers=who["ana"]).status_code == 409
    assert c.patch(f"/api/assessments/{a['id']}", json={"name": "Chat 2", "version": a["version"] - 1 or 99}, headers=who["ana"]).status_code == 409
    b = c.post("/api/breaches", json={"facts": {"title": "Lost key", "aware_at": demo.s.clock() - 60}}, headers=who["jonas"])
    assert b.status_code == 201
    assert c.post(f"/api/breaches/{b.json()['id']}/notify", json={}, headers=who["jonas"]).status_code == 403
    assert c.post(f"/api/breaches/{b.json()['id']}/launch", json={}, headers=who["mira"]).status_code == 404
