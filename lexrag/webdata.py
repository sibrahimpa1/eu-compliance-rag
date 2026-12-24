"""The data the browser rules run on: the same obligations, questions and word lists the Python side uses."""
from __future__ import annotations

import dataclasses

from . import assess, contract, retrieval, workspace
from .corpus import load
from .obligations import OBLIGATIONS


def rules() -> dict:
    return {"obligations": [dataclasses.asdict(o) for o in OBLIGATIONS], "questions": assess.QUESTIONS, "classes": assess.CLASSES,
            "words": {"stop": sorted(retrieval.STOP), "glossary": retrieval.GLOSSARY, "gdpr_terms": retrieval.GDPR_TERMS,
                      "ai_terms": retrieval.AI_TERMS, "synonyms": workspace.SYNONYMS},
            "contract": dict(contract.WORDS, items=contract.ITEMS)}


def law() -> list:
    """Every provision, in order. refs keep only what the search follows."""
    return [{"id": c.id, "label": c.label, "regulation": c.regulation, "kind": c.kind, "number": c.number, "paragraph": c.paragraph, "point": c.point,
             "title": c.title, "chapter": c.chapter, "text": c.text, "url": c.url,
             "refs": [{"regulation": d["regulation"], "article": d["article"], "paragraph": d["paragraph"]} for d in map(dict, c.refs)]} for c in load()]


def documents(ws) -> list:
    order = list(workspace.COLLECTIONS)
    return [{"id": d.id, "title": d.title, "collection": d.collection, "owner": d.owner, "version": d.version, "effective": d.effective, "source": d.source,
             "clauses": [{"id": c.id, "label": c.label, "section": c.title, "number": c.number, "paragraph": c.paragraph, "text": c.text,
                          "refs": workspace.law_refs(c)} for c in d.chunks]}
            for d in sorted(ws.docs.values(), key=lambda d: (order.index(d.collection), d.title))]
