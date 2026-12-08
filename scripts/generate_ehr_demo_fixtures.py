"""Generate sanitized per-patient EHR chart fixtures from chartspec_clinical.

Connects strictly via the least-privilege ``chartspec_readonly`` PostgreSQL role
and withholds all raw PHI dates/timestamps (``dod``, ``deathtime``, ``birth_date``,
``admittime``, ``dischtime``, ``intime``, ``outtime``, ``charttime``, etc.).
"""

from __future__ import annotations

import json
import os
import re
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import psycopg

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.governance.zones_and_pii import build_readonly_db_url  # noqa: E402

OUT_PATH = ROOT_DIR / "web" / "src" / "data" / "ehrDemoCharts.json"
MAX_BUNDLE_BYTES = 600 * 1024
PHI_REDACTION_MARKER = "[PHI REDACTED]"
DATE_OR_TIMESTAMP_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2})?")


def _resolve_readonly_dsn() -> str:
    """Return a PostgreSQL DSN strictly using the chartspec_readonly role."""
    try:
        dsn = build_readonly_db_url()
    except Exception:
        dsn = os.environ.get(
            "CLINICAL_READONLY_DB_URL",
            "postgresql://chartspec_readonly:chartspec_readonly@localhost:5432/chartspec_clinical",
        )
    parsed = urlparse(dsn)
    if parsed.username != "chartspec_readonly":
        raise RuntimeError(
            f"Refusing to connect with non-readonly user {parsed.username!r}; "
            "expected 'chartspec_readonly'"
        )
    return dsn


def _num(val: Any, digits: int = 2) -> float | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        val = float(val)
    return round(float(val), digits)


def _fetch_all_dicts(cur: psycopg.Cursor, sql: str) -> list[dict[str, Any]]:
    cur.execute(sql)
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _fetch_patients(cur: psycopg.Cursor) -> list[dict[str, Any]]:
    return _fetch_all_dicts(
        cur,
        """
        SELECT subject_id, gender, anchor_age
        FROM mimiciv_hosp.patients
        ORDER BY subject_id ASC
        """,
    )


def _fetch_admissions_and_diagnoses(
    cur: psycopg.Cursor,
) -> tuple[dict[int, list[dict[str, Any]]], int, int]:
    adm_rows = _fetch_all_dicts(
        cur,
        """
        SELECT subject_id, hadm_id, admission_type, hospital_expire_flag
        FROM mimiciv_hosp.admissions
        ORDER BY subject_id ASC, hadm_id ASC
        """,
    )
    diag_rows = _fetch_all_dicts(
        cur,
        """
        WITH ranked AS (
          SELECT d.hadm_id,
                 d.seq_num,
                 TRIM(d.icd_code) AS icd_code,
                 d.icd_version,
                 dd.long_title,
                 ROW_NUMBER() OVER (PARTITION BY d.hadm_id ORDER BY d.seq_num ASC) AS rn,
                 COUNT(*) OVER (PARTITION BY d.hadm_id) AS total_count
          FROM mimiciv_hosp.diagnoses_icd d
          JOIN mimiciv_hosp.d_icd_diagnoses dd
            ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
        )
        SELECT hadm_id, seq_num, icd_code, icd_version, long_title, total_count
        FROM ranked
        WHERE rn <= 4
        ORDER BY hadm_id ASC, seq_num ASC
        """,
    )
    diags_by_hadm: dict[int, list[dict[str, Any]]] = {}
    diag_count_by_hadm: dict[int, int] = {}
    for r in diag_rows:
        hadm_id = int(r["hadm_id"])
        diag_count_by_hadm[hadm_id] = int(r["total_count"])
        diags_by_hadm.setdefault(hadm_id, []).append(
            {
                "seq_num": int(r["seq_num"]),
                "icd_code": str(r["icd_code"]),
                "icd_version": int(r["icd_version"]),
                "long_title": str(r["long_title"]),
            }
        )

    by_subject: dict[int, list[dict[str, Any]]] = {}
    expire_adm_count = 0
    for r in adm_rows:
        subj = int(r["subject_id"])
        hadm_id = int(r["hadm_id"])
        expire_flag = int(r["hospital_expire_flag"] or 0)
        if expire_flag == 1:
            expire_adm_count += 1
        by_subject.setdefault(subj, []).append(
            {
                "hadm_id": hadm_id,
                "admission_type": str(r["admission_type"] or ""),
                "hospital_expire_flag": expire_flag,
                "deathtime": PHI_REDACTION_MARKER,
                "diagnoses_count": diag_count_by_hadm.get(hadm_id, 0),
                "diagnoses": diags_by_hadm.get(hadm_id, []),
            }
        )
    return by_subject, len(adm_rows), expire_adm_count


def _fetch_icu_stays(cur: psycopg.Cursor) -> dict[int, list[dict[str, Any]]]:
    rows = _fetch_all_dicts(
        cur,
        """
        WITH inv_vent AS (
          SELECT pe.stay_id,
                 ROUND(SUM(EXTRACT(EPOCH FROM (pe.endtime - pe.starttime)) / 3600.0)::numeric, 2)
                   AS invasive_vent_hours
          FROM mimiciv_icu.procedureevents pe
          JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
          WHERE di.label = 'Invasive Ventilation'
            AND pe.stay_id IS NOT NULL
            AND pe.endtime > pe.starttime
          GROUP BY pe.stay_id
        )
        SELECT i.subject_id,
               i.stay_id,
               i.hadm_id,
               i.first_careunit,
               i.last_careunit,
               ROUND(i.los::numeric, 2) AS los,
               COALESCE(iv.invasive_vent_hours, 0) AS invasive_vent_hours
        FROM mimiciv_icu.icustays i
        LEFT JOIN inv_vent iv ON i.stay_id = iv.stay_id
        ORDER BY i.subject_id ASC, i.stay_id ASC
        """,
    )
    by_subject: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        subj = int(r["subject_id"])
        by_subject.setdefault(subj, []).append(
            {
                "stay_id": int(r["stay_id"]),
                "hadm_id": int(r["hadm_id"]),
                "first_careunit": str(r["first_careunit"]),
                "last_careunit": str(r["last_careunit"]),
                "los": _num(r["los"], 2) or 0.0,
                "invasive_vent_hours": _num(r["invasive_vent_hours"], 2) or 0.0,
            }
        )
    return by_subject


def _fetch_vitals(
    cur: psycopg.Cursor,
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]]]:
    icu_rows = _fetch_all_dicts(
        cur,
        """
        SELECT i.subject_id,
               i.stay_id,
               MIN(CASE WHEN ce.itemid = 220052 AND ce.valuenum BETWEEN 1 AND 300
                        THEN ce.valuenum END) AS arterial_map_min,
               MAX(CASE WHEN ce.itemid = 220052 AND ce.valuenum BETWEEN 1 AND 300
                        THEN ce.valuenum END) AS arterial_map_max,
               AVG(CASE WHEN ce.itemid = 220052 AND ce.valuenum BETWEEN 1 AND 300
                        THEN ce.valuenum END) AS arterial_map_mean,
               MIN(CASE WHEN ce.itemid IN (220052, 220181) AND ce.valuenum BETWEEN 1 AND 300
                        THEN ce.valuenum END) AS map_any_min,
               MAX(CASE WHEN ce.itemid IN (220052, 220181) AND ce.valuenum BETWEEN 1 AND 300
                        THEN ce.valuenum END) AS map_any_max,
               MIN(CASE WHEN ce.itemid = 220045 AND ce.valuenum > 0 AND ce.valuenum < 300
                        THEN ce.valuenum END) AS hr_min,
               MAX(CASE WHEN ce.itemid = 220045 AND ce.valuenum > 0 AND ce.valuenum < 300
                        THEN ce.valuenum END) AS hr_max,
               AVG(CASE WHEN ce.itemid = 220045 AND ce.valuenum > 0 AND ce.valuenum < 300
                        THEN ce.valuenum END) AS hr_mean,
               MIN(CASE WHEN ce.itemid = 223835 AND ce.valuenum > 0 AND ce.valuenum <= 100
                        THEN (CASE WHEN ce.valuenum > 1.0 THEN ce.valuenum / 100.0
                                   ELSE ce.valuenum END)
                        END) AS fio2_min,
               MAX(CASE WHEN ce.itemid = 223835 AND ce.valuenum > 0 AND ce.valuenum <= 100
                        THEN (CASE WHEN ce.valuenum > 1.0 THEN ce.valuenum / 100.0
                                   ELSE ce.valuenum END)
                        END) AS fio2_max,
               MIN(CASE WHEN ce.itemid = 220277 AND ce.valuenum > 0 AND ce.valuenum <= 100
                        THEN ce.valuenum END) AS spo2_min,
               MAX(CASE WHEN ce.itemid = 220277 AND ce.valuenum > 0 AND ce.valuenum <= 100
                        THEN ce.valuenum END) AS spo2_max
        FROM mimiciv_icu.icustays i
        LEFT JOIN mimiciv_icu.chartevents ce
          ON i.stay_id = ce.stay_id
         AND ce.itemid IN (220052, 220181, 220045, 223835, 220277)
         AND ce.valuenum IS NOT NULL
        GROUP BY i.subject_id, i.stay_id
        ORDER BY i.subject_id ASC, i.stay_id ASC
        """,
    )
    icu_by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in icu_rows:
        subj = int(r["subject_id"])
        icu_by_subj.setdefault(subj, []).append(
            {
                "stay_id": int(r["stay_id"]),
                "arterial_map_min": _num(r["arterial_map_min"], 1),
                "arterial_map_max": _num(r["arterial_map_max"], 1),
                "arterial_map_mean": _num(r["arterial_map_mean"], 1),
                "map_any_min": _num(r["map_any_min"], 1),
                "map_any_max": _num(r["map_any_max"], 1),
                "hr_min": _num(r["hr_min"], 1),
                "hr_max": _num(r["hr_max"], 1),
                "hr_mean": _num(r["hr_mean"], 1),
                "fio2_min": _num(r["fio2_min"], 2),
                "fio2_max": _num(r["fio2_max"], 2),
                "spo2_min": _num(r["spo2_min"], 1),
                "spo2_max": _num(r["spo2_max"], 1),
            }
        )

    ed_rows = _fetch_all_dicts(
        cur,
        """
        WITH vit_agg AS (
          SELECT encounter_fhir_id,
                 AVG(CASE WHEN loinc_code = '8480-6' AND value_num > 0
                          THEN value_num END) AS sbp_mean,
                 AVG(CASE WHEN loinc_code = '8462-4' AND value_num > 0
                          THEN value_num END) AS dbp_mean,
                 AVG(CASE WHEN loinc_code = '8867-4' AND value_num > 0
                          THEN value_num END) AS hr_mean,
                 AVG(CASE WHEN loinc_code = '2708-6' AND value_num > 0
                          THEN value_num END) AS spo2_mean,
                 AVG(CASE WHEN loinc_code = '8310-5' AND value_num > 0
                          THEN value_num END) AS temp_f_mean,
                 AVG(CASE WHEN loinc_code = '9279-1' AND value_num > 0
                          THEN value_num END) AS rr_mean
          FROM fhir_r4.fhir_observation_vitals_ed
          GROUP BY encounter_fhir_id
        )
        SELECT fp.mimic_subject_id AS subject_id,
               fed.fhir_id AS encounter_fhir_id,
               fe.mimic_hadm_id AS hadm_id,
               fed.admit_source,
               fed.discharge_disposition,
               va.sbp_mean,
               va.dbp_mean,
               va.hr_mean,
               va.spo2_mean,
               va.temp_f_mean,
               va.rr_mean,
               CASE
                 WHEN va.sbp_mean > 0 AND va.hr_mean > 0
                   THEN va.hr_mean / va.sbp_mean
                 ELSE NULL
               END AS shock_index
        FROM fhir_r4.fhir_encounter_ed fed
        JOIN fhir_r4.fhir_patient fp ON fed.patient_fhir_id = fp.fhir_id
        LEFT JOIN fhir_r4.fhir_encounter fe ON fed.part_of_encounter_fhir_id = fe.fhir_id
        LEFT JOIN vit_agg va ON va.encounter_fhir_id = fed.fhir_id
        ORDER BY fp.mimic_subject_id ASC,
                 (fed.discharge_disposition = 'ADMITTED') DESC,
                 fed.period_start ASC,
                 fed.fhir_id ASC
        """,
    )
    ed_by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in ed_rows:
        subj = int(r["subject_id"])
        ed_by_subj.setdefault(subj, []).append(
            {
                "encounter_fhir_id": str(r["encounter_fhir_id"]),
                "hadm_id": int(r["hadm_id"]) if r["hadm_id"] is not None else None,
                "admit_source": str(r["admit_source"] or ""),
                "discharge_disposition": str(r["discharge_disposition"] or ""),
                "sbp_mean": _num(r["sbp_mean"], 1),
                "dbp_mean": _num(r["dbp_mean"], 1),
                "hr_mean": _num(r["hr_mean"], 1),
                "spo2_mean": _num(r["spo2_mean"], 1),
                "temp_f_mean": _num(r["temp_f_mean"], 1),
                "rr_mean": _num(r["rr_mean"], 1),
                "shock_index": _num(r["shock_index"], 2),
            }
        )
    return icu_by_subj, ed_by_subj


def _fetch_labs(
    cur: psycopg.Cursor,
) -> tuple[dict[int, list[dict[str, Any]]], dict[int, dict[str, Any]]]:
    stay_rows = _fetch_all_dicts(
        cur,
        """
        WITH cr_win AS (
          SELECT i.stay_id,
                 le.valuenum,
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
        kdigo AS (
          SELECT stay_id,
                 MIN(valuenum) AS creatinine_baseline_7d,
                 MAX(valuenum) AS creatinine_peak,
                 COALESCE(
                   BOOL_OR((valuenum - min_48h) >= 0.3 OR valuenum >= 1.5 * base_7d),
                   FALSE
                 ) AS kdigo_aki_flag
          FROM cr_win
          GROUP BY stay_id
        ),
        stay_other_labs AS (
          SELECT i.stay_id,
                 MAX(CASE WHEN le.itemid = 50813 AND le.valuenum > 0 THEN le.valuenum END)
                   AS lactate_peak,
                 MIN(CASE WHEN le.itemid = 51265 AND le.valuenum > 0 THEN le.valuenum END)
                   AS platelets_min,
                 MAX(CASE WHEN le.itemid = 50885 AND le.valuenum >= 0 THEN le.valuenum END)
                   AS bilirubin_max,
                 MIN(CASE WHEN le.itemid = 50821 AND le.valuenum > 0 THEN le.valuenum END)
                   AS pao2_min
          FROM mimiciv_icu.icustays i
          LEFT JOIN mimiciv_hosp.labevents le
            ON i.subject_id = le.subject_id
           AND le.itemid IN (50813, 51265, 50885, 50821)
           AND le.valuenum IS NOT NULL
           AND le.charttime >= i.intime - INTERVAL '24 hours'
           AND le.charttime <= COALESCE(i.outtime, i.intime + INTERVAL '30 days')
          GROUP BY i.stay_id
        )
        SELECT i.subject_id,
               i.stay_id,
               k.creatinine_baseline_7d,
               k.creatinine_peak,
               COALESCE(k.kdigo_aki_flag, FALSE) AS kdigo_aki_flag,
               sol.lactate_peak,
               sol.platelets_min,
               sol.bilirubin_max,
               sol.pao2_min
        FROM mimiciv_icu.icustays i
        LEFT JOIN kdigo k ON i.stay_id = k.stay_id
        LEFT JOIN stay_other_labs sol ON i.stay_id = sol.stay_id
        ORDER BY i.subject_id ASC, i.stay_id ASC
        """,
    )
    stay_by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in stay_rows:
        subj = int(r["subject_id"])
        stay_by_subj.setdefault(subj, []).append(
            {
                "stay_id": int(r["stay_id"]),
                "creatinine_baseline_7d": _num(r["creatinine_baseline_7d"], 2),
                "creatinine_peak": _num(r["creatinine_peak"], 2),
                "kdigo_aki_flag": bool(r["kdigo_aki_flag"]),
                "lactate_peak": _num(r["lactate_peak"], 2),
                "platelets_min": _num(r["platelets_min"], 1),
                "bilirubin_max": _num(r["bilirubin_max"], 2),
                "pao2_min": _num(r["pao2_min"], 1),
            }
        )

    pt_rows = _fetch_all_dicts(
        cur,
        """
        SELECT subject_id,
               MIN(CASE WHEN itemid = 50912 AND valuenum > 0 THEN valuenum END)
                 AS creatinine_min,
               MAX(CASE WHEN itemid = 50912 AND valuenum > 0 THEN valuenum END)
                 AS creatinine_peak,
               MAX(CASE WHEN itemid = 50813 AND valuenum > 0 THEN valuenum END)
                 AS lactate_peak,
               COUNT(CASE WHEN itemid = 50813 AND valuenum > 0 THEN 1 END)
                 AS lactate_count
        FROM mimiciv_hosp.labevents
        WHERE itemid IN (50912, 50813) AND valuenum IS NOT NULL
        GROUP BY subject_id
        """,
    )
    pt_summary: dict[int, dict[str, Any]] = {}
    for r in pt_rows:
        pt_summary[int(r["subject_id"])] = {
            "creatinine_min": _num(r["creatinine_min"], 2),
            "creatinine_peak": _num(r["creatinine_peak"], 2),
            "lactate_peak": _num(r["lactate_peak"], 2),
            "lactate_count": int(r["lactate_count"] or 0),
        }
    return stay_by_subj, pt_summary


def _fetch_meds(cur: psycopg.Cursor) -> dict[int, dict[str, Any]]:
    vaso_rows = _fetch_all_dicts(
        cur,
        """
        SELECT ie.subject_id,
               ie.stay_id,
               ie.itemid,
               di.label AS agent,
               MAX(ie.rateuom) AS raw_rate_unit,
               AVG(ie.rate) AS raw_mean_rate,
               MAX(ie.rate) AS raw_max_rate,
               AVG(
                 CASE
                   WHEN ie.itemid IN (221906, 221289) THEN ie.rate
                   WHEN ie.itemid = 221749 THEN ie.rate * 0.1
                   WHEN ie.itemid = 221662 THEN ie.rate * 0.01
                   WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5
                   ELSE NULL
                 END
               ) AS mean_nee_mcg_kg_min,
               MAX(
                 CASE
                   WHEN ie.itemid IN (221906, 221289) THEN ie.rate
                   WHEN ie.itemid = 221749 THEN ie.rate * 0.1
                   WHEN ie.itemid = 221662 THEN ie.rate * 0.01
                   WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5
                   ELSE NULL
                 END
               ) AS max_nee_mcg_kg_min,
               COUNT(*) AS event_count
        FROM mimiciv_icu.inputevents ie
        JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
        WHERE ie.itemid IN (221906, 221289, 221749, 221662, 222315)
          AND ie.rate IS NOT NULL
          AND ie.rate > 0
        GROUP BY ie.subject_id, ie.stay_id, ie.itemid, di.label
        ORDER BY ie.subject_id ASC, ie.stay_id ASC, max_nee_mcg_kg_min DESC
        """,
    )
    abx_rows = _fetch_all_dicts(
        cur,
        """
        SELECT ie.subject_id,
               ARRAY_AGG(DISTINCT di.label ORDER BY di.label) AS iv_abx_labels,
               COUNT(DISTINCT ie.stay_id) AS iv_abx_stay_count
        FROM mimiciv_icu.inputevents ie
        JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
        WHERE ie.ordercategoryname = '08-Antibiotics (IV)'
        GROUP BY ie.subject_id
        """,
    )

    meds_by_subj: dict[int, dict[str, Any]] = {}
    for r in vaso_rows:
        subj = int(r["subject_id"])
        entry = meds_by_subj.setdefault(
            subj,
            {
                "has_vasopressor": False,
                "has_iv_antibiotics": False,
                "max_nee_mcg_kg_min": None,
                "vasopressors": [],
                "iv_antibiotic_agents": [],
            },
        )
        max_nee = _num(r["max_nee_mcg_kg_min"], 4)
        entry["has_vasopressor"] = True
        if max_nee is not None and (
            entry["max_nee_mcg_kg_min"] is None or max_nee > entry["max_nee_mcg_kg_min"]
        ):
            entry["max_nee_mcg_kg_min"] = max_nee
        entry["vasopressors"].append(
            {
                "stay_id": int(r["stay_id"]),
                "itemid": int(r["itemid"]),
                "agent": str(r["agent"]),
                "raw_rate_unit": str(r["raw_rate_unit"] or ""),
                "raw_mean_rate": _num(r["raw_mean_rate"], 4),
                "raw_max_rate": _num(r["raw_max_rate"], 4),
                "mean_nee_mcg_kg_min": _num(r["mean_nee_mcg_kg_min"], 4),
                "max_nee_mcg_kg_min": max_nee,
                "event_count": int(r["event_count"]),
            }
        )

    for r in abx_rows:
        subj = int(r["subject_id"])
        entry = meds_by_subj.setdefault(
            subj,
            {
                "has_vasopressor": False,
                "has_iv_antibiotics": False,
                "max_nee_mcg_kg_min": None,
                "vasopressors": [],
                "iv_antibiotic_agents": [],
            },
        )
        labels = [str(x) for x in (r["iv_abx_labels"] or []) if x]
        entry["has_iv_antibiotics"] = len(labels) > 0
        entry["iv_antibiotic_agents"] = labels
    return meds_by_subj


def _fetch_fluids(cur: psycopg.Cursor) -> dict[int, list[dict[str, Any]]]:
    rows = _fetch_all_dicts(
        cur,
        """
        WITH intake_24h AS (
          SELECT i.stay_id, COALESCE(SUM(ie.amount), 0) AS intake_24h_ml
          FROM mimiciv_icu.icustays i
          LEFT JOIN mimiciv_icu.inputevents ie
            ON i.stay_id = ie.stay_id
           AND LOWER(ie.amountuom) = 'ml'
           AND ie.starttime >= i.intime
           AND ie.starttime < i.intime + INTERVAL '24 hours'
          GROUP BY i.stay_id
        ),
        output_24h AS (
          SELECT i.stay_id, COALESCE(SUM(oe.value), 0) AS output_24h_ml
          FROM mimiciv_icu.icustays i
          LEFT JOIN mimiciv_icu.outputevents oe
            ON i.stay_id = oe.stay_id
           AND LOWER(oe.valueuom) = 'ml'
           AND oe.charttime >= i.intime
           AND oe.charttime < i.intime + INTERVAL '24 hours'
          GROUP BY i.stay_id
        ),
        uo_24h AS (
          SELECT i.stay_id,
                 COALESCE(
                   SUM(CASE WHEN oe.itemid = 227488 THEN -oe.value ELSE oe.value END),
                   0
                 ) AS urine_output_24h_ml,
                 COALESCE(
                   SUM(CASE WHEN oe.itemid = 227488 THEN oe.value ELSE 0 END),
                   0
                 ) AS gu_irrigant_24h_ml
          FROM mimiciv_icu.icustays i
          LEFT JOIN mimiciv_icu.outputevents oe
            ON i.stay_id = oe.stay_id
           AND oe.itemid IN (
               226559, 226560, 226561, 226584, 226563, 226564,
               226565, 226567, 226557, 226558, 227488, 227489
           )
           AND LOWER(oe.valueuom) = 'ml'
           AND oe.charttime >= i.intime
           AND oe.charttime < i.intime + INTERVAL '24 hours'
          GROUP BY i.stay_id
        )
        SELECT i.subject_id,
               i.stay_id,
               ROUND(in24.intake_24h_ml::numeric, 2) AS intake_24h_ml,
               ROUND(out24.output_24h_ml::numeric, 2) AS output_24h_ml,
               ROUND((in24.intake_24h_ml - out24.output_24h_ml)::numeric, 2) AS net_fluid_24h_ml,
               ROUND(uo24.urine_output_24h_ml::numeric, 2) AS urine_output_24h_ml,
               ROUND(uo24.gu_irrigant_24h_ml::numeric, 2) AS gu_irrigant_24h_ml
        FROM mimiciv_icu.icustays i
        JOIN intake_24h in24 ON i.stay_id = in24.stay_id
        JOIN output_24h out24 ON i.stay_id = out24.stay_id
        JOIN uo_24h uo24 ON i.stay_id = uo24.stay_id
        ORDER BY i.subject_id ASC, i.stay_id ASC
        """,
    )
    by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        subj = int(r["subject_id"])
        by_subj.setdefault(subj, []).append(
            {
                "stay_id": int(r["stay_id"]),
                "intake_24h_ml": _num(r["intake_24h_ml"], 2) or 0.0,
                "output_24h_ml": _num(r["output_24h_ml"], 2) or 0.0,
                "net_fluid_24h_ml": _num(r["net_fluid_24h_ml"], 2) or 0.0,
                "urine_output_24h_ml": _num(r["urine_output_24h_ml"], 2) or 0.0,
                "gu_irrigant_24h_ml": _num(r["gu_irrigant_24h_ml"], 2) or 0.0,
            }
        )
    return by_subj


def _fetch_sepsis(cur: psycopg.Cursor) -> dict[int, list[dict[str, Any]]]:
    rows = _fetch_all_dicts(
        cur,
        """
        WITH fio2_24h AS (
          SELECT i.stay_id,
                 MAX(CASE WHEN ce.valuenum > 1.0 THEN ce.valuenum / 100.0 ELSE ce.valuenum END)
                   AS max_fio2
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
                 MAX(CASE WHEN ie.itemid = 221653 AND ie.rate > 0
                          THEN 1 ELSE 0 END) AS has_dobutamine,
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
                 MIN(
                   COALESCE(gcs_eye, 4) + COALESCE(gcs_verbal, 5) + COALESCE(gcs_motor, 6)
                 ) AS min_gcs
          FROM gcs_points
          GROUP BY stay_id
        ),
        uo_24h AS (
          SELECT i.stay_id,
                 COUNT(oe.itemid) AS uo_events,
                 COALESCE(
                   SUM(CASE WHEN oe.itemid = 227488 THEN -oe.value ELSE oe.value END),
                   0
                 ) AS uo_ml
          FROM mimiciv_icu.icustays i
          LEFT JOIN mimiciv_icu.outputevents oe
            ON i.stay_id = oe.stay_id
           AND oe.itemid IN (
               226559, 226560, 226561, 226584, 226563, 226564,
               226565, 226567, 226557, 226558, 227488, 227489
           )
           AND LOWER(oe.valueuom) = 'ml'
           AND oe.charttime >= i.intime
           AND oe.charttime < i.intime + INTERVAL '24 hours'
          GROUP BY i.stay_id
        ),
        sofa_parts AS (
          SELECT i.stay_id,
                 GREATEST(
                   CASE
                     WHEN p.min_pao2 IS NULL THEN 0
                     WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 100
                          AND v.stay_id IS NOT NULL THEN 4
                     WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 200
                          AND v.stay_id IS NOT NULL THEN 3
                     WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 300 THEN 2
                     WHEN (p.min_pao2 / COALESCE(f.max_fio2, 0.21)) < 400 THEN 1
                     ELSE 0
                   END,
                   CASE
                     WHEN s.min_spo2 IS NULL THEN 0
                     WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 148
                          AND v.stay_id IS NOT NULL THEN 4
                     WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 221
                          AND v.stay_id IS NOT NULL THEN 3
                     WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 315 THEN 2
                     WHEN (s.min_spo2 / COALESCE(f.max_fio2, 0.21)) < 357 THEN 1
                     ELSE 0
                   END
                 ) AS resp,
                 CASE
                   WHEN clr.min_platelets < 20 THEN 4
                   WHEN clr.min_platelets < 50 THEN 3
                   WHEN clr.min_platelets < 100 THEN 2
                   WHEN clr.min_platelets < 150 THEN 1
                   ELSE 0
                 END AS coag,
                 CASE
                   WHEN clr.max_bilirubin >= 12.0 THEN 4
                   WHEN clr.max_bilirubin >= 6.0 THEN 3
                   WHEN clr.max_bilirubin >= 2.0 THEN 2
                   WHEN clr.max_bilirubin >= 1.2 THEN 1
                   ELSE 0
                 END AS liver,
                 CASE
                   WHEN COALESCE(va.max_dopamine, 0) > 15
                        OR COALESCE(va.max_nee, 0) > 0.1 THEN 4
                   WHEN COALESCE(va.max_dopamine, 0) > 5
                        OR (COALESCE(va.max_nee, 0) > 0
                            AND COALESCE(va.max_nee, 0) <= 0.1) THEN 3
                   WHEN COALESCE(va.max_dopamine, 0) > 0
                        OR COALESCE(va.has_dobutamine, 0) = 1 THEN 2
                   WHEN m.min_map < 70 THEN 1
                   ELSE 0
                 END AS cardio,
                 CASE
                   WHEN g.min_gcs < 6 THEN 4
                   WHEN g.min_gcs BETWEEN 6 AND 9 THEN 3
                   WHEN g.min_gcs BETWEEN 10 AND 12 THEN 2
                   WHEN g.min_gcs BETWEEN 13 AND 14 THEN 1
                   ELSE 0
                 END AS cns,
                 GREATEST(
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
                 ) AS renal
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
          SELECT i.stay_id,
                 COALESCE(BOOL_OR(p.onset_time IS NOT NULL), FALSE) AS suspected_infection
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
        )
        SELECT i.subject_id,
               i.stay_id,
               sp.resp,
               sp.coag,
               sp.liver,
               sp.cardio,
               sp.cns,
               sp.renal,
               (sp.resp + sp.coag + sp.liver + sp.cardio + sp.cns + sp.renal)
                 AS sofa_24h_total,
               si.suspected_infection,
               (icd.hadm_id IS NOT NULL) AS icd_sepsis_flag,
               (si.suspected_infection
                AND (sp.resp + sp.coag + sp.liver + sp.cardio + sp.cns + sp.renal) >= 2)
                 AS sepsis3_flag,
               CASE
                 WHEN (si.suspected_infection
                       AND (sp.resp + sp.coag + sp.liver + sp.cardio + sp.cns + sp.renal) >= 2)
                      AND icd.hadm_id IS NULL
                   THEN 'Undercoded Sepsis-3 (No ICD)'
                 WHEN (si.suspected_infection
                       AND (sp.resp + sp.coag + sp.liver + sp.cardio + sp.cns + sp.renal) >= 2)
                      AND icd.hadm_id IS NOT NULL
                   THEN 'Concordant Sepsis-3 & ICD'
                 WHEN NOT (si.suspected_infection
                           AND (sp.resp + sp.coag + sp.liver + sp.cardio + sp.cns + sp.renal) >= 2)
                      AND icd.hadm_id IS NOT NULL
                   THEN 'ICD-Only (SOFA<2 or Late)'
                 ELSE 'Non-Sepsis'
               END AS concordance_category
        FROM mimiciv_icu.icustays i
        JOIN sofa_parts sp ON i.stay_id = sp.stay_id
        JOIN suspected_inf si ON i.stay_id = si.stay_id
        LEFT JOIN sepsis_icd_hadms icd ON i.hadm_id = icd.hadm_id
        ORDER BY i.subject_id ASC, i.stay_id ASC
        """,
    )
    by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        subj = int(r["subject_id"])
        by_subj.setdefault(subj, []).append(
            {
                "stay_id": int(r["stay_id"]),
                "sofa_24h_total": int(r["sofa_24h_total"]),
                "resp": int(r["resp"]),
                "coag": int(r["coag"]),
                "liver": int(r["liver"]),
                "cardio": int(r["cardio"]),
                "cns": int(r["cns"]),
                "renal": int(r["renal"]),
                "suspected_infection": bool(r["suspected_infection"]),
                "icd_sepsis_flag": bool(r["icd_sepsis_flag"]),
                "sepsis3_flag": bool(r["sepsis3_flag"]),
                "concordance_category": str(r["concordance_category"]),
            }
        )
    return by_subj


def _fetch_fhir(cur: psycopg.Cursor) -> dict[int, dict[str, Any]]:
    summary_rows = _fetch_all_dicts(
        cur,
        """
        WITH ed_cnt AS (
          SELECT patient_fhir_id, COUNT(*) AS cnt
          FROM fhir_r4.fhir_encounter_ed GROUP BY patient_fhir_id
        ),
        icu_cnt AS (
          SELECT patient_fhir_id, COUNT(*) AS cnt
          FROM fhir_r4.fhir_encounter_icu GROUP BY patient_fhir_id
        ),
        cond_cnt AS (
          SELECT patient_fhir_id, COUNT(*) AS cnt
          FROM fhir_r4.fhir_condition GROUP BY patient_fhir_id
        ),
        med_cnt AS (
          SELECT patient_fhir_id, COUNT(*) AS cnt
          FROM fhir_r4.fhir_med_admin_icu GROUP BY patient_fhir_id
        ),
        vit_cnt AS (
          SELECT patient_fhir_id, COUNT(*) AS cnt
          FROM fhir_r4.fhir_observation_vitals_ed GROUP BY patient_fhir_id
        )
        SELECT fp.mimic_subject_id AS subject_id,
               fp.fhir_id AS patient_fhir_id,
               COALESCE(ed.cnt, 0) AS ed_encounters_count,
               COALESCE(icu.cnt, 0) AS icu_encounters_count,
               COALESCE(cond.cnt, 0) AS conditions_count,
               COALESCE(med.cnt, 0) AS med_admin_count,
               COALESCE(vit.cnt, 0) AS ed_vitals_count
        FROM fhir_r4.fhir_patient fp
        LEFT JOIN ed_cnt ed ON fp.fhir_id = ed.patient_fhir_id
        LEFT JOIN icu_cnt icu ON fp.fhir_id = icu.patient_fhir_id
        LEFT JOIN cond_cnt cond ON fp.fhir_id = cond.patient_fhir_id
        LEFT JOIN med_cnt med ON fp.fhir_id = med.patient_fhir_id
        LEFT JOIN vit_cnt vit ON fp.fhir_id = vit.patient_fhir_id
        ORDER BY fp.mimic_subject_id ASC
        """,
    )
    cond_rows = _fetch_all_dicts(
        cur,
        """
        WITH dedup AS (
          SELECT fp.mimic_subject_id AS subject_id,
                 fc.code,
                 fc.display,
                 fc.category,
                 COUNT(*) AS occurrences,
                 ROW_NUMBER() OVER (
                   PARTITION BY fp.mimic_subject_id
                   ORDER BY COUNT(*) DESC, fc.code ASC
                 ) AS rn
          FROM fhir_r4.fhir_condition fc
          JOIN fhir_r4.fhir_patient fp ON fc.patient_fhir_id = fp.fhir_id
          GROUP BY fp.mimic_subject_id, fc.code, fc.display, fc.category
        )
        SELECT subject_id, code, display, category, occurrences
        FROM dedup
        WHERE rn <= 5
        ORDER BY subject_id ASC, rn ASC
        """,
    )
    med_rows = _fetch_all_dicts(
        cur,
        """
        WITH dedup AS (
          SELECT fp.mimic_subject_id AS subject_id,
                 fm.medication_display,
                 fm.category,
                 fm.method,
                 COUNT(*) AS occurrences,
                 ROW_NUMBER() OVER (
                   PARTITION BY fp.mimic_subject_id
                   ORDER BY COUNT(*) DESC, fm.medication_display ASC
                 ) AS rn
          FROM fhir_r4.fhir_med_admin_icu fm
          JOIN fhir_r4.fhir_patient fp ON fm.patient_fhir_id = fp.fhir_id
          GROUP BY fp.mimic_subject_id, fm.medication_display, fm.category, fm.method
        )
        SELECT subject_id, medication_display, category, method, occurrences
        FROM dedup
        WHERE rn <= 5
        ORDER BY subject_id ASC, rn ASC
        """,
    )

    cond_by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in cond_rows:
        cond_by_subj.setdefault(int(r["subject_id"]), []).append(
            {
                "code": str(r["code"] or ""),
                "display": str(r["display"] or ""),
                "category": str(r["category"] or ""),
                "occurrences": int(r["occurrences"]),
            }
        )

    med_by_subj: dict[int, list[dict[str, Any]]] = {}
    for r in med_rows:
        med_by_subj.setdefault(int(r["subject_id"]), []).append(
            {
                "medication_display": str(r["medication_display"] or ""),
                "category": str(r["category"] or ""),
                "method": str(r["method"] or ""),
                "occurrences": int(r["occurrences"]),
            }
        )

    by_subj: dict[int, dict[str, Any]] = {}
    for r in summary_rows:
        subj = int(r["subject_id"])
        by_subj[subj] = {
            "patient_fhir_id": str(r["patient_fhir_id"]),
            "ed_encounters_count": int(r["ed_encounters_count"]),
            "icu_encounters_count": int(r["icu_encounters_count"]),
            "conditions_count": int(r["conditions_count"]),
            "med_admin_count": int(r["med_admin_count"]),
            "ed_vitals_count": int(r["ed_vitals_count"]),
            "top_conditions": cond_by_subj.get(subj, []),
            "top_med_admins": med_by_subj.get(subj, []),
        }
    return by_subj


def _assert_no_phi_leaks(bundle: dict[str, Any], raw_json: str) -> None:
    """Assert zero PHI date/timestamp strings and required redaction markers."""
    assert len(bundle["patients"]) == 100, (
        f"Expected 100 patients, got {len(bundle['patients'])}"
    )
    for pt in bundle["patients"]:
        assert pt["dod"] == PHI_REDACTION_MARKER, (
            f"Patient {pt['subject_id']} dod not redacted"
        )
        assert pt["birth_date"] == PHI_REDACTION_MARKER, (
            f"Patient {pt['subject_id']} birth_date not redacted"
        )
        for adm in pt["admissions"]:
            assert adm.get("deathtime") == PHI_REDACTION_MARKER, (
                f"Admission {adm['hadm_id']} deathtime not redacted"
            )

    leaks = DATE_OR_TIMESTAMP_RE.findall(raw_json)
    assert not leaks, f"Found potential PHI date/timestamp leaks in JSON: {leaks[:5]}"

    size_bytes = len(raw_json.encode("utf-8"))
    assert size_bytes < MAX_BUNDLE_BYTES, (
        f"ehrDemoCharts.json size {size_bytes} bytes exceeds {MAX_BUNDLE_BYTES} bytes"
    )


def build_ehr_demo_fixtures() -> dict[str, Any]:
    dsn = _resolve_readonly_dsn()
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT current_user")
        active_user = cur.fetchone()[0]
        assert active_user == "chartspec_readonly", (
            f"Expected active DB role 'chartspec_readonly', got {active_user!r}"
        )

        patient_rows = _fetch_patients(cur)
        adm_by_subj, total_admissions, expire_admissions = _fetch_admissions_and_diagnoses(cur)
        stays_by_subj = _fetch_icu_stays(cur)
        icu_vitals_by_subj, ed_vitals_by_subj = _fetch_vitals(cur)
        stay_labs_by_subj, pt_lab_summary = _fetch_labs(cur)
        meds_by_subj = _fetch_meds(cur)
        fluids_by_subj = _fetch_fluids(cur)
        sepsis_by_subj = _fetch_sepsis(cur)
        fhir_by_subj = _fetch_fhir(cur)

    patients_out: list[dict[str, Any]] = []
    total_icu_stays = 0
    sepsis3_stays = 0
    sepsis3_patients = 0
    icd_sepsis_stays = 0
    kdigo_aki_stays = 0
    kdigo_aki_patients = 0
    vaso_stays = 0
    iv_abx_patients = 0
    fhir_ed_encounters = 0
    fhir_icu_encounters = 0
    fhir_conditions = 0
    fhir_med_admins = 0

    for p in patient_rows:
        subj = int(p["subject_id"])
        admissions = adm_by_subj.get(subj, [])
        icu_stays = stays_by_subj.get(subj, [])
        icu_vitals = icu_vitals_by_subj.get(subj, [])
        ed_triage = ed_vitals_by_subj.get(subj, [])
        stay_labs = stay_labs_by_subj.get(subj, [])
        lab_pt = pt_lab_summary.get(
            subj,
            {
                "creatinine_min": None,
                "creatinine_peak": None,
                "lactate_peak": None,
                "lactate_count": 0,
            },
        )
        meds = meds_by_subj.get(
            subj,
            {
                "has_vasopressor": False,
                "has_iv_antibiotics": False,
                "max_nee_mcg_kg_min": None,
                "vasopressors": [],
                "iv_antibiotic_agents": [],
            },
        )
        fluids = fluids_by_subj.get(subj, [])
        sepsis_stays = sepsis_by_subj.get(subj, [])
        fhir = fhir_by_subj.get(
            subj,
            {
                "patient_fhir_id": "",
                "ed_encounters_count": 0,
                "icu_encounters_count": 0,
                "conditions_count": 0,
                "med_admin_count": 0,
                "ed_vitals_count": 0,
                "top_conditions": [],
                "top_med_admins": [],
            },
        )

        total_icu_stays += len(icu_stays)
        pt_sepsis3 = any(s["sepsis3_flag"] for s in sepsis_stays)
        pt_icd_sepsis = any(s["icd_sepsis_flag"] for s in sepsis_stays)
        pt_aki = any(lab["kdigo_aki_flag"] for lab in stay_labs)

        sepsis3_stays += sum(1 for s in sepsis_stays if s["sepsis3_flag"])
        icd_sepsis_stays += sum(1 for s in sepsis_stays if s["icd_sepsis_flag"])
        kdigo_aki_stays += sum(1 for lab in stay_labs if lab["kdigo_aki_flag"])
        if pt_sepsis3:
            sepsis3_patients += 1
        if pt_aki:
            kdigo_aki_patients += 1

        vaso_stays += len({v["stay_id"] for v in meds["vasopressors"]})
        if meds["has_iv_antibiotics"]:
            iv_abx_patients += 1

        fhir_ed_encounters += fhir["ed_encounters_count"]
        fhir_icu_encounters += fhir["icu_encounters_count"]
        fhir_conditions += fhir["conditions_count"]
        fhir_med_admins += fhir["med_admin_count"]

        map_mins = [v["arterial_map_min"] for v in icu_vitals if v["arterial_map_min"] is not None]
        map_maxs = [v["arterial_map_max"] for v in icu_vitals if v["arterial_map_max"] is not None]
        hr_mins = [v["hr_min"] for v in icu_vitals if v["hr_min"] is not None]
        hr_maxs = [v["hr_max"] for v in icu_vitals if v["hr_max"] is not None]
        fio2_mins = [v["fio2_min"] for v in icu_vitals if v["fio2_min"] is not None]
        fio2_maxs = [v["fio2_max"] for v in icu_vitals if v["fio2_max"] is not None]
        ed_sis = [e["shock_index"] for e in ed_triage if e["shock_index"] is not None]

        cr_bases = [
            lab["creatinine_baseline_7d"]
            for lab in stay_labs
            if lab["creatinine_baseline_7d"] is not None
        ]
        cr_peaks = [
            lab["creatinine_peak"] for lab in stay_labs if lab["creatinine_peak"] is not None
        ]
        max_sofa = max((s["sofa_24h_total"] for s in sepsis_stays), default=0)

        patients_out.append(
            {
                "subject_id": subj,
                "gender": str(p["gender"]),
                "anchor_age": int(p["anchor_age"]),
                "dod": PHI_REDACTION_MARKER,
                "birth_date": PHI_REDACTION_MARKER,
                "flags": {
                    "any_sepsis3": pt_sepsis3,
                    "any_icd_sepsis": pt_icd_sepsis,
                    "any_kdigo_aki": pt_aki,
                    "has_vasopressor": meds["has_vasopressor"],
                    "has_iv_antibiotics": meds["has_iv_antibiotics"],
                    "hospital_expire_any": any(a["hospital_expire_flag"] == 1 for a in admissions),
                    "max_sofa_24h": max_sofa,
                },
                "admissions": admissions,
                "icu_stays": icu_stays,
                "vitals": {
                    "summary": {
                        "arterial_map_min": min(map_mins) if map_mins else None,
                        "arterial_map_max": max(map_maxs) if map_maxs else None,
                        "hr_min": min(hr_mins) if hr_mins else None,
                        "hr_max": max(hr_maxs) if hr_maxs else None,
                        "fio2_min": min(fio2_mins) if fio2_mins else None,
                        "fio2_max": max(fio2_maxs) if fio2_maxs else None,
                        "max_ed_shock_index": max(ed_sis) if ed_sis else None,
                    },
                    "icu_stays": icu_vitals,
                    "ed_triage": ed_triage,
                },
                "labs": {
                    "summary": {
                        "creatinine_baseline_7d_min": (
                            min(cr_bases) if cr_bases else lab_pt["creatinine_min"]
                        ),
                        "creatinine_peak": (
                            max(cr_peaks) if cr_peaks else lab_pt["creatinine_peak"]
                        ),
                        "any_kdigo_aki": pt_aki,
                        "lactate_peak": lab_pt["lactate_peak"],
                        "lactate_count": lab_pt["lactate_count"],
                    },
                    "icu_stays": stay_labs,
                },
                "meds": meds,
                "fluids": {
                    "icu_stays": fluids,
                },
                "sepsis": {
                    "any_sepsis3": pt_sepsis3,
                    "any_icd_sepsis": pt_icd_sepsis,
                    "max_sofa_24h": max_sofa,
                    "icu_stays": sepsis_stays,
                },
                "fhir": fhir,
            }
        )

    bundle = {
        "schema_version": "1.0.0",
        "generated_from": "chartspec_clinical (MIMIC-IV Demo v2.2 + MIMIC-IV FHIR Demo v2.1.0)",
        "phi_policy": {
            "db_role": "chartspec_readonly",
            "redaction_marker": PHI_REDACTION_MARKER,
            "withheld_fields": [
                "dod",
                "deathtime",
                "birth_date",
                "admittime",
                "dischtime",
                "intime",
                "outtime",
                "charttime",
                "starttime",
                "endtime",
            ],
            "banner_text": (
                "chartspec_readonly • PHI Redacted (dod, deathtime, birth_date withheld)"
            ),
        },
        "cohort_summary": {
            "patient_count": len(patients_out),
            "admission_count": total_admissions,
            "hospital_expire_admission_count": expire_admissions,
            "icu_stay_count": total_icu_stays,
            "sepsis3_stay_count": sepsis3_stays,
            "sepsis3_patient_count": sepsis3_patients,
            "icd_sepsis_stay_count": icd_sepsis_stays,
            "kdigo_aki_stay_count": kdigo_aki_stays,
            "kdigo_aki_patient_count": kdigo_aki_patients,
            "vasopressor_stay_count": vaso_stays,
            "iv_antibiotic_patient_count": iv_abx_patients,
            "fhir_ed_encounter_count": fhir_ed_encounters,
            "fhir_icu_encounter_count": fhir_icu_encounters,
            "fhir_condition_count": fhir_conditions,
            "fhir_med_admin_count": fhir_med_admins,
        },
        "patients": patients_out,
    }

    raw_json = json.dumps(bundle, separators=(",", ":")) + "\n"
    _assert_no_phi_leaks(bundle, raw_json)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(raw_json, encoding="utf-8")
    size_kb = len(raw_json.encode("utf-8")) / 1024.0
    print(
        f"Wrote {len(patients_out)} sanitized patient charts "
        f"({total_admissions} admissions, {total_icu_stays} ICU stays, "
        f"{sepsis3_stays} Sepsis-3 stays, {icd_sepsis_stays} ICD sepsis stays, "
        f"{kdigo_aki_stays} KDIGO AKI stays) -> {OUT_PATH} ({size_kb:.1f} KB)"
    )
    return bundle


if __name__ == "__main__":
    build_ehr_demo_fixtures()
