"""Hybrid retrieval: BM25 keyword scores + (when available) embedding similarity, fused with reciprocal rank.

Collections are isolated: callers choose 'patient' (must pass patient_id) or 'hr'.
"""
import math
import re
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Chunk
from app.llm.client import LLMClient, LLMUnavailable
from app.rag import vectorstore

STOP = set("a an the is are was were be been of to in on for and or with at by from as it its this that these those "
           "what which who whom how many much do does did can could should would will may i my me we our you your "
           "have has had not no any all if then than so such about into over under per".split())


def tokens(text: str) -> list[str]:
    toks = re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", text.lower())
    out = []
    for t in toks:
        if t in STOP or (len(t) == 1 and not t.isdigit()):
            continue
        out.append(t)
        if len(t) > 3 and t.endswith("s"):
            out.append(t[:-1])                      # crude plural folding
        elif len(t) > 5 and t.endswith("ing"):
            out.append(t[:-3])                      # looking -> look
    return out


class BM25:
    def __init__(self, docs: list[list[str]], k1=1.4, b=0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.avg = (sum(len(d) for d in docs) / len(docs)) if docs else 0
        df = {}
        for d in docs:
            for t in set(d):
                df[t] = df.get(t, 0) + 1
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, q: list[str]) -> list[float]:
        out = []
        for d in self.docs:
            tf, s = {}, 0.0
            for t in d:
                tf[t] = tf.get(t, 0) + 1
            for t in set(q):
                if t in tf:
                    f = tf[t]
                    s += self.idf.get(t, 0) * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(d) / (self.avg or 1)))
            out.append(s)
        return out


_embedder = LLMClient()
_embed_down_until = 0.0




def embeddings_available() -> bool:
    return _embedder.available()


def embed_texts(texts: list[str], kind: str) -> list[np.ndarray] | None:
    """kind: 'document' | 'query' (nomic-embed-text expects these prefixes). None if the server is unavailable."""
    global _embed_down_until
    import time
    if time.time() < _embed_down_until or not _embedder.available():
        return None
    try:
        vecs = _embedder.embed([f"search_{kind}: {t}" for t in texts])
    except LLMUnavailable:
        _embed_down_until = time.time() + 60        # model missing: don't retry on every query
        return None
    arr = [np.asarray(v, dtype=np.float32) for v in vecs]
    return [v / (np.linalg.norm(v) or 1.0) for v in arr]


@dataclass
class Hit:
    chunk: Chunk
    score: float            # fused score, higher is better
    overlap: float          # fraction of query terms found in the chunk (0-1), used for "not found" decisions


def retrieve(session: Session, collection: str, query: str, patient_id: str | None = None, k: int = 5) -> list[Hit]:
    if collection == "patient" and not patient_id:
        raise ValueError("patient retrieval requires a patient_id (identity is resolved before retrieval)")
    stmt = select(Chunk).where(Chunk.collection == collection)
    if collection == "patient":
        stmt = stmt.where(Chunk.patient_id == patient_id)
    chunks = session.scalars(stmt).all()
    if not chunks:
        return []
    q = tokens(query)
    docs = [tokens(c.text) for c in chunks]
    bm = BM25(docs).scores(q)
    rank = {i: r for r, i in enumerate(sorted(range(len(chunks)), key=lambda i: -bm[i]))}
    fused = {i: 1.0 / (60 + rank[i]) for i in range(len(chunks))}

    if settings.embed_model and any(c.embedding for c in chunks):
        qv = embed_texts([query], "query")
        if qv:
            vrank = vectorstore.query(qv[0], collection, patient_id, n=max(20, k * 4)) if vectorstore.enabled() else None
            if vrank is not None:                       # vector database path (nearest neighbours)
                for i, c in enumerate(chunks):
                    fused[i] += 1.0 / (60 + vrank.get(c.id, 1000))
            else:                                       # fallback: compare against vectors stored in SQLite
                sims = [float(np.frombuffer(c.embedding, dtype=np.float32) @ qv[0]) if c.embedding else -1.0 for c in chunks]
                erank = {i: r for r, i in enumerate(sorted(range(len(chunks)), key=lambda i: -sims[i]))}
                for i in fused:
                    fused[i] += 1.0 / (60 + erank[i])

    qset = set(q)
    order = sorted(range(len(chunks)), key=lambda i: -fused[i])[:k]
    return [Hit(chunks[i], fused[i], (len(qset & set(docs[i])) / len(qset)) if qset else 0.0) for i in order]
