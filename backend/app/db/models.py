"""SQLite tables (SQLAlchemy 2.x)."""
import datetime as dt
import json

from sqlalchemy import JSON, Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


class Patient(Base):
    __tablename__ = "patients"
    patient_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    gender: Mapped[str | None] = mapped_column(String(10))
    dob: Mapped[dt.date | None] = mapped_column(Date)
    phone: Mapped[str | None] = mapped_column(String(15), index=True)
    address: Mapped[str | None] = mapped_column(Text)
    blood_group: Mapped[str | None] = mapped_column(String(5))
    allergies: Mapped[str | None] = mapped_column(String(120))
    emergency_contact: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    documents: Mapped[list["Document"]] = relationship(back_populates="patient")


class Document(Base):
    __tablename__ = "documents"
    doc_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    patient_id: Mapped[str | None] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    doc_type: Mapped[str | None] = mapped_column(String(30))
    doc_date: Mapped[dt.date | None] = mapped_column(Date)
    file_path: Mapped[str] = mapped_column(String(300))
    file_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    ocr_text: Mapped[str] = mapped_column(Text, default="")
    ocr_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    extracted_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="processed")  # processed | review | duplicate
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    patient: Mapped["Patient | None"] = relationship(back_populates="documents")


class Visit(Base):
    __tablename__ = "visits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    visit_date: Mapped[dt.date | None] = mapped_column(Date)
    diagnosis: Mapped[str | None] = mapped_column(String(200))
    doctor: Mapped[str | None] = mapped_column(String(120))
    department: Mapped[str | None] = mapped_column(String(80))
    source_doc_id: Mapped[str | None] = mapped_column(String(40))


class LabResult(Base):
    __tablename__ = "lab_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    test_name: Mapped[str] = mapped_column(String(80), index=True)
    value_text: Mapped[str] = mapped_column(String(80))
    value_num: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(30))
    ref_range: Mapped[str | None] = mapped_column(String(40))
    flag: Mapped[str | None] = mapped_column(String(12))
    result_date: Mapped[dt.date | None] = mapped_column(Date)
    source_doc_id: Mapped[str | None] = mapped_column(String(40))


class Medication(Base):
    __tablename__ = "medications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    dose: Mapped[str | None] = mapped_column(String(60))
    frequency: Mapped[str | None] = mapped_column(String(120))
    duration: Mapped[str | None] = mapped_column(String(40))
    prescribed_date: Mapped[dt.date | None] = mapped_column(Date)
    source_doc_id: Mapped[str | None] = mapped_column(String(40))


class ReviewItem(Base):
    __tablename__ = "review_queue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(String(40), index=True)
    reason: Mapped[str] = mapped_column(String(40))
    candidates: Mapped[list] = mapped_column(JSON, default=list)  # [{patient_id, score, name}]
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    resolved_patient_id: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)


class Employee(Base):
    __tablename__ = "employees"
    employee_id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(30))
    department: Mapped[str | None] = mapped_column(String(60))
    joining_date: Mapped[dt.date] = mapped_column(Date)
    casual_balance: Mapped[int] = mapped_column(Integer, default=0)
    sick_balance: Mapped[int] = mapped_column(Integer, default=0)
    earned_balance: Mapped[int] = mapped_column(Integer, default=0)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime, default=dt.datetime.utcnow)
    actor: Mapped[str] = mapped_column(String(80))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str | None] = mapped_column(String(80))
    detail: Mapped[str | None] = mapped_column(Text)


class User(Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(80), primary_key=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20))            # clinical | receptionist | hr | admin
    display_name: Mapped[str] = mapped_column(String(120))
    employee_id: Mapped[str | None] = mapped_column(String(10))
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Chunk(Base):
    """Search index. collection='patient' chunks always carry patient_id; collection='hr' chunks never do."""
    __tablename__ = "chunks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    collection: Mapped[str] = mapped_column(String(10), index=True)
    patient_id: Mapped[str | None] = mapped_column(String(20), index=True)
    doc_id: Mapped[str] = mapped_column(String(60), index=True)
    title: Mapped[str] = mapped_column(String(160))          # shown in citations
    section: Mapped[str | None] = mapped_column(String(160))
    page: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)


engine = create_engine(f"sqlite:///{settings.db_path}", future=True)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db(reset: bool = False):
    if reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)


def parse_date(s):
    if not s:
        return None
    if isinstance(s, dt.date):
        return s
    return dt.date.fromisoformat(s)
