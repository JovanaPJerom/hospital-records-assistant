"""Build and maintain the two search collections."""
import logging
from pathlib import Path

import numpy as np
import pymupdf
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Chunk, Document, Patient
from app.ocr.engine import _page_lines
from app.rag.chunker import chunk_patient_doc, chunk_policy
from app.rag import vectorstore
from app.rag.search import embed_texts

log = logging.getLogger(__name__)


def _store(session: Session, rows: list[Chunk]):
    vecs = embed_texts([r.text for r in rows], "document") if rows else None
    for i, r in enumerate(rows):
        if vecs:
            r.embedding = vecs[i].tobytes()
        session.add(r)
    if vecs:
        session.flush()                                    # assigns chunk ids
        vectorstore.upsert((r.id, r.collection, r.patient_id, r.doc_id, vecs[i]) for i, r in enumerate(rows))


def index_document(session: Session, doc: Document, patient: Patient | None = None):
    """Index one attached document under its patient. Never raises: indexing problems must not block uploads."""
    try:
        if not doc.patient_id:
            return
        patient = patient or session.get(Patient, doc.patient_id)
        session.execute(delete(Chunk).where(Chunk.collection == "patient", Chunk.doc_id == doc.doc_id))
        vectorstore.delete_doc(doc.doc_id)
        label = (doc.doc_type or "document").replace("_", " ")
        header = f"[{label} | {doc.doc_date or 'undated'} | patient {patient.name if patient else doc.patient_id}]"
        title = f"{label.title()} {doc.doc_date or ''}".strip()
        _store(session, [Chunk(collection="patient", patient_id=doc.patient_id, doc_id=doc.doc_id, title=title,
                               page=1, text=t) for t in chunk_patient_doc(doc.ocr_text or "", header)])
    except Exception as e:                                 # pragma: no cover
        log.warning("indexing %s failed: %s", doc.doc_id, e)


def index_hr_policies(session: Session, folder: Path | None = None) -> int:
    folder = folder or settings.hr_dir
    session.execute(delete(Chunk).where(Chunk.collection == "hr"))
    vectorstore.delete_collection_rows("hr")
    rows = []
    for pdf in sorted(Path(folder).glob("*.pdf")):
        doc = pymupdf.open(pdf)
        pages = [_page_lines(p) for p in doc]
        title = doc.metadata.get("title") or pdf.stem.split("_", 1)[-1].replace("_", " ")
        for c in chunk_policy(pages, title):
            rows.append(Chunk(collection="hr", patient_id=None, doc_id=pdf.stem, title=c["title"],
                              section=c["section"], page=c["page"], text=c["text"]))
    _store(session, rows)
    session.commit()
    return len(rows)


def embed_missing(session: Session) -> int:
    """Add embeddings to chunks created while the embedding model was unavailable."""
    todo = session.scalars(select(Chunk).where(Chunk.embedding.is_(None))).all()
    done = 0
    for i in range(0, len(todo), 32):
        batch = todo[i:i + 32]
        vecs = embed_texts([c.text for c in batch], "document")
        if not vecs:
            break
        for c, v in zip(batch, vecs):
            c.embedding = v.tobytes()
            done += 1
    session.commit()
    vectorstore.sync(session)                              # keep the vector database identical to the SQL table
    return done
