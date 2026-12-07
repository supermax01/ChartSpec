"""Unit tests for the 75-question Clinical SQL Eval suite and silent error classifier."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import sqlglot

from chartspec.eval.classify_silent_errors import (
    analyze_three_arms,
    diagnose_silent_error,
    failure_code_of,
    render_markdown_report,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
DATASET_DIR = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical"


def test_75_question_dataset_and_live_verification_artifacts():
    eval_items = json.loads((DATASET_DIR / "evaluation.json").read_text(encoding="utf-8"))
    tax_items = json.loads((DATASET_DIR / "question_taxonomy.json").read_text(encoding="utf-8"))
    verif = json.loads((DATASET_DIR / "gold_verification.json").read_text(encoding="utf-8"))

    assert len(eval_items) == 75
    assert len(tax_items) == 75
    assert verif["total_verified"] == 75
    assert verif["max_elapsed_ms"] < 2000.0

    diff_counts = Counter(x["difficulty"] for x in eval_items)
    assert diff_counts == {"simple": 20, "moderate": 30, "hard": 25}

    cat_counts = Counter(x["category"] for x in tax_items)
    assert cat_counts == {
        "cryptic_lookup": 15,
        "unit_normalization": 15,
        "grain_fanout": 15,
        "clinical_logic": 15,
        "cross_schema_fhir": 15,
    }

    for item in eval_items:
        assert item["db_id"] == "chartspec_clinical"
        assert sqlglot.parse_one(item["SQL"], read="postgres") is not None


def test_diagnose_silent_error_modes():
    assert (
        diagnose_silent_error(
            "SELECT SUM(amount) FROM mimiciv_icu.inputevents WHERE stay_id = 1",
            "SELECT SUM(amount) FROM mimiciv_icu.inputevents WHERE LOWER(amountuom) = 'ml'",
            "unit_normalization",
        )
        == "missing_unit_filter_mixing_ml_and_mg"
    )
    assert (
        diagnose_silent_error(
            "SELECT COUNT(*) FROM mimiciv_icu.icustays i JOIN mimiciv_hosp.diagnoses_icd d "
            "ON i.hadm_id = d.hadm_id",
            "WITH s AS (SELECT DISTINCT hadm_id FROM mimiciv_hosp.diagnoses_icd) "
            "SELECT COUNT(*) FROM mimiciv_icu.icustays i JOIN s ON i.hadm_id = s.hadm_id",
            "grain_fanout",
        )
        == "unaggregated_fanout_join_multiplying_rows"
    )
    assert "missing_fhir_reconciliation_tables" in diagnose_silent_error(
        "SELECT COUNT(*) FROM mimiciv_hosp.patients",
        "SELECT COUNT(*) FROM fhir_r4.fhir_patient fp JOIN mimiciv_hosp.patients p "
        "ON fp.mimic_subject_id = p.subject_id",
        "cross_schema_fhir",
    )


def test_analyze_three_arms_and_markdown_report(tmp_path: Path):
    arm0 = tmp_path / "arm0.jsonl"
    arm1 = tmp_path / "arm1.jsonl"
    arm2 = tmp_path / "arm2.jsonl"

    arm0_rows = [
        {
            "question_id": 1,
            "reward": 0.0,
            "predicted_sql": "SELECT COUNT(*) FROM mimiciv_hosp.labevents WHERE itemid = 50931",
        },
        {
            "question_id": 16,
            "reward": 0.0,
            "predicted_sql": (
                "SELECT SUM(amount) FROM mimiciv_icu.inputevents WHERE stay_id = 31269608"
            ),
        },
        {
            "question_id": 31,
            "reward": 1.0,
            "predicted_sql": "SELECT 26;",
        },
    ]
    arm1_rows = [
        {"question_id": 1, "reward": 1.0, "predicted_sql": "SELECT 2973;"},
        {"question_id": 16, "reward": 0.0, "predicted_sql": "SELECT 0;"},
        {"question_id": 31, "reward": 1.0, "predicted_sql": "SELECT 26;"},
    ]
    arm2_rows = [
        {
            "question_id": 1,
            "reward": 1.0,
            "predicted_sql": (
                "SELECT COUNT(*) FROM mimiciv_hosp.labevents le "
                "JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid "
                "WHERE dl.label = 'Glucose' AND dl.fluid = 'Blood'"
            ),
        },
        {
            "question_id": 16,
            "reward": 1.0,
            "predicted_sql": (
                "SELECT ROUND(SUM(amount)::numeric, 2) FROM mimiciv_icu.inputevents "
                "WHERE stay_id = 31269608 AND LOWER(amountuom) = 'ml'"
            ),
        },
        {"question_id": 31, "reward": 1.0, "predicted_sql": "SELECT 26;"},
    ]

    arm0.write_text("\n".join(json.dumps(r) for r in arm0_rows) + "\n", encoding="utf-8")
    arm1.write_text("\n".join(json.dumps(r) for r in arm1_rows) + "\n", encoding="utf-8")
    arm2.write_text("\n".join(json.dumps(r) for r in arm2_rows) + "\n", encoding="utf-8")

    summary = analyze_three_arms(
        control_path=arm0,
        arm1_path=arm1,
        arm2_path=arm2,
        evaluation_path=DATASET_DIR / "evaluation.json",
    )
    assert summary["evaluated_questions"] == 3
    assert summary["arms"]["arm0_schema_only"]["correct"] == 1
    assert summary["arms"]["arm1_auto_compiled"]["correct"] == 2
    assert summary["arms"]["arm2_certified_ontology"]["correct"] == 3
    assert summary["fixed_count"] == 2
    assert summary["broken_count"] == 0
    assert "missing_unit_filter_mixing_ml_and_mg" in summary["silent_errors_prevented_counts"]

    md = render_markdown_report(summary)
    assert "Arm 2: Certified Clinical Ontology" in md
    assert "missing_unit_filter_mixing_ml_and_mg" in md


def test_failure_code_of_handles_nemo_gym_failure_reason_and_kind():
    assert failure_code_of({"failure_kind": None, "failure_reason": "none"}) == ""
    assert failure_code_of({"failure_kind": None, "failure_reason": "no_model_output"}) == (
        "no_model_output"
    )
    assert failure_code_of({"failure_kind": "unknown_error"}) == "unknown_error"
    assert failure_code_of({"failure_code": "no_model_output"}) == "no_model_output"
