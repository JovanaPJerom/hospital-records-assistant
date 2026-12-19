"""Patient matching: decides ATTACH / NEW / REVIEW. Patient safety rule: never guess between two people.

Outcomes
  attach  - confident match to exactly one existing patient
  new     - registration form for someone not in the system
  review  - anything uncertain; a human decides
"""
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Patient
from app.nlp.names import name_score
from app.nlp.schema import ExtractedDoc


@dataclass
class Candidate:
    patient_id: str
    name: str
    name_score: float
    dob: str            # match | mismatch | unknown
    phone: str          # match | mismatch | unknown
    score: float = 0.0

    def as_dict(self):
        return {"patient_id": self.patient_id, "name": self.name, "score": round(self.score, 1),
                "name_score": round(self.name_score, 1), "dob": self.dob, "phone": self.phone}


@dataclass
class MatchResult:
    outcome: str                      # attach | new | review
    reason: str                       # short machine-readable reason
    patient_id: str | None = None
    candidates: list[Candidate] = field(default_factory=list)


def _cmp(a, b):
    if a is None or b is None:
        return "unknown"
    return "match" if a == b else "mismatch"


def _candidates(doc: ExtractedDoc, patients) -> list[Candidate]:
    pi, out = doc.patient, []
    for p in patients:
        ns = name_score(pi.name_raw, p.name)
        if ns < settings.name_weak:
            continue
        dob, ph = _cmp(pi.dob, p.dob), _cmp(pi.phone, p.phone)
        score = ns + (25 if dob == "match" else 0) + (15 if ph == "match" else 0) \
            - (40 if dob == "mismatch" else 0) - (20 if ph == "mismatch" else 0)
        out.append(Candidate(p.patient_id, p.name, ns, dob, ph, score))
    return sorted(out, key=lambda c: -c.score)


def match_patient(doc: ExtractedDoc, session: Session) -> MatchResult:
    pi = doc.patient
    patients = session.scalars(select(Patient)).all()

    # 1. UHID printed on the document is the strongest signal, but the name must still agree.
    if pi.uhid:
        p = session.get(Patient, pi.uhid)
        if p:
            ns = name_score(pi.name_raw, p.name) if pi.name_raw else 100.0
            if ns >= 60 and not (pi.dob and p.dob and pi.dob != p.dob):
                return MatchResult("attach", "uhid", p.patient_id)
            return MatchResult("review", "uhid_conflicts_with_name_or_dob", None,
                               [Candidate(p.patient_id, p.name, ns, _cmp(pi.dob, p.dob), _cmp(pi.phone, p.phone), ns)])

    if not pi.name_raw:
        return MatchResult("review", "no_patient_name_found")

    cands = _candidates(doc, patients)
    strong = [c for c in cands if c.name_score >= settings.name_strong and c.dob != "mismatch" and c.phone != "mismatch"]
    confirmed = [c for c in strong if c.dob == "match" or c.phone == "match"]

    # 2. Name + at least one identifier agree, and no other candidate does -> attach
    if len(confirmed) == 1:
        return MatchResult("attach", "name_plus_identifier", confirmed[0].patient_id, cands)
    if len(confirmed) > 1:
        return MatchResult("review", "multiple_patients_match_identifiers", None, cands)

    # 3. No identifier confirmed. Strong name, but is it the only plausible person?
    if strong:
        if len(strong) == 1 and len(cands) == 1:
            return MatchResult("attach", "unique_name_only", strong[0].patient_id, cands)
        return MatchResult("review", "ambiguous_same_name", None, cands)

    # 4. Something resembles the name but identifiers contradict it (same name, different person - or an OCR slip)
    if cands:
        if doc.doc_type == "registration_form" and all(c.dob == "mismatch" for c in cands) and pi.dob:
            # registration form with its own DOB that differs from every namesake -> a different person
            return MatchResult("new", "same_name_different_dob", None, cands)
        return MatchResult("review", "identifier_conflict_or_weak_name", None, cands)

    # 5. Nobody like this in the system. Only a registration form (full demographics) may create a patient.
    if doc.doc_type == "registration_form" and pi.name and (pi.dob or pi.phone):
        return MatchResult("new", "not_registered", None, [])
    return MatchResult("review", "unknown_patient_needs_registration", None, [])
