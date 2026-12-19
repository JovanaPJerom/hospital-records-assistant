"""The whole hospital app: one FastAPI server = REST API + the web page.   Run: uvicorn app.main:app"""
import datetime as dt
import re
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.engine import answer
from app.config import settings
from app.db.models import (AuditLog, Chunk, Document, Employee, LabResult, Medication, Patient, ReviewItem,
                           User, Visit, init_db)
from app.llm.client import LLMClient
from app.pipeline.ingest import audit, ingest_file, resolve_review
from app.rag import vectorstore
from app.security.auth import can, create_token, current_user, get_db, require, verify_password

STATIC = Path(__file__).parent / "static"
llm = LLMClient()
ALLOWED = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}


@asynccontextmanager
async def lifespan(app):
    init_db()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    yield


app = FastAPI(title="Hospital Records Assistant", lifespan=lifespan)


# ---------- helpers ----------
def _tmp_dir() -> Path:
    d = settings.db_path.parent / "incoming"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _iso(d):
    return d.isoformat() if d else None


def _patient_row(p: Patient, basic=False):
    row = {"id": p.patient_id, "name": p.name, "gender": p.gender, "dob": _iso(p.dob), "phone": p.phone}
    if not basic:
        row.update(address=p.address, blood_group=p.blood_group, allergies=p.allergies,
                   emergency_contact=p.emergency_contact)
    return row


def _doc_row(d: Document):
    warnings = (d.extracted_json or {}).get("warnings", [])
    return {"doc_id": d.doc_id, "patient_id": d.patient_id, "type": d.doc_type, "date": _iso(d.doc_date),
            "status": d.status, "confidence": round(d.ocr_confidence or 0, 1), "warnings": warnings,
            "uploaded": d.created_at.isoformat(timespec="seconds")}


# ---------- auth ----------
class LoginIn(BaseModel):
    username: str
    password: str


def _me(u: User):
    from app.security.auth import PERMISSIONS
    return {"username": u.username, "name": u.display_name, "role": u.role, "employee_id": u.employee_id,
            "permissions": sorted(PERMISSIONS.get(u.role, set()))}


@app.post("/api/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    u = db.get(User, body.username.strip())
    if not u or not u.active or not verify_password(body.password, u.password_hash):
        audit(db, body.username[:60], "login_failed")
        db.commit()
        raise HTTPException(401, "Wrong username or password")
    audit(db, u.username, "login")
    db.commit()
    return {"token": create_token(u), "user": _me(u)}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return _me(user)


# ---------- chat ----------
class ChatIn(BaseModel):
    message: str
    patient_id: str | None = None


@app.post("/api/chat")
def chat(body: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = answer(db, user, body.message, patient_id=body.patient_id, llm=llm)
    for c in r.get("citations", []):           # only real scanned documents can be opened
        c["viewable"] = bool(db.get(Document, c["doc_id"])) and can(user, "documents_read")
    return r


# ---------- upload & review ----------
@app.post("/api/upload")
def upload(files: list[UploadFile] = File(...), user: User = Depends(require("upload")), db: Session = Depends(get_db)):
    results = []
    for f in files:
        ext = Path(f.filename or "").suffix.lower()
        if ext not in ALLOWED:
            results.append({"file": f.filename, "outcome": "rejected", "reason": f"unsupported file type {ext or '(none)'}"})
            continue
        doc_id = f"UP-{dt.datetime.now():%Y%m%d%H%M%S}-{uuid.uuid4().hex[:4]}"
        dest = _tmp_dir() / f"{doc_id}{ext}"
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        try:
            r = ingest_file(dest, db, actor=user.username, doc_id=doc_id)
        except Exception as e:  # never lose the whole batch for one bad file
            db.rollback()
            dest.unlink(missing_ok=True)
            audit(db, user.username, "upload_failed", None, f"{f.filename}: {e}"[:200])
            db.commit()
            results.append({"file": f.filename, "outcome": "error", "reason": str(e)[:200]})
            continue
        dest.unlink(missing_ok=True)               # ingest keeps its own copy in the upload folder
        doc = db.get(Document, r.doc_id)
        patient = db.get(Patient, r.patient_id) if r.patient_id else None
        results.append({"file": f.filename, "outcome": r.outcome, "reason": r.reason, "doc_id": r.doc_id,
                        "patient": {"id": patient.patient_id, "name": patient.name} if patient else None,
                        "confidence": round(r.ocr_confidence, 1),
                        "status": doc.status if doc else None,
                        "warnings": ((doc.extracted_json or {}).get("warnings", []) if doc else []),
                        "review_item_id": r.review_item_id})
    return {"results": results}


@app.get("/api/review")
def review_queue(user: User = Depends(require("review")), db: Session = Depends(get_db)):
    items = db.scalars(select(ReviewItem).where(ReviewItem.resolved.is_(False)).order_by(ReviewItem.id)).all()
    out = []
    for it in items:
        d = db.get(Document, it.doc_id)
        ex = (d.extracted_json or {}) if d else {}
        out.append({"id": it.id, "doc_id": it.doc_id, "reason": it.reason, "candidates": it.candidates,
                    "confidence": round(d.ocr_confidence or 0, 1) if d else None,
                    "extracted_name": (ex.get("patient") or {}).get("name_raw"),
                    "doc_type": d.doc_type if d else None, "warnings": ex.get("warnings", []),
                    "created": it.created_at.isoformat(timespec="seconds")})
    return out


class ResolveIn(BaseModel):
    patient_id: str | None = None
    create_new: bool = False


@app.post("/api/review/{item_id}/resolve")
def resolve(item_id: int, body: ResolveIn, user: User = Depends(require("review")), db: Session = Depends(get_db)):
    try:
        r = resolve_review(db, item_id, user.username, patient_id=body.patient_id, create_new=body.create_new)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"doc_id": r.doc_id, "patient_id": r.patient_id}


@app.get("/api/documents")
def documents(status: str | None = None, user: User = Depends(require("documents_read")), db: Session = Depends(get_db)):
    q = select(Document).order_by(Document.created_at.desc()).limit(300)
    if status:
        q = q.where(Document.status == status)
    return [_doc_row(d) for d in db.scalars(q).all()]


@app.get("/api/documents/{doc_id}/file")
def document_file(doc_id: str, user: User = Depends(require("documents_read")), db: Session = Depends(get_db)):
    d = db.get(Document, doc_id)
    if not d or not Path(d.file_path).exists():
        raise HTTPException(404, "Document file not found")
    if d.patient_id and not can(user, "patients_read"):
        raise HTTPException(403, "Your role cannot open patient documents")
    audit(db, user.username, "document_view", doc_id)
    db.commit()
    return FileResponse(d.file_path)


# ---------- patients ----------
@app.get("/api/patients")
def patients(q: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    full = can(user, "patients_read")
    if not full and not can(user, "patients_basic"):
        raise HTTPException(403, f"Your role ({user.role}) is not allowed to view patients")
    stmt = select(Patient).order_by(Patient.name).limit(200)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Patient.name.ilike(like) | (Patient.patient_id.ilike(like)) | (Patient.phone.like(like)))
    return [_patient_row(p, basic=not full) for p in db.scalars(stmt).all()]


@app.get("/api/patients/{pid}")
def patient_detail(pid: str, user: User = Depends(require("patients_read")), db: Session = Depends(get_db)):
    p = db.get(Patient, pid)
    if not p:
        raise HTTPException(404, "Patient not found")
    audit(db, user.username, "patient_view", pid)
    db.commit()
    s = lambda m, *o: db.scalars(select(m).where(m.patient_id == pid).order_by(*o)).all()
    return {
        "patient": _patient_row(p),
        "visits": [{"date": _iso(v.visit_date), "diagnosis": v.diagnosis, "doctor": v.doctor,
                    "department": v.department, "doc_id": v.source_doc_id} for v in s(Visit, Visit.visit_date.desc())],
        "labs": [{"test": r.test_name, "value": r.value_text, "unit": r.unit, "range": r.ref_range, "flag": r.flag,
                  "date": _iso(r.result_date), "doc_id": r.source_doc_id} for r in s(LabResult, LabResult.result_date.desc(), LabResult.test_name)],
        "medications": [{"name": m.name, "dose": m.dose, "frequency": m.frequency, "duration": m.duration,
                         "date": _iso(m.prescribed_date), "doc_id": m.source_doc_id} for m in s(Medication, Medication.prescribed_date.desc())],
        "documents": [_doc_row(d) for d in db.scalars(select(Document).where(Document.patient_id == pid).order_by(Document.doc_date.desc())).all()],
    }


# ---------- HR, audit, stats, health ----------
@app.get("/api/hr/me")
def hr_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    e = db.get(Employee, user.employee_id) if user.employee_id else None
    if not e:
        return {"employee": None}
    return {"employee": {"id": e.employee_id, "name": e.name, "role": e.role, "department": e.department,
                         "joining_date": _iso(e.joining_date),
                         "balances": {"casual": e.casual_balance, "sick": e.sick_balance, "earned": e.earned_balance}}}


@app.get("/api/audit")
def audit_log(limit: int = 200, user: User = Depends(require("audit")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))).all()
    return [{"ts": r.ts.isoformat(timespec="seconds"), "actor": r.actor, "action": r.action, "target": r.target,
             "detail": r.detail} for r in rows]


@app.get("/api/stats")
def stats(user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = lambda stmt: db.scalar(stmt) or 0
    out = {"hr_chunks": c(select(func.count()).select_from(Chunk).where(Chunk.collection == "hr"))}
    if can(user, "patients_read") or can(user, "patients_basic"):
        out["patients"] = c(select(func.count()).select_from(Patient))
    if can(user, "documents_read"):
        out["documents"] = c(select(func.count()).select_from(Document))
        out["needs_check"] = c(select(func.count()).select_from(Document).where(Document.status == "needs_check"))
        out["pending_review"] = c(select(func.count()).select_from(ReviewItem).where(ReviewItem.resolved.is_(False)))
    return out


@app.get("/api/health")
def health():
    from app.ocr.engine import _tesseract_ok  # noqa
    ok = llm.available(ttl=5)
    emb = False
    if ok:
        try:
            llm.embed(["ping"]); emb = True
        except Exception:
            pass
    return {"ollama": ok, "model": settings.llm_model, "embeddings": emb, "embed_model": settings.embed_model,
            "tesseract": _tesseract_ok(), "vector_db": vectorstore.available(), "vectors": vectorstore.count()}


DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"     # built React app (npm run build)
if (DIST / "index.html").exists():
    app.mount("/", StaticFiles(directory=DIST, html=True), name="ui")             # API routes above take priority
else:                                                                               # fallback: the plain-JS page
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
