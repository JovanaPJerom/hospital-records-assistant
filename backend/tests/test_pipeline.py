"""Fast unit tests (no OCR, no LLM). Run: pytest backend/tests -q"""
import datetime as dt

from app.llm.client import LLMUnavailable
from app.nlp.extractor import extract, needs_llm
from app.nlp.names import clean_name, name_score
from app.nlp.rules import extract_rules

LAB = """Apex Diagnostics Laboratory
LABORATORY REPORT
Patient Name: Ikshita Yadav UHID: HMS-00010
Age / Sex: 41 Y / Female Date of Birth: 12-Oct-1983
Date: 14-Feb-2025
Referred by: Dr. Laksh Konda
Test Result Unit Reference Range Flag
HbA1c 7.2 % 4 - 5.6 H
Serum Calcium 78 mg/dL 8.6 - 10.2 L
Platelet Count 28,000 /uL 150000 - 410000 L
NS1 Antigen Positive Negative ABNORMAL
H = above reference range
"""


def test_names():
    assert clean_name("KUMAR, RAMESH") == "Ramesh Kumar"
    assert clean_name("Mr. Ramesh Kumar") == "Ramesh Kumar"
    assert clean_name("— Rayaan Prabhu") == "Rayaan Prabhu"
    assert name_score("R. Kumar", "Ramesh Kumar") >= 90
    assert name_score("S. Kumar", "Ramesh Kumar") == 0
    assert name_score("Ramesh Kumar", "Suresh Kumar") < 90
    assert name_score("Kumar, Ramesh", "Ramesh Kumar") == 100


def test_lab_extraction_and_decimal_repair():
    d = extract_rules(LAB)
    assert d.doc_type == "lab_report"
    assert d.patient.name == "Ikshita Yadav" and d.patient.uhid == "HMS-00010"
    assert d.patient.dob == dt.date(1983, 10, 12) and d.doc_date == dt.date(2025, 2, 14)
    by = {l.test: l for l in d.labs}
    assert by["HbA1c"].flag == "H"
    assert by["Serum Calcium"].value == "7.8" and "repaired" in by["Serum Calcium"].note   # OCR lost the '.'
    assert by["Platelet Count"].value_num == 28000.0
    assert by["NS1 Antigen"].flag == "ABNORMAL"


def test_missing_fields_stay_none():
    d = extract_rules("PRESCRIPTION\nPatient Name: Anita Menon Sex: Female\nDate: 01/02/2025\nDiagnosis: Migraine")
    assert d.patient.dob is None and d.patient.phone is None and d.patient.uhid is None
    assert "medications" in needs_llm(d)


def test_hybrid_degrades_when_llm_down():
    class Down:
        def chat_json(self, *a, **k):
            raise LLMUnavailable("down")
    d, info = extract("PRESCRIPTION\nPatient Name: Anita Menon Sex: Female\nDate: 01/02/2025\nDiagnosis: Migraine",
                      mode="hybrid", client=Down())
    assert info["llm_called"] and info["llm_error"] and d.patient.name == "Anita Menon"


def test_llm_fills_gaps_but_never_overwrites():
    class Fake:
        def chat_json(self, *a, **k):
            return {"doc_type": "lab_report", "diagnosis": "WRONG",
                    "patient": {"name_raw": "Someone Else", "dob": "1990-01-02", "phone": "+91 98765 43210"},
                    "medications": [{"name": "Metformin", "dose": "500 mg"}]}
    d, info = extract("PRESCRIPTION\nPatient Name: Anita Menon Sex: Female\nDate: 01/02/2025\nDiagnosis: Migraine",
                      mode="hybrid", client=Fake())
    assert d.doc_type == "prescription" and d.diagnosis == "Migraine" and d.patient.name == "Anita Menon"
    assert d.patient.dob == dt.date(1990, 1, 2) and d.patient.phone == "9876543210"   # gaps filled, validated
    assert d.medications[0].name == "Metformin" and d.sources["medications"] == "llm"


def test_label_merged_by_ocr():
    d = extract_rules("OUTPATIENT CONSULTATION NOTE\nPatientName: Bina Yogi Age / Sex: 36 Y / Female\nDate: 09/09/2025")
    assert d.patient.name == "Bina Yogi"


WRAPPED_LAB = """LABORATORY REPORT
Patient Name: Test Person Age / Sex: 30 Y / Male
Date: 14.02.2025
Test Result Unit Reference Range Flag
Platelet Count 256,021 /uL 150000 -
410000
Widal Test Reactive (TO Non-reactive ABNORMAL
1:160)
Urine Culture E. coli >100000 No growth ABNORMAL
CFU/mL
Total Testosterone 130 ng/dL 15 - 70 H
(Female)
Free T4 % ng/dL 0.8 - 1.8 L
H = above reference range
"""


def test_wrapped_lab_rows_and_unreadable_row_warning():
    d = extract_rules(WRAPPED_LAB)
    by = {l.test: l for l in d.labs}
    assert by["Platelet Count"].value == "256021" and by["Platelet Count"].ref_range.startswith("150000")
    assert by["Widal Test"].value == "Reactive (TO 1:160)" and by["Widal Test"].flag == "ABNORMAL"
    assert by["Urine Culture"].value == "E. coli >100000 CFU/mL"
    assert "Total Testosterone (Female)" in by and by["Total Testosterone (Female)"].flag == "H"
    assert "Free T4" not in by and any("Free T4" in w for w in d.warnings)     # surfaced, not silently dropped


def test_prescription_misread_dose_is_flagged_and_wrapped_name_joined():
    d = extract_rules("""PRESCRIPTION
Patient Name: A B Age / Sex: 30 Y / Male
Date: 01/02/2025
Diagnosis: Asthma
No. Medicine Dose Frequency Duration
1 Budesonide-Formoterol 160/4.5 mcg 2 puffs twice daily 30 days
inhaler
2 Myo-inositol 22 one sachet twice daily 30 days
Advice
""")
    names = [m.name for m in d.medications]
    assert names == ["Budesonide-Formoterol inhaler", "Myo-inositol"]
    assert any("Myo-inositol" in w for w in d.warnings)


def test_crosschecks_flag_values_that_ocr_may_have_misread():
    # decimal lost in BOTH value and range, printed flag says H -> range differs from the catalog
    d = extract_rules("LABORATORY REPORT\nPatient Name: A B Age / Sex: 30 Y / Male\nDate: 01.02.2025\n"
                      "Test Result Unit Reference Range Flag\nHbA1c 69 % 4-56 H\nH = above")
    assert any("reference range" in w for w in d.warnings)
    # digit misread: printed L but 17 is inside 13.5-17.5
    d = extract_rules("LABORATORY REPORT\nPatient Name: A B Age / Sex: 30 Y / Male\nDate: 01.02.2025\n"
                      "Test Result Unit Reference Range Flag\nHemoglobin 17 g/dL 13.5 - 17.5 L\nH = above")
    assert any("flag" in w for w in d.warnings)
    # a clean, consistent row raises no warning
    d = extract_rules("LABORATORY REPORT\nPatient Name: A B Age / Sex: 30 Y / Male\nDate: 01.02.2025\n"
                      "Test Result Unit Reference Range Flag\nHbA1c 7.2 % 4 - 5.6 H\nH = above")
    assert d.warnings == []


def test_wrapped_qualitative_name():
    d = extract_rules("LABORATORY REPORT\nPatient Name: A B Age / Sex: 30 Y / Male\nDate: 01.02.2025\n"
                      "Test Result Unit Reference Range Flag\nH. pylori Stool Negative Negative\nAntigen\nH = above")
    assert [l.test for l in d.labs] == ["H. pylori Stool Antigen"] and d.warnings == []
