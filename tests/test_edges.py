"""Edge cases found by using the service the way people write contracts, share cases and lose connections:
periods in words, two periods in one clause, saves that change nothing, broken characters, refusals."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lexrag import breach, redline
from lexrag.obligations import evaluate, periods
from lexrag.platform.auth import Forbidden
from lexrag.platform.webhooks import BadSignature, verify
from lexrag.service import demo_run
from lexrag.retrieval import Retriever
from lexrag.workspace import WORKSPACE, Workspace, parse
from test_security import svc

H = breach.HOUR
WEB = Path(__file__).resolve().parent.parent / "lexrag" / "web"
RETENTION = (WORKSPACE / "retention-policy.md").read_text(encoding="utf-8")
BREACH_LINE = next(x for x in RETENTION.splitlines() if "5 working days" in x)
ERASURE_LINE = next(x for x in RETENTION.splitlines() if "one month" in x)


def space(old, new):
    docs = [parse(p.read_text(encoding="utf-8")) for p in sorted(WORKSPACE.glob("*.md")) if p.name != "retention-policy.md"]
    return Workspace(docs + [parse(RETENTION.replace(old, new))])


def status(ws, oid):
    return next(r for r in evaluate(ws) if r["id"] == oid)


@pytest.mark.parametrize("text,hours", [
    ("seventy-two (72) hours", 72), ("72 (seventy-two) hours", 72), ("forty-eight hours", 48), ("five (5) business days", 168),
    ("10 calendar days", 240), ("a 14-day period", 336), ("fifteen days", 360), ("twenty-one days", 504), ("1.5 days", 36),
    ("within a week", 168), ("1,000 hours", 1000), ("ninety days", 2160), ("nine consecutive days", 216)])
def test_periods_are_read_the_way_contracts_write_them(text, hours):
    assert [h for _, h in periods(f"The breach is reported {text} after it.")] == [pytest.approx(hours)]


def test_a_rate_is_not_a_period():
    assert periods("The desk is open 24 hours a day and tested every quarter.") == [("24 hours", 24)]


@pytest.mark.parametrize("period", ["ten (10) business days", "fifteen calendar days", "a fortnight and nine days"])
def test_a_long_deadline_in_words_is_a_conflict_not_met(period):
    ws = space("5 working days", period)
    assert status(ws, "breach-authority")["status"] == "conflict"


def test_a_redline_replaces_the_period_it_found_and_not_the_same_digits_elsewhere():
    ws = space(BREACH_LINE, "3.1 The Data Protection Officer notifies the supervisory authority of a breach within 5 days, and in any case within 15 days.")
    edit = redline.propose(ws, status(ws, "breach-authority"))
    assert edit["after"].endswith("within 72 hours, and in any case within 72 hours.")


def test_how_long_the_record_is_kept_is_not_the_deadline_to_notify():
    ws = space(BREACH_LINE, "3.1 The Data Protection Officer notifies the supervisory authority of a breach within 72 hours and keeps the record for 5 years.")
    assert status(ws, "breach-authority")["status"] == "met"
    ws = space(BREACH_LINE, "3.1 The Data Protection Officer notifies the supervisory authority of a breach within 9 days and keeps the record for 5 years.")
    assert redline.propose(ws, status(ws, "breach-authority"))["after"].endswith("within 72 hours and keeps the record for 5 years.")


def test_the_extension_the_gdpr_allows_is_not_a_conflict():
    said = "2.1 Requests to erase personal data are answered within one month of receipt, which may be extended by {} for complex requests."
    assert status(space(ERASURE_LINE, said.format("two further months")), "erasure-deadline")["status"] == "met"
    ws = space(ERASURE_LINE, said.format("six months"))
    assert status(ws, "erasure-deadline")["status"] == "conflict"
    assert redline.propose(ws, status(ws, "erasure-deadline"))["after"].endswith("within one month of receipt, which may be extended by two months for complex requests.")


def test_logs_kept_long_enough_and_reviewed_often_meet_the_minimum():
    ws = space("## 2.", "1.9 Logs of an AI system are kept for 12 months and reviewed every 30 days.\n\n## 2.")
    assert status(ws, "ai-logs")["status"] == "met"


def test_a_paragraph_without_a_number_can_be_changed():
    """Its id ends in the section number alone; the edit must not invent a clause number or miss the lines."""
    ws = space(BREACH_LINE, "The Data Protection Officer notifies the supervisory authority\nof a personal data breach within 9 days.")
    edit = redline.propose(ws, status(ws, "breach-authority"))
    edit["after"] = redline.clean(edit["after"], edit["clause"], edit["before"])
    assert edit["after"].startswith("The Data Protection Officer")
    ws.upsert(parse(redline.apply(ws.docs["retention"], edit)))
    assert status(ws, "breach-authority")["status"] == "met"


def test_a_document_saved_on_windows_is_read():
    doc = parse("\ufeff" + RETENTION.replace("\n", "\r\n"))
    assert [c.text for c in doc.chunks] == [c.text for c in parse(RETENTION).chunks]


# ---------------------------------------------------------------- cases
def case(s, **facts):
    return s.save_breach("jonas", facts=dict({"title": "Lost laptop", "aware_at": s.s.clock() - H}, **facts))


def test_the_reporter_cannot_decide_that_the_people_need_not_be_told():
    s = svc()
    b = case(s)
    s.save_breach("mira", b["id"], {"risk": "high"})
    with pytest.raises(Forbidden):
        s.save_breach("jonas", b["id"], {"exempt": "a"})
    with pytest.raises(Forbidden):
        case(s, exempt="b")


def test_a_notification_that_went_out_stays_on_the_case_when_the_risk_is_lowered():
    f = {"aware_at": 0, "risk": "none", "nature": "x", "contact": "y"}
    by = {x["id"]: x["state"] for x in breach.steps(f, {"assess": H, "notify": 2 * H, "gaps": [], "people": 3 * H}, 5 * H)}
    assert by["notify"] == "done" and by["people"] == "done"


def test_a_case_keeps_its_title_and_names_a_contract():
    s = svc()
    b = case(s)
    with pytest.raises(ValueError):
        s.save_breach("jonas", b["id"], {"title": None})
    with pytest.raises(ValueError):
        s.save_breach("jonas", b["id"], {"processor": "retention"})      # a policy isn't a processor's contract


def test_saving_without_a_change_keeps_the_signature():
    s = demo_run(retriever=Retriever(mode="bm25"))
    cv = next(a for a in s.assessments("mira") if a["name"] == "CV ranking tool")
    s.sign_assessment("mira", cv["id"])
    signed = next(a for a in s.assessments("mira") if a["id"] == cv["id"])
    same = s.save_assessment("jonas", cv["id"], name=signed["name"] + " ", purpose=signed["purpose"], facts=signed["facts"], evidence=signed["evidence"])
    assert (same["status"], same["revision"], same["version"]) == ("signed", signed["revision"], signed["version"])


def test_an_auditor_reads_redlines_and_changes_none():
    s = demo_run(retriever=Retriever(mode="bm25"))
    with pytest.raises(Forbidden):
        s.save_redline("paul", "breach-authority", "The Data Protection Officer does as they like about it.")


def test_a_refused_change_is_in_the_audit_log():
    s = svc()
    a = s.save_assessment("jonas", name="Tool")
    b = case(s)
    for act in (lambda: s.save_assessment("ana", a["id"], name="Mine"), lambda: s.save_breach("ana", b["id"], {"nature": "x"}),
                lambda: s.save_breach("jonas", b["id"], {"risk": "none"})):
        before = len([e for e in s.audit.entries() if e["action"] == "refused"])
        with pytest.raises(Forbidden):
            act()
        assert len([e for e in s.audit.entries() if e["action"] == "refused"]) == before + 1
    assert s.audit.verify()["ok"]


def test_the_newest_answers_reach_the_queue_and_the_export_past_a_thousand():
    s = svc()
    a = {"covered": True, "answer": "x", "citations": [], "rejected_citations": [], "retrieved_ids": ["GDPR-article-4-1"], "sources_from": ["eu-law"]}
    with s.s.tx():
        for i in range(1001):
            s.s.clock.t += 1
            s.s.put("answers", f"ask:{i}", {"key": f"ask:{i}", "user": "ana", "at": s.s.clock(), "question": f"Question {i}", "answer": a, "reasons": []},
                    status="in review" if i == 1000 else "answered")
    assert [r["key"] for r in s.review_queue("mira")] == ["ask:1000"]
    assert "Question 1000" in s.export_answers_csv("mira")


# ---------------------------------------------------------------- the API
@pytest.fixture
def client(monkeypatch):
    from lexrag import api
    s = svc()
    monkeypatch.setattr(api, "_svc", lambda: s)
    c = TestClient(api.app, raise_server_exceptions=False)
    c.headers.update({"Authorization": "Bearer " + s.keys.issue("mira", "t")["token"]})
    c.s = s
    return c


def test_half_an_emoji_does_not_lock_everyone_out_of_the_cases(client):
    b = client.post("/api/breaches", json={"facts": {"title": "Lost key", "aware_at": client.s.s.clock() - 60}}).json()
    r = client.patch(f"/api/breaches/{b['id']}", content=json.dumps({"facts": {"nature": "sent \ud83d"}}), headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json()["facts"]["nature"] == "sent \ufffd"
    assert client.get("/api/breaches").status_code == 200
    for path in ("/api/questions", "/ask"):
        assert client.post(path, content=json.dumps({"question": "what is personal data \ud83d"}), headers={"content-type": "application/json"}).status_code == 200


def test_a_job_number_out_of_range_is_not_a_server_error(client):
    client.headers.update({"Authorization": "Bearer " + client.s.keys.issue("ida", "t")["token"]})
    assert client.post("/api/errors/99999999999999999999999/retry").status_code == 422


def test_a_signature_with_odd_characters_is_refused_not_an_error():
    with pytest.raises(BadSignature):
        verify("t=100,v1=\u00e9", b"{}", "secret", 100)


# ---------------------------------------------------------------- the demo's copy of the same steps
DEMO = """
const I = JSON.parse(require("fs").readFileSync(0, "utf8")), R = require(%s), make = require(%s), T = make(I, R), t = I.now + 10;
const fail = f => { try { f(); return null; } catch (e) { return e.message; } }, S = T.fresh(I.now);
const cv = S.assessments.find(a => a.name === "CV ranking tool");
T.sign(S, "mira", cv.id, t); T.editSystem(S, "jonas", cv.id, { name: cv.name + " " }, t); T.editSystem(S, "jonas", cv.id, { purpose: cv.purpose }, t);
const b = T.addBreach(S, "jonas", t);
process.stdout.write(JSON.stringify({ kept: [cv.status, cv.name], exempt: fail(() => T.editBreach(S, "jonas", b, "exempt", "a", t)),
  odd: ["constructor", "__proto__", "toString"].map(id => [T.text(S, id), T.label(S, id)]) }));
""" % (json.dumps(str(WEB / "rules.js")), json.dumps(str(WEB / "state.js")))


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_demo_keeps_signatures_and_roles_and_survives_odd_links():
    from lexrag.site import payload
    p = subprocess.run(["node", "-e", DEMO], input=json.dumps(payload("bm25")), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-1500:]
    out = json.loads(p.stdout)
    assert out["kept"] == ["signed", "CV ranking tool"] and "compliance lead" in out["exempt"]
    assert out["odd"] == [[None, x] for x in ("constructor", "__proto__", "toString")]
