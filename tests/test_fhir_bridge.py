"""Unit tests for ChartSpec SQL-on-FHIR ViewDefinition runner and Ossie emitter."""

from __future__ import annotations

from pathlib import Path

import yaml

from chartspec.fhir_bridge import (
    extract_rows,
    generate_postgres_ddl,
    generate_starter_ossie_yaml,
    load_view_definition,
    load_view_definitions,
)

VD_DIR = Path(__file__).resolve().parent.parent / "data" / "view_definitions"


def test_patient_view_definition_extracts_mimic_id_and_extensions():
    vd = load_view_definition(VD_DIR / "01_fhir_patient.json")
    resource = {
        "resourceType": "Patient",
        "id": "28dcf33b-0c52-587f-83ad-2a3270976719",
        "gender": "female",
        "birthDate": "2083-04-10",
        "identifier": [
            {
                "system": "http://mimic.mit.edu/fhir/mimic/identifier/patient",
                "value": "10007795",
            }
        ],
        "extension": [
            {
                "url": "http://hl7.org/fhir/us/core/StructureDefinition/us-core-race",
                "extension": [
                    {"url": "ombCategory", "valueCoding": {"code": "2106-3"}},
                    {"url": "text", "valueString": "White"},
                ],
            },
            {
                "url": "http://hl7.org/fhir/us/core/StructureDefinition/us-core-ethnicity",
                "extension": [{"url": "text", "valueString": "Not Hispanic or Latino"}],
            },
            {
                "url": "http://hl7.org/fhir/us/core/StructureDefinition/us-core-birthsex",
                "valueCode": "F",
            },
        ],
        "maritalStatus": {"coding": [{"code": "S"}]},
        "communication": [{"language": {"coding": [{"code": "en"}]}}],
    }

    rows = extract_rows(vd, resource)
    assert len(rows) == 1
    assert rows[0] == {
        "fhir_id": "28dcf33b-0c52-587f-83ad-2a3270976719",
        "mimic_subject_id": 10007795,
        "gender": "female",
        "birth_date": "2083-04-10",
        "race": "White",
        "ethnicity": "Not Hispanic or Latino",
        "birth_sex": "F",
        "marital_status": "S",
        "language": "en",
    }


def test_vitals_ed_explodes_bp_panel_and_falls_back_for_single_vital():
    vd = load_view_definition(VD_DIR / "06_fhir_observation_vitals_ed.json")
    bp_panel = {
        "resourceType": "Observation",
        "id": "b1887fd1-0da0-53b5-a9f3-03b2c3061561",
        "subject": {"reference": "Patient/pat-1"},
        "encounter": {"reference": "Encounter/enc-ed-1"},
        "effectiveDateTime": "2180-07-22T19:47:00-04:00",
        "code": {"coding": [{"code": "85354-9", "display": "Blood pressure panel"}]},
        "component": [
            {
                "code": {"coding": [{"code": "8480-6", "display": "Systolic blood pressure"}]},
                "valueQuantity": {"value": 81, "unit": "mm[Hg]"},
            },
            {
                "code": {"coding": [{"code": "8462-4", "display": "Diastolic blood pressure"}]},
                "valueQuantity": {"value": 38, "unit": "mm[Hg]"},
            },
        ],
    }
    heart_rate = {
        "resourceType": "Observation",
        "id": "ec32d91d-fed5-5b2a-9c14-00fedeb885ea",
        "subject": {"reference": "Patient/pat-1"},
        "encounter": {"reference": "Encounter/enc-ed-1"},
        "effectiveDateTime": "2180-07-22T19:47:00-04:00",
        "code": {"coding": [{"code": "8867-4", "display": "Heart rate"}]},
        "valueQuantity": {"value": 110, "unit": "beats/minute"},
    }

    bp_rows = extract_rows(vd, bp_panel)
    assert len(bp_rows) == 2
    assert bp_rows[0]["obs_row_id"] == "b1887fd1-0da0-53b5-a9f3-03b2c3061561:0"
    assert bp_rows[0]["loinc_code"] == "8480-6"
    assert bp_rows[0]["value_num"] == 81.0
    assert bp_rows[0]["patient_fhir_id"] == "pat-1"
    assert bp_rows[0]["encounter_fhir_id"] == "enc-ed-1"
    assert bp_rows[1]["loinc_code"] == "8462-4"
    assert bp_rows[1]["value_num"] == 38.0

    hr_rows = extract_rows(vd, heart_rate)
    assert len(hr_rows) == 1
    assert hr_rows[0]["obs_row_id"] == "ec32d91d-fed5-5b2a-9c14-00fedeb885ea:0"
    assert hr_rows[0]["loinc_code"] == "8867-4"
    assert hr_rows[0]["value_num"] == 110.0
    assert hr_rows[0]["unit"] == "beats/minute"


def test_med_admin_icu_handles_period_and_datetime_fallback():
    vd = load_view_definition(VD_DIR / "07_fhir_med_admin_icu.json")
    continuous = {
        "id": "med-1",
        "subject": {"reference": "Patient/pat-1"},
        "context": {"reference": "Encounter/icu-1"},
        "medicationCodeableConcept": {
            "coding": [{"code": "221906", "display": "Norepinephrine"}]
        },
        "category": {"coding": [{"code": "01-Drips"}]},
        "dosage": {
            "dose": {"value": 4.0, "unit": "mg"},
            "rateQuantity": {"value": 0.12, "unit": "mcg/kg/min"},
            "method": {"coding": [{"code": "Continuous IV"}]},
        },
        "effectivePeriod": {
            "start": "2180-07-23T17:00:00-04:00",
            "end": "2180-07-23T18:00:00-04:00",
        },
    }
    bolus = {
        "id": "med-2",
        "subject": {"reference": "Patient/pat-1"},
        "context": {"reference": "Encounter/icu-1"},
        "medicationCodeableConcept": {"coding": [{"code": "226452", "display": "PO Intake"}]},
        "category": {"coding": [{"code": "14-Oral/Gastric Intake"}]},
        "dosage": {"dose": {"value": 100, "unit": "ml"}, "method": {"coding": [{"code": "Bolus"}]}},
        "effectiveDateTime": "2180-07-23T21:11:00-04:00",
    }

    r1 = extract_rows(vd, continuous)[0]
    assert r1["mimic_itemid"] == 221906
    assert r1["rate_value"] == 0.12
    assert r1["rate_unit"] == "mcg/kg/min"
    assert r1["effective_start"] == "2180-07-23T17:00:00-04:00"
    assert r1["effective_end"] == "2180-07-23T18:00:00-04:00"

    r2 = extract_rows(vd, bolus)[0]
    assert r2["effective_start"] == "2180-07-23T21:11:00-04:00"
    assert r2["effective_end"] is None


def test_ddl_and_starter_ossie_generation():
    view_defs = load_view_definitions(VD_DIR)
    ddl = generate_postgres_ddl(view_defs)
    assert "CREATE TABLE fhir_r4.fhir_patient" in ddl
    assert "COMMENT ON TABLE fhir_r4.fhir_observation_vitals_ed" in ddl
    assert "FOREIGN KEY (mimic_subject_id) REFERENCES mimiciv_hosp.patients(subject_id)" in ddl

    ossie_raw = generate_starter_ossie_yaml(view_defs)
    ossie = yaml.safe_load(ossie_raw)
    assert ossie["version"] == "0.2.0"
    assert len(ossie["datasets"]) == 7
    dataset_names = {d["name"] for d in ossie["datasets"]}
    assert "fhir_r4.fhir_patient" in dataset_names
    assert "fhir_r4.fhir_observation_vitals_ed" in dataset_names
    assert any(r["to"] == "mimiciv_hosp.patients" for r in ossie["relationships"])
