"""Hybrid extraction: rules first (fast, deterministic); the local LLM only fills what rules could not find.

Modes (settings.extractor_mode): "rules" | "llm" | "hybrid".
The LLM is never allowed to overwrite a value the rules found, because a regex hit on a clean template is more
trustworthy than a 7B model's reading of noisy OCR text.
"""
import logging

from pydantic import ValidationError

from app.config import settings
from app.llm.client import LLMClient, LLMUnavailable
from app.llm.prompts import EXTRACT_SYSTEM
from app.nlp.rules import extract_rules
from app.nlp.schema import ExtractedDoc

log = logging.getLogger(__name__)


def needs_llm(d: ExtractedDoc) -> list[str]:
    """Which important fields are still missing after the rules ran."""
    gaps = []
    if not d.doc_type:
        gaps.append("doc_type")
    if not d.patient.name:
        gaps.append("patient.name")
    if d.doc_type in ("consultation_note", "prescription", "discharge_summary") and not d.diagnosis:
        gaps.append("diagnosis")
    if d.doc_type == "lab_report" and not d.labs:
        gaps.append("labs")
    if d.doc_type in ("prescription", "discharge_summary") and not d.medications:
        gaps.append("medications")
    if d.doc_type != "registration_form" and not d.doc_date:
        gaps.append("doc_date")
    return gaps


def _llm_extract(text: str, client: LLMClient, retries: int = 1) -> ExtractedDoc:
    schema = ExtractedDoc.model_json_schema()
    schema["properties"].pop("sources", None)
    schema["properties"].pop("warnings", None)
    last = None
    for _ in range(retries + 1):
        try:
            raw = client.chat_json(EXTRACT_SYSTEM, f"OCR TEXT:\n{text[:6000]}", schema)
            return ExtractedDoc.model_validate(raw)
        except (ValidationError, ValueError) as e:      # malformed JSON or wrong shape -> retry once
            last = e
    raise ValueError(f"LLM returned invalid output: {last}")


def _merge(base: ExtractedDoc, llm: ExtractedDoc) -> ExtractedDoc:
    """Fill empty fields of `base` from `llm`. Never overwrite."""
    out = base.model_copy(deep=True)
    for f in ("doc_type", "doc_date", "diagnosis", "icd10", "doctor", "department", "admit_date", "discharge_date"):
        if getattr(out, f) in (None, "") and getattr(llm, f) not in (None, ""):
            setattr(out, f, getattr(llm, f))
            out.sources[f] = "llm"
    for f in type(llm.patient).model_fields:
        if getattr(out.patient, f) in (None, "") and getattr(llm.patient, f) not in (None, ""):
            setattr(out.patient, f, getattr(llm.patient, f))
            out.sources["patient." + f] = "llm"
    if not out.labs and llm.labs:
        out.labs, out.sources["labs"] = llm.labs, "llm"
    if not out.medications and llm.medications:
        out.medications, out.sources["medications"] = llm.medications, "llm"
    return out


def extract(text: str, mode: str | None = None, client: LLMClient | None = None) -> tuple[ExtractedDoc, dict]:
    """Returns (document, info). info has: mode_used, llm_called, gaps_before, llm_error."""
    mode = mode or settings.extractor_mode
    info = {"mode_used": mode, "llm_called": False, "gaps_before": [], "llm_error": None}
    base = extract_rules(text)
    info["gaps_before"] = needs_llm(base)
    if mode == "rules" or (mode == "hybrid" and not info["gaps_before"]):
        return base, info
    client = client or LLMClient()
    try:
        info["llm_called"] = True
        llm_doc = _llm_extract(text, client)
    except (LLMUnavailable, ValueError) as e:
        info["llm_error"] = str(e)
        log.warning("LLM extraction skipped: %s", e)
        return base, info          # degrade gracefully to rules-only
    if mode == "llm":
        llm_doc.sources = {k: "llm" for k, v in llm_doc.model_dump().items() if v not in (None, [], {}) and k not in ("sources", "warnings")}
        return llm_doc, info
    return _merge(base, llm_doc), info
