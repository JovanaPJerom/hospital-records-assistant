"""Reset the database and seed registered patients + employees from the synthetic dataset.

Only demographics are seeded for patients. Visits, labs and medications come from uploaded documents.
Patients with registered=false (NEW-xx) are deliberately NOT loaded.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.db.models import Employee, Patient, SessionLocal, init_db, parse_date  # noqa: E402


def seed_core(s):
    """Insert registered patients and employees into an open session. Returns (n_patients, n_employees)."""
    syn = settings.data_dir / "synthetic"
    master = json.loads((syn / "master.json").read_text())
    employees = json.loads((syn / "employees.json").read_text())
    n = 0
    for p in master["patients"]:
        if not p["registered"]:
            continue
        ec = p["emergency_contact"]
        s.add(Patient(patient_id=p["patient_id"], name=p["name"], gender=p["gender"], dob=parse_date(p["dob"]),
                      phone=p["phone"], address=p["address"], blood_group=p["blood_group"],
                      allergies=p["allergies"],
                      emergency_contact=f"{ec['name']} ({ec['relation']}) {ec['phone']}"))
        n += 1
    for e in employees:
        b = e["leave_balance"]
        s.add(Employee(employee_id=e["employee_id"], name=e["name"], role=e["role"], department=e["department"],
                       joining_date=parse_date(e["joining_date"]), casual_balance=b["casual"],
                       sick_balance=b["sick"], earned_balance=b["earned"]))
    s.commit()
    return n, len(employees)


def main():
    init_db(reset=True)
    with SessionLocal() as s:
        n, m = seed_core(s)
    print(f"seeded {n} patients and {m} employees into {settings.db_path}")


if __name__ == "__main__":
    main()
