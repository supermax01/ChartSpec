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

from chartspec.ontology.pack import load_clinical_pack_with_addons  # noqa: E402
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
    pack = load_clinical_pack_with_addons(
        ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
        ["sepsis3_sofa"],
    )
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
            "id": "sepsis3-vs-icd-sepsis",
            "title": "Physiological Sepsis-3 (SOFA >= 2) vs ICD-Coded Sepsis",
            "category": "clinical_logic",
            "question": (
                "Compare physiological Sepsis-3 (first-24h 6-organ SOFA >= 2 + Seymour "
                "[-24h, +72h] suspected infection) against administrative ICD-coded sepsis "
                "across all 140 ICU stays."
            ),
            "silent_trap_avoided": (
                "Scores all 6 SOFA organ systems (normalizing FiO2 21..100 -> 0.21..1.0, "
                "filtering MAP 220052 artifacts 1..300 mmHg, converting Vasopressin/Phenylephrine "
                "NEE, summing GCS 220739/223900/223901, subtracting GU irrigant 227488) and pairs "
                "systemic IV/PO antibiotics with cultures in [-24h, +72h] — uncovering 83 "
                "physiological Sepsis-3 stays vs 26 ICD-coded stays (59 under-coded Sepsis-3 "
                "stays missed by billing codes)."
            ),
            "sql_code": """WITH fio2_24h AS (
  SELECT i.stay_id,
         MAX(CASE WHEN ce.valuenum > 1.0 THEN ce.valuenum / 100.0 ELSE ce.valuenum END) AS max_fio2
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.chartevents ce
    ON i.stay_id = ce.stay_id AND ce.itemid = 223835
   AND ce.valuenum > 0 AND ce.valuenum <= 100
   AND ce.charttime >= i.intime AND ce.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
vent_24h AS (
  SELECT DISTINCT i.stay_id
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.procedureevents pe
    ON i.stay_id = pe.stay_id AND pe.itemid IN (225792, 225794)
   AND pe.starttime < i.intime + INTERVAL '24 hours'
   AND COALESCE(pe.endtime, pe.starttime) >= i.intime
),
pao2_24h AS (
  SELECT i.stay_id, MIN(le.valuenum) AS min_pao2
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.labevents le
    ON i.subject_id = le.subject_id AND le.itemid = 50821 AND le.valuenum > 0
   AND le.charttime >= i.intime - INTERVAL '6 hours'
   AND le.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
spo2_24h AS (
  SELECT i.stay_id, MIN(ce.valuenum) AS min_spo2
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.chartevents ce
    ON i.stay_id = ce.stay_id AND ce.itemid = 220277
   AND ce.valuenum > 0 AND ce.valuenum <= 97
   AND ce.charttime >= i.intime AND ce.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
coag_liver_renal_labs AS (
  SELECT i.stay_id,
         MIN(CASE WHEN le.itemid = 51265 AND le.valuenum > 0 THEN le.valuenum END)
           AS min_platelets,
         MAX(CASE WHEN le.itemid = 50885 AND le.valuenum >= 0 THEN le.valuenum END)
           AS max_bilirubin,
         MAX(CASE WHEN le.itemid = 50912 AND le.valuenum > 0 THEN le.valuenum END)
           AS max_creatinine
  FROM mimiciv_icu.icustays i
  LEFT JOIN mimiciv_hosp.labevents le
    ON i.subject_id = le.subject_id AND le.itemid IN (51265, 50885, 50912)
   AND le.valuenum IS NOT NULL
   AND le.charttime >= i.intime - INTERVAL '6 hours'
   AND le.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
map_24h AS (
  SELECT i.stay_id, MIN(ce.valuenum) AS min_map
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.chartevents ce
    ON i.stay_id = ce.stay_id AND ce.itemid IN (220052, 220181)
   AND ce.valuenum BETWEEN 1 AND 300
   AND ce.charttime >= i.intime AND ce.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
vaso_24h AS (
  SELECT i.stay_id,
         MAX(CASE WHEN ie.itemid = 221662 THEN ie.rate ELSE 0 END) AS max_dopamine,
         MAX(CASE WHEN ie.itemid = 221653 AND ie.rate > 0 THEN 1 ELSE 0 END) AS has_dobutamine,
         MAX(CASE
               WHEN ie.itemid IN (221906, 221289) THEN ie.rate
               WHEN ie.itemid = 221749 THEN ie.rate * 0.1
               WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5
               ELSE 0
             END) AS max_nee
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.inputevents ie
    ON i.stay_id = ie.stay_id
   AND ie.itemid IN (221662, 221653, 221289, 221906, 221749, 222315)
   AND ie.rate > 0
   AND ie.starttime < i.intime + INTERVAL '24 hours'
   AND COALESCE(ie.endtime, ie.starttime) >= i.intime
  GROUP BY i.stay_id
),
gcs_points AS (
  SELECT i.stay_id, ce.charttime,
         MAX(CASE WHEN ce.itemid = 220739 THEN ce.valuenum END) AS gcs_eye,
         MAX(CASE WHEN ce.itemid = 223900 THEN ce.valuenum END) AS gcs_verbal,
         MAX(CASE WHEN ce.itemid = 223901 THEN ce.valuenum END) AS gcs_motor
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.chartevents ce
    ON i.stay_id = ce.stay_id AND ce.itemid IN (220739, 223900, 223901)
   AND ce.valuenum IS NOT NULL
   AND ce.charttime >= i.intime AND ce.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id, ce.charttime
),
gcs_24h AS (
  SELECT stay_id,
         MIN(COALESCE(gcs_eye, 4) + COALESCE(gcs_verbal, 5) + COALESCE(gcs_motor, 6)) AS min_gcs
  FROM gcs_points
  GROUP BY stay_id
),
uo_24h AS (
  SELECT i.stay_id,
         COUNT(oe.itemid) AS uo_events,
         COALESCE(SUM(CASE WHEN oe.itemid = 227488 THEN -oe.value ELSE oe.value END), 0) AS uo_ml
  FROM mimiciv_icu.icustays i
  LEFT JOIN mimiciv_icu.outputevents oe
    ON i.stay_id = oe.stay_id
   AND oe.itemid IN (
       226559, 226560, 226561, 226584, 226563, 226564,
       226565, 226567, 226557, 226558, 227488, 227489
   )
   AND LOWER(oe.valueuom) = 'ml'
   AND oe.charttime >= i.intime AND oe.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id
),
sofa_totals AS (
  SELECT i.stay_id,
         (
           GREATEST(
             CASE
               WHEN p.min_pao2 IS NULL THEN 0
               WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 100 AND v.stay_id IS NOT NULL THEN 4
               WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 200 AND v.stay_id IS NOT NULL THEN 3
               WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 300 THEN 2
               WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 400 THEN 1
               ELSE 0
             END,
             CASE
               WHEN s.min_spo2 IS NULL THEN 0
               WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 148 AND v.stay_id IS NOT NULL THEN 4
               WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 221 AND v.stay_id IS NOT NULL THEN 3
               WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 315 THEN 2
               WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 357 THEN 1
               ELSE 0
             END
           )
           + CASE
               WHEN clr.min_platelets < 20 THEN 4
               WHEN clr.min_platelets < 50 THEN 3
               WHEN clr.min_platelets < 100 THEN 2
               WHEN clr.min_platelets < 150 THEN 1
               ELSE 0
             END
           + CASE
               WHEN clr.max_bilirubin >= 12.0 THEN 4
               WHEN clr.max_bilirubin >= 6.0 THEN 3
               WHEN clr.max_bilirubin >= 2.0 THEN 2
               WHEN clr.max_bilirubin >= 1.2 THEN 1
               ELSE 0
             END
           + CASE
               WHEN COALESCE(va.max_dopamine, 0) > 15
                    OR COALESCE(va.max_nee, 0) > 0.1 THEN 4
               WHEN COALESCE(va.max_dopamine, 0) > 5
                    OR (COALESCE(va.max_nee, 0) > 0 AND COALESCE(va.max_nee, 0) <= 0.1)
                 THEN 3
               WHEN COALESCE(va.max_dopamine, 0) > 0
                    OR COALESCE(va.has_dobutamine, 0) = 1 THEN 2
               WHEN m.min_map < 70 THEN 1
               ELSE 0
             END
           + CASE
               WHEN g.min_gcs < 6 THEN 4
               WHEN g.min_gcs BETWEEN 6 AND 9 THEN 3
               WHEN g.min_gcs BETWEEN 10 AND 12 THEN 2
               WHEN g.min_gcs BETWEEN 13 AND 14 THEN 1
               ELSE 0
             END
           + GREATEST(
               CASE
                 WHEN clr.max_creatinine >= 5.0 THEN 4
                 WHEN clr.max_creatinine >= 3.5 THEN 3
                 WHEN clr.max_creatinine >= 2.0 THEN 2
                 WHEN clr.max_creatinine >= 1.2 THEN 1
                 ELSE 0
               END,
               CASE
                 WHEN i.los >= 0.9 AND uo.uo_events > 0 AND uo.uo_ml < 200 THEN 4
                 WHEN i.los >= 0.9 AND uo.uo_events > 0 AND uo.uo_ml < 500 THEN 3
                 ELSE 0
               END
             )
         ) AS sofa_24h_total
  FROM mimiciv_icu.icustays i
  LEFT JOIN fio2_24h f ON i.stay_id = f.stay_id
  LEFT JOIN vent_24h v ON i.stay_id = v.stay_id
  LEFT JOIN pao2_24h p ON i.stay_id = p.stay_id
  LEFT JOIN spo2_24h s ON i.stay_id = s.stay_id
  LEFT JOIN coag_liver_renal_labs clr ON i.stay_id = clr.stay_id
  LEFT JOIN map_24h m ON i.stay_id = m.stay_id
  LEFT JOIN vaso_24h va ON i.stay_id = va.stay_id
  LEFT JOIN gcs_24h g ON i.stay_id = g.stay_id
  LEFT JOIN uo_24h uo ON i.stay_id = uo.stay_id
),
abx_events AS (
  SELECT i.stay_id, ie.starttime AS abx_time
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.inputevents ie
    ON i.stay_id = ie.stay_id
   AND ie.ordercategoryname = '08-Antibiotics (IV)'
   AND ie.starttime IS NOT NULL
  UNION
  SELECT i.stay_id, pr.starttime AS abx_time
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.prescriptions pr
    ON i.subject_id = pr.subject_id
   AND pr.starttime IS NOT NULL
   AND (UPPER(COALESCE(pr.route, '')) LIKE 'IV%' OR UPPER(COALESCE(pr.route, '')) = 'PO')
   AND pr.drug NOT ILIKE '%neomycin%'
   AND pr.drug NOT ILIKE '%vancomycin oral%'
   AND pr.drug ILIKE ANY(ARRAY[
       '%cillin%', '%cef%', '%ceph%', '%penem%', '%vancomycin%',
       '%azithromycin%', '%clarithromycin%', '%clindamycin%',
       '%tobramycin%', '%gentamicin%', '%amikacin%', '%floxacin%',
       '%cycline%', '%sulfameth%', '%trimethoprim%', '%bactrim%',
       '%linezolid%', '%daptomycin%', '%aztreonam%', '%metronidazole%',
       '%fluconazole%', '%voriconazole%', '%micafungin%',
       '%caspofungin%', '%amphotericin%'
   ])
),
cult_events AS (
  SELECT i.stay_id, COALESCE(me.charttime, me.chartdate::timestamp) AS cult_time
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.microbiologyevents me
    ON i.subject_id = me.subject_id
   AND COALESCE(me.charttime, me.chartdate::timestamp) IS NOT NULL
),
suspected_inf AS (
  SELECT i.stay_id, BOOL_OR(p.onset_time IS NOT NULL) AS suspected_infection_flag
  FROM mimiciv_icu.icustays i
  LEFT JOIN (
    SELECT a.stay_id, LEAST(a.abx_time, c.cult_time) AS onset_time
    FROM abx_events a
    JOIN cult_events c ON a.stay_id = c.stay_id
    WHERE (a.abx_time >= c.cult_time AND a.abx_time <= c.cult_time + INTERVAL '72 hours')
       OR (c.cult_time >= a.abx_time AND c.cult_time <= a.abx_time + INTERVAL '24 hours')
  ) p
    ON i.stay_id = p.stay_id
   AND p.onset_time >= i.intime - INTERVAL '48 hours'
   AND p.onset_time <= i.outtime
  GROUP BY i.stay_id
),
sepsis_icd_hadms AS (
  SELECT DISTINCT d.hadm_id
  FROM mimiciv_hosp.diagnoses_icd d
  JOIN mimiciv_hosp.d_icd_diagnoses dd
    ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
  WHERE LOWER(dd.long_title) LIKE '%sepsis%'
     OR LOWER(dd.long_title) LIKE '%septic shock%'
),
classified AS (
  SELECT i.stay_id,
         i.subject_id,
         i.intime,
         st.sofa_24h_total,
         CASE
           WHEN (si.suspected_infection_flag AND st.sofa_24h_total >= 2)
                AND icd.hadm_id IS NULL
             THEN 'Undercoded Sepsis-3 (No ICD)'
           WHEN (si.suspected_infection_flag AND st.sofa_24h_total >= 2)
                AND icd.hadm_id IS NOT NULL
             THEN 'Concordant Sepsis-3 & ICD'
           WHEN NOT (si.suspected_infection_flag AND st.sofa_24h_total >= 2)
                AND icd.hadm_id IS NOT NULL
             THEN 'ICD-Only (SOFA<2 or Late)'
           ELSE 'Non-Sepsis'
         END AS cohort_concordance_category
  FROM mimiciv_icu.icustays i
  JOIN sofa_totals st ON i.stay_id = st.stay_id
  JOIN suspected_inf si ON i.stay_id = si.stay_id
  LEFT JOIN sepsis_icd_hadms icd ON i.hadm_id = icd.hadm_id
)
SELECT c.cohort_concordance_category,
       COUNT(*) AS stay_count,
       ROUND(AVG(c.sofa_24h_total)::numeric, 2) AS mean_sofa_24h,
       ROUND(AVG(
         CASE
           WHEN p.dod IS NOT NULL AND p.dod::timestamp <= c.intime + INTERVAL '28 days'
             THEN 100.0
           ELSE 0.0
         END
       )::numeric, 1) AS mortality_28d_pct
FROM classified c
JOIN mimiciv_hosp.patients p ON c.subject_id = p.subject_id
GROUP BY c.cohort_concordance_category
ORDER BY CASE c.cohort_concordance_category
           WHEN 'Undercoded Sepsis-3 (No ICD)' THEN 1
           WHEN 'Concordant Sepsis-3 & ICD' THEN 2
           WHEN 'ICD-Only (SOFA<2 or Late)' THEN 3
           ELSE 4
         END;""",
            "chart": {
                "title": "Physiological Sepsis-3 (83 Stays) vs ICD-Coded Sepsis (26 Stays)",
                "xKey": "cohort_concordance_category",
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
                    },
                    {
                        "id": "chartevents",
                        "schema": "mimiciv_icu",
                        "table": "chartevents",
                        "grain": "FiO2/SpO2/MAP/GCS",
                        "role": "Measure",
                    },
                    {
                        "id": "inputevents",
                        "schema": "mimiciv_icu",
                        "table": "inputevents",
                        "grain": "NEE Vaso + IV Abx",
                        "role": "Measure",
                    },
                    {
                        "id": "labevents",
                        "schema": "mimiciv_hosp",
                        "table": "labevents",
                        "grain": "PaO2/Plt/Bili/Cr",
                        "role": "Measure",
                    },
                    {
                        "id": "microbiologyevents",
                        "schema": "mimiciv_hosp",
                        "table": "microbiologyevents",
                        "grain": "[-24h,+72h] cultures",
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
                ],
                "edges": [
                    {
                        "from": "chartevents",
                        "to": "icustays",
                        "on": "stay_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "inputevents",
                        "to": "icustays",
                        "on": "stay_id",
                        "cardinality": "N:1",
                        "crossSchema": False,
                    },
                    {
                        "from": "labevents",
                        "to": "icustays",
                        "on": "subject_id + window",
                        "cardinality": "N:1",
                        "crossSchema": True,
                    },
                    {
                        "from": "microbiologyevents",
                        "to": "icustays",
                        "on": "subject_id + window",
                        "cardinality": "N:1",
                        "crossSchema": True,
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
                ],
            },
            "definitions_used": _defs(
                [
                    "ICU Stay",
                    "ICU Charted Event",
                    "ICU Fluid & Medication Input",
                    "Laboratory Event",
                    "Microbiology Culture Event",
                    "ICD Diagnosis Event",
                ],
                [
                    "sepsis3_physiological_vs_icd_cohort",
                    "first_24h_sofa_score_breakdown",
                    "sepsis3_suspected_infection_onset",
                ],
            ),
            "control_bug_comparison": {
                "bug_title": "ICD-Only Billing Cohort Missing 59 Physiological Sepsis-3 Stays",
                "naive_sql": """WITH icd_sepsis AS (
  SELECT DISTINCT d.hadm_id
  FROM mimiciv_hosp.diagnoses_icd d
  JOIN mimiciv_hosp.d_icd_diagnoses dd
    ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
  WHERE LOWER(dd.long_title) LIKE '%sepsis%'
     OR LOWER(dd.long_title) LIKE '%septic shock%'
)
SELECT CASE
         WHEN s.hadm_id IS NOT NULL THEN 'ICD-Coded Sepsis'
         ELSE 'No Sepsis ICD Code'
       END AS billing_cohort,
       COUNT(*) AS stay_count
FROM mimiciv_icu.icustays i
LEFT JOIN icd_sepsis s ON i.hadm_id = s.hadm_id
GROUP BY (s.hadm_id IS NOT NULL)
ORDER BY stay_count ASC;""",
                "wrong_summary": (
                    "Finds only 26 ICD-coded sepsis ICU stays (18.6%) and labels 114 stays "
                    "non-septic — missing 59 physiological Sepsis-3 stays (71.1% under-coded)"
                ),
                "certified_summary": (
                    "Identifies 83 physiological Sepsis-3 stays (24 concordant with ICD "
                    "[92.3% sensitivity] + 59 undercoded Sepsis-3 stays) vs 26 ICD-coded stays"
                ),
            },
        },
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
