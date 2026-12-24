import pytest
from fastapi.testclient import TestClient

from lexrag.platform.auth import Forbidden
from lexrag.platform.store import Store
from lexrag.retrieval import Retriever
from lexrag.service import AMENDED, Service, demo_run
from lexrag.site import SHOWCASE

HIRE, MAIL, BIAS = SHOWCASE[1], SHOWCASE[0], SHOWCASE[2]

def svc():
    return Service(Store(), retriever=Retriever(mode="bm25"))


def drain(s):
    for _ in range(8):
        s.jobs.run_due()
        t = s.s.clock() + 600
        s.s.clock = lambda t=t: t


def by(s, user, q):
    return next(a for a in s.answers() if a["user"] == user and a["question"] == q)


def test_double_submit_is_answered_once_and_outage_retried():
    s = svc()
    s.adapters["Claude"].fail_next(1, ConnectionError("529"))
    a = s.ask("ana", HIRE, "d")
    assert s.ask("ana", HIRE.upper(), "d")["duplicate"]
    drain(s)
    assert len(s.answers()) == 1 and s.jobs.get(a["id"])["attempts"] == 2


def test_code_decides_what_needs_review():
    s = svc()
    s.ask("ana", HIRE, "d")
    s.ask("ana", BIAS, "d")
    drain(s)
    hire, bias = by(s, "ana", HIRE), by(s, "ana", BIAS)
    assert hire["_status"] == "in review" and any("Annex III" in r for r in hire["reasons"])
    assert any("GDPR Article 9(1)" in r for r in bias["reasons"])
    assert [j for j in s.jobs.list() if j["kind"] == "review.notify"]


def test_review_rules():
    s = svc()
    s.ask("mira", BIAS, "d")
    s.ask("ana", HIRE, "d")
    drain(s)
    with pytest.raises(Forbidden):
        s.decide("ana", by(s, "ana", HIRE)["key"], True)
    with pytest.raises(ValueError):
        s.decide("mira", by(s, "mira", BIAS)["key"], True)
    s.decide("mira", by(s, "ana", HIRE)["key"], True, "ok")
    with pytest.raises(ValueError):
        s.decide("mira", by(s, "ana", HIRE)["key"], True)   # already decided


def test_approved_answer_is_served_from_the_library():
    s = svc()
    s.ask("ana", HIRE, "d")
    drain(s)
    s.decide("mira", by(s, "ana", HIRE)["key"], True)
    calls = len(s.adapters["Claude"].calls)
    s.ask("jonas", HIRE, "d2")
    drain(s)
    j = by(s, "jonas", HIRE)
    assert j["_status"] == "from library" and j["answer"]["reviewed_by"] == "mira"
    assert len(s.adapters["Claude"].calls) == calls


def test_changed_provision_marks_cited_answers_stale():
    s = svc()
    s.ask("ana", HIRE, "d")
    s.ask("ana", MAIL, "d")
    drain(s)
    s.decide("mira", by(s, "ana", HIRE)["key"], True)
    s.decide("mira", by(s, "ana", MAIL)["key"], True)
    s.check_texts("ida", "d3")
    s.check_texts("mira", "d3")          # same night: compared once
    drain(s)
    assert s.text("AIAct-article-26-2") == AMENDED["AIAct-article-26-2"]
    hire = by(s, "ana", HIRE)
    assert hire["_status"] == "stale" and "the quote is no longer in AI Act Article 26(2)" in hire["reasons"][0]
    assert by(s, "ana", MAIL)["_status"] == "approved"          # cites nothing that changed
    assert sum(j["kind"] == "chunk.reindex" for j in s.jobs.list()) == len(AMENDED)
    s.ask("jonas", HIRE, "d4")
    drain(s)
    assert by(s, "jonas", HIRE)["_status"] != "from library"       # a stale answer is never served


def test_amendments_survive_a_restart(tmp_path):
    db = str(tmp_path / "s.db")
    s = Service(Store(db), retriever=Retriever(mode="bm25"))
    s.check_texts("ida", "d")
    drain(s)
    again = Service(Store(db), retriever=Retriever(mode="bm25"))
    assert again.text("AIAct-article-4") == AMENDED["AIAct-article-4"]


def test_reindex_retries_after_vector_store_outage():
    s = svc()
    s.adapters["Qdrant"].fail_next(1, ConnectionError("503"))
    s.check_texts("ida", "d")
    drain(s)
    jobs = [j for j in s.jobs.list() if j["kind"] == "chunk.reindex"]
    assert all(j["status"] == "done" for j in jobs) and max(j["attempts"] for j in jobs) == 2


def test_roles():
    s = svc()
    for fn, a in ((s.ask, ("paul", HIRE, "d")), (s.check_texts, ("jonas", "d")), (s.update_setting, ("mira", "check_hour_utc", 3))):
        with pytest.raises(Forbidden):
            fn(*a)
    s.update_setting("ida", "check_hour_utc", 3)


def test_demo_is_deterministic():
    a, b = demo_run(retriever=Retriever(mode="bm25")), demo_run(retriever=Retriever(mode="bm25"))
    assert [e["hash"] for e in a.audit.entries(limit=500)] == [e["hash"] for e in b.audit.entries(limit=500)]
    assert a.audit.verify()["ok"] and not a.jobs.list("dead")


def test_api_service_routes(monkeypatch):
    from lexrag.api import app
    monkeypatch.setenv("LEXRAG_TRUST_X_USER", "1")   # behind an SSO proxy
    with TestClient(app) as c:
        r = c.post("/api/questions", json={"question": HIRE}, headers={"X-User": "ana"})
        assert r.status_code == 200 and r.json()["answer"]["_status"] == "in review"
        key = r.json()["answer"]["key"]
        assert c.post(f"/api/review/{key}/approve", json={}, headers={"X-User": "ana"}).status_code == 403
        assert c.post(f"/api/review/{key}/approve", json={"note": "ok"}, headers={"X-User": "mira"}).json()["_status"] == "approved"
        assert c.post("/api/texts/check", headers={"X-User": "ida"}).status_code == 202
        c.post("/api/worker/run", headers={"X-User": "ida"})
        jobs = c.get("/api/jobs", headers={"X-User": "paul"}).json()
        assert {j["status"] for j in jobs if j["kind"] == "chunk.reindex"} == {"done"}
        assert c.get("/health").json() == {"ok": True}                       # open to anyone, so it says nothing else
        assert c.get("/api/status", headers={"X-User": "paul"}).json()["audit"]["ok"]
