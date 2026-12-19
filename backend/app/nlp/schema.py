"""Structured output of the extraction step (validated with Pydantic)."""
import datetime as dt
import re

from pydantic import BaseModel, Field, field_validator

DOC_TYPES = ["registration_form", "consultation_note", "prescription", "lab_report", "discharge_summary"]
_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%d.%m.%Y", "%d-%m-%Y", "%d/%b/%Y", "%d %b %Y", "%d %B %Y"]


def parse_any_date(v):
    """Day-first date parser. Returns None instead of raising, so one bad field never kills a document."""
    if v is None or isinstance(v, dt.date):
        return v
    s = str(v).strip()
    for f in _FORMATS:
        try:
            return dt.datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def _digits(v, n=10):
    if v is None:
        return None
    d = re.sub(r"\D", "", str(v))
    return d[-n:] if len(d) >= n else None


class LabItem(BaseModel):
    test: str
    value: str
    value_num: float | None = None
    unit: str = ""
    ref_range: str = ""
    flag: str = ""
    note: str = ""          # e.g. "decimal point repaired from OCR" - shown to reviewers


class MedItem(BaseModel):
    name: str
    dose: str = ""
    frequency: str = ""
    duration: str = ""


class PatientInfo(BaseModel):
    name_raw: str | None = None      # exactly as printed (may be "R. Kumar", "KUMAR, RAMESH", "Mr. ...")
    name: str | None = None          # cleaned: no title, "First Last"
    uhid: str | None = None
    age: int | None = None
    gender: str | None = None
    dob: dt.date | None = None
    phone: str | None = None
    address: str | None = None
    blood_group: str | None = None
    allergies: str | None = None
    emergency_contact: str | None = None

    @field_validator("dob", mode="before")
    @classmethod
    def _dob(cls, v):
        return parse_any_date(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        return _digits(v)

    @field_validator("gender", mode="before")
    @classmethod
    def _gender(cls, v):
        if not v:
            return None
        s = str(v).strip().lower()
        return "Male" if s.startswith("m") else "Female" if s.startswith("f") else None

    @field_validator("age", mode="before")
    @classmethod
    def _age(cls, v):
        try:
            a = int(v)
            return a if 0 <= a <= 120 else None
        except (TypeError, ValueError):
            return None


class ExtractedDoc(BaseModel):
    doc_type: str | None = None
    patient: PatientInfo = Field(default_factory=PatientInfo)
    doc_date: dt.date | None = None
    diagnosis: str | None = None
    icd10: str | None = None
    doctor: str | None = None
    department: str | None = None
    admit_date: dt.date | None = None
    discharge_date: dt.date | None = None
    labs: list[LabItem] = Field(default_factory=list)
    medications: list[MedItem] = Field(default_factory=list)
    sources: dict[str, str] = Field(default_factory=dict)   # field -> "rules" | "llm"
    warnings: list[str] = Field(default_factory=list)       # things a human should double-check

    @field_validator("doc_date", "admit_date", "discharge_date", mode="before")
    @classmethod
    def _dates(cls, v):
        return parse_any_date(v)

    @field_validator("doc_type", mode="before")
    @classmethod
    def _dt(cls, v):
        return v if v in DOC_TYPES else None
