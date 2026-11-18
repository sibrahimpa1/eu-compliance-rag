"""Vector storage: Qdrant in Docker, or an in-memory index for tests and the offline demo."""
from __future__ import annotations

import os

import numpy as np


class VectorStore:
    def count(self) -> int:
        raise NotImplementedError

    def index(self, chunks, vectors: np.ndarray) -> None:
        raise NotImplementedError

    def search(self, vector: np.ndarray, k: int, regulation: str | None = None) -> list:
        """[(chunk_id, cosine score), ...] best first."""
        raise NotImplementedError


class MemoryStore(VectorStore):
    def __init__(self):
        self.ids, self.regs, self.matrix = [], [], None

    def count(self) -> int:
        return len(self.ids)

    def index(self, chunks, vectors) -> None:
        self.ids = [c.id for c in chunks]
        self.regs = np.array([c.regulation for c in chunks])
        self.matrix = np.asarray(vectors, dtype=np.float32)

    def search(self, vector, k, regulation=None) -> list:
        scores = self.matrix @ np.asarray(vector, dtype=np.float32)
        if regulation:
            scores = np.where(self.regs == regulation, scores, -np.inf)
        top = np.argsort(-scores)[:k]
        return [(self.ids[i], float(scores[i])) for i in top if np.isfinite(scores[i])]


class QdrantStore(VectorStore):
    def __init__(self, dim: int, url: str | None = None, collection: str = "lexrag"):
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams

        self.client = QdrantClient(url=url or os.environ.get("QDRANT_URL", "http://localhost:6333"))
        self.collection = collection
        if not self.client.collection_exists(collection):
            self.client.create_collection(collection, vectors_config=VectorParams(size=dim, distance=Distance.COSINE))

    def count(self) -> int:
        return self.client.count(self.collection, exact=True).count

    def index(self, chunks, vectors) -> None:
        from qdrant_client.models import PointStruct

        points = [PointStruct(id=i, vector=v.tolist(), payload={"chunk_id": c.id, "regulation": c.regulation})
                  for i, (c, v) in enumerate(zip(chunks, vectors))]
        for start in range(0, len(points), 256):
            self.client.upsert(self.collection, points=points[start:start + 256], wait=True)

    def search(self, vector, k, regulation=None) -> list:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        flt = Filter(must=[FieldCondition(key="regulation", match=MatchValue(value=regulation))]) if regulation else None
        res = self.client.query_points(self.collection, query=np.asarray(vector).tolist(), limit=k, query_filter=flt)
        return [(p.payload["chunk_id"], float(p.score)) for p in res.points]


def get_store(dim: int, kind: str | None = None) -> VectorStore:
    kind = (kind or os.environ.get("VECTOR_STORE", "memory")).lower()
    if kind == "qdrant":
        return QdrantStore(dim)
    return MemoryStore()
