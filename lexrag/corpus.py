"""The ingested corpus and the citation label for each chunk."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "data" / "corpus.json"
REGULATIONS = ("GDPR", "AI Act")


@dataclass(frozen=True)
class Chunk:
    id: str
    regulation: str
    kind: str          # article | recital | annex | clause (a workspace document)
    number: str
    paragraph: str
    point: str
    title: str
    chapter: str
    text: str
    url: str
    refs: tuple

    @property
    def label(self) -> str:
        """How a lawyer would cite it: 'GDPR Article 6(1)(f)', 'AI Act Annex III point 4', 'GDPR Recital 47'."""
        if self.kind == "recital":
            return f"{self.regulation} Recital {self.number}"
        if self.kind == "clause":
            return f"{self.regulation} §{self.number}" + (f".{self.paragraph}" if self.paragraph else "")
        if self.kind == "annex":
            return f"{self.regulation} Annex {self.number}" + (f" point {self.paragraph}" if self.paragraph else "")
        return (f"{self.regulation} Article {self.number}" + (f"({self.paragraph})" if self.paragraph else "")
                + (f"({self.point})" if self.point else ""))

    @property
    def article_key(self) -> str:
        """Article-level key used by the eval: 'GDPR:6', 'AI Act:annex-III', 'GDPR:recital-47'."""
        if self.kind == "article":
            return f"{self.regulation}:{self.number}"
        return f"{self.regulation}:{self.kind}-{self.number}"

    def embed_text(self) -> str:
        head = self.label + (f" - {self.title}" if self.title else "")
        return f"{head}\n{self.text}"


@lru_cache(maxsize=1)
def load(path: str = str(CORPUS)) -> tuple:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return tuple(Chunk(**{**c, "point": c.get("point", ""), "refs": tuple(tuple(sorted(r.items())) for r in c["refs"])})
                 for c in data["chunks"])


def by_id() -> dict:
    return {c.id: c for c in load()}


def sources() -> dict:
    return json.loads(CORPUS.read_text(encoding="utf-8"))["sources"]
