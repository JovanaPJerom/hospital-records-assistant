"""Vector database path, tested with a fake deterministic embedder (no Ollama needed)."""
import hashlib
import tempfile
from pathlib import Path

import numpy as np
import pytest

from app.config import settings
from app.db.models import Chunk, SessionLocal, init_db
from app.rag import index, search, vectorstore


def fake_embed(texts, kind):
    out = []
    for t in texts:
        v = np.zeros(256, dtype=np.float32)
        for w in search.tokens(t):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 256] += 1
        out.append(v / (np.linalg.norm(v) or 1))
    return out


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "chroma_dir", tmp_path / "chroma")
    monkeypatch.setattr(settings, "db_path", tmp_path / "t.db")
    monkeypatch.setattr(vectorstore, "_col", None)
    monkeypatch.setattr(vectorstore, "_client", None)
    monkeypatch.setattr(vectorstore, "_failed", False)
    monkeypatch.setattr(search, "embed_texts", fake_embed)
    monkeypatch.setattr(index, "embed_texts", fake_embed)
    yield


def test_vectors_stored_and_filtered(env):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.models import Base
    eng = create_engine(f"sqlite:///{settings.db_path}")
    Base.metadata.create_all(eng)
    with sessionmaker(eng)() as s:
        n = index.index_hr_policies(s)
        assert n > 0 and vectorstore.count() == n               # every chunk is in the vector database
        s.add(Chunk(collection="patient", patient_id="P1", doc_id="d1", title="t", page=1, text="Hemoglobin 12.5 g/dL"))
        s.add(Chunk(collection="patient", patient_id="P2", doc_id="d2", title="t", page=1, text="Hemoglobin 9.1 g/dL"))
        s.commit()
        for c in s.query(Chunk).filter(Chunk.collection == "patient"):
            c.embedding = fake_embed([c.text], "document")[0].tobytes()
        s.commit()
        assert vectorstore.sync(s) == 2                          # sync adds the missing ones
        # patient isolation inside the vector query
        q = fake_embed(["hemoglobin"], "query")[0]
        ids = {c.id: c.patient_id for c in s.query(Chunk).filter(Chunk.collection == "patient")}
        r1 = vectorstore.query(q, "patient", "P1")
        assert r1 and all(ids[i] == "P1" for i in r1)
        # HR query never returns patient chunks
        r2 = vectorstore.query(q, "hr", None, n=50)
        assert r2 and not set(r2) & set(ids)
        # stale vectors are removed on sync
        s.query(Chunk).filter(Chunk.collection == "patient").delete()
        s.commit()
        vectorstore.sync(s)
        assert vectorstore.count() == n


def test_fallback_when_disabled(monkeypatch):
    monkeypatch.setattr(settings, "vector_backend", "sqlite")
    assert not vectorstore.enabled()
