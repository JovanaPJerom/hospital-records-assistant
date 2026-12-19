"""Rule-based extractor: regex + fuzzy matching over OCR text. Fast, deterministic, no LLM."""
import re

from rapidfuzz import fuzz

from app.nlp.lab_catalog import LAB_CATALOG
from app.nlp.names import clean_name
from app.nlp.schema import ExtractedDoc, LabItem, MedItem, PatientInfo, parse_any_date

DATE = r"(\d{1,2}[/.\-](?:\d{1,2}|[A-Za-z]{3})[/.\-]\d{4})"
TITLES = {
    "registration_form": "PATIENT REGISTRATION FORM",
    "consultation_note": "OUTPATIENT CONSULTATION NOTE",
    "prescription": "PRESCRIPTION",
    "lab_report": "LABORATORY REPORT",
    "discharge_summary": "DISCHARGE SUMMARY",
}
STOP = r"(?=\s+(?:UHID|Age|Sex|Date|Phone)\b|\s*$)"
QUAL = r"(?:Positive|Negative|Non-reactive|Reactive\s*\([^)]*\)|No growth|E\. coli\s+\S+\s+CFU/mL|Klebsiella\s+\S+\s+CFU/mL)"
LAB_NAMES = [
    "HbA1c", "Fasting Blood Glucose", "Total Cholesterol", "LDL Cholesterol", "HDL Cholesterol", "Triglycerides",
    "Hemoglobin", "Ferritin", "TSH", "Free T4", "Serum Creatinine", "eGFR", "Blood Urea", "Serum Potassium",
    "Platelet Count", "Hematocrit", "WBC Count", "CRP", "ESR", "Urine Pus Cells", "Absolute Eosinophil Count",
    "Serum Calcium", "Vitamin D (25-OH)", "Total Testosterone (Female)", "NS1 Antigen", "Widal Test",
    "Urine Culture", "H. pylori Stool Antigen",
]


def _lines(text):
    return [l.strip() for l in text.splitlines() if l.strip()]


def detect_doc_type(text):
    best, best_score = None, 0
    for line in _lines(text)[:12]:
        up = line.upper()
        for key, title in TITLES.items():
            s = fuzz.partial_ratio(title, up) if len(up) >= 8 else 0
            if s > best_score:
                best, best_score = key, s
    return best if best_score >= 85 else None


def _first(pattern, text, flags=re.I | re.M, group=1):
    m = re.search(pattern, text, flags)
    return m.group(group).strip() if m else None


def extract_patient(text):
    p = PatientInfo()
    raw = _first(r"Full\s*name\s*:?\s*(.+?)\s*$", text)
    if not raw:
        raw = _first(r"Patient\s*Name\s*:?\s*(.+?)" + STOP, text)
    if not raw:
        raw = _first(r"^Patient\s+(?!complains|Name)(.+?)" + STOP, text)
    if raw:
        raw = raw.strip(" :;|")
        p.name_raw, p.name = raw, clean_name(raw)
    m = re.search(r"H\s*[MN]\s*S\s*[-\s]?\s*(\d{5})", text, re.I)
    if m:
        p.uhid = f"HMS-{m.group(1)}"
    m = re.search(r"(\d{1,3})\s*Y\s*/\s*(Male|Female)", text, re.I)
    if m:
        p.age, p.gender = int(m.group(1)), m.group(2).capitalize()
    else:
        g = _first(r"Sex\s*:?\s*(Male|Female)", text)
        p.gender = g.capitalize() if g else None
    d = _first(r"Date\s+of(?:\s+Birth)?\s*:?\s*" + DATE, text)
    p.dob = parse_any_date(d) if d else None
    ph = _first(r"(?:Phone|Mobile(?:\s+number)?)\s*:?\s*(?:\+\s*91[\s-]*)?(\d[\d ]{8,12}\d)", text)
    if ph:
        digits = re.sub(r"\D", "", ph)
        p.phone = digits[-10:] if len(digits) >= 10 else None
    p.address = _first(r"^Address\s*:?\s*(.+)$", text)
    bg = _first(r"Blood\s+group\s*:?\s*((?:AB|A|B|O)\s*[+-])", text)
    p.blood_group = bg.replace(" ", "").upper() if bg else None
    p.allergies = _first(r"(?:Known\s+)?allergies\s*:?\s*(.+)$", text)
    p.emergency_contact = _first(r"Emergency\s+contact\s*:?\s*(.+)$", text)
    return p


def _parse_ref(ref):
    ref = ref.replace(",", "")
    m = re.match(r"<\s*([\d.]+)", ref)
    if m:
        return 0.0, float(m.group(1)) - 1
    m = re.match(r"([\d.]+)\s*-\s*([\d.]+)", ref)
    return (float(m.group(1)), float(m.group(2))) if m else None


def _snap_lab_name(name):
    best, score = name, 0
    f = lambda x: x.lower().replace("l", "1").replace("o", "0")   # OCR mixes l/1 and o/0
    for cand in LAB_NAMES:
        s = fuzz.ratio(f(name), f(cand))
        if s > score:
            best, score = cand, s
    return best if score >= 85 else name


def _f(x):
    return x.lower().replace("l", "1").replace("o", "0")          # OCR mixes l/1 and o/0


_PREFIXES = {}
for _n in LAB_NAMES:
    _w = _n.split()
    for _k in range(1, len(_w) + 1):
        _PREFIXES.setdefault(_k, set()).add(_f(" ".join(_w[:_k])))


def _starts_with_test(line):
    w = line.split()
    return any(fuzz.ratio(_f(" ".join(w[:n])), c) >= 85 for n in range(1, min(5, len(w)) + 1) for c in _PREFIXES.get(n, ()))


_NUM = re.compile(r"^(?P<name>.+?)\s+(?P<val>[\d,]+(?:\.\d+)?)(?:\s+[a-z])?\s+(?P<unit>\S+)\s+"
                  r"(?P<ref><\s*\d+|[\d.,]+\s*-\s*[\d.,]+)(?:\s+(?P<flag>[HL]))?(?:\s+\S{1,3}){0,2}\s*$")
_QUAL = re.compile(rf"^(?P<name>.+?)\s+(?P<val>Positive|Negative|Non-reactive|No growth|Reactive\s*\(TO|E\. coli\s+\S+|"
                   rf"Klebsiella\s+\S+)\s+(?P<ref>Negative|Non-reactive|No growth)(?:\s+ABNO\w*)?(?:\s+(?P<tail>\S+))?\s*$", re.I)


def _parse_lab_row(line, extra=""):
    m = _NUM.match(line)
    if m:
        name = m["name"].strip()
        if extra and len(extra.split()) <= 2 and not re.search(r"\d", extra.replace("(Female)", "")):
            name = f"{name} {extra}"              # a name cell that wrapped onto the next line
        val, ref = m["val"].replace(",", ""), m["ref"].strip()
        rng, v, note = _parse_ref(ref), float(val), ""
        dec = max((len(x.split(".")[1]) for x in re.findall(r"\d+\.\d+", ref)), default=0)
        if rng and dec and "." not in val and v > 5 * rng[1] and len(val) > dec:   # OCR dropped the decimal point
            fixed = float(val[:-dec] + "." + val[-dec:])
            if rng[0] * 0.3 <= fixed <= rng[1] * 3:
                val, v, note = f"{fixed:g}", fixed, f"decimal point repaired (OCR read {m['val']})"
        flag = "" if not rng else ("H" if v > rng[1] else "L" if v < rng[0] else "")
        test, warns = _snap_lab_name(name), []
        cat = LAB_CATALOG.get(test)
        if cat and rng and not any(abs(rng[0] - lo) < 0.01 * max(hi, 1) and abs(rng[1] - hi) < 0.01 * max(hi, 1)
                                   for lo, hi in cat["ranges"]):
            warns.append(f"{test}: printed reference range '{ref}' differs from the expected range - OCR may have "
                         f"dropped a decimal point or digit, verify the value ({val})")
        printed = m["flag"] or ""
        if rng and printed != flag:
            warns.append(f"{test}: printed flag '{printed or 'none'}' does not match value {val} - value may be misread")
        return LabItem(test=test, value=val, value_num=v, unit=m["unit"], ref_range=ref, flag=flag, note=note), warns
    q = _QUAL.match(line)
    if q:
        val, name = q["val"].strip(), q["name"].strip()
        if q["tail"]:
            if re.match(r"Reactive|E\.|Klebsiella", val, re.I):
                val = f"{val} {q['tail']}"        # value cell wrapped around the reference column
            elif re.fullmatch(r"[A-Za-z]+", q["tail"]):
                name = f"{name} {q['tail']}"      # name cell wrapped ("H. pylori Stool" / "Antigen")
        if val.endswith("(TO"):
            return None, []
        ref = q["ref"].strip()
        return LabItem(test=_snap_lab_name(name), value=val, ref_range=ref,
                       flag="" if val.lower() == ref.lower() else "ABNORMAL"), []
    return None, []


def extract_labs(text):
    """Returns (labs, warnings). Table rows that wrap over several lines are merged before parsing."""
    lines = _lines(text)
    start = next((i for i, l in enumerate(lines) if re.search(r"reference\s+range", l, re.I)), None)
    if start is None:
        return [], ["lab table header not found"]
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"H\s*=|Verified|SYNTHETIC", lines[i])), len(lines))
    body = [re.sub(r"\s+", " ", l.replace("|", " ")).strip() for l in lines[start + 1:end]]
    body = [re.sub(r"\s=\s|\s=$", " ", l).strip() for l in body]
    groups = []
    for l in body:
        if _starts_with_test(l) or not groups:
            groups.append([l])
        else:
            groups[-1].append(l)
    labs, warns = [], []
    for g in groups:
        if not _starts_with_test(g[0]):
            continue                                              # noise before the first real row
        item, w = _parse_lab_row(" ".join(g))
        if not item:
            item, w = _parse_lab_row(g[0], " ".join(g[1:]))
        if item:
            labs.append(item)
            warns += w
        else:
            warns.append(f"lab row could not be read: '{g[0][:70]}'")
    if not labs and not warns:
        warns.append("no lab rows found")
    return labs, warns


DOSE = r"(?:\d[\d./]*|[Il])\s*(?:mg|mcg|meg|g|mL|IU|sachet)(?:\s*/\s*[\d.]+\s*(?:mg|mcg|IU))?"


def _fix_dose(d):
    d = re.sub(r"^[Il](?=\s*(?:mg|mcg|meg|g)\b)", "1", d.strip())
    d = re.sub(r"\bmeg\b", "mcg", d)
    return re.sub(r"(\d)\s*(mg|mcg|g|mL|IU)\b", r"\1 \2", d)


_NAME_SUFFIX = {"inhaler", "syrup", "tablet", "tablets", "capsule", "drops", "sachet"}
_FREQ = r"(?:once|twice|three|at|every|one|two|\d\s*puffs|in|as|before|after)\b"


def extract_meds(text, doc_type):
    """Returns (meds, warnings)."""
    lines = [re.sub(r"\s+", " ", l.replace("|", " ")).strip() for l in _lines(text)]
    meds, warns = [], []
    if doc_type == "discharge_summary":
        for l in lines:
            if not re.match(r"^\d+\.\s*\S", l):
                continue
            m = re.match(rf"^\d+\.\s*(.+?)\s+({DOSE})\s+[-\u2013]\s+(.+?)\s+for\s+(.+)$", l)
            if m:
                meds.append(MedItem(name=m[1], dose=_fix_dose(m[2]), frequency=m[3], duration=m[4]))
            else:
                warns.append(f"medication line could not be read: '{l[:70]}'")
    elif doc_type == "prescription":
        start = next((i for i, l in enumerate(lines) if re.match(r"No\.?\s+Medicine", l, re.I)), None)
        if start is None:
            return meds, ["medication table header not found"]
        for i in range(start + 1, len(lines)):
            l = lines[i]
            if re.match(r"Advice|Next review", l, re.I):
                break
            if not re.match(r"^\d\s+[A-Za-z]", l):
                continue
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            frag = nxt if re.fullmatch(r"[a-z]+", nxt or "") else ""
            m = re.match(rf"^\d\s+(.+?)\s+({DOSE})\s+(.+?)\s+(\d+\s*days?|as needed)$", l, re.I)
            if m:
                name, freq = m[1], m[3]
                if frag in _NAME_SUFFIX:
                    name += " " + frag
                elif frag:
                    freq += " " + frag
                meds.append(MedItem(name=name, dose=_fix_dose(m[2]), frequency=freq, duration=m[4]))
                continue
            # the dose itself was misread by OCR: keep the drug, flag the dose
            f = re.match(rf"^\d\s+([A-Za-z][A-Za-z\- ]+?)\s+(\S+(?:\s\S+)?)\s+({_FREQ}.+?)\s+(\d+\s*days?|as needed)$", l, re.I)
            if f:
                meds.append(MedItem(name=f[1], dose=f[2], frequency=f[3], duration=f[4]))
                warns.append(f"dose of {f[1]} may be misread by OCR (read '{f[2]}') - verify against the original")
            else:
                warns.append(f"medication row could not be read: '{l[:70]}'")
    return meds, warns


def extract_rules(text) -> ExtractedDoc:
    doc_type = detect_doc_type(text)
    d = ExtractedDoc(doc_type=doc_type, patient=extract_patient(text))
    date = _first(r"\bDate\s*:\s*" + DATE, text, flags=re.M) or _first(r"Date of registration\s*:?\s*" + DATE, text)
    d.doc_date = parse_any_date(date) if date else None
    dx = _first(r"(?:Final\s+)?Diagnosis\s*:?\s*\n?\s*([^\n(]+?)\s*(?:\(|$)", text, flags=re.I | re.M)
    d.diagnosis = dx
    d.icd10 = (_first(r"ICD-?10\s*:?\s*([A-Za-z]\d{2}(?:\.\d+)?)", text) or "").upper() or None
    sig = re.search(r"(Dr\.?\s+[A-Za-z][A-Za-z .'\-]+?)\s*\(?\s*Reg\W{0,2}\s*No", text)
    d.doctor = sig.group(1).strip() if sig else (
        _first(r"(?:Consulting Doctor|Referred by)\s*:?\s*(Dr\.?\s+.+)$", text))
    d.department = _first(r"Department\s*:\s*(.+)$", text)
    m = re.search(DATE + r"\s+" + DATE + r"\s+(.+?)\s+(Dr\.?\s+.+)$", text, re.M)
    if m:
        d.admit_date, d.discharge_date = parse_any_date(m[1]), parse_any_date(m[2])
        d.department = m[3].strip()
        d.doctor = d.doctor or m[4].strip()
    if doc_type == "lab_report":
        d.labs, w = extract_labs(text)
        d.warnings += w
    d.medications, w = extract_meds(text, doc_type)
    d.warnings += w
    d.warnings += [f"{l.test}: {l.note}" for l in d.labs if l.note]
    d.sources = {k: "rules" for k, v in d.model_dump().items() if v not in (None, [], {}) and k not in ("sources", "warnings")}
    return d
