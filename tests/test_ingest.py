import collections

from lexrag.corpus import by_id, load
from lexrag.ingest import parse, split_points

FIXTURE = """<html><body>
<div class="eli-subdivision" id="rct_1"><p>(1) The protection of natural persons is a fundamental right.</p></div>
<div id="cpt_II"><p class="oj-ti-section-1">CHAPTER II</p><div class="eli-title"><p class="oj-ti-section-2">PRINCIPLES</p></div>
<div class="eli-subdivision" id="art_6"><p class="oj-ti-art">Article 6</p>
<div class="eli-title" id="art_6.tit_1"><p class="oj-sti-art">Lawfulness of processing</p></div>
<div id="006.001"><p>1. Processing shall be lawful only if:</p><table><tr><td><p>(a)</p></td><td><p>consent;</p></td></tr></table></div>
<div id="006.002"><p>2. Member States may maintain more specific provisions, see Article 9(1) of Regulation (EU) 2016/679.</p></div>
</div></div>
<div class="eli-container" id="anx_III"><p class="oj-doc-ti">ANNEX III</p><p class="oj-doc-ti">High-risk AI systems referred to in Article 6(2)</p>
<p>Intro.</p><table><tr><td><p>1.</p></td><td><p>Biometrics</p></td></tr></table><table><tr><td><p>2.</p></td><td><p>Critical infrastructure</p></td></tr></table></div>
</body></html>"""


def test_parse_follows_legal_structure():
    chunks = {c["id"]: c for c in parse("AI Act", FIXTURE)}
    assert set(chunks) == {"AIAct-recital-1", "AIAct-article-6-1", "AIAct-article-6-2",
                           "AIAct-annex-III", "AIAct-annex-III-1", "AIAct-annex-III-2"}
    assert chunks["AIAct-article-6-1"]["title"] == "Lawfulness of processing"
    assert chunks["AIAct-article-6-1"]["chapter"] == "Chapter II: Principles"
    assert chunks["AIAct-article-6-1"]["text"] == "1. Processing shall be lawful only if: (a) consent;"
    assert chunks["AIAct-article-6-2"]["refs"] == [{"regulation": "GDPR", "article": "9", "paragraph": "1"}]
    assert chunks["AIAct-annex-III-2"]["text"].startswith("2. Critical")


def test_split_points_keeps_the_lead_in_and_ignores_roman_i():
    text = "1. The following are prohibited: (a) one; (b) two (i) sub one (ii) sub two; (c) three."
    pieces = split_points(text, numbered=False)
    assert [p[0] for p in pieces] == ["a", "b", "c"]
    assert all(p[1].startswith("1. The following are prohibited:") for p in pieces)
    assert "(i) sub one" in pieces[1][1]


def test_corpus_has_both_regulations_with_full_structure():
    chunks = load()
    kinds = collections.Counter((c.regulation, c.kind) for c in chunks)
    assert kinds[("GDPR", "recital")] == 173 and kinds[("AI Act", "recital")] == 180
    assert len({c.number for c in chunks if c.regulation == "GDPR" and c.kind == "article"}) == 99
    assert len({c.number for c in chunks if c.regulation == "AI Act" and c.kind == "article"}) == 113


def test_labels_match_how_provisions_are_cited():
    b = by_id()
    assert b["GDPR-article-6-1"].label == "GDPR Article 6(1)"
    assert b["GDPR-article-4-11"].label == "GDPR Article 4(11)"          # definitions split per point
    assert b["GDPR-article-4-11"].text.startswith("(11) ‘consent’")
    assert b["AIAct-article-5-1-h"].label == "AI Act Article 5(1)(h)"
    assert b["AIAct-annex-III-4"].label == "AI Act Annex III point 4"
    assert b["GDPR-recital-47"].label == "GDPR Recital 47"
    assert b["GDPR-article-6-1"].url.endswith("CELEX:32016R0679#art_6")


def test_no_chunk_is_empty_and_ids_are_unique():
    chunks = load()
    assert len({c.id for c in chunks}) == len(chunks)
    assert all(len(c.text) > 20 for c in chunks)


def test_ai_act_points_back_to_the_gdpr():
    refs = [c for c in load() if c.regulation == "AI Act" and any(dict(r)["regulation"] == "GDPR" for r in c.refs)]
    assert any(c.id.startswith("AIAct-article-10-5") for c in refs)
