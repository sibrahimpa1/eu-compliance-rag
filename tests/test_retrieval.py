from lexrag.retrieval import Retriever, expand, route

R = Retriever(mode="bm25")


def test_router():
    assert route("Do we need a DPO under the GDPR?") == ["GDPR"]
    assert route("Is our chatbot covered by the AI Act?") == ["AI Act"]
    assert route("Does the GDPR apply alongside the AI Act?") == ["GDPR", "AI Act"]
    assert route("Can our AI system process personal data?") == ["GDPR", "AI Act"]
    assert route("What is the minimum wage in France?") == ["GDPR", "AI Act"]


def test_glossary_adds_legal_terms_without_dropping_the_question():
    q = "Can a customer ask us to delete their data?"
    assert expand(q).startswith(q) and "erasure" in expand(q)


def test_explicit_article_reference_comes_first():
    hits = R.search("What does Article 22 of the GDPR say?")["hits"]
    assert hits[0].chunk.id.startswith("GDPR-article-22") and hits[0].via == ["explicit"]


def test_cross_regulation_question_gets_both_texts():
    res = R.search("Can a high-risk AI system process special categories of personal data under the GDPR to detect bias?")
    regs = {h.chunk.regulation for h in res["hits"][:4]}
    assert regs == {"GDPR", "AI Act"}


def test_reference_following_from_annex_to_article():
    res = R.search("Is an AI tool that screens job applicants considered high-risk?")
    ids = [h.chunk.id for h in res["hits"]]
    assert "AIAct-annex-III-4" in ids and "AIAct-article-6-2" in ids
