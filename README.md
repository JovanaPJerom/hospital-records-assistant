# Hospital Records Assistant (local, integrated)

One program: scanned records -> OCR -> extraction -> patient matching -> database -> chat (patient records + HR policy), with login, review queue and audit log.
Everything runs on your computer. The LLM is a local Ollama model; no data leaves the machine.

## Folder layout
    Projects\hospital-ai\
        data\        <- the synthetic dataset (unzip hospital-dataset.zip so that data\synthetic exists)
        backend\     <- Python server (app\, scripts\, tests\, requirements.txt)
    frontend\    <- React app (src\ = source, dist\ = built, served by the server)

## One-time setup (PowerShell, inside the backend folder)
    py -3.11 -m venv C:\venvs\hospital
    C:\venvs\hospital\Scripts\Activate.ps1
    pip install --default-timeout=120 -r requirements.txt
    ollama pull qwen2.5:7b-instruct
    ollama pull nomic-embed-text        # optional but recommended: semantic search

If pip shows SSL errors: `pip install truststore` then `pip install --use-feature=truststore -r requirements.txt`.

## Every time
    python scripts\bootstrap.py --load demo     # creates the DB, users, HR index, loads 59 demo documents (about 1-2 min)
    python -m uvicorn app.main:app --port 8000
Open http://localhost:8000

(`--load all` loads all 369 documents; `--load none` starts empty so you can upload files yourself. Bootstrap RESETS the database.)

## Frontend (React)
- Source: `frontend\src` (React + Vite). The **built app is already included** in `frontend\dist`, and the Python server serves it, so you do NOT need npm to run the project.
- Only if you want to change the UI: `cd frontend`, `npm install`, then either `npm run build` (updates `dist`) or `npm run dev` (live reload at http://localhost:5173, with the Python server running on port 8000).
- If `frontend\dist` is missing, the server falls back to the old plain page in `backend\app\static`.

## RAG and the vector database
- Vectors live in **ChromaDB** (embedded, folder `runtime\chroma`, no server). Records, keyword (BM25) search and audit stay in SQLite.
- Search = BM25 keywords + Chroma nearest-neighbour search, fused by reciprocal rank. Patient questions search only that patient's vectors; HR questions only HR vectors (enforced in the Chroma query filter).
- Needs `ollama pull nomic-embed-text`. If Ollama or Chroma is unavailable the app falls back automatically (SQLite vectors, then keywords only).
- `bootstrap` rebuilds the vector database; the header shows a **VectorDB** dot with the vector count.
- Set `HMS_VECTOR_BACKEND=sqlite` to turn Chroma off.

## Logins
| role | username | password | can do |
|---|---|---|---|
| clinical | dr.daksh.bakshi | Demo@1234 | chat about patients, upload, review, view scans |
| receptionist | pahal.chaudry | Demo@1234 | upload, review, basic patient list (no clinical data) |
| hr | chakradhar.rai | Demo@1234 | HR policy + own leave only |
| admin | admin | Admin@1234 | everything + audit log |

## Try
- Upload: any PDF from data\synthetic\uploads (Upload tab). New patients are registered, known ones filed, uncertain ones go to Review.
- Chat: "Show the medications of HMS-00008", "What conditions has <name> been diagnosed with?", "How many casual leaves do I get?", "Can I apply for casual leave from 14 Dec to 17 Dec 2026?"
- Header dots show whether the LLM, embeddings and OCR are reachable. Without Ollama the chat still works (extractive answers).

## Checks
    python scripts\eval_chat.py                   # 110 questions, keyword-only (needs bootstrap --load all)
    python scripts\eval_chat.py --llm             # with the local LLM
    python -m pytest -q tests                     # needs bootstrap --load demo
    python scripts\check_setup.py                 # verifies Tesseract / Ollama / models

## Design rules
- Identity is resolved before any retrieval; two patients with the same name are never guessed between.
- Facts (labs, meds, visits, demographics) come straight from the database; the LLM only phrases narrative answers and HR wording, and must say NOT_FOUND if unsupported.
- Leave eligibility is computed by code, not the LLM.
- Low-confidence OCR, suspicious lab values and ambiguous matches go to humans; every access is audited.
