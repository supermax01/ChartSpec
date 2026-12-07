"""Clinical cohort prevalence and unit-distribution profiler over chartspec_clinical.

Empirically profiles prevalence, units, and clinical signal across the 100 demo
patients before locking certified SQL Attributes and evaluation queries.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import psycopg
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent


def _default_db_url() -> str:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    user = os.environ.get("POSTGRES_USER") or cfg.get("POSTGRES_USER") or "postgres"
    password = (
        os.environ.get("POSTGRES_PASSWORD")
        or cfg.get("POSTGRES_PASSWORD")
        or "chartspec-dev-password"
    )
    port = os.environ.get("POSTGRES_PORT") or cfg.get("POSTGRES_PORT") or "5432"
    db_name = (
        os.environ.get("CLINICAL_DB_NAME")
        or cfg.get("CLINICAL_DB_NAME")
        or "chartspec_clinical"
    )
    return f"postgresql://{user}:{password}@localhost:{port}/{db_name}"


def _fetch_dicts(cur: psycopg.Cursor, sql: str) -> list[dict[str, Any]]:
    cur.execute(sql)
    cols = [d.name for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def profile_cohort(db_url: str) -> dict[str, Any]:
    report: dict[str, Any] = {}
    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        # 1. Core volume & fan-out risk
        report["core_volume"] = _fetch_dicts(
            cur,
            """
            SELECT
                (SELECT COUNT(*) FROM mimiciv_hosp.patients) AS patients,
                (SELECT COUNT(*) FROM mimiciv_hosp.admissions) AS admissions,
                (SELECT COUNT(*) FROM mimiciv_icu.icustays) AS icustays,
                (SELECT COUNT(*) FROM (
                    SELECT subject_id FROM mimiciv_hosp.admissions
                    GROUP BY subject_id HAVING COUNT(*) > 1
                ) a) AS multi_admission_patients,
                (SELECT COUNT(*) FROM (
                    SELECT subject_id FROM mimiciv_icu.icustays
                    GROUP BY subject_id HAVING COUNT(*) > 1
                ) s) AS multi_icustay_patients,
                (SELECT COUNT(*) FROM (
                    SELECT hadm_id FROM mimiciv_icu.icustays
                    GROUP BY hadm_id HAVING COUNT(*) > 1
                ) h) AS multi_icustay_admissions,
                (SELECT COUNT(*) FROM fhir_r4.fhir_encounter_ed) AS fhir_ed_encounters,
                (SELECT COUNT(DISTINCT fed.fhir_id)
                 FROM fhir_r4.fhir_encounter_ed fed
                 JOIN fhir_r4.fhir_encounter fe
                   ON fed.part_of_encounter_fhir_id = fe.fhir_id
                 JOIN mimiciv_icu.icustays i
                   ON fe.mimic_hadm_id = i.hadm_id) AS ed_linked_to_icu_adms;
            """,
        )[0]

        # 2. Mortality & fan-out delta
        report["mortality"] = _fetch_dicts(
            cur,
            """
            WITH first_icu AS (
                SELECT DISTINCT ON (subject_id) subject_id, hadm_id, stay_id, intime
                FROM mimiciv_icu.icustays
                ORDER BY subject_id, intime ASC
            )
            SELECT
                (SELECT COUNT(*) FROM mimiciv_hosp.admissions WHERE hospital_expire_flag = 1)
                    AS hospital_expire_admissions,
                (SELECT COUNT(*) FROM mimiciv_hosp.patients WHERE dod IS NOT NULL)
                    AS patients_with_dod,
                (SELECT COUNT(*)
                 FROM mimiciv_icu.icustays i
                 JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id
                 WHERE p.dod IS NOT NULL
                   AND p.dod::timestamp <= i.intime + INTERVAL '28 days')
                    AS stay_level_28d_mortality_events,
                (SELECT COUNT(*)
                 FROM first_icu f
                 JOIN mimiciv_hosp.patients p ON f.subject_id = p.subject_id
                 WHERE p.dod IS NOT NULL
                   AND p.dod::timestamp <= f.intime + INTERVAL '28 days')
                    AS patient_first_stay_28d_mortality;
            """,
        )[0]

        # 3. Vasopressors (itemids & rate/amount units)
        report["vasopressors"] = _fetch_dicts(
            cur,
            """
            SELECT
                ie.itemid,
                di.label,
                ie.rateuom,
                ie.amountuom,
                COUNT(*) AS event_rows,
                COUNT(DISTINCT ie.stay_id) AS distinct_stays
            FROM mimiciv_icu.inputevents ie
            JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
            WHERE ie.itemid IN (221906, 221289, 221749, 221662, 222315)
            GROUP BY ie.itemid, di.label, ie.rateuom, ie.amountuom
            ORDER BY ie.itemid, event_rows DESC;
            """,
        )

        # 4. First-24h Fluid Balance (inputevents & outputevents)
        report["fluid_balance"] = {
            "input_units": _fetch_dicts(
                cur,
                """
                SELECT amountuom, COUNT(*) AS rows, COUNT(DISTINCT stay_id) AS stays
                FROM mimiciv_icu.inputevents
                GROUP BY amountuom ORDER BY rows DESC LIMIT 10;
                """,
            ),
            "output_units": _fetch_dicts(
                cur,
                """
                SELECT valueuom, COUNT(*) AS rows, COUNT(DISTINCT stay_id) AS stays
                FROM mimiciv_icu.outputevents
                GROUP BY valueuom ORDER BY rows DESC LIMIT 10;
                """,
            ),
            "first_24h_summary": _fetch_dicts(
                cur,
                """
                WITH intake AS (
                    SELECT i.stay_id,
                           COALESCE(SUM(CASE
                               WHEN LOWER(ie.amountuom) IN ('ml', 'cc') THEN ie.amount
                               WHEN LOWER(ie.amountuom) = 'l' THEN ie.amount * 1000.0
                               ELSE 0 END), 0) AS intake_ml
                    FROM mimiciv_icu.icustays i
                    LEFT JOIN mimiciv_icu.inputevents ie
                      ON i.stay_id = ie.stay_id
                     AND ie.starttime >= i.intime
                     AND ie.starttime < i.intime + INTERVAL '24 hours'
                    GROUP BY i.stay_id
                ),
                outtake AS (
                    SELECT i.stay_id,
                           COALESCE(SUM(oe.value), 0) AS output_ml
                    FROM mimiciv_icu.icustays i
                    LEFT JOIN mimiciv_icu.outputevents oe
                      ON i.stay_id = oe.stay_id
                     AND oe.charttime >= i.intime
                     AND oe.charttime < i.intime + INTERVAL '24 hours'
                    GROUP BY i.stay_id
                )
                SELECT
                    COUNT(*) AS total_stays,
                    COUNT(*) FILTER (WHERE intake_ml > 0) AS stays_with_intake,
                    COUNT(*) FILTER (WHERE output_ml > 0) AS stays_with_output,
                    ROUND(MIN(intake_ml - output_ml)::numeric, 2) AS min_net_ml,
                    ROUND(
                        (
                            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY intake_ml - output_ml)
                        )::numeric,
                        2
                    ) AS median_net_ml,
                    ROUND(MAX(intake_ml - output_ml)::numeric, 2) AS max_net_ml
                FROM intake JOIN outtake USING (stay_id);
                """,
            )[0],
        }

        # 5. KDIGO AKI & Labs
        report["labs_and_aki"] = {
            "key_labs": _fetch_dicts(
                cur,
                """
                SELECT dl.itemid, dl.label, dl.fluid, COUNT(*) AS rows,
                       COUNT(DISTINCT le.hadm_id) AS distinct_hadm
                FROM mimiciv_hosp.labevents le
                JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
                WHERE le.itemid IN (50912, 50813, 50885, 51265, 51301)
                GROUP BY dl.itemid, dl.label, dl.fluid
                ORDER BY dl.itemid;
                """,
            ),
            "kdigo_creatinine_stays": _fetch_dicts(
                cur,
                """
                WITH stay_cr AS (
                    SELECT
                        i.stay_id,
                        le.charttime,
                        le.valuenum,
                        MIN(le.valuenum) OVER (
                            PARTITION BY i.stay_id
                            ORDER BY le.charttime
                            RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW
                        ) AS base_7d,
                        MIN(le.valuenum) OVER (
                            PARTITION BY i.stay_id
                            ORDER BY le.charttime
                            RANGE BETWEEN INTERVAL '48 hours' PRECEDING AND CURRENT ROW
                        ) AS min_48h
                    FROM mimiciv_icu.icustays i
                    JOIN mimiciv_hosp.labevents le
                      ON i.subject_id = le.subject_id
                     AND le.itemid = 50912
                     AND le.valuenum IS NOT NULL
                     AND le.charttime >= i.intime - INTERVAL '7 days'
                     AND le.charttime <= i.outtime
                ),
                per_stay AS (
                    SELECT
                        stay_id,
                        COUNT(*) FILTER (WHERE valuenum IS NOT NULL) AS cr_obs,
                        BOOL_OR((valuenum - min_48h) >= 0.3 OR valuenum >= 1.5 * base_7d)
                            AS aki_stage_ge1
                    FROM stay_cr
                    GROUP BY stay_id
                )
                SELECT
                    COUNT(*) FILTER (WHERE cr_obs >= 2) AS stays_with_ge2_cr,
                    COUNT(*) FILTER (WHERE aki_stage_ge1) AS stays_meeting_kdigo_cr_aki
                FROM per_stay;
                """,
            )[0],
        }

        # 6. Suspected Infection / Sepsis-3 signals & vitals/weight
        report["sepsis_and_vitals"] = {
            "icd_sepsis_admissions": _fetch_dicts(
                cur,
                """
                SELECT COUNT(DISTINCT d.hadm_id) AS hadm_count,
                       COUNT(DISTINCT i.stay_id) AS stay_count
                FROM mimiciv_hosp.diagnoses_icd d
                JOIN mimiciv_hosp.d_icd_diagnoses dd
                  ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
                LEFT JOIN mimiciv_icu.icustays i ON d.hadm_id = i.hadm_id
                WHERE LOWER(dd.long_title) LIKE '%sepsis%'
                   OR LOWER(dd.long_title) LIKE '%septic shock%';
                """,
            )[0],
            "micro_and_abx": _fetch_dicts(
                cur,
                """
                SELECT
                    (SELECT COUNT(DISTINCT hadm_id) FROM mimiciv_hosp.microbiologyevents
                     WHERE hadm_id IS NOT NULL) AS micro_hadms,
                    (SELECT COUNT(DISTINCT stay_id) FROM mimiciv_icu.inputevents
                     WHERE LOWER(ordercategoryname) LIKE '%antibiotic%') AS abx_iv_stays,
                    (SELECT COUNT(DISTINCT hadm_id) FROM mimiciv_hosp.prescriptions)
                        AS prescription_hadms;
                """,
            )[0],
            "icu_chart_items": _fetch_dicts(
                cur,
                """
                SELECT ce.itemid, di.label, COUNT(*) AS rows, COUNT(DISTINCT ce.stay_id) AS stays
                FROM mimiciv_icu.chartevents ce
                JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
                WHERE ce.itemid IN (220045, 220179, 220050, 220181, 220052, 220277, 226512, 224639)
                GROUP BY ce.itemid, di.label
                ORDER BY rows DESC;
                """,
            ),
        }

        # 7. Mechanical Ventilation vs TPN / Parenteral Nutrition
        report["ventilation_vs_tpn"] = {
            "vent_procedures": _fetch_dicts(
                cur,
                """
                SELECT pe.itemid, di.label, COUNT(*) AS rows, COUNT(DISTINCT pe.stay_id) AS stays
                FROM mimiciv_icu.procedureevents pe
                JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
                WHERE LOWER(di.label) LIKE '%vent%' OR LOWER(di.label) LIKE '%intubat%'
                GROUP BY pe.itemid, di.label
                ORDER BY stays DESC, rows DESC;
                """,
            ),
            "tpn_inputs": _fetch_dicts(
                cur,
                """
                SELECT ie.itemid, di.label, COUNT(*) AS rows, COUNT(DISTINCT ie.stay_id) AS stays
                FROM mimiciv_icu.inputevents ie
                JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
                WHERE LOWER(di.label) LIKE '%tpn%'
                   OR LOWER(di.label) LIKE '%parenteral%'
                   OR LOWER(di.label) LIKE '%amino%'
                   OR LOWER(di.label) LIKE '%lipid%'
                GROUP BY ie.itemid, di.label
                ORDER BY stays DESC, rows DESC;
                """,
            ),
        }

        # 8. ED-to-ICU FHIR Continuity
        report["fhir_ed_icu_continuity"] = {
            "ed_vitals_loinc": _fetch_dicts(
                cur,
                """
                SELECT loinc_code, display, unit, COUNT(*) AS rows,
                       COUNT(DISTINCT encounter_fhir_id) AS ed_visits
                FROM fhir_r4.fhir_observation_vitals_ed
                GROUP BY loinc_code, display, unit
                ORDER BY rows DESC;
                """,
            ),
            "ed_to_icu_shock_index_eligible": _fetch_dicts(
                cur,
                """
                WITH ed_hr AS (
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
                SELECT
                    COUNT(DISTINCT i.stay_id) AS icu_stays_with_ed_shock_index,
                    COUNT(DISTINCT fp.mimic_subject_id) AS patients_with_ed_shock_index,
                    ROUND(AVG(hr.mean_hr / sbp.mean_sbp)::numeric, 2) AS avg_ed_shock_index
                FROM mimiciv_icu.icustays i
                JOIN fhir_r4.fhir_encounter fe ON i.hadm_id = fe.mimic_hadm_id
                JOIN fhir_r4.fhir_encounter_ed fed ON fed.part_of_encounter_fhir_id = fe.fhir_id
                JOIN fhir_r4.fhir_patient fp ON fed.patient_fhir_id = fp.fhir_id
                JOIN ed_hr hr ON hr.encounter_fhir_id = fed.fhir_id
                JOIN ed_sbp sbp ON sbp.encounter_fhir_id = fed.fhir_id;
                """,
            )[0],
            "fhir_condition_counts": _fetch_dicts(
                cur,
                """
                SELECT source_profile, COUNT(*) AS rows, COUNT(DISTINCT patient_fhir_id) AS patients
                FROM fhir_r4.fhir_condition
                GROUP BY source_profile;
                """,
            ),
            "fhir_med_admin_icu_summary": _fetch_dicts(
                cur,
                """
                SELECT COUNT(*) AS rows,
                       COUNT(DISTINCT patient_fhir_id) AS patients,
                       COUNT(DISTINCT encounter_fhir_id) AS icu_encounters,
                       COUNT(*) FILTER (WHERE rate_value IS NOT NULL) AS rows_with_rate
                FROM fhir_r4.fhir_med_admin_icu;
                """,
            )[0],
        }

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-url", default=_default_db_url())
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT_DIR / "data" / "profile_demo_cohort.json",
    )
    args = parser.parse_args()

    report = profile_cohort(args.db_url)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"Wrote cohort profiling report to {args.out}")
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
