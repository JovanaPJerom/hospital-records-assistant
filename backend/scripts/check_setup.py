"""Run this first on your machine: python scripts\\check_setup.py
Checks Tesseract, the dataset folder, Ollama + the model, and one real LLM extraction."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import settings  # noqa: E402

ok = True


def step(name, fn):
    global ok
    try:
        print(f"[ OK ] {name}: {fn()}")
    except Exception as e:
        ok = False
        print(f"[FAIL] {name}: {e}")


def tess():
    import pytesseract
    pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
    return f"{pytesseract.get_tesseract_version()} at {settings.tesseract_cmd}"


def data():
    p = settings.data_dir / "synthetic" / "master.json"
    if not p.exists():
        raise FileNotFoundError(f"{p} not found - copy the dataset's `data` folder into the project root")
    return str(settings.data_dir)


def ollama_model():
    import ollama
    names = [m.get("model") or m.get("name") for m in ollama.Client(host=settings.ollama_host).list()["models"]]
    if not any(n and n.startswith(settings.llm_model.split(":")[0]) and settings.llm_model in n for n in names):
        raise RuntimeError(f"model {settings.llm_model} not found; installed: {names}. Run: ollama pull {settings.llm_model}")
    return f"{settings.llm_model} available"


def llm_extract():
    import time
    from app.nlp.extractor import extract
    text = ("PRESCRIPTION\nPatient Name: Anita Menon UHID: HMS-00001\nAge / Sex: 47 Y / Female Date of Birth: 29/05/1977\n"
            "Date: 12/03/2025\nDiagnosis: Type 2 Diabetes Mellitus\nNo. Medicine Dose Frequency Duration\n"
            "1 Metformin 500 mg twice daily after meals 30 days\nAdvice\nDr. Daksh Bakshi (Reg. No. KMC-11111)")
    t = time.time()
    d, info = extract(text, mode="llm")
    if info["llm_error"]:
        raise RuntimeError(info["llm_error"])
    return f"{time.time() - t:.0f}s -> name={d.patient.name!r} dob={d.patient.dob} dx={d.diagnosis!r} meds={[m.name for m in d.medications]}"


step("Tesseract", tess)
step("Dataset folder", data)
step("Ollama model", ollama_model)
step("LLM extraction (first call loads the model, can take 30-90 s)", llm_extract)
print("\nAll good." if ok else "\nFix the FAIL lines above, then re-run.")
