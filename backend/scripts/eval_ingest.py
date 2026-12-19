"""End-to-end ingestion test against the synthetic ground truth.

Resets the DB, seeds the registered patients, uploads documents in upload_order and compares each outcome with
`expected_outcome`. Key safety metric: WRONG-PATIENT ATTACHES must be 0.

Usage: python scripts/eval_ingest.py [--demo] [--limit N] [--mode rules|hybrid|llm]
"""
import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.seed_db import main as seed  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.models import AuditLog, Document, LabResult, Medication, Patient, SessionLocal, Visit  # noqa: E402
from app.nlp.names import name_score  # noqa: E402
from app.pipeline.ingest import ingest_file  # noqa: E402
from sqlalchemy import func, select  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--demo", action="store_true")
ap.add_argument("--limit", type=int, default=0)
ap.add_argument("--mode", default="rules")
a = ap.parse_args()

syn = settings.data_dir / "synthetic"
master = json.loads((syn / "master.json").read_text())
patients = {p["patient_id"]: p for p in master["patients"]}
docs = sorted(master["documents"], key=lambda d: d["upload_order"])
if a.demo:
    keep = set(json.loads((syn / "demo_subset.json").read_text()))
    keep |= {d["duplicate_of"] for d in docs if d.get("duplicate_of") and d["doc_id"] in keep}   # original of a duplicate
    docs = [d for d in docs if d["doc_id"] in keep]
if a.limit:
    docs = docs[:a.limit]

seed()
for f in settings.upload_dir.glob("*"):
    f.unlink()
real_id = {}             # ground-truth NEW-xx id -> id the system assigned
rows, t0 = [], time.time()
with SessionLocal() as s:
    for i, d in enumerate(docs, 1):
        r = ingest_file(syn / d["upload_file"], s, actor="eval", doc_id=d["doc_id"], extractor_mode=a.mode)
        want_out = {"new_patient": "new"}.get(d["expected_outcome"], d["expected_outcome"])
        want_pid = real_id.get(d["patient_id"], d["patient_id"])
        if r.outcome == "new":
            real_id[d["patient_id"]] = r.patient_id
        ok_out = r.outcome == want_out
        wrong_patient = r.outcome == "attach" and r.patient_id != want_pid
        if r.outcome == "new" and want_out == "new":
            ok_out = name_score(s.get(Patient, r.patient_id).name, patients[d["patient_id"]]["name"]) >= 90
        rows.append({"doc_id": d["doc_id"], "degr": d["degradation"], "type": d["doc_type"], "want": want_out,
                     "got": r.outcome, "reason": r.reason, "ok": ok_out and not wrong_patient,
                     "wrong_patient": wrong_patient, "conf": round(r.ocr_confidence), "flags": d["edge_flags"]})
        if i % 50 == 0:
            print(f"  {i}/{len(docs)} ({time.time() - t0:.0f}s)", flush=True)
    n_visit = s.scalar(select(func.count()).select_from(Visit))
    n_lab = s.scalar(select(func.count()).select_from(LabResult))
    n_med = s.scalar(select(func.count()).select_from(Medication))
    n_pat = s.scalar(select(func.count()).select_from(Patient))
    n_audit = s.scalar(select(func.count()).select_from(AuditLog))

print(f"\n{len(rows)} documents in {time.time() - t0:.0f}s  (extractor mode: {a.mode})")
print("DB now holds:", dict(patients=n_pat, visits=n_visit, lab_results=n_lab, medications=n_med, audit_rows=n_audit))
ok = sum(r["ok"] for r in rows)
print(f"correct outcome: {ok}/{len(rows)} = {100 * ok / len(rows):.1f}%")
print("WRONG-PATIENT ATTACHES (safety):", sum(r["wrong_patient"] for r in rows))
print("\nexpected -> actual:")
for k, v in sorted(Counter((r["want"], r["got"]) for r in rows).items()):
    print(f"  {k[0]:10s} -> {k[1]:10s} {v}")
print("\nby scan quality:")
for deg in ("none", "scan", "photo", "severe"):
    sub = [r for r in rows if r["degr"] == deg]
    if sub:
        print(f"  {deg:7s} {sum(r['ok'] for r in sub)}/{len(sub)}")
bad = [r for r in rows if not r["ok"]]
print(f"\nmismatches ({len(bad)}):")
for r in bad[:40]:
    print(f"  {r['doc_id']} {r['degr']:6s} {r['type']:18s} want={r['want']:9s} got={r['got']:9s} "
          f"reason={r['reason']} conf={r['conf']} {r['flags']}")
(settings.db_path.parent / "ingest_eval.json").write_text(json.dumps(rows, indent=1))
