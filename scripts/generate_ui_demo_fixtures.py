"""Generate verified live-Postgres cohort presets for the 3-Pane Clinical UI."""

from __future__ import annotations

import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.ontology.pack import load_clinical_pack  # noqa: E402
from scripts.seed_clinical_db import _default_db_url  # noqa: E402

OUT_PATH = ROOT_DIR / "web" / "src" / "data" / "demoPresets.json"


def _json_safe(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    return str(val)


def _query_rows(
    cur: psycopg.Cursor, sql: str
) -> tuple[list[str], list[dict[str, Any]]]:
    cur.execute(sql)
    cols = [d.name for d in cur.description]
    rows = [
        {col: _json_safe(v) for col, v in zip(cols, row)} for row in cur.fetchall()
    ]
    return cols, rows


def _validate_graph_integrity(spec: dict[str, Any]) -> None:
    sql_lower = spec["sql_code"].lower()
    nodes = spec["join_graph"]["nodes"]
    edges = spec["join_graph"]["edges"]
    node_by_id = {n["id"]: n for n in nodes}

    for node in nodes:
        fq = f"{node['schema']}.{node['table']}".lower()
        assert fq in sql_lower, (
            f"Preset {spec['id']!r} graph node {fq!r} is not referenced in sql_code"
        )

    for edge in edges:
        src = node_by_id[edge["from"]]
        tgt = node_by_id[edge["to"]]
        expected_cross = src["schema"] != tgt["schema"]
        assert edge["crossSchema"] is expected_cross, (
            f"Preset {spec['id']!r} edge {edge['from']} -> {edge['to']} "
            f"has crossSchema={edge['crossSchema']}, expected {expected_cross}"
        )


def build_presets() -> dict[str, Any]:
    pack = load_clinical_pack(ROOT_DIR / "ontology" / "clinical_pack.spec.yaml")
    receipt_path = ROOT_DIR / "ontology" / "provenance_receipt.json"
    receipt = (
        json.loads(receipt_path.read_text(encoding="utf-8"))
        if receipt_path.exists()
        else {}
    )
    ontology_sha = next(
        iter((receipt.get("artifacts") or {}).values()),
        "offline-preview",
    )

    terms_by_name = {t["name"]: t for t in pack["terms"]}
    attrs_by_name = {a["name"]: a for a in pack["sql_attributes"]}

    def _defs(term_names: list[str], attr_names: list[str]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tn in term_names:
            t = terms_by_name[tn]
            out.append(
                {
                    "kind": "Term",
                    "name": t["name"],
                    "table": t["target_table"],
                    "grain": t["grain"],
                    "certified": bool(t.get("certified", True)),
                    "description": t["description"].strip(),
                }
            )
        for an in attr_names:
            a = attrs_by_name[an]
            grain_cols = a.get("grain_key") or []
            grain_str = (
                f"1 row per {', '.join(grain_cols)}"
                if grain_cols
                else "stay_id / certified expression"
            )
            out.append(
                {
                    "kind": "SQL Attribute",
                    "name": a["name"],
                    "table": a["target_table"],
                    "grain": grain_str,
                    "certified": bool(a.get("certified", True)),
                    "description": a["description"].strip(),
                }
            )
        return out

    specs = [
        {
            "id": "sepsis-fluid-balance",
            "title": "ICD-Coded Sepsis First-24h Net Fluid Balance",
            "category": "clinical_logic",
            "question": (
                "Show the top 12 ICD-coded Sepsis ICU stays by first-24h net fluid "
                "balance (mL) alongside 28-day mortality status."
            ),
            "silent_trap_avoided": (
                "Filters inputevents to LOWER(amountuom) = 'ml' (excluding 9,728 mg/mcg/units "
                "drug rows), aggregates intake and output in separate stay_id CTEs to prevent "
                "M:N Cartesian fan-out, and explicitly scopes administrative ICD-coded sepsis "
                "(distinct from physiological Sepsis-3 SOFA criteria)."
            ),
            "sql_code": """WITH sepsis_hadms AS (
  SELECT DISTINCT d.hadm_id
  FROM mimiciv_hosp.diagnoses_icd d
  JOIN mimiciv_hosp.d_icd_diagnoses dd
    ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
  WHERE LOWER(dd.long_title) LIKE '%sepsis%'
     OR LOWER(dd.long_title) LIKE '%septic shock%'
),
intake_24h AS (
  SELECT i.stay_id, COALESCE(SUM(ie.amount), 0) AS intake_ml
  FROM mimiciv_icu.icustays i
  LEFT JOIN mimiciv_icu.inputevents ie
    ON i.stay_id = ie.stay_id
   AND LOWER(ie.amountuom) = 'ml'
   AND ie.starttime >= i.intime
   AND ie.starttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
output_24h AS (
  SELECT i.stay_id, COALESCE(SUM(oe.value), 0) AS output_ml
  FROM mimiciv_icu.icustays i
  LEFT JOIN mimiciv_icu.outputevents oe
    ON i.stay_id = oe.stay_id
   AND LOWER(oe.valueuom) = 'ml'
   AND oe.charttime >= i.intime
   AND oe.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
)
SELECT i.stay_id::text AS stay_id,
       ROUND(in24.intake_ml::numeric, 2) AS intake_ml,
       ROUND(out24.output_ml::numeric, 2) AS output_ml,
       ROUND((in24.intake_ml - out24.output_ml)::numeric, 2) AS net_fluid_ml,
       (p.dod IS NOT NULL AND p.dod::timestamp <= i.intime + INTERVAL '28 days') AS died_28d
FROM mimiciv_icu.icustays i
JOIN sepsis_hadms sh ON i.hadm_id = sh.hadm_id
JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id
JOIN intake_24h in24 ON i.stay_id = in24.stay_id
JOIN output_24h out24 ON i.stay_id = out24.stay_id
ORDER BY net_fluid_ml DESC, i.stay_id ASC
LIMIT 12;""",
            "chart": {
                "title": "First-24h Net Fluid Balance by ICD-Coded Sepsis ICU Stay (mL)",
                "xKey": "stay_id",
                "yKey": "net_fluid_ml",
                "unit": "mL",
                "outcomeKey": "died_28d",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "icustays",
                        "schema": "mimiciv_icu",
                        "table": "icustays",
                        "grain": "1 row / stay_id",
                        "role": "Anchor",
                    },
                    {
                        "id": "inputevents",
                        "schema": "mimiciv_icu",
                        "table": "inputevents",
                        "grain": "Pre-agg stay_id (ml)",
                        "role": "Measure",
                    },
                    {
                        "id": "outputevents",
                        "schema": "mimiciv_icu",
                        "table": "outputevents",
                        "grain": "Pre-agg stay_id (ml)",
                        "role": "Measure",
                    },
                    {
                        "id": "diagnoses_icd",
                        "schema": "mimiciv_hosp",
                        "table": "diagnoses_icd",
                        "grain": "DISTINCT hadm_id",
                        "role": "Cohort",
                    },
                    {
                        "id": "d_icd_diagnoses",
                        "schema": "mimiciv_hosp",
                        "table": "d_icd_diagnoses",
                        "grain": "1 row / (code, ver)",
                        "role": "Dictionary",
                    },
                    {
                        "id": "patients",
                        "schema": "mimiciv_hosp",
                        "table": "patients",
                        "grain": "1 row / subject_id",
                        "role": "Outcome",
                    },
                ],
                "edges": [
                    {
                        "from": "inputevents",
                        "to": "icustays",
                        "on": "stay_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "outputevents",
                        "to": "icustays",
                        "on": "stay_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "diagnoses_icd",
                        "to": "d_icd_diagnoses",
                        "on": "icd_code, icd_version",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "diagnoses_icd",
                        "to": "icustays",
                        "on": "hadm_id",
                        "cardinality": "N:1",
                        "crossSchema": True,
                    },
                    {
                        "from": "icustays",
                        "to": "patients",
                        "on": "subject_id",
                        "cardinality": "N:1",
                        "crossSchema": True,
                    },
                ],
            },
            "definitions_used": _defs(
                [
                    "ICU Stay",
                    "ICU Fluid & Medication Input",
                    "ICU Fluid Output",
                    "ICD Diagnosis Event",
                    "ICD Diagnosis Dictionary",
                    "Patient",
                ],
                ["first_24h_net_fluid_balance_ml", "sepsis_icu_cohort_flag"],
            ),
            "control_bug_comparison": {
                "bug_title": "Mixed Drug Units (mg/mcg/units) + M:N Join Fan-Out",
                "naive_sql": """WITH sep AS (
  SELECT DISTINCT d.hadm_id
  FROM mimiciv_hosp.diagnoses_icd d
  JOIN mimiciv_hosp.d_icd_diagnoses dd
    ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
  WHERE LOWER(dd.long_title) LIKE '%sepsis%'
     OR LOWER(dd.long_title) LIKE '%septic shock%'
)
SELECT i.stay_id::text AS stay_id,
       ROUND((COALESCE(SUM(ie.amount), 0) - COALESCE(SUM(oe.value), 0))::numeric, 2)
           AS net_fluid_ml
FROM mimiciv_icu.icustays i
JOIN sep ON i.hadm_id = sep.hadm_id
LEFT JOIN mimiciv_icu.inputevents ie
  ON i.stay_id = ie.stay_id
 AND ie.starttime >= i.intime AND ie.starttime < i.intime + INTERVAL '24 hours'
LEFT JOIN mimiciv_icu.outputevents oe
  ON i.stay_id = oe.stay_id
 AND oe.charttime >= i.intime AND oe.charttime < i.intime + INTERVAL '24 hours'
GROUP BY i.stay_id
ORDER BY net_fluid_ml DESC
LIMIT 12;""",
                "wrong_summary": (
                    "stay_id 39061571 = +275,478.14 mL (275 L in 24h! Sums mg/mcg/units "
                    "medications and multiplies inputevents x outputevents rows)"
                ),
                "certified_summary": (
                    "stay_id 39061571 = +10,283.19 mL (10,843.19 mL mL-only intake minus "
                    "560.00 mL pre-aggregated output)"
                ),
            },
        },
        {
            "id": "vasopressor-nee",
            "title": "Normalized Vasopressor Dose (NEE)",
            "category": "unit_normalization",
            "question": (
                "Compare average Norepinephrine-Equivalent (NEE) dose in mcg/kg/min "
                "and distinct ICU stays across all 5 vasopressors."
            ),
            "silent_trap_avoided": (
                "Vasopressin (itemid 222315) is stored in 'units/hour', unlike catecholamines "
                "in 'mcg/kg/min'. Applies certified (rate / 60.0) * 2.5 Vasopressin and "
                "0.1x Phenylephrine / 0.01x Dopamine NEE conversions."
            ),
            "sql_code": """SELECT di.label AS vasopressor,
       MAX(ie.rateuom) AS raw_rate_unit,
       COUNT(DISTINCT ie.stay_id) AS distinct_stays,
       ROUND(AVG(
           CASE
               WHEN ie.itemid IN (221906, 221289) THEN ie.rate
               WHEN ie.itemid = 221749 THEN ie.rate * 0.1
               WHEN ie.itemid = 221662 THEN ie.rate * 0.01
               WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5
           END
       )::numeric, 4) AS avg_nee_mcg_kg_min
FROM mimiciv_icu.inputevents ie
JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
WHERE ie.itemid IN (221906, 221289, 221749, 221662, 222315)
  AND ie.rate IS NOT NULL
GROUP BY di.label
ORDER BY avg_nee_mcg_kg_min DESC, di.label ASC;""",
            "chart": {
                "title": "Mean NEE Vasopressor Dose (mcg/kg/min)",
                "xKey": "vasopressor",
                "yKey": "avg_nee_mcg_kg_min",
                "unit": "mcg/kg/min",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "inputevents",
                        "schema": "mimiciv_icu",
                        "table": "inputevents",
                        "grain": "many / stay_id",
                        "role": "Measure",
                    },
                    {
                        "id": "d_items",
                        "schema": "mimiciv_icu",
                        "table": "d_items",
                        "grain": "1 row / itemid",
                        "role": "Dictionary",
                    },
                ],
                "edges": [
                    {
                        "from": "inputevents",
                        "to": "d_items",
                        "on": "itemid",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    }
                ],
            },
            "definitions_used": _defs(
                ["ICU Fluid & Medication Input", "ICU Item Dictionary"],
                ["normalized_vasopressor_nee_mcg_kg_min"],
            ),
            "control_bug_comparison": {
                "bug_title": "Unconverted Vasopressin (units/hr) & Unscaled Catecholamines",
                "naive_sql": """SELECT di.label AS vasopressor,
       COUNT(DISTINCT ie.stay_id) AS distinct_stays,
       ROUND(AVG(ie.rate)::numeric, 4) AS raw_avg_rate
FROM mimiciv_icu.inputevents ie
JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
WHERE ie.itemid IN (221906, 221289, 221749, 221662, 222315)
  AND ie.rate IS NOT NULL
GROUP BY di.label
ORDER BY raw_avg_rate DESC, di.label ASC;""",
                "wrong_summary": (
                    "Ranks Dopamine #1 (3.4124) & Vasopressin #2 (2.2516 units/hr) — "
                    "12x-18x above Norepinephrine (0.1891)"
                ),
                "certified_summary": (
                    "Ranks Norepinephrine #1 (0.1891 mcg/kg/min), Phenylephrine #2 (0.1413), "
                    "Vasopressin #3 (0.0938), Dopamine #5 (0.0341)"
                ),
            },
        },
        {
            "id": "kdigo-aki-los",
            "title": "KDIGO Creatinine AKI vs ICU Length of Stay",
            "category": "clinical_logic",
            "question": (
                "Compare stay count and mean ICU length of stay (days) between ICU stays "
                "meeting KDIGO creatinine AKI Stage >= 1 and non-AKI stays."
            ),
            "silent_trap_avoided": (
                "Joins labevents on subject_id + [intime - 7d, outtime] instead of hadm_id so "
                "pre-admission outpatient baseline creatinine values (where hadm_id IS NULL) "
                "are captured in forward-looking 48h/7d KDIGO windows."
            ),
            "sql_code": """WITH cr_win AS (
  SELECT i.stay_id, i.los, le.valuenum,
         MIN(le.valuenum) OVER (
             PARTITION BY i.stay_id ORDER BY le.charttime
             RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW
         ) AS base_7d,
         MIN(le.valuenum) OVER (
             PARTITION BY i.stay_id ORDER BY le.charttime
             RANGE BETWEEN INTERVAL '48 hours' PRECEDING AND CURRENT ROW
         ) AS min_48h
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.labevents le
    ON i.subject_id = le.subject_id
   AND le.itemid = 50912
   AND le.valuenum IS NOT NULL
   AND le.charttime >= i.intime - INTERVAL '7 days'
   AND le.charttime <= COALESCE(i.outtime, i.intime + INTERVAL '30 days')
),
flags AS (
  SELECT stay_id,
         MAX(los) AS los,
         BOOL_OR((valuenum - min_48h) >= 0.3 OR valuenum >= 1.5 * base_7d) AS aki_flag
  FROM cr_win
  GROUP BY stay_id
)
SELECT CASE WHEN aki_flag THEN 'KDIGO AKI Stage >= 1' ELSE 'No KDIGO AKI' END AS aki_status,
       COUNT(*) AS stay_count,
       ROUND(AVG(los)::numeric, 2) AS avg_los_days
FROM flags
GROUP BY aki_flag
ORDER BY aki_flag DESC;""",
            "chart": {
                "title": "Mean ICU Length of Stay by KDIGO Creatinine AKI Status (Days)",
                "xKey": "aki_status",
                "yKey": "avg_los_days",
                "unit": "days",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "icustays",
                        "schema": "mimiciv_icu",
                        "table": "icustays",
                        "grain": "1 row / stay_id",
                        "role": "Anchor",
                    },
                    {
                        "id": "labevents",
                        "schema": "mimiciv_hosp",
                        "table": "labevents",
                        "grain": "subject_id + 7d window",
                        "role": "Measure",
                    },
                ],
                "edges": [
                    {
                        "from": "labevents",
                        "to": "icustays",
                        "on": "subject_id + charttime",
                        "cardinality": "N:1",
                        "crossSchema": True,
                    }
                ],
            },
            "definitions_used": _defs(
                ["ICU Stay", "Laboratory Event"],
                ["kdigo_creatinine_aki_flag"],
            ),
            "control_bug_comparison": {
                "bug_title": "Undirected Stay MAX-MIN Spread + Missing 7d Pre-ICU Baseline",
                "naive_sql": """WITH stay_cr AS (
  SELECT i.stay_id, i.los,
         (MAX(le.valuenum) - MIN(le.valuenum) >= 0.3
          OR MAX(le.valuenum) >= 1.5 * MIN(le.valuenum)) AS aki_flag
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.labevents le ON i.hadm_id = le.hadm_id
  WHERE le.itemid = 50912
    AND le.valuenum IS NOT NULL
    AND le.charttime BETWEEN i.intime AND i.outtime
  GROUP BY i.stay_id, i.los
)
SELECT aki_flag, COUNT(*) AS stay_count, ROUND(AVG(los)::numeric, 2) AS avg_los_days
FROM stay_cr
GROUP BY aki_flag
ORDER BY aki_flag DESC;""",
                "wrong_summary": (
                    "Flags 55 AKI stays (6.15d LOS) — misclassifies post-peak creatinine "
                    "recovery drops as acute rises and drops outpatient hadm_id IS NULL labs"
                ),
                "certified_summary": (
                    "Flags 48 true KDIGO AKI stays (6.56d LOS) vs 86 non-AKI stays (2.09d LOS) "
                    "using causal 48h/7d rolling windows"
                ),
            },
        },
        {
            "id": "fhir-ed-shock-index",
            "title": "Cross-Schema ED Triage Shock Index (FHIR -> ICU)",
            "category": "cross_schema_fhir",
            "question": (
                "List the top 12 ICU stays by ED triage Shock Index (LOINC Heart Rate 8867-4 / "
                "Systolic BP 8480-6) bridging FHIR R4 ED vitals to ICU stays."
            ),
            "silent_trap_avoided": (
                "Resolves multi-ED-per-admission fan-out (hadm_id 29079034 / stay_id 39553978) "
                "via ed_admitting_encounter_to_icu_bridge (DISTINCT ON mimic_hadm_id prioritizing "
                "discharge_disposition = 'ADMITTED') for strict 69/69 unique stay_id grain."
            ),
            "sql_code": """WITH ed_admitting AS (
  SELECT DISTINCT ON (fe.mimic_hadm_id)
         fe.mimic_hadm_id AS hadm_id,
         fed.fhir_id AS ed_encounter_fhir_id,
         fed.admit_source
  FROM fhir_r4.fhir_encounter fe
  JOIN fhir_r4.fhir_encounter_ed fed
    ON fed.part_of_encounter_fhir_id = fe.fhir_id
  WHERE fe.mimic_hadm_id IS NOT NULL
  ORDER BY fe.mimic_hadm_id,
           (fed.discharge_disposition = 'ADMITTED') DESC,
           fed.period_start DESC,
           fed.fhir_id ASC
),
ed_hr AS (
  SELECT encounter_fhir_id, AVG(value_num) AS mean_hr
  FROM fhir_r4.fhir_observation_vitals_ed
  WHERE loinc_code = '8867-4' AND value_num > 0
  GROUP BY encounter_fhir_id
),
ed_sbp AS (
  SELECT encounter_fhir_id, AVG(value_num) AS mean_sbp
  FROM fhir_r4.fhir_observation_vitals_ed
  WHERE loinc_code = '8480-6' AND value_num > 0
  GROUP BY encounter_fhir_id
)
SELECT i.stay_id::text AS stay_id,
       i.first_careunit,
       ea.admit_source,
       ROUND(hr.mean_hr::numeric, 1) AS ed_mean_hr,
       ROUND(sbp.mean_sbp::numeric, 1) AS ed_mean_sbp,
       ROUND((hr.mean_hr / sbp.mean_sbp)::numeric, 2) AS ed_shock_index
FROM mimiciv_icu.icustays i
JOIN ed_admitting ea ON i.hadm_id = ea.hadm_id
JOIN ed_hr hr ON hr.encounter_fhir_id = ea.ed_encounter_fhir_id
JOIN ed_sbp sbp ON sbp.encounter_fhir_id = ea.ed_encounter_fhir_id
ORDER BY ed_shock_index DESC, i.stay_id ASC
LIMIT 12;""",
            "chart": {
                "title": "Top 12 ICU Stays by FHIR R4 Admitting ED Shock Index",
                "xKey": "stay_id",
                "yKey": "ed_shock_index",
                "unit": "HR/SBP",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "fhir_observation_vitals_ed",
                        "schema": "fhir_r4",
                        "table": "fhir_observation_vitals_ed",
                        "grain": "LOINC 8867-4 & 8480-6",
                        "role": "FHIR Source",
                    },
                    {
                        "id": "fhir_encounter_ed",
                        "schema": "fhir_r4",
                        "table": "fhir_encounter_ed",
                        "grain": "DISTINCT admitting ED",
                        "role": "Bridge",
                    },
                    {
                        "id": "fhir_encounter",
                        "schema": "fhir_r4",
                        "table": "fhir_encounter",
                        "grain": "1 row / hadm_id",
                        "role": "Cross-Schema Bridge",
                    },
                    {
                        "id": "icustays",
                        "schema": "mimiciv_icu",
                        "table": "icustays",
                        "grain": "1 row / stay_id",
                        "role": "Anchor",
                    },
                ],
                "edges": [
                    {
                        "from": "fhir_observation_vitals_ed",
                        "to": "fhir_encounter_ed",
                        "on": "encounter_fhir_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "fhir_encounter_ed",
                        "to": "fhir_encounter",
                        "on": "part_of_encounter_fhir_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "fhir_encounter",
                        "to": "icustays",
                        "on": "mimic_hadm_id = hadm_id",
                        "cardinality": "1:N",
                        "crossSchema": True,
                    },
                ],
            },
            "definitions_used": _defs(
                [
                    "FHIR ED Vital Signs Observation",
                    "FHIR Emergency Department Encounter",
                    "FHIR Hospital Encounter",
                    "ICU Stay",
                ],
                [
                    "ed_to_icu_triage_shock_index",
                    "ed_admitting_encounter_to_icu_bridge",
                ],
            ),
            "control_bug_comparison": {
                "bug_title": "Multi-ED-per-Admission Fan-Out (Duplicate stay_id Rows)",
                "naive_sql": """WITH ed_hr AS (
  SELECT encounter_fhir_id, AVG(value_num) AS mean_hr
  FROM fhir_r4.fhir_observation_vitals_ed
  WHERE loinc_code = '8867-4' AND value_num > 0
  GROUP BY encounter_fhir_id
),
ed_sbp AS (
  SELECT encounter_fhir_id, AVG(value_num) AS mean_sbp
  FROM fhir_r4.fhir_observation_vitals_ed
  WHERE loinc_code = '8480-6' AND value_num > 0
  GROUP BY encounter_fhir_id
)
SELECT i.stay_id::text AS stay_id,
       fed.discharge_disposition,
       ROUND((hr.mean_hr / sbp.mean_sbp)::numeric, 2) AS ed_shock_index
FROM mimiciv_icu.icustays i
JOIN fhir_r4.fhir_encounter fe ON i.hadm_id = fe.mimic_hadm_id
JOIN fhir_r4.fhir_encounter_ed fed ON fed.part_of_encounter_fhir_id = fe.fhir_id
JOIN ed_hr hr ON hr.encounter_fhir_id = fed.fhir_id
JOIN ed_sbp sbp ON sbp.encounter_fhir_id = fed.fhir_id
ORDER BY ed_shock_index DESC, i.stay_id ASC
LIMIT 12;""",
                "wrong_summary": (
                    "Emits 70 rows for 69 unique ICU stays — stay_id 39553978 is counted "
                    "twice (SI 1.08 from prior 'HOME' ED visit and 1.00 from 'ADMITTED' visit)"
                ),
                "certified_summary": (
                    "Emits 69/69 unique stay_ids — binds stay_id 39553978 strictly to its "
                    "'ADMITTED' ED encounter (SI = 1.00)"
                ),
            },
        },
        {
            "id": "mortality-fanout-audit",
            "title": "Patient vs Stay Grain & Care-Unit Audit",
            "category": "grain_fanout",
            "question": (
                "Report ICU stay count, unique patients, and mean LOS by first_careunit "
                "without multi-stay patient duplication."
            ),
            "silent_trap_avoided": (
                "Separates COUNT(*) stay_count (140 total stays) from COUNT(DISTINCT subject_id) "
                "because 26 patients have multiple ICU stays; prevents stay-level vs "
                "patient-level denominator inflation across ICU care units."
            ),
            "sql_code": """SELECT first_careunit,
       COUNT(*) AS stay_count,
       COUNT(DISTINCT subject_id) AS distinct_patient_count,
       ROUND(AVG(los)::numeric, 2) AS mean_stay_los_days
FROM mimiciv_icu.icustays
GROUP BY first_careunit
ORDER BY stay_count DESC, first_careunit ASC;""",
            "chart": {
                "title": "ICU Stay Volume by Initial Care Unit (140 Stays / 100 Patients)",
                "xKey": "first_careunit",
                "yKey": "stay_count",
                "unit": "stays",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "icustays",
                        "schema": "mimiciv_icu",
                        "table": "icustays",
                        "grain": "1 row / stay_id",
                        "role": "Anchor",
                    }
                ],
                "edges": [],
            },
            "definitions_used": _defs(
                ["ICU Stay"],
                ["patient_first_stay_28d_mortality", "icu_30d_readmission_flag"],
            ),
            "control_bug_comparison": {
                "bug_title": "Stay-Grain vs Patient-Grain Denominator Conflation",
                "naive_sql": """SELECT first_careunit,
       COUNT(*) AS stay_count,
       COUNT(subject_id) AS unguarded_patient_count,
       ROUND(AVG(los)::numeric, 2) AS mean_stay_los_days
FROM mimiciv_icu.icustays
GROUP BY first_careunit
ORDER BY stay_count DESC, first_careunit ASC;""",
                "wrong_summary": (
                    "Reports 31 MICU 'patients' (140 total across units), double-counting "
                    "readmitted ICU patients (same trap inflates 28d deaths from 14 to 24)"
                ),
                "certified_summary": (
                    "Separates 31 MICU stays across 27 distinct patients (140 stays across "
                    "100 unique patients database-wide)"
                ),
            },
        },
        {
            "id": "invasive-vent-duration",
            "title": "Invasive Mechanical Ventilation Duration",
            "category": "cryptic_lookup",
            "question": (
                "List the top 12 ICU stays by total Invasive Ventilation duration (hours) "
                "from procedureevents."
            ),
            "silent_trap_avoided": (
                "Resolves 'Invasive Ventilation' via d_items (itemid 225792, 60 stays) instead "
                "of wildcard '%ventilation%' matching that conflates Non-invasive Ventilation "
                "(225794, 8 stays) or Intubation point events (224385)."
            ),
            "sql_code": """SELECT pe.stay_id::text AS stay_id,
       ROUND(SUM(EXTRACT(EPOCH FROM (pe.endtime - pe.starttime)) / 3600.0)::numeric, 2)
           AS invasive_vent_hours
FROM mimiciv_icu.procedureevents pe
JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
WHERE di.label = 'Invasive Ventilation'
  AND pe.stay_id IS NOT NULL
  AND pe.endtime > pe.starttime
GROUP BY pe.stay_id
ORDER BY invasive_vent_hours DESC, pe.stay_id ASC
LIMIT 12;""",
            "chart": {
                "title": "Top 12 ICU Stays by Invasive Ventilation Duration (Hours)",
                "xKey": "stay_id",
                "yKey": "invasive_vent_hours",
                "unit": "hours",
            },
            "join_graph": {
                "nodes": [
                    {
                        "id": "procedureevents",
                        "schema": "mimiciv_icu",
                        "table": "procedureevents",
                        "grain": "timed intervals / stay_id",
                        "role": "Measure",
                    },
                    {
                        "id": "d_items",
                        "schema": "mimiciv_icu",
                        "table": "d_items",
                        "grain": "itemid 225792",
                        "role": "Dictionary",
                    },
                ],
                "edges": [
                    {
                        "from": "procedureevents",
                        "to": "d_items",
                        "on": "itemid",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    }
                ],
            },
            "definitions_used": _defs(
                ["ICU Procedure Event", "ICU Item Dictionary"],
                ["invasive_ventilation_duration_hours"],
            ),
            "control_bug_comparison": {
                "bug_title": "Wildcard Dictionary Lookup Mixing Non-Invasive & Invasive Vent",
                "naive_sql": """SELECT pe.stay_id::text AS stay_id,
       ROUND(SUM(EXTRACT(EPOCH FROM (pe.endtime - pe.starttime)) / 3600.0)::numeric, 2)
           AS vent_hours
FROM mimiciv_icu.procedureevents pe
JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
WHERE LOWER(di.label) LIKE '%ventilation%'
  AND pe.stay_id IS NOT NULL
  AND pe.endtime > pe.starttime
GROUP BY pe.stay_id
ORDER BY vent_hours DESC, pe.stay_id ASC
LIMIT 12;""",
                "wrong_summary": (
                    "Matches 66 stays / 4,996.62 total hours by mixing Non-invasive "
                    "Ventilation (BiPAP/CPAP itemid 225794) into invasive ventilator hours"
                ),
                "certified_summary": (
                    "Isolates 60 invasively ventilated ICU stays / 4,810.83 total hours "
                    "via exact d_items itemid 225792 ('Invasive Ventilation')"
                ),
            },
        },
    ]

    presets_out: list[dict[str, Any]] = []
    with psycopg.connect(_default_db_url()) as conn, conn.cursor() as cur:
        for spec in specs:
            _validate_graph_integrity(spec)
            cols, rows = _query_rows(cur, spec["sql_code"])
            assert rows, f"Preset {spec['id']} returned 0 rows"
            # Verify naive control comparison SQL executes cleanly against chartspec_clinical
            cmp_obj = spec.get("control_bug_comparison")
            if cmp_obj:
                _, naive_rows = _query_rows(cur, cmp_obj["naive_sql"])
                assert naive_rows, f"Preset {spec['id']} naive_sql returned 0 rows"
            presets_out.append(
                {
                    **spec,
                    "columns": cols,
                    "rows": rows,
                    "row_count": len(rows),
                    "ontology_sha256": ontology_sha,
                }
            )

    bundle = {
        "generated_from": "chartspec_clinical (MIMIC-IV Demo v2.2 + MIMIC-IV FHIR Demo v2.1.0)",
        "ontology_sha256": ontology_sha,
        "presets": presets_out,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(presets_out)} live-verified UI presets -> {OUT_PATH}")
    return bundle


if __name__ == "__main__":
    build_presets()
