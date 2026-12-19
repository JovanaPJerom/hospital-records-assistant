"""Leave questions: 'can I apply for ...' (decision by code) and 'how many ... do I have left' (balance)."""
import datetime as dt
import re

from sqlalchemy.orm import Session

from app.chat.dates import find_dates, split_today
from app.db.models import Employee, User
from app.security.auth import can
from app.tools.policy import CITE, check_leave, counted_days

TYPES = {"casual": r"\bcasual\b", "sick": r"\bsick\b", "earned": r"\b(earned|privilege)\b"}
ICON = {"ELIGIBLE": "Eligible", "ELIGIBLE_WITH_CONDITION": "Eligible, with conditions", "NOT_ELIGIBLE": "Not eligible"}


def leave_type(msg: str):
    for t, rx in TYPES.items():
        if re.search(rx, msg, re.I):
            return t
    return None


def _employee(session: Session, user: User, msg: str):
    m = re.search(r"\bEMP-\d{3}\b", msg, re.I)
    target = m.group(0).upper() if m else user.employee_id
    if not target:
        return None, "I could not tell which employee this is for. Please include the employee ID (for example EMP-001)."
    if target != user.employee_id and not (user.role in ("hr", "admin")):
        return None, "You can only check leave for yourself. HR staff can check other employees."
    emp = session.get(Employee, target)
    return (emp, None) if emp else (None, f"No employee {target} found.")


def _balance_line(emp: Employee) -> str:
    return f"casual {emp.casual_balance}, sick {emp.sick_balance}, earned {emp.earned_balance}"


def leave_balance(session: Session, user: User, msg: str) -> dict:
    emp, err = _employee(session, user, msg)
    if err:
        return {"answer": err, "status": "clarify" if "include" in err else "forbidden", "citations": []}
    t = leave_type(msg)
    if t:
        n = getattr(emp, f"{t}_balance")
        ans = f"{emp.name} ({emp.employee_id}) has {n} day(s) of {t} leave left this year."
    else:
        ans = f"Leave balance for {emp.name} ({emp.employee_id}): {_balance_line(emp)} day(s)."
    return {"answer": ans, "status": "ok", "citations": [{"doc_id": "employees", "label": "Employee leave record"}]}


def leave_request(session: Session, user: User, msg: str) -> dict:
    emp, err = _employee(session, user, msg)
    if err:
        return {"answer": err, "status": "clarify" if "include" in err else "forbidden", "citations": []}
    text, today = split_today(msg)
    today = today or dt.date.today()
    t = leave_type(text)
    dates = find_dates(text, today)
    if not t:
        return {"answer": "Which type of leave: casual, sick or earned?", "status": "clarify", "citations": []}
    if not dates:
        return {"answer": f"Which dates do you want {t} leave for? (for example: from 14 Dec 2026 to 17 Dec 2026)",
                "status": "clarify", "citations": []}
    start, end = (dates[0], dates[-1]) if len(dates) > 1 else (dates[0], dates[0])
    if end < start:
        start, end = end, start
    bal = {"casual": emp.casual_balance, "sick": emp.sick_balance, "earned": emp.earned_balance}
    r = check_leave(emp.joining_date, bal, t, start, end, today)
    fmt = lambda d: d.strftime("%d %b %Y")
    span = fmt(start) if start == end else f"{fmt(start)} to {fmt(end)}"
    lines = [f"{ICON[r['verdict']]}: {t} leave for {emp.name} ({emp.employee_id}), {span}.",
             f"Counted days: {r['days']} (Sundays and public holidays are not counted). "
             f"Balance: {bal[t]} {t} day(s). Today: {fmt(today)}."]
    if r["reasons"]:
        lines += ["Why not:"] + [f"- {x}" for x in r["reasons"]]
    if r["conditions"]:
        lines += ["Conditions:"] + [f"- {x}" for x in r["conditions"]]
    if r["verdict"] == "ELIGIBLE":
        lines.append("No policy issues found.")
    ans = "\n".join(lines)
    return {"answer": ans, "status": "ok", "citations": [{"doc_id": "01_Leave_Policy", "label": CITE[t]}],
            "leave": {"verdict": r["verdict"], "days": r["days"], "type": t, "reasons": r["reasons"],
                      "conditions": r["conditions"], "start": start.isoformat(), "end": end.isoformat()}}
