"""Vector database (ChromaDB, embedded, stored in runtime/chroma). Falls back silently to the SQLite vectors if unavailable.

We always hand Chroma our own embeddings (from the local Ollama model), so it never downloads or calls anything else.
Each vector is stored under the Chunk row id, with metadata used for filtering: collection ('patient'|'hr') and patient_id.
"""
import logging

import numpy as np

from app.config import settings

log = logging.getLogger(__name__)
_col = None
_client = None
_failed = False


def enabled() -> bool:
    return settings.vector_backend == "chroma" and not _failed


def _collection():
    global _col, _client, _failed
    if _col is not None:
        return _col
    if not enabled():
        return None
    try:
        import chromadb
        from chromadb.config import Settings as CS
        settings.chroma_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(settings.chroma_dir), settings=CS(anonymized_telemetry=False))
        _client = client
        _col = client.get_or_create_collection("chunks", metadata={"hnsw:space": "cosine"})
    except Exception as e:
        log.warning("vector database unavailable, using SQLite vectors: %s", e)
        _failed = True
        return None
    return _col


def available() -> bool:
    return _collection() is not None


def count() -> int:
    c = _collection()
    return c.count() if c else 0


def reset():
    """Drop everything (used when the SQL database is reset)."""
    global _col
    if _collection() is None:
        return
    try:
        _client.delete_collection("chunks")
    except Exception:
        pass
    _col = _client.get_or_create_collection("chunks", metadata={"hnsw:space": "cosine"})


def upsert(rows):
    """rows: iterable of (chunk_id, collection, patient_id, doc_id, vector)."""
    c = _collection()
    rows = list(rows)
    if c is None or not rows:
        return
    try:
        c.upsert(ids=[str(r[0]) for r in rows],
                 embeddings=[np.asarray(r[4], dtype=np.float32).tolist() for r in rows],
                 metadatas=[{"collection": r[1], "patient_id": r[2] or "", "doc_id": r[3]} for r in rows])
    except Exception as e:
        log.warning("vector upsert failed: %s", e)


def delete_doc(doc_id: str):
    c = _collection()
    if c is not None:
        try:
            c.delete(where={"doc_id": doc_id})
        except Exception as e:
            log.warning("vector delete failed: %s", e)


def delete_collection_rows(collection: str):
    c = _collection()
    if c is not None:
        try:
            c.delete(where={"collection": collection})
        except Exception as e:
            log.warning("vector delete failed: %s", e)


def query(vec, collection: str, patient_id: str | None, n: int = 20) -> dict[int, int] | None:
    """Nearest chunks inside one collection (and one patient). Returns {chunk_id: rank} or None if unavailable."""
    c = _collection()
    if c is None or c.count() == 0:
        return None
    where = {"collection": collection} if collection == "hr" else \
        {"$and": [{"collection": "patient"}, {"patient_id": patient_id or ""}]}
    try:
        r = c.query(query_embeddings=[np.asarray(vec, dtype=np.float32).tolist()], n_results=n, where=where)
    except Exception as e:
        log.warning("vector query failed: %s", e)
        return None
    return {int(i): rank for rank, i in enumerate(r["ids"][0])}


def sync(session) -> int:
    """Make Chroma match the SQLite chunk table (add missing vectors, drop stale ones). Returns vectors added."""
    from sqlalchemy import select
    from app.db.models import Chunk
    c = _collection()
    if c is None:
        return 0
    have = set(c.get(include=[])["ids"])
    rows = session.scalars(select(Chunk)).all()
    live = {str(r.id) for r in rows}
    stale = list(have - live)
    for i in range(0, len(stale), 500):
        c.delete(ids=stale[i:i + 500])
    todo = [(r.id, r.collection, r.patient_id, r.doc_id, np.frombuffer(r.embedding, dtype=np.float32))
            for r in rows if r.embedding and str(r.id) not in have]
    for i in range(0, len(todo), 200):
        upsert(todo[i:i + 200])
    return len(todo)
