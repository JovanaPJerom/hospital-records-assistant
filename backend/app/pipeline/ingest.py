"""Upload pipeline: file -> OCR -> extraction -> patient matching -> storage (or review queue)."""
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import AuditLog, Document, LabResult, Medication, Patient, ReviewItem, Visit
from app.llm.client import LLMClient
from app.nlp.extractor import extract
from app.nlp.matcher import MatchResult, match_patient
from app.nlp.names import clean_name
from app.nlp.schema import ExtractedDoc
from app.ocr.engine import ocr_file
from app.rag.index import index_document


@dataclass
class IngestResult:
    doc_id: str
    outcome: str                       # attach | new | review | duplicate
    reason: str = ""
    patient_id: str | None = None
    ocr_confidence: float = 0.0
    review_item_id: int | None = None
    extraction_info: dict = field(default_factory=dict)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit(session: Session, actor: str, action: str, target: str | None = None, detail: str | None = None):
    session.add(AuditLog(actor=actor, action=action, target=target, detail=detail))


def _next_patient_id(session: Session) -> str:
    ids = session.scalars(select(Patient.patient_id).where(Patient.patient_id.like("HMS-%"))).all()
    nums = [int(i.split("-")[1]) for i in ids if i.split("-")[1].isdigit()]
    return f"HMS-{(max(nums) + 1 if nums else 1):05d}"


def _create_patient(session: Session, d: ExtractedDoc) -> Patient:
    pi = d.patient
    p = Patient(patient_id=_next_patient_id(session), name=clean_name(pi.name_raw) or pi.name, gender=pi.gender,
                dob=pi.dob, phone=pi.phone, address=pi.address, blood_group=pi.blood_group,
                allergies=pi.allergies, emergency_contact=pi.emergency_contact)
    session.add(p)
    session.flush()
    return p


def _fill_blank_demographics(p: Patient, d: ExtractedDoc):
    """Registration forms may complete a record, but never overwrite what is already there."""
    pi = d.patient
    for attr, val in (("gender", pi.gender), ("dob", pi.dob), ("phone", pi.phone), ("address", pi.address),
                      ("blood_group", pi.blood_group), ("allergies", pi.allergies),
                      ("emergency_contact", pi.emergency_contact)):
        if getattr(p, attr) in (None, "") and val:
            setattr(p, attr, val)


def store_records(session: Session, patient_id: str, doc_id: str, d: ExtractedDoc):
    """Write the structured records of one document under a patient."""
    when = d.doc_date
    if d.doc_type in ("consultation_note", "discharge_summary"):
        session.add(Visit(patient_id=patient_id, visit_date=d.admit_date or when, diagnosis=d.diagnosis,
                          doctor=d.doctor, department=d.department, source_doc_id=doc_id))
    for lab in d.labs:
        session.add(LabResult(patient_id=patient_id, test_name=lab.test, value_text=lab.value, value_num=lab.value_num,
                              unit=lab.unit, ref_range=lab.ref_range, flag=lab.flag, result_date=when,
                              source_doc_id=doc_id))
    for m in d.medications:
        session.add(Medication(patient_id=patient_id, name=m.name, dose=m.dose, frequency=m.frequency,
                               duration=m.duration, prescribed_date=when, source_doc_id=doc_id))
    if d.doc_type == "registration_form":
        p = session.get(Patient, patient_id)
        if p:
            _fill_blank_demographics(p, d)


def ingest_file(path, session: Session, actor: str = "system", doc_id: str | None = None,
                extractor_mode: str | None = None, llm_client: LLMClient | None = None) -> IngestResult:
    path = Path(path)
    file_hash = _sha256(path)
    doc_id = doc_id or path.stem

    dup = session.scalar(select(Document).where(Document.file_hash == file_hash))
    if dup:
        audit(session, actor, "upload_duplicate", dup.doc_id, f"{path.name} is identical to {dup.doc_id}")
        session.commit()
        return IngestResult(doc_id=dup.doc_id, outcome="duplicate", reason="identical_file_hash", patient_id=dup.patient_id)
    if session.get(Document, doc_id):
        doc_id = f"{doc_id}-{file_hash[:8]}"

    stored = settings.upload_dir / f"{doc_id}{path.suffix.lower()}"
    shutil.copyfile(path, stored)

    ocr = ocr_file(stored)
    low_conf = ocr.confidence < settings.ocr_min_confidence
    # never spend LLM time on unreadable text
    extracted, info = extract(ocr.text, mode="rules" if low_conf else extractor_mode, client=llm_client)

    document = Document(doc_id=doc_id, doc_type=extracted.doc_type, doc_date=extracted.doc_date, file_path=str(stored),
                        file_hash=file_hash, ocr_text=ocr.text, ocr_confidence=ocr.confidence,
                        extracted_json=json.loads(extracted.model_dump_json()))
    session.add(document)
    session.flush()

    if low_conf:
        match = MatchResult("review", "low_ocr_confidence", None, [])
        # still show the reviewer likely candidates
        match.candidates = match_patient(extracted, session).candidates
    else:
        match = match_patient(extracted, session)

    result = IngestResult(doc_id=doc_id, outcome=match.outcome, reason=match.reason, ocr_confidence=ocr.confidence,
                          extraction_info=info)
    if match.outcome == "review":
        document.status = "review"
        item = ReviewItem(doc_id=doc_id, reason=match.reason, candidates=[c.as_dict() for c in match.candidates])
        session.add(item)
        session.flush()
        result.review_item_id = item.id
        audit(session, actor, "upload_review", doc_id, match.reason)
    else:
        if match.outcome == "new":
            patient = _create_patient(session, extracted)
            audit(session, actor, "patient_registered", patient.patient_id, f"from {doc_id}")
            pid = patient.patient_id
        else:
            pid = match.patient_id
        document.patient_id = pid
        document.status = "needs_check" if extracted.warnings else "processed"
        store_records(session, pid, doc_id, extracted)
        index_document(session, document)
        result.patient_id = pid
        audit(session, actor, f"upload_{match.outcome}", doc_id, f"patient={pid} reason={match.reason}")
    session.commit()
    return result


def resolve_review(session: Session, item_id: int, actor: str, patient_id: str | None = None,
                   create_new: bool = False) -> IngestResult:
    """A human decides: attach to a chosen patient, or register a new one."""
    item = session.get(ReviewItem, item_id)
    if not item or item.resolved:
        raise ValueError("review item not found or already resolved")
    doc = session.get(Document, item.doc_id)
    d = ExtractedDoc.model_validate(doc.extracted_json)
    if create_new:
        if not d.patient.name_raw:
            raise ValueError("cannot register a new patient: no name was extracted from this document")
        pid = _create_patient(session, d).patient_id
        audit(session, actor, "patient_registered", pid, f"from review of {doc.doc_id}")
    else:
        if not patient_id or not session.get(Patient, patient_id):
            raise ValueError("unknown patient_id")
        pid = patient_id
    doc.patient_id, doc.status = pid, "processed"
    item.resolved, item.resolved_patient_id = True, pid
    store_records(session, pid, doc.doc_id, d)
    index_document(session, doc)
    audit(session, actor, "review_resolved", doc.doc_id, f"patient={pid} reason_was={item.reason}")
    session.commit()
    return IngestResult(doc_id=doc.doc_id, outcome="attach", reason="human_resolved", patient_id=pid,
                        ocr_confidence=doc.ocr_confidence)


def pending_reviews(session: Session):
    return session.scalars(select(ReviewItem).where(ReviewItem.resolved.is_(False)).order_by(ReviewItem.id)).all()


def count_documents(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Document)) or 0
