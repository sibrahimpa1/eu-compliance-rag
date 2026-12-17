import json
import re

from lexrag.answer import NOT_COVERED, Answerer, validate
from lexrag.corpus import by_id
from lexrag.llm import REPLAY, ExtractiveLLM, ReplayLLM
from lexrag.retrieval import Hit, Retriever

B = by_id()


class StubRetriever:
    def __init__(self, ids, best=0.9, mode="hybrid"):
        self.ids, self.best, self.mode = ids, best, mode

    def search(self, q, k=6):
        return {"regulations": ["GDPR"], "hits": [Hit(B[i], 1.0) for i in self.ids], "best_dense": self.best}


class StubLLM:
    name = "stub"

    def __init__(self, out):
        self.out = out
        self.calls = 0

    def answer(self, *a):
        self.calls += 1
        return self.out


def test_validate_keeps_only_real_quotes():
    mapping = {"S1": B["GDPR-article-33-1"]}
    raw = {"citations": [
        {"source": "S1", "quote": "not later than 72 hours after having become aware of it"},
        {"source": "S1", "quote": "within 24 hours of the breach"},
        {"source": "S9", "quote": "not later than 72 hours after having become aware of it"}]}
    valid, rejected = validate(raw, mapping)
    assert [v["id"] for v in valid] == ["GDPR-article-33-1"]
    assert {r["reason"] for r in rejected} == {"quote not found in the cited provision", "unknown source"}


def test_out_of_scope_is_stopped_before_the_model():
    llm = StubLLM({"covered": True, "answer": "x", "citations": []})
    ans = Answerer(StubRetriever(["GDPR-article-33-1"], best=0.5), llm).ask("What is the VAT rate in Germany?")
    assert not ans.covered and ans.answer == NOT_COVERED and llm.calls == 0


def test_answer_without_a_valid_citation_is_not_shown():
    llm = StubLLM({"covered": True, "answer": "You have 24 hours.", "citations": [{"source": "S1", "quote": "within 24 hours"}]})
    ans = Answerer(StubRetriever(["GDPR-article-33-1"]), llm).ask("How fast must we report a breach?")
    assert not ans.covered and "24 hours" not in ans.answer and ans.rejected_citations


def test_valid_answer_carries_regulation_article_and_text():
    llm = StubLLM({"covered": True, "answer": "Within 72 hours.",
                   "citations": [{"source": "S1", "quote": "not later than 72 hours after having become aware of it"}]})
    ans = Answerer(StubRetriever(["GDPR-article-33-1"]), llm).ask("How fast must we report a breach?")
    c = ans.citations[0]
    assert ans.covered and (c["regulation"], c["article"], c["paragraph"]) == ("GDPR", "33", "1")
    assert c["supporting_text"] in B["GDPR-article-33-1"].text and "not legal advice" in ans.disclaimer


def test_model_can_say_not_covered():
    llm = StubLLM({"covered": False, "answer": "The texts do not cover tax.", "citations": []})
    ans = Answerer(StubRetriever(["GDPR-article-33-1"]), llm).ask("tax question here")
    assert not ans.covered and ans.answer == "The texts do not cover tax."


def test_extractive_mode_always_cites_real_text():
    ans = Answerer(Retriever(mode="bm25"), ExtractiveLLM()).ask("How long do we have to notify a personal data breach?")
    assert ans.covered and ans.citations and all(c["supporting_text"] in B[c["id"]].text for c in ans.citations)


def test_recorded_answers_quote_their_provisions_exactly():
    from lexrag.workspace import Workspace
    texts = {**{k: v.text for k, v in B.items()}, **{c.id: c.text for c in Workspace().chunks}}
    records = json.loads(REPLAY.read_text())
    assert len(records) == 5
    for rec in records.values():
        for v in rec.get("variants", [rec]):
            for c in v["citations"]:
                assert c["quote"] in texts[c["id"]], c


def test_replay_validates_through_the_same_checker():
    q = "We want to use an AI tool to screen job applicants. Is it high-risk, and what do we have to do?"
    rec = json.loads(REPLAY.read_text())[ReplayLLM.key(q)]
    ids = list(dict.fromkeys(c["id"] for c in rec["citations"]))
    ans = Answerer(StubRetriever(ids), ReplayLLM()).ask(q)
    assert ans.covered and len(ans.citations) == len(rec["citations"]) and not ans.rejected_citations
