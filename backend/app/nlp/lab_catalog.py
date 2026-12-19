"""Test master of the laboratory: expected unit and reference range(s) per test.

Used to cross-check what OCR read. In a real deployment this would come from the lab information system.
Reference ranges are (low, high) inclusive; gender-specific tests list both.
"""
LAB_CATALOG = {
    "HbA1c": {
        "unit": "%",
        "ranges": [
            [
                4.0,
                5.6
            ]
        ]
    },
    "Fasting Blood Glucose": {
        "unit": "mg/dL",
        "ranges": [
            [
                70.0,
                99.0
            ]
        ]
    },
    "Total Cholesterol": {
        "unit": "mg/dL",
        "ranges": [
            [
                0.0,
                199.0
            ]
        ]
    },
    "LDL Cholesterol": {
        "unit": "mg/dL",
        "ranges": [
            [
                0.0,
                99.0
            ]
        ]
    },
    "HDL Cholesterol": {
        "unit": "mg/dL",
        "ranges": [
            [
                40.0,
                80.0
            ]
        ]
    },
    "Triglycerides": {
        "unit": "mg/dL",
        "ranges": [
            [
                0.0,
                149.0
            ]
        ]
    },
    "Hemoglobin": {
        "unit": "g/dL",
        "ranges": [
            [
                13.5,
                17.5
            ],
            [
                12.0,
                15.5
            ]
        ]
    },
    "Ferritin": {
        "unit": "ng/mL",
        "ranges": [
            [
                20.0,
                250.0
            ]
        ]
    },
    "TSH": {
        "unit": "mIU/L",
        "ranges": [
            [
                0.4,
                4.0
            ]
        ]
    },
    "Free T4": {
        "unit": "ng/dL",
        "ranges": [
            [
                0.8,
                1.8
            ]
        ]
    },
    "Serum Creatinine": {
        "unit": "mg/dL",
        "ranges": [
            [
                0.6,
                1.2
            ]
        ]
    },
    "eGFR": {
        "unit": "mL/min/1.73m2",
        "ranges": [
            [
                90.0,
                120.0
            ]
        ]
    },
    "Blood Urea": {
        "unit": "mg/dL",
        "ranges": [
            [
                15.0,
                40.0
            ]
        ]
    },
    "Serum Potassium": {
        "unit": "mmol/L",
        "ranges": [
            [
                3.5,
                5.1
            ]
        ]
    },
    "Platelet Count": {
        "unit": "/uL",
        "ranges": [
            [
                150000.0,
                410000.0
            ]
        ]
    },
    "Hematocrit": {
        "unit": "%",
        "ranges": [
            [
                40.0,
                52.0
            ],
            [
                36.0,
                46.0
            ]
        ]
    },
    "WBC Count": {
        "unit": "/uL",
        "ranges": [
            [
                4000.0,
                11000.0
            ]
        ]
    },
    "CRP": {
        "unit": "mg/L",
        "ranges": [
            [
                0.0,
                6.0
            ]
        ]
    },
    "ESR": {
        "unit": "mm/hr",
        "ranges": [
            [
                0.0,
                20.0
            ]
        ]
    },
    "Urine Pus Cells": {
        "unit": "/hpf",
        "ranges": [
            [
                0.0,
                5.0
            ]
        ]
    },
    "Absolute Eosinophil Count": {
        "unit": "/uL",
        "ranges": [
            [
                40.0,
                440.0
            ]
        ]
    },
    "Serum Calcium": {
        "unit": "mg/dL",
        "ranges": [
            [
                8.6,
                10.2
            ]
        ]
    },
    "Vitamin D (25-OH)": {
        "unit": "ng/mL",
        "ranges": [
            [
                30.0,
                100.0
            ]
        ]
    },
    "Total Testosterone (Female)": {
        "unit": "ng/dL",
        "ranges": [
            [
                15.0,
                70.0
            ]
        ]
    }
}
