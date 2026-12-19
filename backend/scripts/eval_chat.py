"""Run the 110 ground-truth questions through the chat engine and score them.

Prerequisite: python scripts/bootstrap.py --load all
Scoring is automatic and approximate for free-text HR answers (numbers must match); read the printed failures.
Usage: python scripts/eval_chat.py [--llm]     (--llm lets the local model write HR/narrative answers)
"""
import argparse
import datetime as dt
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.chat.engine import answer  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.models import Patient, SessionLocal, User  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--llm", action="store_true")
a = ap.parse_args()

class _NoLLM:
    def available(self, *x, **k): return False
    def chat(self, *x, **k): raise RuntimeError
llm = None if a.llm else _NoLLM()

syn = settings.data_dir / "synthetic"
qs = json.loads((settings.data_dir / "eval" / "questions.json").read_text())
master = json.loads((syn / "master.json").read_text())
truth = {p["patient_id"]: p for p in master["patients"]}


def nice(iso):
    return dt.date.fromisoformat(iso).strftime("%d %b %Y")


def nums(text):
    return re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))


res = defaultdict(lambda: [0, 0])
fails = defaultdict(list)
with SessionLocal() as s:
    clinical = s.get(User, "dr.daksh.bakshi")
    by_emp = {u.employee_id: u for u in s.scalars(select(User)).all() if u.employee_id}
    for q in qs:
        cat, ad = q["category"], q.get("answer_data", {})
        user = by_emp.get(q.get("employee_id"), clinical) if cat == "leave_eligibility" else clinical
        r = answer(s, user, q["question"], llm=llm)
        text, st = r["answer"], r["status"]
        low = text.lower()
        ok = False
        if cat == "patient_last_lab":
            ok = str(ad["value"]) in text and nice(ad["date"]) in text
        elif cat == "patient_lab_trend":
            pos = [text.find(str(v)) for v in ad["values"]]
            ok = all(p >= 0 for p in pos) and pos == sorted(pos)
        elif cat in ("patient_diagnosis", "ambiguous_patient_resolved"):
            ok = all(dx in text for dx in ad["diagnoses"])
        elif cat == "patient_medications":
            ok = all(m in text for m in ad["medications"])   # date check skipped: discharge meds are dated at discharge
        elif cat == "patient_last_visit":
            ok = nice(ad["date"]) in text and ad["doctor"] in text
        elif cat == "patient_visit_count":
            ok = f"{ad['count']} visit" in text
        elif cat == "patient_demographics":
            if "dob" in ad: ok = nice(ad["dob"]) in text
            elif "phone" in ad: ok = ad["phone"] in text
            else: ok = ad["allergies"] in text and ad["blood_group"] in text
        elif cat == "not_found_in_records":
            ok = st == "not_found"
        elif cat == "patient_not_registered":
            ok = st == "not_registered"
        elif cat == "ambiguous_patient":
            ok = st == "ambiguous" and {c["id"] for c in r["candidates"]} == set(ad["candidates"])
        elif cat == "new_patient_after_upload":
            ok = ad["blood_group"] in text and all(dx in text for dx in ad["diagnoses"])
        elif cat == "hr_policy":
            exp = q["expected_answer"].split(" (")[0]      # the part that answers the question
            n = nums(exp)
            ok = st == "ok" and (all(x in nums(text) for x in n) if n else
                                 any(w in low for w in re.findall(r"[a-z]{4,}", exp.lower())[:4]))
        elif cat == "hr_not_found":
            ok = st == "not_found"
        elif cat == "leave_eligibility":
            ok = r.get("leave", {}).get("verdict") == ad["verdict"] and r["leave"]["days"] == ad["counted_days"]
        res[cat][1] += 1
        res[cat][0] += ok
        if not ok:
            fails[cat].append((q["id"], q["question"][:110], st, text.replace("\n", " | ")[:170], q["expected_answer"][:110]))

tot = sum(v[1] for v in res.values())
good = sum(v[0] for v in res.values())
print(f"LLM {'ON' if a.llm else 'OFF'}: {good}/{tot} = {100 * good / tot:.1f}%\n")
for k, (g, n) in sorted(res.items()):
    print(f"  {k:28s} {g:3d}/{n:<3d} {'' if g == n else '  <-- check'}")
for k, rows in fails.items():
    print(f"\nFAIL {k}")
    for qid, q, st, t, exp in rows[:5]:
        print(f"  {qid} [{st}] {q}\n     got : {t}\n     want: {exp}")
