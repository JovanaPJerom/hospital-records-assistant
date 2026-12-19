"""Measure extraction accuracy (OCR + rules) against the ground truth. Usage: eval_extraction.py [--limit N] [--llm]"""
import argparse, json, sys, time
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import settings
from app.nlp.names import name_score
from app.nlp.rules import extract_rules
from app.ocr.engine import ocr_file

ap = argparse.ArgumentParser(); ap.add_argument("--limit", type=int, default=0); ap.add_argument("--demo", action="store_true")
ap.add_argument("--degradation", default="")
a = ap.parse_args()
syn = settings.data_dir / "synthetic"
master = json.loads((syn / "master.json").read_text())
pats = {p["patient_id"]: p for p in master["patients"]}
visits = {v["visit_id"]: v for p in master["patients"] for v in p["visits"]}
docs = [d for d in master["documents"] if not d.get("duplicate_of")]
if a.demo:
    keep = set(json.loads((syn / "demo_subset.json").read_text())); docs = [d for d in docs if d["doc_id"] in keep]
if a.degradation:
    docs = [d for d in docs if d["degradation"] in a.degradation.split(",")]
if a.limit:
    docs = docs[:a.limit]
acc = defaultdict(lambda: [0, 0]); fails = defaultdict(list)
def chk(key, ok, info=""):
    acc[key][1] += 1; acc[key][0] += bool(ok)
    if not ok and len(fails[key]) < 6: fails[key].append(info)
t0 = time.time()
for d in docs:
    r = ocr_file(syn / d["upload_file"]); e = extract_rules(r.text)
    p = pats[d["patient_id"]]; v = visits.get(d["visit_id"]) if d["visit_id"] else None
    tag = d["doc_id"] + "/" + d["degradation"]
    chk("doc_type", e.doc_type == d["doc_type"], f"{tag} got {e.doc_type} want {d['doc_type']}")
    chk("name", name_score(e.patient.name_raw, d["printed_name"]) >= 90, f"{tag} got {e.patient.name_raw!r} want {d['printed_name']!r}")
    if d["show_dob"]: chk("dob", str(e.patient.dob) == p["dob"], f"{tag} got {e.patient.dob} want {p['dob']}")
    else: chk("dob_absent_stays_none", e.patient.dob is None, tag)
    if d["show_phone"]: chk("phone", e.patient.phone == p["phone"], f"{tag} got {e.patient.phone} want {p['phone']}")
    else: chk("phone_absent_stays_none", e.patient.phone is None, tag)
    if d["show_uhid"]: chk("uhid", e.patient.uhid == p["patient_id"], f"{tag} got {e.patient.uhid}")
    else: chk("uhid_absent_stays_none", e.patient.uhid is None, tag)
    chk("doc_date", str(e.doc_date) == d["date"], f"{tag} got {e.doc_date} want {d['date']}")
    if v and d["doc_type"] != "registration_form":
        if d["doc_type"] != "lab_report": chk("diagnosis", (e.diagnosis or "").lower() == v["diagnosis"].lower(), f"{tag} got {e.diagnosis!r} want {v['diagnosis']!r}")
        chk("doctor", (e.doctor or "").replace("Dr. ", "") == v["doctor"].replace("Dr. ", ""), f"{tag} got {e.doctor!r} want {v['doctor']!r}")
    if d["doc_type"] == "lab_report":
        want = {l["test"]: str(l["value"]) for l in v["labs"]}; got = {l.test: l.value for l in e.labs}
        chk("lab_all_tests_found", set(want) == set(got), f"{tag} got {sorted(got)} want {sorted(want)}")
        for t, val in want.items(): chk("lab_value", got.get(t) == val, f"{tag} {t} got {got.get(t)} want {val}")
    if d["doc_type"] in ("prescription", "discharge_summary"):
        want = [(m["name"], m["dose"]) for m in v["medications"]]; got = [(m.name, m.dose) for m in e.medications]
        chk("meds_name_dose", sorted(want) == sorted(got), f"{tag} got {got} want {want}")
    if d["doc_type"] == "registration_form":
        chk("reg_blood_group", e.patient.blood_group == p["blood_group"], f"{tag} got {e.patient.blood_group}")
        chk("reg_address", (e.patient.address or "").replace(" ", "")[:20] == p["address"].replace(" ", "")[:20], f"{tag} got {e.patient.address!r}")
print(f"{len(docs)} docs in {time.time()-t0:.0f}s")
for k, (ok, n) in sorted(acc.items()): print(f"  {k:28s} {ok:4d}/{n:<4d} {100*ok/n:5.1f}%")
json.dump({k: v for k, v in fails.items()}, open(settings.db_path.parent / "extraction_failures.json", "w"), indent=1)
for k, v in fails.items():
    print("FAIL", k)
    for x in v[:4]: print("   ", x)
