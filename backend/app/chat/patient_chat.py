"""Patient questions. Identity is resolved FIRST; only then is anything read.

Facts (lab values, medications, visits, demographics) are answered from the structured tables, so they can never be
hallucinated. Narrative questions use RAG over that one patient's chunks, optionally phrased by the local LLM.
"""
import datetime as dt
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.chat.dates import find_dates
from app.db.models import Document, LabResult, Medication, Patient, Visit
from app.llm.client import LLMClient, LLMUnavailable
from app.llm.prompts import PATIENT_SYSTEM
from app.nlp.names import name_score
from app.rag.search import retrieve

STARTERS = {"what", "who", "when", "how", "does", "do", "is", "are", "show", "tell", "give", "can", "which", "please",
            "list", "where", "has", "have", "did", "was", "were", "will", "find", "get", "display", "and", "the", "for"}
LAB_ALIASES = {
    "HbA1c": r"hba1c|hb a1c|glycated|glycosylated",
    "Fasting Blood Glucose": r"fasting (blood )?(glucose|sugar)|blood (sugar|glucose)|\bglucose\b|\bfbs\b",
    "Total Cholesterol": r"total cholesterol|\bcholesterol\b",
    "LDL Cholesterol": r"\bldl\b",
    "HDL Cholesterol": r"\bhdl\b",
    "Triglycerides": r"triglyceride|\btg\b",
    "Hemoglobin": r"h(a)?emoglobin|\bhb\b",
    "Ferritin": r"ferritin",
    "TSH": r"\btsh\b|thyroid stimulating",
    "Free T4": r"free t4|\bft4\b|\bt4\b",
    "Serum Creatinine": r"creatinine",
    "eGFR": r"egfr|gfr",
    "Blood Urea": r"blood urea|\burea\b",
    "Serum Potassium": r"potassium",
    "Platelet Count": r"platelet",
    "Hematocrit": r"h(a)?ematocrit|\bhct\b|\bpcv\b",
    "WBC Count": r"\bwbc\b|white (blood )?cell",
    "CRP": r"\bcrp\b|c-reactive",
    "ESR": r"\besr\b",
    "Urine Pus Cells": r"pus cell",
    "Absolute Eosinophil Count": r"eosinophil",
    "Serum Calcium": r"calcium",
    "Vitamin D (25-OH)": r"vitamin d|25-oh",
    "Total Testosterone (Female)": r"testosterone",
    "NS1 Antigen": r"\bns1\b",
    "Widal Test": r"widal",
    "Urine Culture": r"urine culture",
    "H. pylori Stool Antigen": r"pylori",
}


def fmt(d) -> str:
    return d.strftime("%d %b %Y") if d else "undated"


def age_of(dob: dt.date | None, on: dt.date | None = None) -> int | None:
    if not dob:
        return None
    on = on or dt.date.today()
    return on.year - dob.year - ((on.month, on.day) < (dob.month, dob.day))


# ------------------------------------------------------------------ identity
def candidate_windows(message: str) -> list[str]:
    """Possible person names in the message: runs of 2-3 capitalised words, minus leading question words."""
    out = []
    tok = r"[A-Z][A-Za-z'\u2019\-]*[a-z](?!\w)"
    for m in re.finditer(rf"\b{tok}(?:\s+{tok}){{1,3}}", message):
        words = [re.sub(r"['\u2019]s$", "", w) for w in m.group(0).split()]     # "Dave's" -> "Dave"
        while words and words[0].lower() in STARTERS:
            words = words[1:]
        for n in (3, 2):
            for i in range(0, len(words) - n + 1):
                out.append(" ".join(words[i:i + n]))
    return out


def find_patients(session: Session, message: str) -> tuple[list[Patient], str | None]:
    """Returns (matching patients, unresolved_name). One match = resolved; several = same-name ambiguity."""
    m = re.search(r"\bHMS-\d{5}\b", message, re.I)
    if m:
        p = session.get(Patient, m.group(0).upper())
        return ([p] if p else []), (None if p else m.group(0).upper())
    cands = candidate_windows(message)
    if not cands:
        return [], None
    patients = session.scalars(select(Patient)).all()
    best, best_score = [], 0.0
    for w in sorted(set(cands), key=len, reverse=True):
        sc = [(name_score(w, p.name), p) for p in patients]
        top = max((s for s, _ in sc), default=0)
        if top >= 90 and top >= best_score:
            best_score = top
            best = [p for s, p in sc if s >= top - 0.01]
            break
    if best:
        # an exact full-name hit may still be shared by two patients (same-name pair)
        return best, None
    return [], cands[0] if cands else None


def disambiguate(patients: list[Patient], message: str, context_id: str | None) -> Patient | None:
    if len(patients) == 1:
        return patients[0]
    for d in find_dates(message):
        hit = [p for p in patients if p.dob == d]
        if len(hit) == 1:
            return hit[0]
    ctx = [p for p in patients if p.patient_id == context_id]
    return ctx[0] if len(ctx) == 1 else None


# ----------------------------------------------------------------- helpers
def _cite(session: Session, doc_ids) -> list[dict]:
    out, seen = [], set()
    for i in doc_ids:
        if not i or i in seen:
            continue
        seen.add(i)
        d = session.get(Document, i)
        if d:
            out.append({"doc_id": d.doc_id, "label": f"{(d.doc_type or 'document').replace('_', ' ').title()} {fmt(d.doc_date)}",
                        "page": 1, "needs_check": d.status == "needs_check"})
    return out


def _check_note(session: Session, doc_ids) -> str:
    flagged = [i for i in doc_ids if i and (d := session.get(Document, i)) and d.status == "needs_check"]
    return "\nNote: a source document was flagged for human verification (possible OCR error), so please confirm against the original scan." if flagged else ""


def detect_tests(message: str) -> list[str]:
    low = message.lower()
    found = [t for t, rx in LAB_ALIASES.items() if re.search(rx, low)]
    if "Total Cholesterol" in found and any(t in found for t in ("LDL Cholesterol", "HDL Cholesterol")):
        found.remove("Total Cholesterol") if not re.search(r"total cholesterol", low) else None
    return found


# ------------------------------------------------------------------ intents
def lab_answer(session: Session, p: Patient, tests: list[str], message: str) -> dict:
    trend = bool(re.search(r"chang|trend|over (time|their|the)|history|progress|all (the )?(results|values)|each visit|compare", message, re.I))
    lines, docs, missing = [], [], []
    for t in tests:
        rows = session.scalars(select(LabResult).where(LabResult.patient_id == p.patient_id, LabResult.test_name == t)
                               .order_by(LabResult.result_date, LabResult.id)).all()
        if not rows:
            missing.append(t)
            continue
        flag = lambda r: {"H": " (high)", "L": " (low)", "ABNORMAL": " (abnormal)"}.get(r.flag or "", "")
        if trend:
            lines.append(f"{t} over time:")
            lines += [f"- {fmt(r.result_date)}: {r.value_text} {r.unit or ''}{flag(r)}" for r in rows]
        else:
            r = rows[-1]
            lines.append(f"{t}: {r.value_text} {r.unit or ''} on {fmt(r.result_date)}{flag(r)}"
                         f"{' (reference ' + r.ref_range + ')' if r.ref_range else ''}")
        docs += [r.source_doc_id for r in rows[-1:] if not trend] + ([r.source_doc_id for r in rows] if trend else [])
    if missing and not lines:
        return {"answer": f"No {', '.join(missing)} result was found in {p.name}'s records.", "status": "not_found",
                "citations": []}
    if missing:
        lines.append(f"(No result found for: {', '.join(missing)}.)")
    return {"answer": "\n".join(lines) + _check_note(session, docs), "status": "ok", "citations": _cite(session, docs)}


def meds_answer(session: Session, p: Patient, message: str) -> dict:
    rows = session.scalars(select(Medication).where(Medication.patient_id == p.patient_id)
                           .order_by(Medication.prescribed_date, Medication.id)).all()
    if not rows:
        return {"answer": f"No medications were found in {p.name}'s records.", "status": "not_found", "citations": []}
    allh = bool(re.search(r"\b(all|history|ever|previous|past|earlier)\b", message, re.I))
    dates = sorted({r.prescribed_date for r in rows if r.prescribed_date}, key=lambda d: d)
    chosen = dates if allh else dates[-1:]
    lines, docs = [], []
    for d in chosen:
        seen = set()
        lines.append(f"Medications prescribed on {fmt(d)}:")
        for r in rows:
            if r.prescribed_date == d and (r.name, r.dose) not in seen:
                seen.add((r.name, r.dose))
                lines.append(f"- {r.name} {r.dose or ''} - {r.frequency or ''} for {r.duration or ''}".replace("  ", " "))
                docs.append(r.source_doc_id)
    return {"answer": "\n".join(lines) + _check_note(session, docs), "status": "ok", "citations": _cite(session, docs)}


def visits_answer(session: Session, p: Patient, kind: str) -> dict:
    vs = session.scalars(select(Visit).where(Visit.patient_id == p.patient_id).order_by(Visit.visit_date, Visit.id)).all()
    if not vs:
        return {"answer": f"No visits were found in {p.name}'s records.", "status": "not_found", "citations": []}
    if kind == "count":
        lines = [f"{p.name} has {len(vs)} visit(s) on record:"] + [f"- {fmt(v.visit_date)}: {v.diagnosis or 'diagnosis not recorded'} ({v.doctor or 'doctor not recorded'})" for v in vs]
    elif kind == "last":
        v = vs[-1]
        lines = [f"Last visit: {fmt(v.visit_date)}, {v.doctor or 'doctor not recorded'}"
                 f"{' (' + v.department + ')' if v.department else ''}. Diagnosis: {v.diagnosis or 'not recorded'}."]
    else:  # diagnoses
        seen, lines = {}, []
        for v in vs:
            if v.diagnosis:
                seen.setdefault(v.diagnosis, []).append(v.visit_date)
        lines = [f"Diagnoses recorded for {p.name}:"] + [f"- {dx} (seen {', '.join(fmt(d) for d in ds)})" for dx, ds in seen.items()]
    return {"answer": "\n".join(lines), "status": "ok", "citations": _cite(session, [v.source_doc_id for v in vs])}


def demographics_answer(session: Session, p: Patient, message: str) -> dict:
    low, parts = message.lower(), []
    born = r"born|" if not find_dates(message) else ""        # 'born 12 Oct 1983' is a disambiguator, not a question
    if re.search(rf"\bdob\b|date of birth|{born}birth ?day|\bage\b|how old", low):
        parts.append(f"Date of birth: {fmt(p.dob)} (age {age_of(p.dob)})" if p.dob else "Date of birth: not recorded")
    if re.search(r"phone|mobile|contact number|\bcall\b", low):
        parts.append(f"Phone: {p.phone or 'not recorded'}")
    if re.search(r"allerg", low):
        parts.append(f"Known allergies: {p.allergies or 'not recorded'}")
    if re.search(r"blood group|blood type", low):
        parts.append(f"Blood group: {p.blood_group or 'not recorded'}")
    if re.search(r"address|lives|live in|resid", low):
        parts.append(f"Address: {p.address or 'not recorded'}")
    if re.search(r"emergency|next of kin|relative", low):
        parts.append(f"Emergency contact: {p.emergency_contact or 'not recorded'}")
    if re.search(r"gender|\bsex\b", low):
        parts.append(f"Gender: {p.gender or 'not recorded'}")
    return {"answer": "\n".join(parts) if parts else "", "status": "ok" if parts else "none", "citations": []}


def summary_answer(session: Session, p: Patient) -> dict:
    lines = [f"{p.name} ({p.patient_id}) - {p.gender or '?'}, born {fmt(p.dob)}"
             f"{f' (age {age_of(p.dob)})' if p.dob else ''}. Phone {p.phone or 'n/a'}. Blood group {p.blood_group or 'n/a'}. "
             f"Allergies: {p.allergies or 'n/a'}."]
    docs = []
    vs = session.scalars(select(Visit).where(Visit.patient_id == p.patient_id).order_by(Visit.visit_date)).all()
    if vs:
        lines.append("Visits:")
        lines += [f"- {fmt(v.visit_date)}: {v.diagnosis or '-'} ({v.doctor or '-'})" for v in vs]
        docs += [v.source_doc_id for v in vs]
    labs = session.scalars(select(LabResult).where(LabResult.patient_id == p.patient_id)
                           .order_by(LabResult.result_date, LabResult.id)).all()
    latest = {}
    for r in labs:
        latest[r.test_name] = r
    if latest:
        lines.append("Latest lab results:")
        lines += [f"- {t}: {r.value_text} {r.unit or ''} ({fmt(r.result_date)})" for t, r in latest.items()]
        docs += [r.source_doc_id for r in latest.values()]
    m = meds_answer(session, p, "")
    if m["status"] == "ok":
        lines.append(m["answer"].split("\nNote:")[0])
        docs += [c["doc_id"] for c in m["citations"]]
    n = session.scalar(select(func.count()).select_from(Document).where(Document.patient_id == p.patient_id))
    lines.append(f"{n} document(s) on file.")
    return {"answer": "\n".join(lines) + _check_note(session, docs), "status": "ok", "citations": _cite(session, docs)}


def rag_answer(session: Session, p: Patient, message: str, llm: LLMClient) -> dict:
    hits = retrieve(session, "patient", message, patient_id=p.patient_id, k=4)
    if not hits or max(h.overlap for h in hits) < 0.3:
        return {"answer": f"I could not find that in {p.name}'s records.", "status": "not_found", "citations": []}
    cites = _cite(session, [h.chunk.doc_id for h in hits[:3]])
    if llm.available():
        ctx = "\n\n".join(f"[{h.chunk.title}]\n{h.chunk.text}" for h in hits)
        try:
            out = llm.chat(PATIENT_SYSTEM, f"RECORD EXCERPTS for {p.name}:\n{ctx}\n\nQUESTION: {message}").strip()
            if "NOT_FOUND" in out:
                return {"answer": f"I could not find that in {p.name}'s records.", "status": "not_found", "citations": []}
            return {"answer": out, "status": "ok", "citations": cites, "used_llm": True}
        except LLMUnavailable:
            pass
    top = hits[0].chunk
    return {"answer": f"Most relevant record excerpt ({top.title}):\n{top.text[:700]}\n\n(The local language model is not "
                      f"running, so this is the raw excerpt, not a written answer.)",
            "status": "ok", "citations": cites, "used_llm": False}


def _combine(first: dict, second: dict) -> dict:
    cites = first["citations"] + [c for c in second["citations"] if c not in first["citations"]]
    return {"answer": first["answer"] + "\n\n" + second["answer"], "status": "ok", "citations": cites}


def patient_answer(session: Session, p: Patient, message: str, llm: LLMClient) -> dict:
    low = message.lower()
    other = None
    tests = detect_tests(message)
    if tests:
        other = lab_answer(session, p, tests, message)
    elif re.search(r"medic|prescri|\bdrugs?\b|tablet|dose|taking", low):
        other = meds_answer(session, p, message)
    elif re.search(r"how many (visits|times)|number of visits|visit count", low):
        other = visits_answer(session, p, "count")
    elif re.search(r"last visit|latest visit|most recent visit|last seen|which doctor|what doctor|when .*(visit|seen|come)", low):
        other = visits_answer(session, p, "last")
    elif re.search(r"diagnos|condition|suffer|illness|disease|problem", low):
        other = visits_answer(session, p, "diagnoses")
    d = demographics_answer(session, p, message)
    if other and d["status"] == "ok":
        return _combine(d, other)            # a question can ask for several things at once
    if other:
        if other["status"] == "not_found":
            pend = _pending_hint(session, p)
            if pend:
                other["answer"] += pend
        return other
    if d["status"] == "ok":
        return d
    if re.search(r"\brecords?\b|summary|history|overview|everything|full details|profile|show me", low):
        return summary_answer(session, p)
    return rag_answer(session, p, message, llm)


def _pending_hint(session: Session, p: Patient) -> str:
    n = session.scalar(select(func.count()).select_from(Document).where(Document.patient_id == p.patient_id,
                                                                        Document.status == "needs_check"))
    return f"\n({n} document(s) for this patient are flagged for verification, so some data may be missing.)" if n else ""
