"""HR policy parameters and the leave-eligibility check.

The numbers mirror the policy PDFs in data/hr_policies (same source file generated both). The decision is made
by this code, never by the LLM, so the answer is deterministic and auditable; the policy text is retrieved
separately and cited next to it.
"""
import datetime as dt

P = {
    "casual_annual": 12, "casual_free_consecutive": 3, "casual_max_consecutive": 5, "casual_notice_days": 2,
    "sick_annual": 10, "sick_cert_after_days": 2,
    "earned_annual": 15, "earned_min_days": 3, "earned_max_days": 15, "earned_notice_days": 15,
    "probation_months": 6,
}
HOLIDAYS = {
    dt.date(2026, 12, 25): "Christmas Day", dt.date(2027, 1, 1): "New Year's Day",
    dt.date(2027, 1, 26): "Republic Day", dt.date(2027, 5, 1): "May Day",
    dt.date(2027, 8, 15): "Independence Day", dt.date(2027, 10, 2): "Gandhi Jayanti",
    dt.date(2027, 11, 1): "Kerala Piravi", dt.date(2027, 12, 25): "Christmas Day",
}
CITE = {   # which policy section backs each rule (used for citations)
    "casual": "Leave Policy section 2 (Casual Leave)",
    "sick": "Leave Policy section 3 (Sick Leave)",
    "earned": "Leave Policy section 4 (Earned Leave)",
}


def counted_days(start: dt.date, end: dt.date):
    """Sundays and listed public holidays are not counted as leave."""
    out, d = [], start
    while d <= end:
        if d.weekday() != 6 and d not in HOLIDAYS:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def check_leave(joining: dt.date, balance: dict, leave_type: str, start: dt.date, end: dt.date, today: dt.date) -> dict:
    """verdict: ELIGIBLE | ELIGIBLE_WITH_CONDITION | NOT_ELIGIBLE"""
    reasons, conditions = [], []
    if end < start:
        return {"verdict": "NOT_ELIGIBLE", "days": 0, "reasons": ["end date is before start date"], "conditions": []}
    days = len(counted_days(start, end))
    notice = (start - today).days
    if days == 0:
        return {"verdict": "NOT_ELIGIBLE", "days": 0, "conditions": [],
                "reasons": ["no working days in the requested range (Sundays and holidays are not counted)"]}
    if leave_type == "casual":
        if days > balance["casual"]:
            reasons.append(f"insufficient casual leave balance ({balance['casual']} left, {days} requested)")
        if days > P["casual_max_consecutive"]:
            reasons.append(f"casual leave cannot exceed {P['casual_max_consecutive']} consecutive days")
        elif days > P["casual_free_consecutive"]:
            conditions.append("written approval of department head required (more than 3 consecutive days)")
        if notice < P["casual_notice_days"]:
            reasons.append(f"casual leave needs at least {P['casual_notice_days']} days notice")
    elif leave_type == "sick":
        if days > balance["sick"]:
            reasons.append(f"insufficient sick leave balance ({balance['sick']} left, {days} requested)")
        if days > P["sick_cert_after_days"]:
            conditions.append("medical certificate required (more than 2 consecutive days)")
    elif leave_type == "earned":
        if (start - joining).days / 30.44 < P["probation_months"]:
            reasons.append("employee is on probation (first 6 months), not eligible for earned leave")
        if days < P["earned_min_days"]:
            reasons.append(f"earned leave must be at least {P['earned_min_days']} days per application")
        if days > P["earned_max_days"]:
            reasons.append(f"earned leave cannot exceed {P['earned_max_days']} days at a time")
        if days > balance["earned"]:
            reasons.append(f"insufficient earned leave balance ({balance['earned']} left, {days} requested)")
        if notice < P["earned_notice_days"]:
            reasons.append(f"earned leave needs at least {P['earned_notice_days']} days notice")
    else:
        return {"verdict": "NOT_ELIGIBLE", "days": days, "reasons": [f"unknown leave type {leave_type}"], "conditions": []}
    if reasons:
        return {"verdict": "NOT_ELIGIBLE", "days": days, "reasons": reasons, "conditions": conditions}
    if conditions:
        return {"verdict": "ELIGIBLE_WITH_CONDITION", "days": days, "reasons": [], "conditions": conditions}
    return {"verdict": "ELIGIBLE", "days": days, "reasons": [], "conditions": []}
