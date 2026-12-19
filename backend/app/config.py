"""Central settings. Override any value with an environment variable (prefix HMS_) or a .env file."""
import shutil
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _find_tesseract() -> str:
    found = shutil.which("tesseract")
    if found:
        return found
    for p in (r"C:\Program Files\Tesseract-OCR\tesseract.exe",
              r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if Path(p).exists():
            return p
    return "tesseract"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HMS_", env_file=".env", extra="ignore")

    data_dir: Path = PROJECT_DIR / "data"
    db_path: Path = PROJECT_DIR / "runtime" / "hospital.db"
    upload_dir: Path = PROJECT_DIR / "runtime" / "uploads"

    tesseract_cmd: str = _find_tesseract()
    ocr_lang: str = "eng"
    # below this mean word confidence (0-100) a document is sent to the review queue
    ocr_min_confidence: float = 60.0

    ollama_host: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b-instruct"
    llm_timeout_s: int = 300
    # "rules": regex only (fast, no LLM) | "llm": LLM only | "hybrid": rules first, LLM fills gaps
    extractor_mode: str = "hybrid"

    # embeddings for RAG (served by the same local Ollama; falls back to keyword search if unavailable)
    embed_model: str = "nomic-embed-text"
    vector_backend: str = "chroma"          # "chroma" (vector database) | "sqlite" (vectors in the SQL table)
    chroma_dir: Path = PROJECT_DIR / "runtime" / "chroma"
    hr_dir: Path | None = None
    secret_key: str = ""
    token_hours: int = 8

    # matcher thresholds (0-100 name similarity)
    name_strong: float = 90.0
    name_weak: float = 75.0


settings = Settings()
if settings.hr_dir is None:
    settings.hr_dir = settings.data_dir / "hr_policies"
if not settings.secret_key:
    _kf = settings.db_path.parent / "secret.key"
    if not _kf.exists():
        import secrets
        _kf.parent.mkdir(parents=True, exist_ok=True)
        _kf.write_text(secrets.token_hex(32))
    settings.secret_key = _kf.read_text().strip()
settings.db_path.parent.mkdir(parents=True, exist_ok=True)
settings.upload_dir.mkdir(parents=True, exist_ok=True)
