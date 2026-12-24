"""Round 2: migrations, API keys and rate limits, settings ranges, pagination and exports, workspace
collections with team access, the obligation map, signed webhooks both ways, change impact and
"asked before"."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from lexrag.obligations import evaluate, periods, summary
from lexrag.platform.auth import Forbidden
from lexrag.platform.keys import ApiKeys
from lexrag.platform.ratelimit import RateLimiter
from lexrag.platform.store import SCHEMA, SCHEMA_VERSION, Store
from lexrag.platform.webhooks import BadSignature, sign, verify
from lexrag.retrieval import Retriever
from lexrag.service import AI_POLICY_V2, WORKSPACE_QUESTIONS, Service, demo_run
from lexrag.site import SHOWCASE
from lexrag.workspace import ParseError, ScopedRetriever, Workspace, parse

CV, BREACH = WORKSPACE_QUESTIONS
HIRE = SHOWCASE[1]


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def svc(clock=None):
    return Service(Store(clock=clock or Clock()), retriever=Retriever(mode="bm25"))


def drain(s, clock=None):
    for _ in range(8):
        s.jobs.run_due()
        if clock:
            clock.t += 600


# ---------------------------------------------------------------- platform
def test_fresh_and_legacy_databases_reach_the_latest_schema(tmp_path):
    assert Store().schema_version() == SCHEMA_VERSION
    db = str(tmp_path / "old.db")
    con = sqlite3.connect(db)                       # a database from before migrations were numbered
    for sql in SCHEMA:
        con.execute(sql)
    con.execute("INSERT INTO schema_version VALUES (7)")
    con.commit()
    con.close()
    s = Store(db)
    assert s.schema_version() == SCHEMA_VERSION
    assert s.x("SELECT COUNT(*) FROM api_keys").fetchone()[0] == 0
    assert Store(db).migrate() == []                # nothing runs twice


def test_api_keys_are_stored_hashed_and_revocable():
    s = Store()
    keys = ApiKeys(s)
    k = keys.issue("ana", "laptop")
    assert k["token"].startswith("clk_") and keys.resolve(k["token"])["user"] == "ana"
    assert k["token"] not in json.dumps([dict(r) for r in s.x("SELECT * FROM api_keys").fetchall()])
    keys.revoke(k["id"], "ida")
    assert keys.resolve(k["token"]) is None and keys.resolve("clk_nope") is None
    with pytest.raises(KeyError):
        keys.revoke(k["id"], "ida")


def test_rate_limit_refills_over_time():
    c = Clock()
    rl = RateLimiter(5, c)
    assert all(rl.take("k")[0] for _ in range(5))
    ok, wait = rl.take("k")
    assert not ok and wait >= 1
    assert rl.take("other")[0]                        # buckets are per key
    c.t += 12
    assert rl.take("k")[0]


def test_signature_window_and_tamper():
    body = b'{"event_id":"1"}'
    sig = sign("s3cret", 1000, body)
    assert verify(sig, body, "s3cret", 1100) == 1000
    for bad in [(sig, body + b" ", 1100), (sig, body, 1000 + 301), ("t=1000,v1=00", body, 1000), ("", body, 1000)]:
        with pytest.raises(BadSignature):
            verify(bad[0], bad[1], "s3cret", bad[2])


def test_settings_are_checked_against_their_ranges():
    s = svc()
    for k, v in [("check_hour_utc", 27), ("check_hour_utc", "3"), ("max_attempts", 0), ("llm_provider", "gemini"),
                 ("review_high_stakes", 1), ("webhook_url", "http://plain"), ("similar_threshold", 2)]:
        with pytest.raises(ValueError):
            s.update_setting("ida", k, v)
    s.update_setting("ida", "similar_threshold", 1 // 2 + 0.5)
    with pytest.raises(Forbidden):
        s.update_setting("mira", "check_hour_utc", 3)


# ---------------------------------------------------------------- workspace
def test_documents_chunk_by_clause_and_resolve_law_references():
    ws = Workspace()
    c = ws.by_id["ws-ai-use-3-1"]
    assert c.label == "AI Use Policy §3.1" and c.title == "Human oversight"
    assert [dict(r)["id"] for r in c.refs] == ["AIAct-article-26-2"]
    assert [x.id for x in ws.citing("AIAct-article-26-2")] == ["ws-ai-use-3-1"]
    for bad in ["no front matter", "---\nid: x\ntitle: X\ncollection: secret\nowner: a\nversion: 1\n---\n## 1. A\n1.1 b",
                "---\nid: x\ntitle: X\ncollection: policies\nowner: a\nversion: 1\n---\n## 1. A\n1.1 b\n1.1 c",
                "---\nid: x\ntitle: X\ncollection: policies\nowner: a\nversion: 1\n---\njust prose"]:
        with pytest.raises(ParseError):
            parse(bad)


def test_retrieval_only_searches_collections_the_team_may_read():
    law = Retriever(mode="bm25")
    ws = Workspace()
    legal = ScopedRetriever(law, ws, Workspace.readable("Legal")).search(BREACH)
    sales = ScopedRetriever(law, ws, Workspace.readable("Sales")).search(BREACH)
    assert "ws-dpa-brightline-7-1" in [h.chunk.id for h in legal["hits"]]
    assert not [h for h in sales["hits"] if h.chunk.id.startswith("ws-dpa")]
    hr_q = "How does the CV ranking tool shortlist candidates?"
    assert [h for h in ScopedRetriever(law, ws, Workspace.readable("HR")).search(hr_q)["hits"] if h.chunk.id.startswith("ws-screening")]
    assert not [h for h in ScopedRetriever(law, ws, Workspace.readable("Sales")).search(hr_q)["hits"] if h.chunk.id.startswith("ws-screening")]


def test_answers_differ_by_team_and_quotes_are_checked():
    c = Clock()
    s = svc(c)
    s.ask("mira", BREACH, "d")
    s.ask("ana", BREACH, "d")
    drain(s, c)
    by = {a["user"]: a["answer"] for a in s.answers()}
    assert "ws-dpa-brightline-7-1" in [x["id"] for x in by["mira"]["citations"]]
    assert all(not x["id"].startswith("ws-dpa") for x in by["ana"]["citations"])
    assert by["ana"]["covered"] and not by["ana"]["rejected_citations"]
    assert "contracts" not in by["ana"]["collections"]


# ---------------------------------------------------------------- obligation map
def test_obligation_map_reads_deadlines_in_code():
    assert periods("within 5 working days of the breach")[0][1] == 168
    assert periods("within one month of receipt")[0][1] == 744
    rows = {r["id"]: r for r in evaluate(Workspace())}
    assert rows["breach-authority"]["status"] == "conflict" and "5 working days" in rows["breach-authority"]["why"]
    assert rows["breach-processor"]["status"] == "met"          # 48 hours is within the limit
    assert rows["erasure-deadline"]["status"] == "met"
    assert rows["ai-literacy"]["status"] == "missing"


def test_signed_document_webhook_reingests_once_and_moves_the_map():
    c = Clock()
    s = svc(c)
    body = json.dumps({"event_id": "e1", "source": "sharepoint", "document": AI_POLICY_V2}).encode()
    with pytest.raises(BadSignature):
        s.document_webhook(body, sign("wrong", c(), body))
    first = s.document_webhook(body, sign(s.docs_secret, c(), body))
    assert s.document_webhook(body, sign(s.docs_secret, c(), body)) == {"duplicate": True, "job": first["job"]}
    drain(s, c)
    rows = {r["id"]: r["status"] for r in s.obligations("mira")}
    assert rows["ai-literacy"] == "met"
    assert {"id": "ai-literacy", "from": "missing", "to": "met"}.items() <= s.s.setting("obligation_history")[-1].items()
    assert any(e["action"] == "refused" and e["target"] == "webhook:documents" for e in s.audit.entries())
    with pytest.raises(Forbidden):
        s.obligations("ana")


def test_document_webhook_refuses_without_a_secret():
    s = Service(Store(clock=Clock()), retriever=Retriever(mode="bm25"), docs_secret=None)
    body = json.dumps({"event_id": "e1", "document": AI_POLICY_V2}).encode()
    with pytest.raises(BadSignature):
        s.document_webhook(body, sign("", s.s.clock(), body))


def test_malformed_document_is_refused_before_the_job():
    s = svc()
    with pytest.raises(ParseError):
        s.ingest("mira", "no front matter here")
    with pytest.raises(Forbidden):
        s.ingest("ana", AI_POLICY_V2)


def test_changed_provision_flags_the_clauses_that_rely_on_it():
    c = Clock()
    s = svc(c)
    s.check_texts("ida", "d")
    drain(s, c)
    flags = s.flags()
    assert [(f["clause"], f["owner"], f["_status"]) for f in flags] == [("ws-ai-use-3-1", "mira", "open")]
    assert {r["id"]: r["status"] for r in s.obligations()}["human-oversight"] == "recheck"
    with pytest.raises(Forbidden):
        s.resolve_flag("ana", flags[0]["id"])
    s.resolve_flag("mira", flags[0]["id"], "Still matches the corrected wording.")
    assert {r["id"]: r["status"] for r in s.obligations()}["human-oversight"] == "met"
    events = [x["event"] for x in s.adapters["Outbound webhooks"].calls]
    assert "clause.flagged" in events and "obligation.changed" in events


def test_outbound_webhooks_are_signed_and_retried():
    c = Clock()
    s = svc(c)
    s.adapters["Outbound webhooks"].fail_next(1, ConnectionError("502"))
    s._event("document.updated", {"document": "x"})
    drain(s, c)
    calls = s.adapters["Outbound webhooks"].calls
    assert len(calls) == 2
    sig = calls[-1]["headers"]["X-Clause-Signature"]
    sent_at = int(sig.split(",")[0][2:])
    assert verify(sig, calls[-1]["body"].encode(), s.out_secret, sent_at + 5) == sent_at
    with pytest.raises(ValueError):
        s._event("not.an.event", {})


# ---------------------------------------------------------------- lists, exports, asked before
def test_pages_filters_and_employees_see_their_own():
    c = Clock()
    s = svc(c)
    for u, q in [("ana", HIRE), ("jonas", CV), ("mira", BREACH)]:
        s.ask(u, q, "d")
    drain(s, c)
    assert s.page_answers("paul", limit=2)["next"] == 2 and s.page_answers("paul")["total"] == 3
    assert [a["user"] for a in s.page_answers("ana")["items"]] == ["ana"]
    assert s.page_answers("paul", q="breach")["total"] == 1
    assert s.page_answers("paul", status="in review")["total"] == 1


def test_csv_export_and_evidence_pack():
    c = Clock()
    s = svc(c)
    s.ask("jonas", CV, "d")
    drain(s, c)
    out = s.export_answers_csv("paul").splitlines()
    assert out[0].startswith("key,asked_at_utc,asked_by,team") and "Data Retention Policy §1.2" in out[1]
    key = s.answers()[0]["key"]
    ev = s.evidence("paul", key)
    assert all(x["quote_still_in_text"] for x in ev["citations"]) and ev["audit"]
    with pytest.raises(Forbidden):
        s.export_answers_csv("ana")


def test_asked_before_points_at_the_reviewed_answer():
    c = Clock()
    s = svc(c)
    s.ask("ana", HIRE, "d")
    drain(s, c)
    s.decide("mira", s.answers()[0]["key"], True, "ok")
    hits = s.similar("We want to use an AI tool to screen job applicants: is that high-risk?")
    assert hits and hits[0]["reviewed_by"] == "mira"
    assert not s.similar("How long do we keep CCTV footage?")


# ---------------------------------------------------------------- API
def test_api_needs_a_key_and_enforces_team_access(monkeypatch):
    from lexrag.api import app
    monkeypatch.delenv("LEXRAG_TRUST_X_USER", raising=False)
    monkeypatch.setenv("DOCS_WEBHOOK_SECRET", "whsec_test_docs")
    with TestClient(app) as cl:
        from lexrag.api import state
        svc_ = state["svc"]
        ana = svc_.keys.issue("ana", "t")["token"]
        mira = svc_.keys.issue("mira", "t")["token"]
        ida = svc_.keys.issue("ida", "t")["token"]
        H = lambda t: {"Authorization": f"Bearer {t}"}  # noqa: E731
        assert cl.get("/api/answers").status_code == 401
        assert cl.get("/api/answers", headers={"X-User": "ida"}).status_code == 401      # not trusted by default
        assert cl.get("/api/clauses/ws-dpa-brightline-7-1", headers=H(ana)).status_code == 403
        assert cl.get("/api/clauses/ws-dpa-brightline-7-1", headers=H(mira)).json()["label"].endswith("§7.1")
        assert cl.get("/api/clauses/GDPR-article-33-1", headers=H(ana)).status_code == 200
        cols = {c["id"]: c["readable"] for c in cl.get("/api/collections", headers=H(ana)).json()}
        assert cols == {"eu-law": True, "policies": True, "contracts": False, "hr": False}
        assert cl.get("/api/obligations", headers=H(ana)).status_code == 403
        assert cl.get("/api/obligations", headers=H(mira)).json()["summary"]["conflict"] == 1
        assert cl.put("/api/settings/check_hour_utc", json={"value": 40}, headers=H(ida)).status_code == 409
        assert cl.get("/api/export/answers.csv", headers=H(mira)).text.startswith("key,")
        new = cl.post("/api/keys", json={"user": "paul", "label": "x"}, headers=H(ida)).json()
        assert cl.delete(f"/api/keys/{new['id']}", headers=H(ida)).status_code == 200
        assert cl.get("/api/answers", headers=H(new["token"])).status_code == 401
        body = json.dumps({"event_id": "api-1", "source": "drive", "document": AI_POLICY_V2}).encode()
        assert cl.post("/api/webhooks/documents", content=body, headers={"X-Clause-Signature": "t=1,v1=0"}).status_code == 401
        ok = cl.post("/api/webhooks/documents", content=body, headers={"X-Clause-Signature": sign(svc_.docs_secret, svc_.s.clock(), body)})
        assert ok.status_code == 202 and not ok.json()["duplicate"]
        svc_.update_setting("ida", "rate_limit_per_minute", 5)
        codes = [cl.get("/api/library", headers=H(ana)).status_code for _ in range(7)]
        assert codes[-1] == 429
        r = cl.get("/api/library", headers=H(ana))
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert cl.get("/api/status", headers=H(ida)).json()["schema_version"] == SCHEMA_VERSION


def test_demo_tells_the_round_two_story():
    s = demo_run(retriever=Retriever(mode="bm25"))
    assert summary(s.obligations()) == {"met": 7, "conflict": 1, "missing": 0, "recheck": 1}
    assert [(f["clause"], f["_status"]) for f in s.flags()] == [("ws-ai-use-3-1", "open")]
    assert any(k["revoked_at"] for k in s.keys.list())
    assert s.audit.verify()["ok"] and not s.jobs.list("dead")


def test_workspace_eval_gate_holds():
    from lexrag.evaluate_workspace import run
    rep = run()
    assert rep["summary"]["leaks"] == 0 and rep["summary"]["clause_hit@3"] >= 0.85
    assert all(r["ok"] for r in rep["obligations"])
