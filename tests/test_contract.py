"""Checking a contract from outside: what is found, what is proposed, the Word file that comes back, and
the browser copy that does the same without sending it anywhere."""
import base64
import io
import json
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lexrag import contract, webdata
from lexrag.corpus import by_id
from lexrag.workspace import WORKSPACE
from test_security import svc

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "lexrag" / "web"
DRAFT = (ROOT / "data" / "samples" / "supplier-draft.md").read_text(encoding="utf-8")
BRIGHTLINE = (WORKSPACE / "dpa-brightline.md").read_text(encoding="utf-8")
DATE = "2026-12-03T00:00:00Z"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# A file as Word writes one: words cut into runs, a field, a picture frame with its own text, a deletion that is already tracked,
# a namespace the rest of the file relies on, and a header next to it.
WORD = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" mc:Ignorable="w14"><w:body>
<w:p w14:paraId="1"><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r><w:t>Processing Agreement</w:t></w:r></w:p>
<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Breaches &amp; security</w:t></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="1"/></w:numPr><w:rPr><w:b/></w:rPr></w:pPr><w:r><w:rPr><w:rFonts w:ascii="Georgia"/><w:sz w:val="22"/></w:rPr><w:t xml:space="preserve">The Processor notifies the Controller of a breach within fif</w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>teen (15) da</w:t></w:r><w:r><w:t>ys</w:t><w:tab/><w:t xml:space="preserve"> of learning of it.</w:t></w:r><w:del w:id="7" w:author="x" w:date="2026-01-01T00:00:00Z"><w:r><w:delText> Or never.</w:delText></w:r></w:del></w:p>
<w:p><w:r><w:rPr><w:b/><w:rPrChange w:id="8" w:author="x" w:date="2026-01-01T00:00:00Z"><w:rPr><w:i/></w:rPr></w:rPrChange></w:rPr><w:t>No audits are allowed.</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>The Processor has appropriate security measures.</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:p/>
<w:sectPr/></w:body></w:document>"""


def word(xml=WORD, extra=(("word/header1.xml", "<h/>"), ("[Content_Types].xml", "<Types/>"))):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, t in extra:
            z.writestr(n, t)
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def status(data, picked=None):
    c, results, planned = contract.report(data, picked)
    return {r["id"]: r["status"] for r in results}, results, planned, c


def accepted(xml):
    """The text Word shows after 'Accept all'."""
    root = ET.fromstring(xml)
    return ["".join(t.text or "" for t in p.iter(W + "t")) for p in root.iter(W + "p")]


def rejected(xml):
    root, out = ET.fromstring(xml), []
    for p in root.iter(W + "p"):
        new = {id(t) for i in p.iter(W + "ins") for t in i.iter(W + "t")}
        out.append("".join(t.text or "" for t in p.iter() if t.tag in (W + "t", W + "delText") and id(t) not in new))
    return out


def body(data):
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()


def test_the_supplier_draft_is_read_clause_by_clause():
    got, results, planned, _ = status(DRAFT)
    assert got == {"instructions": "partial", "confidentiality": "covered", "security": "covered", "sub-processors": "conflict", "rights": "conflict",
                   "assistance": "missing", "end": "partial", "audits": "conflict", "breach": "conflict"}
    after = "\n".join(e["after"] for e in planned["edits"])
    assert "within 48 hours of confirming it and keeps an incident record for two years" in after
    assert "3.1 The Supplier engages another processor only with the prior written authorisation of the Customer" in after
    assert planned["section"][0] == "8. Data protection terms" and planned["section"][1].startswith("8.1 The Supplier processes")


def test_the_companys_own_contract_has_gaps_too():
    got = status(BRIGHTLINE)[0]
    assert {k for k, v in got.items() if v != "covered"} == {"security", "sub-processors", "rights", "assistance", "end", "audits"}
    assert got["breach"] == got["instructions"] == "covered"


@pytest.mark.parametrize("text", [DRAFT, BRIGHTLINE, "The Processor sorts parcels.", "Agreement\n\nNo audits. The Processor may refuse to assist data subjects with their rights."])
def test_accepting_every_change_closes_every_gap(text):
    out = contract.redlined(text, "Mira Costa", DATE)
    assert set(status(out)[0].values()) == {"covered"}, status(out)[0]


def test_each_proposed_wording_meets_its_own_requirement():
    for item in contract.ITEMS:
        for p, c in (("Processor", "Controller"), ("Supplier", "Customer"), ("Service Provider", "Company")):
            got = status("Terms\n\n4.1 " + item["wording"].replace("{p}", p).replace("{c}", c))[0]
            assert got[item["id"]] == "covered", item["id"]
        assert item["ref"] in by_id()


@pytest.mark.parametrize("clause,item,want", [
    ("The Controller shall allow the Processor's staff to read the audit rules.", "audits", "missing"),
    ("The Processor allows audits by the Controller, not more than once a year.", "audits", "covered"),
    ("The Processor shall not engage another processor without prior written consent and imposes the same obligations.", "sub-processors", "covered"),
    ("The Processor notifies the Controller of any breach without undue delay.", "breach", "covered"),
    ("The Processor notifies the Controller of any breach.", "breach", "partial"),
    ("The Processor assists the Controller in notifying the supervisory authority of a breach.", "breach", "missing"),
    ("The Processor notifies the Controller of a breach within seventy-two (72) hours.", "breach", "covered"),
    ("The Processor is under no obligation to assist the Controller with a data protection impact assessment.", "assistance", "conflict"),
    ('"Security measures" means the measures the parties agree.', "security", "missing"),
    ("The Processor shall not process the data for its own purposes and follows documented instructions.", "instructions", "covered")])
def test_how_single_sentences_are_read(clause, item, want):
    assert status("Terms\n\n4.1 " + clause)[0][item] == want


def test_only_the_picked_changes_are_made():
    planned = status(DRAFT, ["breach"])[2]
    assert len(planned["edits"]) == 1 and planned["section"] == []
    assert status(DRAFT, [])[2] == {"edits": [], "after": None, "section": []}


def test_a_word_file_comes_back_as_itself_with_the_changes_tracked():
    data = word()
    out = contract.redlined(data, 'Mira "M" <Costa>', DATE)
    z = zipfile.ZipFile(io.BytesIO(out))
    assert z.read("word/header1.xml") == b"<h/>" and z.testzip() is None
    xml = body(out)
    assert rejected(xml)[:6] == ["Processing Agreement", "Breaches & security", "The Processor notifies the Controller of a breach within fifteen (15) days of learning of it. Or never.",
                                 "No audits are allowed.", "The Processor has appropriate security measures.", ""][:6]
    text = accepted(xml)
    assert "The Processor notifies the Controller of a breach within 48 hours of learning of it." in text and "No audits are allowed." not in text
    assert 'mc:Ignorable="w14"' in xml and '<w:rFonts w:ascii="Georgia"/>' in xml and xml.count("Heading1") == 1
    ids = re.findall(r'<w:(?:ins|del) w:id="(\d+)"', xml)
    assert len(ids) == len(set(ids))
    assert set(status(out)[0].values()) == {"covered"}


def test_unedited_parts_of_the_file_stay_byte_for_byte():
    out = body(contract.redlined(word(), "M", DATE, ["breach"]))
    a, b = WORD.index("<w:r><w:rPr><w:rFonts"), WORD.index("<w:tab/>")
    assert out.startswith(WORD[:a]) and out.endswith(WORD[WORD.index('<w:del w:id="7"'):]) and b > a


@pytest.mark.parametrize("data", [b"PK", b"PK\x03\x04 not really", word(extra=())[:200], word("<w:document/>"), "", " \n "])
def test_a_file_that_is_not_a_contract_is_refused_with_a_reason(data):
    with pytest.raises(contract.Unreadable):
        contract.report(data)


def test_a_file_that_unpacks_to_too_much_is_refused(monkeypatch):
    monkeypatch.setattr(contract, "MAX_XML", 5000)
    with pytest.raises(contract.Unreadable, match="too large"):
        contract.report(word("<w:document>" + " " * 6000 + "</w:document>"))


def test_a_hostile_text_is_read_in_reasonable_time():
    t = time.perf_counter()
    for part in ("sub-processor without ", "process data ", "the controller shall ", "( a ", "notify the ", "keep it for "):
        contract.report(part * (300_000 // len(part)))
        contract.report("\n\n".join([part * 300] * 40))
    assert time.perf_counter() - t < 20


# ---------------------------------------------------------------- the service
def test_the_api_checks_and_redlines_and_keeps_nothing(monkeypatch):
    from lexrag import api
    s = svc()
    monkeypatch.setattr(api, "_svc", lambda: s)
    c = TestClient(api.app)
    who = {u: {"Authorization": "Bearer " + s.keys.issue(u, "t")["token"]} for u in ("ana", "paul")}
    assert c.post("/api/contracts/check", content=DRAFT).status_code == 401
    assert c.post("/api/contracts/check", content=DRAFT, headers=who["paul"]).status_code == 403
    r = c.post("/api/contracts/check", content=DRAFT.encode(), headers=who["ana"]).json()
    assert (r["covered"], r["of"], r["title"]) == (2, 9, "Data Processing Terms, Harbour Route Software")
    out = c.post("/api/contracts/redline?only=breach,audits", content=word(), headers=who["ana"])
    assert out.status_code == 200 and "Ana Lindqvist" in body(out.content) and "makes available" in body(out.content)
    assert c.post("/api/contracts/redline?only=nope", content=word(), headers=who["ana"]).status_code == 422
    assert c.post("/api/contracts/check", content=b"PK\x03\x04", headers=who["ana"]).json()["detail"].startswith("This isn't a Word")
    assert c.post("/api/contracts/check", content=b"", headers=who["ana"]).status_code == 422
    assert "Harbour" not in "\n".join(s.s.db.iterdump())


# ---------------------------------------------------------------- the browser copy
RUN = """
const I = JSON.parse(require("fs").readFileSync(0, "utf8")), C = require(%s), D = require(%s);
(async () => {
  const out = [];
  for (const x of I.cases) {
    const src = x.docx ? await C.open(new Uint8Array(Buffer.from(x.docx, "base64"))) : { contract: C.fromText(x.text) };
    const contract = JSON.parse(JSON.stringify(src.contract)), results = C.check(I.rules, src.contract), plan = C.plan(I.rules, src.contract, results, x.picked);
    out.push({ contract, results, plan, file: Buffer.from(C.build(src, plan, "Mira \\"M\\" <Costa>", I.date)).toString("base64") });
  }
  const bad = [];
  for (const x of I.bad) { try { await C.open(new Uint8Array(Buffer.from(x, "base64"))); bad.push(null); } catch (e) { bad.push(e.message); } }
  process.stdout.write(JSON.stringify({ out, bad }));
})();
""" % (json.dumps(str(WEB / "contract.js")), json.dumps(str(WEB / "docx.js")))


@pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
def test_the_browser_reads_checks_and_writes_the_same():
    law = "\n".join(c.text for c in by_id().values() if c.id.startswith(("GDPR-article-28", "GDPR-article-32", "GDPR-article-33")))
    texts = [(DRAFT, None), (DRAFT, ["breach", "end"]), (BRIGHTLINE, None), (law, None), ("Only a line", None), ("A\r\n\r\nThe Vendor shall notify\r\nthe Client of incidents within 9 days.", None)]
    files = [(word(), None), (word(), ["breach"]), (contract.redlined(DRAFT, "x", DATE), None)]
    bad = [b"PK", b"PK\x03\x04 not really", word(extra=())[:200], word("<w:document/>")]
    b64 = lambda b: base64.b64encode(b).decode()        # noqa: E731
    payload = {"rules": webdata.rules(), "date": DATE, "cases": [{"text": t, "picked": p} for t, p in texts] + [{"docx": b64(f), "picked": p} for f, p in files],
               "bad": [b64(b) for b in bad]}
    p = subprocess.run(["node", "-e", RUN], input=json.dumps(payload), capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-2000:]
    js = json.loads(p.stdout)
    for (data, picked), got in zip(texts + files, js["out"]):
        c, results, planned = contract.report(data, picked)
        assert got["contract"] == c and got["results"] == json.loads(json.dumps(results)) and got["plan"] == json.loads(json.dumps(planned))
        mine, theirs = contract.redlined(data, 'Mira "M" <Costa>', DATE, picked), base64.b64decode(got["file"])
        assert body(theirs) == body(mine)
        a, b = zipfile.ZipFile(io.BytesIO(mine)), zipfile.ZipFile(io.BytesIO(theirs))
        assert b.testzip() is None and {n: a.read(n) for n in a.namelist()} == {n: b.read(n) for n in b.namelist()}
    assert all(js["bad"])


def test_the_demo_page_carries_the_sample_contract_and_the_checker():
    from lexrag import site
    sample = Path("data/samples/supplier-draft.md").read_text(encoding="utf-8")
    assert site.payload(mode="bm25")["sample"] == sample
    found = {r["id"]: r["status"] for r in contract.check(contract.from_text(sample))}
    assert sorted(found.values()).count("covered") == 2 and found["breach"] == "conflict" and found["assistance"] == "missing"
