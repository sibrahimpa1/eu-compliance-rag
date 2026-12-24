"""The browser demo runs its own copy of the rules (lexrag/web/rules.js, search.js). Both sides get the
same cases, a few hundred of them generated, and must give the same results."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from lexrag import assess, breach, redline, webdata
from lexrag.obligations import evaluate, periods
from lexrag.retrieval import Retriever
from lexrag.service import AMENDED
from lexrag.corpus import by_id
from lexrag.workspace import WORKSPACE, Workspace, parse

WEB = Path(__file__).resolve().parent.parent / "lexrag" / "web"
RUN = """
const fs = require("fs"), R = require(%s), S = require(%s), I = JSON.parse(fs.readFileSync(0, "utf8")), out = {};
const ids = new Set(I.law.map(c => c.id)), lab = Object.fromEntries(I.law.map(c => [c.id, c.label]));
out.periods = I.periods.map(t => R.periods(t));
out.diff = I.diff.map(([a, b]) => R.diff(a, b));
out.marks = I.diff.map(([a, b]) => R.marks(a, b));
out.carry = I.carry.map(([a, b, c]) => R.carry(a, b, c));
out.maps = I.maps.map(m => {
  const ws = { docs: m.docs, at: m.at }, rows = R.evaluate(I.rules, ws, m.recheck, x => lab[x]);
  return { rows, edits: rows.map(r => { const e = R.propose(I.rules, ws, r, I.law_was[r.provision]); return e && { edit: e, effect: R.preview(I.rules, ws, e, m.recheck, m.now, ids) }; }) };
});
const as = R.assessor(I.rules.questions);
out.assess = I.assess.map(f => as.result(f, I.map));
out.breach = I.breach.map(b => ({ steps: R.steps(b.f, b.done, b.now, b.policy, b.contract), missing: R.missing(b.f), blocked: ["notify", "complete", "people", "close"].map(a => R.blocked(a, b.f, b.done, b.now)), note: R.notification(b.f, b.now), letter: R.letter(b.f) }));
const e = S.engine(I.rules.words, I.law), cl = I.clauses;
out.search = I.search.map(([q, cols]) => ({ law: e.searchLaw(q, 6).map(c => c.id), docs: e.searchDocs(q, cl, cols).map(c => c.id) }));
process.stdout.write(JSON.stringify(out));
""" % (json.dumps(str(WEB / "rules.js")), json.dumps(str(WEB / "search.js")))


def random_facts(rnd):
    f = {}
    for q in assess.QUESTIONS:
        opts = [o[0] for o in q["options"]]
        r = rnd.random()
        if r < 0.08:
            continue
        if r < 0.14:
            f[q["id"]] = ["unsure"] if q.get("many") else "unsure"
        elif q.get("many"):
            f[q["id"]] = ["none"] if rnd.random() < 0.6 else sorted(rnd.sample(opts[1:], rnd.randint(1, 2)))
        else:
            f[q["id"]] = {"is_ai": "yes", "product": "no"}.get(q["id"]) if q["id"] in ("is_ai", "product") and rnd.random() < 0.85 else rnd.choice(opts)
    return assess.check(f)


def random_breach(rnd):
    now, h = 1_800_000_000, 3600
    f = {"title": "x", "aware_at": now - rnd.choice([1, 40, 71, 72, 73, 200]) * h, "risk": rnd.choice(["", "none", "risk", "high"]), "exempt": rnd.choice(["", "a", "b", "c"])}
    for k in ("nature", "subjects", "records", "contact", "consequences", "measures", "risk_reason", "delay_reason"):
        if rnd.random() < 0.7:
            f[k] = k
    for k in ("subjects_n", "records_n"):
        if rnd.random() < 0.6:
            f[k] = rnd.choice([0, 12, 14500])
    if rnd.random() < 0.5:
        f.update(processor="dpa-brightline", processor_aware_at=f["aware_at"] - rnd.choice([3, 48, 60]) * h)
    done = {}
    for k in ("assess", "notify", "complete", "people", "close"):
        if rnd.random() < 0.4:
            done[k] = f["aware_at"] + rnd.choice([1, 80]) * h
    if "notify" in done:
        done["gaps"] = rnd.choice([[], ["contact"]])
    return {"f": f, "done": done, "now": now, "policy": rnd.choice([None, 48, 168]), "contract": rnd.choice([None, 48])}


def random_workspaces(rnd):
    """The shipped documents with clauses dropped, periods changed and provisions amended."""
    texts = [p.read_text(encoding="utf-8") for p in sorted(WORKSPACE.glob("*.md"))]
    for _ in range(40):
        docs = []
        for t in texts:
            lines = [x for x in t.splitlines() if not (x[:1].isdigit() and rnd.random() < 0.25)]
            t = "\n".join(lines)
            for a, b in (("5 working days", rnd.choice(["72 hours", "5 working days", "ten days", "ten (10) business days", "72 hours and keeps the record for 5 years", "5 days, and in any case within 15 days,"])), ("48 hours", rnd.choice(["48 hours", "one week"])),
                         ("one month", rnd.choice(["one month", "six weeks", "one month, extendable by two further months,", "one month, extended by six months at most,"])), ("4.1 The recruiter records", rnd.choice(["4.1 The recruiter records", "4.1 AI logs are kept for 3 months. The recruiter records", "4.1 AI logs are kept for 9 months and reviewed every 30 days. The recruiter records"]))):
                t = t.replace(a, b)
            try:
                docs.append(parse(t))
            except ValueError:
                docs.append(parse(texts[len(docs)]))
        ws = Workspace(docs)
        recheck = {p: 100.0 for p in AMENDED if rnd.random() < 0.6}
        ws.clause_at = {c.id: rnd.choice([50.0, 150.0]) for c in ws.chunks if rnd.random() < 0.5}
        yield ws, recheck


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_browser_rules_match_python():
    rnd, law = random.Random(4), by_id()
    was = {k: [law[k].text, v] for k, v in AMENDED.items()}
    spaces = list(random_workspaces(rnd))
    facts = [random_facts(rnd) for _ in range(400)]
    cases = [random_breach(rnd) for _ in range(400)]
    some = [c.text for c in rnd.sample(list(law.values()), 60)]
    pairs = [(a, " ".join(w for w in a.split() if rnd.random() > 0.2)) for a in some if len(a) < 1500]
    ws = Workspace()
    eval_q = json.loads((WORKSPACE.parent.parent / "evals" / "questions.json").read_text())
    ws_q = json.loads((WORKSPACE.parent.parent / "evals" / "workspace.json").read_text())
    questions = [[q["question"], ["policies"]] for s in ("questions", "held_out", "out_of_scope") for q in eval_q[s]]
    questions += [[r["question"], Workspace.readable(r["team"])] for r in ws_q["retrieval"]] + [["What does Article 22 say about Annex III?", ["policies"]]]
    docs = webdata.documents(ws)
    flat = [dict(id=c.id, label=c.label, title=c.title, text=c.text, collection=ws.doc_of[c.id].collection) for c in ws.chunks]
    statuses = {r["id"]: r["status"] for r in evaluate(ws)}
    texts = [c.text for c in ws.chunks] + ["ten days, 2 weeks and THREE Months", "no period", "seventy-two (72) hours, 1,000 hours or 1.5 days",
        "five (5) business days, a 14-day period, 48h", "Within a week, then twenty one calendar days", "two further months; 24 hours a day"]
    carries = [[was[k][0], was[k][1], c.text] for k in was for c in ws.chunks]
    carries += [[a, b, a] for a, b in pairs]
    payload = {"rules": webdata.rules(), "law": webdata.law(), "law_was": was, "periods": texts, "diff": pairs, "carry": carries, "map": statuses,
               "maps": [{"docs": docs_in_order(w), "at": w.clause_at, "recheck": r, "now": 200.0} for w, r in spaces],
               "assess": facts, "breach": cases, "clauses": flat, "search": questions}
    p = subprocess.run(["node", "-e", RUN], input=json.dumps(payload), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    js = json.loads(p.stdout)
    plain = lambda x: json.loads(json.dumps(x))        # noqa: E731
    assert docs
    assert js["periods"] == plain([periods(t) for t in texts])
    assert js["diff"] == plain([redline.diff(a, b) for a, b in pairs])
    assert js["marks"] == plain([redline.marks(a, b) for a, b in pairs])
    for (a, b), m in zip(pairs, js["marks"]):
        assert "".join(t for op, t in m if op != "ins") == a and "".join(t for op, t in m if op != "del") == b
    assert js["carry"] == plain([redline.carry(*c) for c in carries])
    for got, (w, r) in zip(js["maps"], spaces):
        rows = evaluate(w, r)
        assert got["rows"] == plain(rows)
        edits = [redline.propose(w, row, tuple(was.get(row["provision"], ()))) for row in rows]
        assert got["edits"] == plain([e and {"edit": e, "effect": redline.preview(w, e, r, 200.0)} for e in edits])
    for f, got in zip(facts, js["assess"]):
        assert got == plain(assess.result(f, statuses)), f
    for b, got in zip(cases, js["breach"]):
        want = {"steps": breach.steps(b["f"], b["done"], b["now"], b["policy"], b["contract"]), "missing": breach.missing(b["f"]),
                "blocked": [breach.blocked(a, b["f"], b["done"], b["now"]) for a in breach.ACTIONS],
                "note": breach.notification(b["f"], b["now"]), "letter": breach.letter(b["f"])}
        assert got == plain(want), b
    r = Retriever(mode="bm25")
    for (q, cols), got in zip(questions, js["search"]):
        assert got == {"law": [h.chunk.id for h in r.search(q)["hits"]], "docs": [c.id for c, _ in ws.search(q, cols)]}, q


FLOW = """
const I = JSON.parse(require("fs").readFileSync(0, "utf8")), R = require(%s), make = require(%s), X = require(%s), T = make(I, R), t = I.now + 10, out = {};
const fail = f => { try { f(); return null; } catch (e) { return e.message; } };
let S = T.fresh(I.now);
out.start = T.statuses(S);
out.refused = fail(() => T.accept(S, "jonas", "human-oversight", t));
const cv = S.assessments.find(a => a.name === "CV ranking tool");
out.sign = [fail(() => T.sign(S, "jonas", cv.id, t)), fail(() => T.sign(S, "mira", cv.id, t))]; out.signed = [cv.status, cv.revision, cv.history.length];
const r = T.map(S).find(x => x.id === "breach-authority"), e = T.redline(S, r);
out.xml = X.documentXml(S.docs.find(d => d.id === e.document), e, "Mira Costa", "2026-12-03T00:00:00Z");
T.accept(S, "mira", "human-oversight", t); out.accepted = T.statuses(S); out.flags = S.flags.map(f => f.status);
T.undoRedline(S, "mira", "human-oversight", t); out.undone = T.statuses(S); out.flagsBack = S.flags.map(f => f.status);
T.editRedline(S, "mira", "breach-authority", "A personal data breach is notified to the supervisory authority within 9 days."); out.edited = T.redline(S, r).effect.closes;
const b = S.breaches.find(x => x.status === "open");
out.breach = [fail(() => T.act(S, "jonas", b.id, "notify", t)), fail(() => T.act(S, "mira", b.id, "close", t)), fail(() => T.editBreach(S, "mira", b.id, "aware_at", t + 999, t)), fail(() => T.editBreach(S, "ana", b.id, "nature", "x", t))];
const own = I.svc.answers.find(a => a.user === "mira" && a.status === "in review"), stale = I.svc.answers.find(a => a.status === "stale"), other = I.svc.answers.find(a => a.user === "jonas" && a.status === "in review");
out.decide = [own, stale, other].map(a => fail(() => T.decide(S, "mira", a.key, true, "", t)));
process.stdout.write(JSON.stringify(out));
""" % tuple(json.dumps(str(WEB / n)) for n in ("rules.js", "state.js", "docx.js"))


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_browser_steps_match_the_service():
    """Accepting, undoing, signing and closing end in the same state in the demo as in the service."""
    import re

    from lexrag.docx import tracked
    from lexrag.service import demo_run
    from lexrag.site import payload
    data = payload("bm25")
    p = subprocess.run(["node", "-e", FLOW], input=json.dumps(data), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    js, s = json.loads(p.stdout), demo_run(retriever=Retriever(mode="bm25"))
    now = lambda: {r["id"]: r["status"] for r in s.obligations()}        # noqa: E731
    assert js["start"] == now()
    line = next(r for r in s.redlines("mira") if r["obligation"] == "breach-authority")
    import io
    import zipfile
    xml = zipfile.ZipFile(io.BytesIO(tracked(s.ws.docs[line["document"]], line, "Mira Costa", "2026-12-03T00:00:00Z"))).read("word/document.xml").decode()
    assert js["xml"] == xml
    r = s.save_redline("mira", "human-oversight")
    s.decide_redline("mira", r["id"], True)
    assert js["accepted"] == now() and js["flags"] == [f["_status"] for f in s.flags()] == ["resolved"]
    s.undo_redline("mira", r["id"])
    assert js["undone"] == now() == js["start"] and js["flagsBack"] == ["open"]
    assert "Mira Costa" in js["refused"] and js["edited"] is False
    assert js["sign"] == ["The compliance lead signs.", None] and js["signed"] == ["signed", 2, 1]
    assert all(js["breach"]) and js["decide"][0] and js["decide"][1] and js["decide"][2] is None
    assert re.search(r"no longer in the text", js["decide"][1])


def test_the_page_runs_only_its_own_script():
    import base64
    import hashlib
    import re

    from lexrag.site import render
    page = render({"x": "</script><script>alert(1)</script>"})
    csp = re.search(r'Content-Security-Policy" content="([^"]+)"', page).group(1)
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    assert len(scripts) == 1 and "alert(1)" not in scripts[0]
    assert "'sha256-" + base64.b64encode(hashlib.sha256(scripts[0].encode()).digest()).decode() + "'" in csp
    assert "unsafe" not in csp and "default-src 'none'" in csp
    assert not re.search(r"""\sstyle=|\son[a-z]+=["']""", scripts[0])


def docs_in_order(w):
    """The map lists clauses in document order, so the browser copy gets the documents in the same order."""
    by = {d["id"]: d for d in webdata.documents(w)}
    return [by[k] for k in w.docs]
