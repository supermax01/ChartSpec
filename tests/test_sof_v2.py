"""Tests for HL7 SQL-on-FHIR v2.0 ViewDefinition schema, evaluator, and PG17 JSONB compiler."""

from __future__ import annotations

import gzip
import io
import json
from pathlib import Path

import psycopg
import pytest
import sqlglot
from pydantic import ValidationError

from chartspec.fhir_bridge import (
    SofV2ViewDefinition,
    compile_all_sof_v2_views,
    compile_viewdef_to_postgres_sql,
    evaluate_sof_v2_viewdef,
    extract_rows,
    load_sof_v2_viewdef,
    load_sof_v2_viewdefs,
    load_view_definition,
)
from scripts.seed_clinical_db import _default_db_url

ROOT_DIR = Path(__file__).resolve().parent.parent
SOF_V2_DIR = ROOT_DIR / "data" / "view_definitions_sof_v2"
LEGACY_VD_DIR = ROOT_DIR / "data" / "view_definitions"
RAW_FHIR_DIR = ROOT_DIR / "data" / "raw" / "mimic-iv-fhir-demo-2.1.0" / "fhir"


def test_sof_v2_pydantic_schema_validation_all_7_specs():
    vds = load_sof_v2_viewdefs(SOF_V2_DIR)
    assert len(vds) == 7
    names = [vd.name for vd in vds]
    assert names == [
        "fhir_patient",
        "fhir_encounter",
        "fhir_encounter_ed",
        "fhir_encounter_icu",
        "fhir_condition",
        "fhir_observation_vitals_ed",
        "fhir_med_admin_icu",
    ]
    for vd in vds:
        assert vd.resourceType == "ViewDefinition"
        assert vd.status == "active"

    vitals_vd = load_sof_v2_viewdef(SOF_V2_DIR / "06_fhir_observation_vitals_ed.json")
    assert vitals_vd.select[0].forEachOrNull == "component"

    cond_vd = load_sof_v2_viewdef(SOF_V2_DIR / "05_fhir_condition.json")
    assert cond_vd.constant is not None
    assert cond_vd.constant[0].name == "source_profile"
    assert cond_vd.constant[0].resolved_value == "MimicCondition"

    # Reject invalid ViewDefinition with both forEach and forEachOrNull
    with pytest.raises(ValidationError):
        SofV2ViewDefinition.model_validate(
            {
                "resourceType": "ViewDefinition",
                "name": "bad_view",
                "status": "active",
                "resource": "Observation",
                "select": [
                    {
                        "forEach": "component",
                        "forEachOrNull": "component",
                        "column": [{"name": "id", "path": "id"}],
                    }
                ],
            }
        )

    # Reject duplicate column names
    with pytest.raises(ValidationError):
        SofV2ViewDefinition.model_validate(
            {
                "resourceType": "ViewDefinition",
                "name": "dup_cols",
                "status": "active",
                "resource": "Patient",
                "select": [
                    {
                        "column": [
                            {"name": "fhir_id", "path": "id"},
                            {"name": "fhir_id", "path": "gender"},
                        ]
                    }
                ],
            }
        )


def test_sof_v2_python_evaluator_fhirpath_features():
    patient_vd = load_sof_v2_viewdef(SOF_V2_DIR / "01_fhir_patient.json")
    patient = {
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
    rows = evaluate_sof_v2_viewdef(patient_vd, patient)
    assert rows == [
        {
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
    ]

    # ResourceType mismatch returns empty list
    enc_vd = load_sof_v2_viewdef(SOF_V2_DIR / "02_fhir_encounter.json")
    assert evaluate_sof_v2_viewdef(enc_vd, patient) == []

    # Encounter where-filter disambiguates hosp vs ED vs ICU encounters
    ed_vd = load_sof_v2_viewdef(SOF_V2_DIR / "03_fhir_encounter_ed.json")
    icu_vd = load_sof_v2_viewdef(SOF_V2_DIR / "04_fhir_encounter_icu.json")
    ed_resource = {
        "resourceType": "Encounter",
        "id": "enc-ed-1",
        "subject": {"reference": "Patient/pat-1"},
        "partOf": {"reference": "Encounter/enc-hosp-1"},
        "identifier": [
            {
                "system": "http://mimic.mit.edu/fhir/mimic/identifier/encounter-ed",
                "value": "33258284",
            }
        ],
        "hospitalization": {
            "admitSource": {"coding": [{"code": "AMBULANCE"}]},
            "dischargeDisposition": {"coding": [{"code": "ADMITTED"}]},
        },
        "period": {
            "start": "2180-05-06T19:17:00-04:00",
            "end": "2180-05-06T23:30:00-04:00",
        },
    }
    assert evaluate_sof_v2_viewdef(enc_vd, ed_resource) == []
    assert evaluate_sof_v2_viewdef(icu_vd, ed_resource) == []
    ed_rows = evaluate_sof_v2_viewdef(ed_vd, ed_resource)
    assert len(ed_rows) == 1
    assert ed_rows[0]["patient_fhir_id"] == "pat-1"
    assert ed_rows[0]["part_of_encounter_fhir_id"] == "enc-hosp-1"
    assert ed_rows[0]["mimic_ed_stay_id"] == 33258284

    # Typed getReferenceKey(Patient) returns None when reference points to non-Patient type
    wrong_ref_ed = {**ed_resource, "subject": {"reference": "Practitioner/prac-9"}}
    assert evaluate_sof_v2_viewdef(ed_vd, wrong_ref_ed)[0]["patient_fhir_id"] is None

    # Condition %source_profile constant + source_tag override
    cond_vd = load_sof_v2_viewdef(SOF_V2_DIR / "05_fhir_condition.json")
    cond_res = {
        "resourceType": "Condition",
        "id": "cond-1",
        "subject": {"reference": "Patient/pat-1"},
        "encounter": {"reference": "Encounter/enc-ed-1"},
        "code": {
            "coding": [{"code": "R6521", "system": "http://icd10", "display": "Septic shock"}]
        },
        "category": [{"coding": [{"code": "encounter-diagnosis"}]}],
    }
    assert evaluate_sof_v2_viewdef(cond_vd, cond_res)[0]["source_profile"] == "MimicCondition"
    assert (
        evaluate_sof_v2_viewdef(cond_vd, cond_res, source_tag="MimicConditionED")[0][
            "source_profile"
        ]
        == "MimicConditionED"
    )

    # Vitals forEachOrNull explodes BP panel and preserves single-vital Observation
    vitals_vd = load_sof_v2_viewdef(SOF_V2_DIR / "06_fhir_observation_vitals_ed.json")
    bp_panel = {
        "resourceType": "Observation",
        "id": "obs-bp",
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
    hr_obs = {
        "resourceType": "Observation",
        "id": "obs-hr",
        "subject": {"reference": "Patient/pat-1"},
        "encounter": {"reference": "Encounter/enc-ed-1"},
        "effectiveDateTime": "2180-07-22T19:47:00-04:00",
        "code": {"coding": [{"code": "8867-4", "display": "Heart rate"}]},
        "valueQuantity": {"value": 110, "unit": "beats/minute"},
    }
    bp_rows = evaluate_sof_v2_viewdef(vitals_vd, bp_panel)
    assert [r["obs_row_id"] for r in bp_rows] == ["obs-bp:0", "obs-bp:1"]
    assert [r["loinc_code"] for r in bp_rows] == ["8480-6", "8462-4"]
    assert [r["value_num"] for r in bp_rows] == [81.0, 38.0]

    hr_rows = evaluate_sof_v2_viewdef(vitals_vd, hr_obs)
    assert len(hr_rows) == 1
    assert hr_rows[0]["obs_row_id"] == "obs-hr:0"
    assert hr_rows[0]["loinc_code"] == "8867-4"
    assert hr_rows[0]["value_num"] == 110.0


def test_sof_v2_evaluator_matches_legacy_runner_on_raw_ndjson_samples():
    if not RAW_FHIR_DIR.exists():
        pytest.skip("Cached raw FHIR NDJSON files not present")

    spec_pairs = [
        ("01_fhir_patient.json", "MimicPatient.ndjson.gz"),
        ("02_fhir_encounter.json", "MimicEncounter.ndjson.gz"),
        ("03_fhir_encounter_ed.json", "MimicEncounterED.ndjson.gz"),
        ("04_fhir_encounter_icu.json", "MimicEncounterICU.ndjson.gz"),
        ("05_fhir_condition.json", "MimicCondition.ndjson.gz"),
        ("05_fhir_condition.json", "MimicConditionED.ndjson.gz"),
        ("06_fhir_observation_vitals_ed.json", "MimicObservationVitalSignsED.ndjson.gz"),
        ("07_fhir_med_admin_icu.json", "MimicMedicationAdministrationICU.ndjson.gz"),
    ]
    for vd_filename, ndjson_filename in spec_pairs:
        v2_vd = load_sof_v2_viewdef(SOF_V2_DIR / vd_filename)
        legacy_vd = load_view_definition(LEGACY_VD_DIR / vd_filename)
        source_tag = ndjson_filename.removesuffix(".ndjson.gz")
        with gzip.open(RAW_FHIR_DIR / ndjson_filename, "rt", encoding="utf-8") as f:
            for idx, line in enumerate(f):
                if idx >= 25:
                    break
                res = json.loads(line)
                expected = extract_rows(legacy_vd, res, source_tag=source_tag)
                actual = evaluate_sof_v2_viewdef(v2_vd, res, source_tag=source_tag)
                assert actual == expected, f"Mismatch in {vd_filename} on {ndjson_filename}#{idx}"


def test_sof_v2_postgres_sql_transpiler_sqlglot_validity():
    vds = load_sof_v2_viewdefs(SOF_V2_DIR)
    for vd in vds:
        for kind in ("VIEW", "MATERIALIZED VIEW", "TEMP VIEW", "SELECT"):
            sql = compile_viewdef_to_postgres_sql(vd, view_kind=kind)
            parsed = sqlglot.parse_one(sql, read="postgres")
            assert parsed is not None, f"sqlglot returned None for {vd.name} ({kind})"
        view_sql = compile_viewdef_to_postgres_sql(vd)
        if vd.name == "fhir_observation_vitals_ed":
            assert "LEFT JOIN LATERAL jsonb_array_elements" in view_sql

    # Verify strict forEach compiles to CROSS JOIN LATERAL
    strict_fe_sql = compile_viewdef_to_postgres_sql(
        {
            "resourceType": "ViewDefinition",
            "name": "bp_components_only",
            "status": "active",
            "resource": "Observation",
            "select": [
                {
                    "forEach": "component",
                    "column": [
                        {"name": "fhir_id", "path": "%resource.id", "type": "id"},
                        {"name": "loinc_code", "path": "code.coding.first().code", "type": "code"},
                    ],
                }
            ],
        }
    )
    assert "CROSS JOIN LATERAL jsonb_array_elements" in strict_fe_sql
    assert sqlglot.parse_one(strict_fe_sql, read="postgres") is not None

    bundle_sql = compile_all_sof_v2_views(SOF_V2_DIR)
    statements = [s for s in sqlglot.parse(bundle_sql, read="postgres") if s is not None]
    # 1 CREATE SCHEMA + 7 CREATE OR REPLACE VIEW statements
    assert len(statements) == 8


@pytest.mark.live_postgres
def test_live_postgres_sof_v2_jsonb_views_exact_parity_with_fhir_r4():
    if not RAW_FHIR_DIR.exists():
        pytest.skip("Raw MIMIC-IV FHIR Demo NDJSON files unavailable")

    vds = load_sof_v2_viewdefs(SOF_V2_DIR)
    ndjson_files = [
        "MimicPatient.ndjson.gz",
        "MimicEncounter.ndjson.gz",
        "MimicEncounterED.ndjson.gz",
        "MimicEncounterICU.ndjson.gz",
        "MimicCondition.ndjson.gz",
        "MimicObservationVitalSignsED.ndjson.gz",
        "MimicMedicationAdministrationICU.ndjson.gz",
    ]

    csv_buf = io.StringIO()
    for fname in ndjson_files:
        with gzip.open(RAW_FHIR_DIR / fname, "rt", encoding="utf-8") as f:
            for line in f:
                s = line.strip()
                if s:
                    csv_buf.write('"' + s.replace('"', '""') + '"\n')
    csv_buf.seek(0)

    expected_counts = {
        "fhir_patient": 100,
        "fhir_encounter": 275,
        "fhir_encounter_ed": 222,
        "fhir_encounter_icu": 140,
        "fhir_condition": 4506,
        "fhir_observation_vitals_ed": 7560,
        "fhir_med_admin_icu": 20404,
    }

    try:
        conn = psycopg.connect(_default_db_url())
    except psycopg.OperationalError as exc:
        pytest.skip(f"Live PostgreSQL unavailable ({exc})")

    with conn, conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE raw_fhir_resources (resource JSONB NOT NULL);")
        with cur.copy("COPY raw_fhir_resources (resource) FROM STDIN WITH (FORMAT csv)") as copy:
            copy.write(csv_buf.getvalue())

        for vd in vds:
            temp_view_sql = compile_viewdef_to_postgres_sql(
                vd,
                raw_table="pg_temp.raw_fhir_resources",
                view_kind="TEMP VIEW",
            )
            cur.execute(temp_view_sql)
            live_filter = (
                "WHERE source_profile = 'MimicCondition'" if vd.name == "fhir_condition" else ""
            )
            cur.execute(
                f"""
                SELECT
                    (SELECT COUNT(*) FROM pg_temp.{vd.name}) AS compiled_rows,
                    (SELECT COUNT(*) FROM fhir_r4.{vd.name} {live_filter}) AS materialized_rows,
                    (SELECT COUNT(*) FROM (
                        (
                            SELECT * FROM pg_temp.{vd.name}
                            EXCEPT
                            SELECT * FROM fhir_r4.{vd.name} {live_filter}
                        )
                        UNION ALL
                        (
                            SELECT * FROM fhir_r4.{vd.name} {live_filter}
                            EXCEPT
                            SELECT * FROM pg_temp.{vd.name}
                        )
                    ) diff) AS symmetric_diff_count;
                """
            )
            compiled_rows, materialized_rows, symmetric_diff = cur.fetchone()
            assert compiled_rows == expected_counts[vd.name], f"Unexpected row count for {vd.name}"
            assert compiled_rows == materialized_rows, f"Row count mismatch on {vd.name}"
            assert symmetric_diff == 0, f"Field-level parity diff={symmetric_diff} on {vd.name}"
