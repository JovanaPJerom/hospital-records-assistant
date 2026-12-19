"""End-to-end API test. Needs: python scripts/bootstrap.py --load demo"""
from pathlib import Path
from fastapi.testclient import TestClient
from app.config import settings
from app.main import app

c = TestClient(app)


def login(u, p):
    r = c.post("/api/login", json={"username": u, "password": p})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_auth_required():
    assert c.get("/api/patients").status_code == 401
    assert c.post("/api/login", json={"username": "admin", "password": "x"}).status_code == 401


def test_roles():
    clin, rec, hr = login("dr.daksh.bakshi", "Demo@1234"), login("pahal.chaudry", "Demo@1234"), login("chakradhar.rai", "Demo@1234")
    pats = c.get("/api/patients", headers=clin).json()
    assert pats and "blood_group" in pats[0]
    assert "blood_group" not in c.get("/api/patients", headers=rec).json()[0]       # receptionist: basic only
    assert c.get("/api/patients", headers=hr).status_code == 403
    assert c.get(f"/api/patients/{pats[0]['id']}", headers=rec).status_code == 403
    assert c.get("/api/audit", headers=clin).status_code == 403
    assert c.get("/api/audit", headers=login("admin", "Admin@1234")).status_code == 200


def test_chat_patient_and_hr():
    clin = login("dr.daksh.bakshi", "Demo@1234")
    pid = c.get("/api/patients", headers=clin).json()[0]["id"]
    r = c.post("/api/chat", headers=clin, json={"message": "Show the records of " + pid}).json()
    assert r["status"] == "ok" and r["patient"]["id"] == pid
    r = c.post("/api/chat", headers=clin, json={"message": "How many casual leaves do I get?"}).json()
    assert r["route"] == "hr_policy" and r["status"] == "ok"
    hr = login("chakradhar.rai", "Demo@1234")
    r = c.post("/api/chat", headers=hr, json={"message": f"Show the records of {pid}"}).json()
    assert r["status"] == "forbidden"


def test_upload_duplicate_and_review():
    rec = login("pahal.chaudry", "Demo@1234")
    f = next((settings.data_dir / "synthetic").rglob("*.pdf"))
    r1 = c.post("/api/upload", headers=rec, files=[("files", (f.name, f.read_bytes(), "application/pdf"))]).json()["results"][0]
    r2 = c.post("/api/upload", headers=rec, files=[("files", (f.name, f.read_bytes(), "application/pdf"))]).json()["results"][0]
    assert r1["outcome"] in {"attach", "new", "review", "duplicate"}
    assert r2["outcome"] == "duplicate"
    bad = c.post("/api/upload", headers=rec, files=[("files", ("x.exe", b"abc", "application/octet-stream"))]).json()["results"][0]
    assert bad["outcome"] == "rejected"
    assert isinstance(c.get("/api/review", headers=rec).json(), list)
