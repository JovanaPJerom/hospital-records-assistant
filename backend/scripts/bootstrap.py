"""One-command setup: tables, demo patients, employees, user logins, HR policy index, and (optionally) documents.

  python scripts/bootstrap.py                 # DB + patients + employees + users + HR index (no documents)
  python scripts/bootstrap.py --load demo     # ... plus the 59-document demo subset, processed through the pipeline
  python scripts/bootstrap.py --load all      # ... plus all 369 documents
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import settings  # noqa: E402
from app.db.models import SessionLocal, User, init_db  # noqa: E402
from app.pipeline.ingest import ingest_file  # noqa: E402
from app.rag import vectorstore  # noqa: E402
from app.rag.index import embed_missing, index_hr_policies  # noqa: E402
from app.security.auth import hash_password  # noqa: E402
from scripts.seed_db import seed_core  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--load", choices=["none", "demo", "all"], default="none")
    ap.add_argument("--mode", default="rules", help="extractor mode for loaded documents: rules | hybrid | llm")
    a = ap.parse_args()

    init_db(reset=True)
    vectorstore.reset()
    for f in settings.upload_dir.glob("*"):
        f.unlink()
    syn = settings.data_dir / "synthetic"
    with SessionLocal() as s:
        n_pat, n_emp = seed_core(s)
        users = json.loads((syn / "users.json").read_text())
        emps = {e["employee_id"]: e for e in json.loads((syn / "employees.json").read_text())}
        for u in users:
            e = emps.get(u["employee_id"])
            s.add(User(username=u["username"], password_hash=hash_password(u["password"]), role=u["role"],
                       display_name=e["name"] if e else "Administrator", employee_id=u["employee_id"]))
        s.commit()
        n_chunks = index_hr_policies(s)
        print(f"patients {n_pat}, employees {n_emp}, users {len(users)}, HR policy chunks {n_chunks}")

        if a.load != "none":
            master = json.loads((syn / "master.json").read_text())
            docs = sorted(master["documents"], key=lambda d: d["upload_order"])
            if a.load == "demo":
                keep = set(json.loads((syn / "demo_subset.json").read_text()))
                keep |= {d["duplicate_of"] for d in docs if d.get("duplicate_of") and d["doc_id"] in keep}
                docs = [d for d in docs if d["doc_id"] in keep]
            t0 = time.time()
            counts = {}
            for i, d in enumerate(docs, 1):
                r = ingest_file(syn / d["upload_file"], s, actor="bootstrap", doc_id=d["doc_id"], extractor_mode=a.mode)
                counts[r.outcome] = counts.get(r.outcome, 0) + 1
                if i % 40 == 0:
                    print(f"  {i}/{len(docs)} documents ({time.time() - t0:.0f}s)", flush=True)
            print(f"loaded {len(docs)} documents in {time.time() - t0:.0f}s: {counts}")
        done = embed_missing(s)
        if vectorstore.available():
            print(f"vector database (Chroma): {vectorstore.count()} vectors")
        print(f"embedded {done} chunks" if done else "embedding model not available: using keyword search "
              f"(run `ollama pull {settings.embed_model}` and re-run bootstrap for semantic search)")

        print("\nDemo logins (password for staff: Demo@1234):")
        seen = set()
        for u in users:
            if u["role"] not in seen:
                seen.add(u["role"])
                print(f"  {u['role']:13s} {u['username']:22s} / {u['password']}")


if __name__ == "__main__":
    main()
