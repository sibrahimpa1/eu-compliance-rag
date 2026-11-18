"""Embedding models. Local by default, so indexing needs no API key.

- fastembed: BAAI/bge-small-en-v1.5 through ONNX on CPU (the default; downloads the model once).
- hash: a deterministic character n-gram hasher for unit tests. It is not used for answers.
"""
from __future__ import annotations

import hashlib
import os
import re

import numpy as np


class Embedder:
    name = "base"
    dim = 0

    def embed(self, texts: list, query: bool = False) -> np.ndarray:
        raise NotImplementedError


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return m / n


class HashEmbedder(Embedder):
    name = "hash"

    def __init__(self, dim: int = 512):
        self.dim = dim

    def embed(self, texts: list, query: bool = False) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            words = re.findall(r"[a-z0-9]+", t.lower())
            grams = words + [w[j:j + 4] for w in words for j in range(max(len(w) - 3, 1))]
            for g in grams:
                h = int(hashlib.md5(g.encode()).hexdigest()[:8], 16)
                out[i, h % self.dim] += 1.0 if (h >> 31) & 1 else -1.0
        return _normalize(out)


class FastEmbedEmbedder(Embedder):
    name = "fastembed"

    def __init__(self, model: str | None = None):
        from fastembed import TextEmbedding

        self.model_name = model or os.environ.get("EMBED_MODEL", "BAAI/bge-small-en-v1.5")
        self.model = TextEmbedding(model_name=self.model_name)
        self.dim = len(next(iter(self.model.embed(["probe"]))))
        self.name = f"fastembed:{self.model_name}"

    def embed(self, texts: list, query: bool = False) -> np.ndarray:
        gen = self.model.query_embed(texts) if query else self.model.embed(texts, batch_size=64)
        return _normalize(np.array(list(gen), dtype=np.float32))


def get_embedder(kind: str | None = None) -> Embedder:
    kind = (kind or os.environ.get("EMBEDDER", "fastembed")).lower()
    if kind == "hash":
        return HashEmbedder()
    return FastEmbedEmbedder()
