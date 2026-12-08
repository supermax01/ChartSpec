"""Unit tests for the standalone Zero-Docker Clinical SQL Linter (`chartspec.drift.linter`)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from chartspec.drift.linter import LintReport, lint_clinical_sql, lint_sql_file
from chartspec.ontology.pack import load_clinical_pack

ROOT_DIR = Path(__file__).resolve().parent.parent
BASE_SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"
SEPSIS3_SPEC_PATH = ROOT_DIR / "ontology" / "packs" / "sepsis3_sofa.spec.yaml"


def _rule_ids(report: LintReport) -> set[str]:
    return {f.rule_id for f in report.findings}


def test_unit_001_case_sensitive_uom_literals() -> None:
    bad_ml = (
        "SELECT stay_id, SUM(amount) AS intake_ml "
        "FROM mimiciv_icu.inputevents "
        "WHERE amountuom = 'mL' GROUP BY stay_id"
    )
    rep_bad = lint_clinical_sql(bad_ml)
    assert rep_bad.passed is False
    assert "UNIT-001" in _rule_ids(rep_bad)

    bad_upper = (
        "SELECT stay_id, SUM(value) AS out_ml "
        "FROM mimiciv_icu.outputevents "
        "WHERE valueuom IN ('ML', 'mL') GROUP BY stay_id"
    )
    rep_upper = lint_clinical_sql(bad_upper)
    assert rep_upper.passed is False
    assert "UNIT-001" in _rule_ids(rep_upper)

    good = (
        "SELECT stay_id, SUM(amount) AS intake_ml "
        "FROM mimiciv_icu.inputevents "
        "WHERE LOWER(amountuom) = 'ml' GROUP BY stay_id"
    )
    rep_good = lint_clinical_sql(good)
    assert rep_good.passed is True
    assert "UNIT-001" not in _rule_ids(rep_good)


def test_unit_002_sum_inputevents_amount_without_amountuom_filter() -> None:
    bad = (
        "SELECT stay_id, SUM(amount) AS total_amount "
        "FROM mimiciv_icu.inputevents GROUP BY stay_id"
    )
    rep_bad = lint_clinical_sql(bad)
    assert rep_bad.passed is False
    assert "UNIT-002" in _rule_ids(rep_bad)

    good_where = (
        "SELECT stay_id, SUM(amount) AS total_ml "
        "FROM mimiciv_icu.inputevents "
        "WHERE LOWER(amountuom) = 'ml' GROUP BY stay_id"
    )
    assert lint_clinical_sql(good_where).passed is True

    good_inline_case = (
        "SELECT stay_id, "
        "SUM(CASE WHEN LOWER(amountuom) = 'ml' THEN amount ELSE 0 END) AS total_ml "
        "FROM mimiciv_icu.inputevents GROUP BY stay_id"
    )
    assert lint_clinical_sql(good_inline_case).passed is True


def test_unit_003_vasopressor_nee_rules() -> None:
    # Missing Vasopressin 222315
    missing_vaso = """
    SELECT stay_id,
           AVG(CASE
               WHEN itemid IN (221906, 221289) THEN rate
               WHEN itemid = 221749 THEN rate * 0.1
               WHEN itemid = 221662 THEN rate * 0.01
           END) AS nee
    FROM mimiciv_icu.inputevents
    WHERE itemid IN (221906, 221289, 221749, 221662)
    GROUP BY stay_id
    """
    assert "UNIT-003" in _rule_ids(lint_clinical_sql(missing_vaso))

    # Vasopressin 222315 without / 60.0 * 2.5
    bad_vaso_scale = """
    SELECT stay_id,
           AVG(CASE
               WHEN itemid IN (221906, 221289) THEN rate
               WHEN itemid = 221749 THEN rate * 0.1
               WHEN itemid = 221662 THEN rate * 0.01
               WHEN itemid = 222315 THEN rate * 2.5
           END) AS nee
    FROM mimiciv_icu.inputevents
    WHERE itemid IN (221906, 221289, 221749, 221662, 222315)
    GROUP BY stay_id
    """
    assert "UNIT-003" in _rule_ids(lint_clinical_sql(bad_vaso_scale))

    # Phenylephrine 221749 missing * 0.1 and Dopamine 221662 missing * 0.01
    bad_phenyl_dopa = """
    SELECT stay_id,
           AVG(CASE
               WHEN itemid IN (221906, 221289) THEN rate
               WHEN itemid = 221749 THEN rate
               WHEN itemid = 221662 THEN rate
               WHEN itemid = 222315 THEN (rate / 60.0) * 2.5
           END) AS nee
    FROM mimiciv_icu.inputevents
    GROUP BY stay_id
    """
    assert "UNIT-003" in _rule_ids(lint_clinical_sql(bad_phenyl_dopa))

    good_nee = """
    SELECT stay_id,
           AVG(CASE
               WHEN itemid IN (221906, 221289) THEN rate
               WHEN itemid = 221749 THEN rate * 0.1
               WHEN itemid = 221662 THEN rate * 0.01
               WHEN itemid = 222315 THEN (rate / 60.0) * 2.5
           END) AS nee
    FROM mimiciv_icu.inputevents
    WHERE itemid IN (221906, 221289, 221749, 221662, 222315)
    GROUP BY stay_id
    """
    rep_good = lint_clinical_sql(good_nee)
    assert rep_good.passed is True
    assert "UNIT-003" not in _rule_ids(rep_good)


def test_clin_001_002_003_rules() -> None:
    # CLIN-001: labevents joined on hadm_id with creatinine 50912
    bad_clin1 = """
    SELECT i.stay_id, MAX(le.valuenum) AS max_cr
    FROM mimiciv_icu.icustays i
    JOIN mimiciv_hosp.labevents le
      ON i.hadm_id = le.hadm_id AND le.itemid = 50912
    GROUP BY i.stay_id
    """
    rep_c1 = lint_clinical_sql(bad_clin1)
    assert rep_c1.passed is False
    assert "CLIN-001" in _rule_ids(rep_c1)

    good_clin1 = """
    SELECT i.stay_id, MAX(le.valuenum) AS max_cr
    FROM mimiciv_icu.icustays i
    JOIN mimiciv_hosp.labevents le
      ON i.subject_id = le.subject_id AND le.itemid = 50912
    GROUP BY i.stay_id
    """
    assert lint_clinical_sql(good_clin1).passed is True

    # CLIN-002: d_icd_diagnoses missing icd_version
    bad_clin2 = """
    SELECT d.hadm_id, dd.long_title
    FROM mimiciv_hosp.diagnoses_icd d
    JOIN mimiciv_hosp.d_icd_diagnoses dd
      ON d.icd_code = dd.icd_code
    """
    rep_c2 = lint_clinical_sql(bad_clin2)
    assert rep_c2.passed is False
    assert "CLIN-002" in _rule_ids(rep_c2)

    good_clin2 = """
    SELECT d.hadm_id, dd.long_title
    FROM mimiciv_hosp.diagnoses_icd d
    JOIN mimiciv_hosp.d_icd_diagnoses dd
      ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
    """
    assert lint_clinical_sql(good_clin2).passed is True

    # CLIN-003 (warning): chartevents 225668 without labevents 50813
    warn_clin3 = """
    SELECT stay_id, MAX(valuenum) AS bedside_lactate
    FROM mimiciv_icu.chartevents
    WHERE itemid = 225668
    GROUP BY stay_id
    """
    rep_c3 = lint_clinical_sql(warn_clin3)
    assert rep_c3.passed is True  # warning only
    assert rep_c3.warning_count >= 1
    assert "CLIN-003" in _rule_ids(rep_c3)

    good_clin3 = """
    SELECT i.stay_id, MAX(le.valuenum) AS lab_lactate, MAX(ce.valuenum) AS bedside_lactate
    FROM mimiciv_icu.icustays i
    LEFT JOIN mimiciv_hosp.labevents le ON i.subject_id = le.subject_id AND le.itemid = 50813
    LEFT JOIN mimiciv_icu.chartevents ce ON i.stay_id = ce.stay_id AND ce.itemid = 225668
    GROUP BY i.stay_id
    """
    assert "CLIN-003" not in _rule_ids(lint_clinical_sql(good_clin3))


def test_grain_001_002_003_rules() -> None:
    # GRAIN-001: direct co-join of inputevents and outputevents
    bad_g1 = """
    SELECT ie.stay_id, SUM(ie.amount) AS in_ml, SUM(oe.value) AS out_ml
    FROM mimiciv_icu.inputevents ie
    JOIN mimiciv_icu.outputevents oe ON ie.stay_id = oe.stay_id
    WHERE LOWER(ie.amountuom) = 'ml' AND LOWER(oe.valueuom) = 'ml'
    GROUP BY ie.stay_id
    """
    rep_g1 = lint_clinical_sql(bad_g1)
    assert rep_g1.passed is False
    assert "GRAIN-001" in _rule_ids(rep_g1)

    # GRAIN-002 (warning): COUNT(*) on microbiologyevents
    warn_g2 = (
        "SELECT subject_id, COUNT(*) AS n "
        "FROM mimiciv_hosp.microbiologyevents GROUP BY subject_id"
    )
    rep_g2 = lint_clinical_sql(warn_g2)
    assert rep_g2.passed is True
    assert "GRAIN-002" in _rule_ids(rep_g2)

    good_g2 = (
        "SELECT subject_id, COUNT(DISTINCT (micro_specimen_id, isolate_num)) AS n "
        "FROM mimiciv_hosp.microbiologyevents GROUP BY subject_id"
    )
    assert "GRAIN-002" not in _rule_ids(lint_clinical_sql(good_g2))

    # GRAIN-003 (warning): outer SELECT *
    warn_g3 = "SELECT * FROM mimiciv_icu.icustays"
    rep_g3 = lint_clinical_sql(warn_g3)
    assert rep_g3.passed is True
    assert "GRAIN-003" in _rule_ids(rep_g3)


def test_phi_001_strict_and_non_strict_modes() -> None:
    for col, tbl in [
        ("dod", "mimiciv_hosp.patients"),
        ("deathtime", "mimiciv_hosp.admissions"),
        ("birth_date", "fhir_r4.fhir_patient"),
        ("edregtime", "mimiciv_hosp.admissions"),
        ("edouttime", "mimiciv_hosp.admissions"),
    ]:
        sql = f"SELECT subject_id, {col} FROM {tbl}"
        rep_strict = lint_clinical_sql(sql, strict_phi=True)
        assert rep_strict.passed is False
        assert rep_strict.error_count == 1
        assert "PHI-001" in _rule_ids(rep_strict)

        rep_relaxed = lint_clinical_sql(sql, strict_phi=False)
        assert rep_relaxed.passed is True
        assert rep_relaxed.warning_count == 1
        assert "PHI-001" in _rule_ids(rep_relaxed)

    # Derived boolean predicate using dod is allowed
    safe_sql = (
        "SELECT subject_id, (dod IS NOT NULL) AS deceased_flag "
        "FROM mimiciv_hosp.patients"
    )
    rep_safe = lint_clinical_sql(safe_sql, strict_phi=True)
    assert rep_safe.passed is True
    assert "PHI-001" not in _rule_ids(rep_safe)


@pytest.mark.parametrize(
    "bad_sql",
    [
        "INSERT INTO mimiciv_icu.icustays (stay_id) VALUES (1)",
        "UPDATE mimiciv_icu.icustays SET los = 0 WHERE stay_id = 1",
        "DELETE FROM mimiciv_hosp.patients WHERE subject_id = 1",
        "DROP TABLE mimiciv_icu.icustays",
        "ALTER TABLE mimiciv_icu.icustays ADD COLUMN x INT",
        "TRUNCATE TABLE mimiciv_icu.icustays",
        "CREATE TABLE tmp_x (id INT)",
        "   ",
        "SELECT FROM WHERE",
    ],
)
def test_safety_001_blocks_non_readonly_and_invalid_sql(bad_sql: str) -> None:
    rep = lint_clinical_sql(bad_sql)
    assert rep.passed is False
    assert "SAFETY-001" in _rule_ids(rep)


def test_lint_sql_file_and_sarif_text_dict_outputs(tmp_path: Path) -> None:
    sql_file = tmp_path / "bad_query.sql"
    sql_file.write_text(
        "SELECT * FROM mimiciv_hosp.patients WHERE subject_id = 10004235;\n",
        encoding="utf-8",
    )
    rep = lint_sql_file(sql_file)
    assert rep.passed is False
    assert {"GRAIN-003", "PHI-001"}.issubset(_rule_ids(rep))

    as_dict = rep.to_dict()
    assert as_dict["passed"] is False
    assert as_dict["error_count"] >= 1
    assert as_dict["warning_count"] >= 1

    text = rep.to_text()
    assert "[FAIL]" in text
    assert "PHI-001" in text

    sarif = rep.to_sarif()
    assert sarif["version"] == "2.1.0"
    assert "$schema" in sarif
    assert len(sarif["runs"]) == 1
    run = sarif["runs"][0]
    assert run["tool"]["driver"]["name"] == "chartspec-sql-linter"
    assert len(run["results"]) == len(rep.findings)
    assert {r["ruleId"] for r in run["results"]} == _rule_ids(rep)
    # Must serialize to valid JSON cleanly
    roundtrip = json.loads(json.dumps(sarif))
    assert roundtrip["version"] == "2.1.0"


def test_all_14_certified_pack_sql_attributes_pass_linter_with_zero_errors() -> None:
    base_pack = load_clinical_pack(BASE_SPEC_PATH)
    sepsis_pack = load_clinical_pack(SEPSIS3_SPEC_PATH)
    all_attrs = list(base_pack["sql_attributes"]) + list(sepsis_pack["sql_attributes"])
    assert len(all_attrs) == 14

    for attr in all_attrs:
        report = lint_clinical_sql(attr["expression"], source=attr["name"])
        assert report.error_count == 0, f"{attr['name']} failed lint:\n{report.to_text()}"
        assert report.passed is True
