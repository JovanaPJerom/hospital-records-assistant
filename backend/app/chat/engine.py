"""One entry point for the chat box: decide what kind of question it is, enforce permissions, answer, audit."""
import re

from sqlalchemy.orm import Session

from app.chat import leave_chat
from app.chat.dates import find_dates, split_today
from app.chat.hr_chat import hr_answer
from app.chat.patient_chat import candidate_windows, disambiguate, find_patients, patient_answer, age_of, fmt
from app.db.models import User
from app.llm.client import LLMClient
from app.pipeline.ingest import audit
from app.security.auth import can

HELP = ("I can help with:\n- Patient records (for clinical staff): \"What was Anita Menon's latest HbA1c?\", "
        "\"Show the records of HMS-00008\"\n- HR policies: \"How many casual leaves do I get?\"\n"
        "- Your leave: \"Can I apply for casual leave from 14 Dec to 17 Dec 2026?\", \"How many sick leaves do I have left?\"")

HR_WORDS = r"leave|holiday|policy|policies|overtime|on-call|on call|shift|grace|late mark|notice period|allowance|maternity|paternity|" \
           r"attendance|absen|probation|carry forward|compensatory|comp off|incident|confidential|conduct|badge|swap|biometric|" \
           r"work from home|\bwfh\b|bonus|salary|payroll|harass|disciplin|login|password|receptionist|hospital system"
HR_PHRASES = r"not under my care|look up the records|my own (record|family)|relative|colleague"
PATIENT_WORDS = r"\bpatient\b|records?\b|\blab\b|result|medic|prescri|diagnos|visit|\bdob\b|date of birth|phone|allerg|blood group|" \
                r"discharge|report|history|summary|hba1c|\bvitals?\b|admitted"
SMALLTALK = re.compile(r"^\s*(hi|hello|hey|thanks|thank you|help|what can you do)\b[\s!.?]*$", re.I)


def _is_leave_request(msg: str) -> bool:
    text, today = split_today(msg)
    return bool(re.search(r"\bleaves?\b", text, re.I) and find_dates(text, today)
                and re.search(r"\b(apply|applying|take|taking|eligible|eligibility|allowed|can i|may i|able to|want|need|request|book)\b", text, re.I))


def _is_leave_balance(msg: str) -> bool:
    return bool(re.search(r"\bleaves?\b", msg, re.I) and re.search(r"\b(left|remaining|balance|available|do i have|have i)\b", msg, re.I)
                and re.search(r"\b(i|my|me)\b", msg, re.I))


def _result(base: dict, route: str, patient=None, **extra) -> dict:
    out = {"answer": "", "status": "ok", "route": route, "patient": None, "citations": [], "candidates": []}
    out.update(base)
    out.update(extra)
    if patient is not None:
        out["patient"] = {"id": patient.patient_id, "name": patient.name}
    return out


def answer(session: Session, user: User, message: str, patient_id: str | None = None,
           llm: LLMClient | None = None) -> dict:
    llm = llm or LLMClient()
    message = (message or "").strip()
    if not message:
        return _result({"answer": HELP}, "help")
    if SMALLTALK.match(message):
        return _result({"answer": HELP}, "help")

    # 1. leave questions (decision made by code, never by the LLM)
    if _is_leave_request(message):
        r = _result(leave_chat.leave_request(session, user, message), "leave")
        audit(session, user.username, "chat_leave", user.employee_id, message[:150])
        session.commit()
        return r
    if _is_leave_balance(message):
        r = _result(leave_chat.leave_balance(session, user, message), "leave")
        audit(session, user.username, "chat_leave_balance", user.employee_id, message[:150])
        session.commit()
        return r

    # 2. is this about a specific patient? (identity first)
    found, unresolved = find_patients(session, message)
    low = message.lower()
    hr_score = 2 * len(re.findall(HR_PHRASES, low)) + len(re.findall(HR_WORDS, low))
    pat_score = len(re.findall(PATIENT_WORDS, low))
    about_patient = bool(found) or (unresolved is not None and pat_score > 0) or \
        (patient_id is not None and pat_score > hr_score) or (pat_score > hr_score and hr_score == 0)

    if about_patient and not (hr_score > 0 and not found and unresolved is None and pat_score <= hr_score):
        return _patient_route(session, user, message, found, unresolved, patient_id, llm)

    # 3. everything else: HR policy
    r = _result(hr_answer(session, message, llm), "hr_policy")
    audit(session, user.username, "chat_hr", None, message[:150])
    session.commit()
    return r


def _patient_route(session, user, message, found, unresolved, context_id, llm):
    if not can(user, "patient_chat"):
        audit(session, user.username, "denied_patient_chat", None, message[:150])
        session.commit()
        return _result({"answer": f"Your role ({user.role}) does not have access to patient records. "
                                  "I can still answer HR policy and leave questions.", "status": "forbidden"}, "patient")
    patient = None
    if found:
        patient = disambiguate(found, message, context_id)
        if patient is None:
            cands = [{"id": p.patient_id, "name": p.name, "dob": p.dob.isoformat() if p.dob else None,
                      "age": age_of(p.dob), "gender": p.gender} for p in found]
            lines = [f"More than one patient is named {found[0].name}. Which one do you mean?"] + \
                    [f"- {c['id']}: born {fmt(p.dob)} (age {c['age']}), {c['gender']}" for c, p in zip(cands, found)]
            audit(session, user.username, "chat_patient_ambiguous", None, message[:150])
            session.commit()
            return _result({"answer": "\n".join(lines) + "\nTell me the date of birth or pick one below.",
                            "status": "ambiguous", "candidates": cands}, "patient")
    elif context_id and unresolved is None:
        from app.db.models import Patient
        patient = session.get(Patient, context_id)
    if patient is None:
        if unresolved:
            audit(session, user.username, "chat_patient_not_found", None, f"name={unresolved}")
            session.commit()
            return _result({"answer": f"No registered patient matches \"{unresolved}\". Check the spelling, or use the "
                                      "patient ID (for example HMS-00008).", "status": "not_registered"}, "patient")
        return _result({"answer": "Which patient do you mean? Please give the patient's full name or ID.",
                        "status": "clarify"}, "patient")
    out = patient_answer(session, patient, message, llm)
    audit(session, user.username, "chat_patient_record", patient.patient_id, message[:150])
    session.commit()
    return _result(out, "patient", patient=patient)
