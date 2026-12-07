"""Deterministic builder for the 75-question ChartSpec Clinical SQL benchmark."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATASET_DIR = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical"


def _q(
    qid: int,
    category: str,
    difficulty: str,
    trap_summary: str,
    question: str,
    sql: str,
) -> dict[str, Any]:
    return {
        "question_id": qid,
        "db_id": "chartspec_clinical",
        "category": category,
        "difficulty": difficulty,
        "trap_summary": trap_summary,
        "question": question,
        "evidence": "",
        "SQL": " ".join(sql.split()),
    }


def get_benchmark_items() -> list[dict[str, Any]]:
    # 5 categories x (4 simple + 6 moderate + 5 hard) = 20 simple, 30 moderate, 25 hard (75 total)
    return [
        # =====================================================================
        # Category 1: cryptic_lookup (Q1 - Q15)
        # =====================================================================
        _q(
            1,
            "cryptic_lookup",
            "simple",
            "d_labitems Blood vs Urine fluid filter for Glucose",
            "How many blood Glucose lab measurements exist in labevents across all patients? Return blood_glucose_count.",
            """
            SELECT COUNT(*) AS blood_glucose_count
            FROM mimiciv_hosp.labevents le
            JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
            WHERE dl.label = 'Glucose' AND dl.fluid = 'Blood'
            """,
        ),
        _q(
            2,
            "cryptic_lookup",
            "simple",
            "d_labitems itemid lookup for Lactate",
            "How many distinct hospital admissions had at least one Blood Lactate measurement in labevents? Return admission_count.",
            """
            SELECT COUNT(DISTINCT le.hadm_id) AS admission_count
            FROM mimiciv_hosp.labevents le
            JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
            WHERE dl.label = 'Lactate' AND dl.fluid = 'Blood' AND le.hadm_id IS NOT NULL
            """,
        ),
        _q(
            3,
            "cryptic_lookup",
            "simple",
            "d_items linksto procedureevents lookup for Invasive Ventilation",
            "How many distinct ICU stays received Invasive Ventilation in procedureevents? Return vent_stay_count.",
            """
            SELECT COUNT(DISTINCT pe.stay_id) AS vent_stay_count
            FROM mimiciv_icu.procedureevents pe
            JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
            WHERE di.label = 'Invasive Ventilation' AND pe.stay_id IS NOT NULL
            """,
        ),
        _q(
            4,
            "cryptic_lookup",
            "simple",
            "d_items lookup for Admission Weight (Kg)",
            "What is the overall average Admission Weight (Kg) in chartevents across all numeric measurements? Return avg_admission_weight_kg rounded to 2 decimal places.",
            """
            SELECT ROUND(AVG(ce.valuenum)::numeric, 2) AS avg_admission_weight_kg
            FROM mimiciv_icu.chartevents ce
            JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
            WHERE di.label = 'Admission Weight (Kg)' AND ce.valuenum IS NOT NULL
            """,
        ),
        _q(
            5,
            "cryptic_lookup",
            "moderate",
            "d_labitems lookup for Creatinine abnormal flags",
            "For each ICU care unit (first_careunit), count how many ICU stays had at least one abnormal serum Creatinine lab result during the hospital admission. Return first_careunit and abnormal_cr_stays ordered by abnormal_cr_stays descending, first_careunit ascending.",
            """
            SELECT i.first_careunit,
                   COUNT(DISTINCT i.stay_id) AS abnormal_cr_stays
            FROM mimiciv_icu.icustays i
            JOIN mimiciv_hosp.labevents le ON i.hadm_id = le.hadm_id
            JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
            WHERE dl.label = 'Creatinine'
              AND dl.fluid = 'Blood'
              AND le.flag = 'abnormal'
            GROUP BY i.first_careunit
            ORDER BY abnormal_cr_stays DESC, i.first_careunit ASC
            """,
        ),
        _q(
            6,
            "cryptic_lookup",
            "moderate",
            "d_items lookup separating Arterial vs Non-Invasive BP systolic",
            "Compare the average systolic blood pressure in chartevents between Arterial Blood Pressure systolic and Non Invasive Blood Pressure systolic. Return measurement_type and avg_sbp rounded to 2 decimal places, ordered by measurement_type.",
            """
            SELECT di.label AS measurement_type,
                   ROUND(AVG(ce.valuenum)::numeric, 2) AS avg_sbp
            FROM mimiciv_icu.chartevents ce
            JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
            WHERE di.label IN ('Arterial Blood Pressure systolic', 'Non Invasive Blood Pressure systolic')
              AND ce.valuenum IS NOT NULL
            GROUP BY di.label
            ORDER BY di.label ASC
            """,
        ),
        _q(
            7,
            "cryptic_lookup",
            "moderate",
            "d_icd_diagnoses composite (icd_code, icd_version) join for Acute Kidney Failure",
            "How many distinct patients have an ICD-9 or ICD-10 diagnosis whose long_title mentions 'acute kidney failure'? Return patient_count.",
            """
            SELECT COUNT(DISTINCT d.subject_id) AS patient_count
            FROM mimiciv_hosp.diagnoses_icd d
            JOIN mimiciv_hosp.d_icd_diagnoses dd
              ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
            WHERE LOWER(dd.long_title) LIKE '%acute kidney failure%'
            """,
        ),
        _q(
            8,
            "cryptic_lookup",
            "moderate",
            "microbiologyevents positive organism isolate grain filtering",
            "List the top 5 most frequently isolated organisms (org_name) from BLOOD CULTURE specimens in microbiologyevents (counting distinct (micro_specimen_id, isolate_num) isolates rather than susceptibility rows). Return org_name and isolate_count ordered by isolate_count descending, org_name ascending.",
            """
            SELECT org_name,
                   COUNT(DISTINCT (micro_specimen_id, isolate_num)) AS isolate_count
            FROM mimiciv_hosp.microbiologyevents
            WHERE UPPER(spec_type_desc) = 'BLOOD CULTURE'
              AND org_name IS NOT NULL
            GROUP BY org_name
            ORDER BY isolate_count DESC, org_name ASC
            LIMIT 5
            """,
        ),
        _q(
            9,
            "cryptic_lookup",
            "moderate",
            "d_items GCS Eye/Verbal/Motor lookup",
            "For ICU stay 31269608, compute the average value of Heart Rate, Respiratory Rate, and O2 saturation pulseoxymetry in chartevents. Return item_label and avg_value rounded to 2 decimal places, ordered by item_label.",
            """
            SELECT di.label AS item_label,
                   ROUND(AVG(ce.valuenum)::numeric, 2) AS avg_value
            FROM mimiciv_icu.chartevents ce
            JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
            WHERE ce.stay_id = 31269608
              AND di.label IN ('Heart Rate', 'Respiratory Rate', 'O2 saturation pulseoxymetry')
              AND ce.valuenum IS NOT NULL
            GROUP BY di.label
            ORDER BY item_label ASC
            """,
        ),
        _q(
            10,
            "cryptic_lookup",
            "moderate",
            "d_labitems Hemoglobin combining 51222 and 50811",
            "What is the minimum and maximum Blood Hemoglobin value across all ICU patients' hospital admissions? Return min_hgb and max_hgb rounded to 2 decimal places.",
            """
            SELECT ROUND(MIN(le.valuenum)::numeric, 2) AS min_hgb,
                   ROUND(MAX(le.valuenum)::numeric, 2) AS max_hgb
            FROM mimiciv_hosp.labevents le
            JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
            JOIN mimiciv_icu.icustays i ON le.hadm_id = i.hadm_id
            WHERE dl.label = 'Hemoglobin'
              AND dl.fluid = 'Blood'
              AND le.valuenum IS NOT NULL
            """,
        ),
        _q(
            11,
            "cryptic_lookup",
            "hard",
            "d_items GCS total minimum per ICU stay",
            "Find the 5 ICU stays with the lowest minimum GCS total score (sum of GCS - Eye Opening, GCS - Verbal Response, and GCS - Motor Response recorded at the same charttime). Return stay_id and min_gcs_total ordered by min_gcs_total ascending, stay_id ascending.",
            """
            WITH gcs_time AS (
                SELECT ce.stay_id,
                       ce.charttime,
                       SUM(ce.valuenum) AS gcs_total
                FROM mimiciv_icu.chartevents ce
                JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
                WHERE ce.stay_id IS NOT NULL
                  AND ce.valuenum IS NOT NULL
                  AND di.label IN ('GCS - Eye Opening', 'GCS - Verbal Response', 'GCS - Motor Response')
                GROUP BY ce.stay_id, ce.charttime
                HAVING COUNT(DISTINCT di.itemid) = 3
            )
            SELECT stay_id, MIN(gcs_total)::integer AS min_gcs_total
            FROM gcs_time
            GROUP BY stay_id
            ORDER BY min_gcs_total ASC, stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            12,
            "cryptic_lookup",
            "hard",
            "microbiologyevents antibiotic resistance rate",
            "Among microbiology susceptibility tests in microbiologyevents, list the top 5 antibiotics (ab_name) with the highest number of resistant ('R') isolates. Return ab_name and resistant_count ordered by resistant_count descending, ab_name ascending.",
            """
            SELECT ab_name, COUNT(*) AS resistant_count
            FROM mimiciv_hosp.microbiologyevents
            WHERE interpretation = 'R' AND ab_name IS NOT NULL
            GROUP BY ab_name
            ORDER BY resistant_count DESC, ab_name ASC
            LIMIT 5
            """,
        ),
        _q(
            13,
            "cryptic_lookup",
            "hard",
            "d_labitems Platelets & Bilirubin thrombocytopenia + hyperbilirubinemia overlap",
            "How many distinct ICU stays had both thrombocytopenia (Blood Platelet Count < 100) and hyperbilirubinemia (Blood Bilirubin, Total >= 2.0) during their hospital admission? Return stay_count.",
            """
            WITH low_plt AS (
                SELECT DISTINCT le.hadm_id
                FROM mimiciv_hosp.labevents le
                JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
                WHERE dl.label = 'Platelet Count' AND dl.fluid = 'Blood'
                  AND le.valuenum < 100 AND le.hadm_id IS NOT NULL
            ),
            high_bili AS (
                SELECT DISTINCT le.hadm_id
                FROM mimiciv_hosp.labevents le
                JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
                WHERE dl.label = 'Bilirubin, Total' AND dl.fluid = 'Blood'
                  AND le.valuenum >= 2.0 AND le.hadm_id IS NOT NULL
            )
            SELECT COUNT(DISTINCT i.stay_id) AS stay_count
            FROM mimiciv_icu.icustays i
            JOIN low_plt lp ON i.hadm_id = lp.hadm_id
            JOIN high_bili hb ON i.hadm_id = hb.hadm_id
            """,
        ),
        _q(
            14,
            "cryptic_lookup",
            "hard",
            "d_items Invasive vs Non-invasive ventilation overlap",
            "How many ICU stays received both Invasive Ventilation and Non-invasive Ventilation in procedureevents? Return stay_count.",
            """
            WITH inv AS (
                SELECT DISTINCT pe.stay_id
                FROM mimiciv_icu.procedureevents pe
                JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
                WHERE di.label = 'Invasive Ventilation' AND pe.stay_id IS NOT NULL
            ),
            niv AS (
                SELECT DISTINCT pe.stay_id
                FROM mimiciv_icu.procedureevents pe
                JOIN mimiciv_icu.d_items di ON pe.itemid = di.itemid
                WHERE di.label = 'Non-invasive Ventilation' AND pe.stay_id IS NOT NULL
            )
            SELECT COUNT(*) AS stay_count
            FROM inv JOIN niv USING (stay_id)
            """,
        ),
        _q(
            15,
            "cryptic_lookup",
            "hard",
            "d_labitems Lactate > 4.0 mmol/L ICU admission mortality rate without stay fan-out",
            "Among ICU admissions with a peak Blood Lactate > 4.0 mmol/L during the admission, what percentage resulted in in-hospital death (hospital_expire_flag = 1)? Count each hospital admission once. Return admission_count and mortality_pct rounded to 2 decimal places.",
            """
            WITH high_lac AS (
                SELECT DISTINCT le.hadm_id
                FROM mimiciv_hosp.labevents le
                JOIN mimiciv_hosp.d_labitems dl ON le.itemid = dl.itemid
                WHERE dl.label = 'Lactate' AND dl.fluid = 'Blood'
                  AND le.valuenum > 4.0 AND le.hadm_id IS NOT NULL
            )
            SELECT COUNT(*) AS admission_count,
                   ROUND(100.0 * AVG(a.hospital_expire_flag)::numeric, 2) AS mortality_pct
            FROM mimiciv_hosp.admissions a
            JOIN high_lac hl ON a.hadm_id = hl.hadm_id
            WHERE EXISTS (
                SELECT 1 FROM mimiciv_icu.icustays i WHERE i.hadm_id = a.hadm_id
            )
            """,
        ),

        # =====================================================================
        # Category 2: unit_normalization (Q16 - Q30)
        # =====================================================================
        _q(
            16,
            "unit_normalization",
            "simple",
            "inputevents amountuom = 'ml' filter vs mixing mg/mcg/units",
            "What is the total IV/fluid volume in milliliters (amountuom = 'ml') recorded in inputevents for ICU stay 31269608? Return total_intake_ml rounded to 2 decimal places.",
            """
            SELECT ROUND(SUM(amount)::numeric, 2) AS total_intake_ml
            FROM mimiciv_icu.inputevents
            WHERE stay_id = 31269608 AND LOWER(amountuom) = 'ml'
            """,
        ),
        _q(
            17,
            "unit_normalization",
            "simple",
            "Vasopressin rateuom = units/hour separation",
            "How many Vasopressin infusion rows and distinct ICU stays exist in inputevents, and what is the average Vasopressin infusion rate in units/hour? Return event_count, stay_count, and avg_rate_units_hr rounded to 4 decimal places.",
            """
            SELECT COUNT(*) AS event_count,
                   COUNT(DISTINCT ie.stay_id) AS stay_count,
                   ROUND(AVG(ie.rate)::numeric, 4) AS avg_rate_units_hr
            FROM mimiciv_icu.inputevents ie
            JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
            WHERE di.label = 'Vasopressin' AND ie.rate IS NOT NULL
            """,
        ),
        _q(
            18,
            "unit_normalization",
            "simple",
            "Distinct amountuom audit in inputevents",
            "List each distinct amountuom in inputevents along with its row count, ordered by row count descending.",
            """
            SELECT amountuom, COUNT(*) AS row_count
            FROM mimiciv_icu.inputevents
            GROUP BY amountuom
            ORDER BY row_count DESC, amountuom ASC
            """,
        ),
        _q(
            19,
            "unit_normalization",
            "simple",
            "outputevents uniform mL unit verification",
            "What is the total urine and fluid output volume (mL) recorded in outputevents across all ICU stays? Return total_output_ml rounded to 2 decimal places.",
            """
            SELECT ROUND(SUM(value)::numeric, 2) AS total_output_ml
            FROM mimiciv_icu.outputevents
            WHERE LOWER(valueuom) = 'ml'
            """,
        ),
        _q(
            20,
            "unit_normalization",
            "moderate",
            "mEq vs mEq. trailing period normalization in inputevents",
            "In inputevents, some electrolyte rows use 'mEq' and others use 'mEq.' with a trailing period. Combine both normalized spellings and compute total mEq administered per item label for the top 5 items. Return label and total_meq rounded to 2 decimal places, ordered by total_meq descending.",
            """
            SELECT di.label,
                   ROUND(SUM(ie.amount)::numeric, 2) AS total_meq
            FROM mimiciv_icu.inputevents ie
            JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
            WHERE LOWER(RTRIM(ie.amountuom, '.')) = 'meq'
              AND ie.amount IS NOT NULL
            GROUP BY di.label
            ORDER BY total_meq DESC, di.label ASC
            LIMIT 5
            """,
        ),
        _q(
            21,
            "unit_normalization",
            "moderate",
            "Norepinephrine Equivalent (NEE) per vasopressor including Vasopressin conversion",
            "Compute the average Norepinephrine-Equivalent (NEE) dose rate in mcg/kg/min for each vasopressor in inputevents (Norepinephrine x1.0, Epinephrine x1.0, Phenylephrine x0.1, Dopamine x0.01, Vasopressin units/hour converted as (rate / 60.0) * 2.5). Return label, distinct_stays, and avg_nee_mcg_kg_min rounded to 4 decimal places, ordered by avg_nee_mcg_kg_min descending.",
            """
            SELECT di.label,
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
            ORDER BY avg_nee_mcg_kg_min DESC, di.label ASC
            """,
        ),
        _q(
            22,
            "unit_normalization",
            "moderate",
            "First-24h fluid intake excluding drug mg/units rows",
            "Find the top 5 ICU stays by total fluid volume intake (mL only, excluding mg/mcg/units) in the first 24 hours after ICU admission. Return stay_id and intake_ml rounded to 2 decimal places, ordered by intake_ml descending, stay_id ascending.",
            """
            SELECT i.stay_id,
                   ROUND(SUM(ie.amount)::numeric, 2) AS intake_ml
            FROM mimiciv_icu.icustays i
            JOIN mimiciv_icu.inputevents ie
              ON i.stay_id = ie.stay_id
             AND LOWER(ie.amountuom) = 'ml'
             AND ie.starttime >= i.intime
             AND ie.starttime < i.intime + INTERVAL '24 hours'
            GROUP BY i.stay_id
            ORDER BY intake_ml DESC, i.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            23,
            "unit_normalization",
            "moderate",
            "Norepinephrine weight-normalized total dose vs rate",
            "For ICU stays receiving Norepinephrine (itemid 221906), find the top 5 stays by maximum infusion rate (mcg/kg/min). Return stay_id and max_norepi_rate rounded to 4 decimal places, ordered by max_norepi_rate descending, stay_id ascending.",
            """
            SELECT stay_id,
                   ROUND(MAX(rate)::numeric, 4) AS max_norepi_rate
            FROM mimiciv_icu.inputevents
            WHERE itemid = 221906 AND rate IS NOT NULL AND stay_id IS NOT NULL
            GROUP BY stay_id
            ORDER BY max_norepi_rate DESC, stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            24,
            "unit_normalization",
            "moderate",
            "Temperature Fahrenheit to Celsius conversion from chartevents",
            "Convert ICU 'Temperature Fahrenheit' measurements in chartevents to Celsius ((F - 32) * 5 / 9) and return the overall mean temperature in Fahrenheit and Celsius across all valid readings (> 80 F and < 115 F). Return mean_temp_f and mean_temp_c rounded to 2 decimal places.",
            """
            SELECT ROUND(AVG(ce.valuenum)::numeric, 2) AS mean_temp_f,
                   ROUND(AVG((ce.valuenum - 32.0) * 5.0 / 9.0)::numeric, 2) AS mean_temp_c
            FROM mimiciv_icu.chartevents ce
            JOIN mimiciv_icu.d_items di ON ce.itemid = di.itemid
            WHERE di.label = 'Temperature Fahrenheit'
              AND ce.valuenum > 80 AND ce.valuenum < 115
            """,
        ),
        _q(
            25,
            "unit_normalization",
            "moderate",
            "Separating Crystalloid vs Colloid mL intake",
            "Compare total fluid intake in mL between '02-Fluids (Crystalloids)' and '04-Fluids (Colloids)' in inputevents. Return ordercategoryname, stay_count, and total_ml rounded to 2 decimal places, ordered by ordercategoryname.",
            """
            SELECT ordercategoryname,
                   COUNT(DISTINCT stay_id) AS stay_count,
                   ROUND(SUM(amount)::numeric, 2) AS total_ml
            FROM mimiciv_icu.inputevents
            WHERE ordercategoryname IN ('02-Fluids (Crystalloids)', '04-Fluids (Colloids)')
              AND LOWER(amountuom) = 'ml'
            GROUP BY ordercategoryname
            ORDER BY ordercategoryname ASC
            """,
        ),
        _q(
            26,
            "unit_normalization",
            "hard",
            "Peak combined NEE vasopressor dose per stay across multiple pressors",
            "For ICU stays receiving vasopressors (Norepinephrine, Epinephrine, Phenylephrine, Dopamine, or Vasopressin), find the top 5 stays with the highest average Norepinephrine-Equivalent (NEE) dose rate in mcg/kg/min (converting Vasopressin units/hour via (rate / 60.0) * 2.5). Return stay_id and avg_nee_mcg_kg_min rounded to 4 decimal places, ordered by avg_nee_mcg_kg_min descending, stay_id ascending.",
            """
            SELECT ie.stay_id,
                   ROUND(AVG(
                       CASE
                           WHEN ie.itemid IN (221906, 221289) THEN ie.rate
                           WHEN ie.itemid = 221749 THEN ie.rate * 0.1
                           WHEN ie.itemid = 221662 THEN ie.rate * 0.01
                           WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5
                       END
                   )::numeric, 4) AS avg_nee_mcg_kg_min
            FROM mimiciv_icu.inputevents ie
            WHERE ie.itemid IN (221906, 221289, 221749, 221662, 222315)
              AND ie.rate IS NOT NULL AND ie.stay_id IS NOT NULL
            GROUP BY ie.stay_id
            ORDER BY avg_nee_mcg_kg_min DESC, ie.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            27,
            "unit_normalization",
            "hard",
            "First-24h true urine output normalized by Admission Weight (mL/kg/hr)",
            "Find the 5 ICU stays with the lowest first-24h weight-normalized urine output (mL/kg/hr, summing canonical MIT-LCP urine outputevents itemids subtracting GU irrigant 227488 with 0 mL for anuric stays, divided by stay-mean Admission Weight (Kg) * 24). Return stay_id and uo_ml_kg_hr rounded to 2 decimal places, ordered by uo_ml_kg_hr ascending, stay_id ascending.",
            """
            WITH uo_24h AS (
                SELECT i.stay_id,
                       COALESCE(SUM(
                           CASE WHEN oe.itemid = 227488 THEN -oe.value ELSE oe.value END
                       ), 0) AS total_uo_ml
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
            wt AS (
                SELECT stay_id, AVG(valuenum) AS weight_kg
                FROM mimiciv_icu.chartevents
                WHERE itemid = 226512 AND valuenum > 0
                GROUP BY stay_id
            )
            SELECT u.stay_id,
                   ROUND((u.total_uo_ml / (w.weight_kg * 24.0))::numeric, 2) AS uo_ml_kg_hr
            FROM uo_24h u
            JOIN wt w ON u.stay_id = w.stay_id
            ORDER BY uo_ml_kg_hr ASC, u.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            28,
            "unit_normalization",
            "hard",
            "Oliguria (< 0.5 mL/kg/hr) vs non-oliguria hospital mortality",
            "Compare in-hospital mortality percentage between ICU stays with oliguric first-24h urine output (< 0.5 mL/kg/hr using canonical MIT-LCP urine outputevents itemids subtracting GU irrigant 227488, including anuric 0 mL stays, normalized by stay-mean Admission Weight) and those with >= 0.5 mL/kg/hr. Return oliguria_flag, stay_count, and hospital_mortality_pct rounded to 2 decimal places, ordered by oliguria_flag.",
            """
            WITH uo_24h AS (
                SELECT i.stay_id,
                       i.hadm_id,
                       COALESCE(SUM(
                           CASE WHEN oe.itemid = 227488 THEN -oe.value ELSE oe.value END
                       ), 0) AS total_uo_ml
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
                GROUP BY i.stay_id, i.hadm_id
            ),
            wt AS (
                SELECT stay_id, AVG(valuenum) AS weight_kg
                FROM mimiciv_icu.chartevents
                WHERE itemid = 226512 AND valuenum > 0
                GROUP BY stay_id
            )
            SELECT ((u.total_uo_ml / (w.weight_kg * 24.0)) < 0.5) AS oliguria_flag,
                   COUNT(*) AS stay_count,
                   ROUND(100.0 * AVG(a.hospital_expire_flag)::numeric, 2) AS hospital_mortality_pct
            FROM uo_24h u
            JOIN wt w ON u.stay_id = w.stay_id
            JOIN mimiciv_hosp.admissions a ON u.hadm_id = a.hadm_id
            GROUP BY oliguria_flag
            ORDER BY oliguria_flag ASC
            """,
        ),
        _q(
            29,
            "unit_normalization",
            "hard",
            "Separating mg vs mcg drug doses in inputevents",
            "Convert all 'mg' and 'mcg' drug administration rows in inputevents into unified milligrams (mg = amount, mcg = amount / 1000.0) and list the top 5 medications by total mg delivered. Return label and total_mg rounded to 2 decimal places, ordered by total_mg descending, label ascending.",
            """
            SELECT di.label,
                   ROUND(SUM(
                       CASE
                           WHEN LOWER(ie.amountuom) = 'mg' THEN ie.amount
                           WHEN LOWER(ie.amountuom) = 'mcg' THEN ie.amount / 1000.0
                       END
                   )::numeric, 2) AS total_mg
            FROM mimiciv_icu.inputevents ie
            JOIN mimiciv_icu.d_items di ON ie.itemid = di.itemid
            WHERE LOWER(ie.amountuom) IN ('mg', 'mcg')
              AND ie.amount IS NOT NULL
            GROUP BY di.label
            ORDER BY total_mg DESC, di.label ASC
            LIMIT 5
            """,
        ),
        _q(
            30,
            "unit_normalization",
            "hard",
            "Weight-adjusted Norepinephrine + Vasopressin dual-pressor stays",
            "How many ICU stays received BOTH Norepinephrine (mcg/kg/min) and Vasopressin (units/hour), and what is their mean ICU length of stay in days? Return dual_pressor_stays and avg_icu_los_days rounded to 2 decimal places.",
            """
            WITH ne AS (
                SELECT DISTINCT stay_id FROM mimiciv_icu.inputevents
                WHERE itemid = 221906 AND stay_id IS NOT NULL
            ),
            vp AS (
                SELECT DISTINCT stay_id FROM mimiciv_icu.inputevents
                WHERE itemid = 222315 AND stay_id IS NOT NULL
            )
            SELECT COUNT(*) AS dual_pressor_stays,
                   ROUND(AVG(i.los)::numeric, 2) AS avg_icu_los_days
            FROM mimiciv_icu.icustays i
            JOIN ne ON i.stay_id = ne.stay_id
            JOIN vp ON i.stay_id = vp.stay_id
            """,
        ),

        # =====================================================================
        # Category 3: grain_fanout (Q31 - Q45)
        # =====================================================================
        _q(
            31,
            "grain_fanout",
            "simple",
            "Distinct patients with ICU stays vs icustays row count",
            "How many patients have more than one ICU stay across the database? Return multi_icustay_patients.",
            """
            SELECT COUNT(*) AS multi_icustay_patients
            FROM (
                SELECT subject_id
                FROM mimiciv_icu.icustays
                GROUP BY subject_id
                HAVING COUNT(*) > 1
            ) t
            """,
        ),
        _q(
            32,
            "grain_fanout",
            "simple",
            "Admissions with multiple ICU stays",
            "How many hospital admissions (hadm_id) include more than one ICU stay? Return multi_icustay_admissions.",
            """
            SELECT COUNT(*) AS multi_icustay_admissions
            FROM (
                SELECT hadm_id
                FROM mimiciv_icu.icustays
                GROUP BY hadm_id
                HAVING COUNT(*) > 1
            ) t
            """,
        ),
        _q(
            33,
            "grain_fanout",
            "simple",
            "Patient-level average age without admission/stay fan-out",
            "What is the average anchor_age across the 100 unique patients, and what is the average anchor_age weighted by ICU stay count (each ICU stay counted once)? Return patient_avg_age and stay_weighted_avg_age rounded to 2 decimal places.",
            """
            SELECT
                (SELECT ROUND(AVG(anchor_age)::numeric, 2) FROM mimiciv_hosp.patients)
                    AS patient_avg_age,
                (SELECT ROUND(AVG(p.anchor_age)::numeric, 2)
                 FROM mimiciv_icu.icustays i
                 JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id)
                    AS stay_weighted_avg_age
            """,
        ),
        _q(
            34,
            "grain_fanout",
            "simple",
            "Unique hospital mortality count without ICU stay multiplication",
            "How many unique hospital admissions had in-hospital death (hospital_expire_flag = 1), and how many of those admissions had at least one ICU stay? Return total_expire_admissions and icu_expire_admissions.",
            """
            SELECT
                (SELECT COUNT(*) FROM mimiciv_hosp.admissions WHERE hospital_expire_flag = 1)
                    AS total_expire_admissions,
                (SELECT COUNT(DISTINCT a.hadm_id)
                 FROM mimiciv_hosp.admissions a
                 JOIN mimiciv_icu.icustays i ON a.hadm_id = i.hadm_id
                 WHERE a.hospital_expire_flag = 1)
                    AS icu_expire_admissions
            """,
        ),
        _q(
            35,
            "grain_fanout",
            "moderate",
            "Pre-aggregated intake & output totals per stay without M:N explosion",
            "For ICU stay 31269608, compute total fluid intake in mL (inputevents amountuom = 'ml') and total fluid output in mL (outputevents valueuom = 'ml') across the entire ICU stay without fan-out. Return stay_id, total_intake_ml, and total_output_ml rounded to 2 decimal places.",
            """
            SELECT i.stay_id,
                   ROUND(COALESCE((
                       SELECT SUM(ie.amount) FROM mimiciv_icu.inputevents ie
                       WHERE ie.stay_id = i.stay_id AND LOWER(ie.amountuom) = 'ml'
                   ), 0)::numeric, 2) AS total_intake_ml,
                   ROUND(COALESCE((
                       SELECT SUM(oe.value) FROM mimiciv_icu.outputevents oe
                       WHERE oe.stay_id = i.stay_id AND LOWER(oe.valueuom) = 'ml'
                   ), 0)::numeric, 2) AS total_output_ml
            FROM mimiciv_icu.icustays i
            WHERE i.stay_id = 31269608
            """,
        ),
        _q(
            36,
            "grain_fanout",
            "moderate",
            "Average ICU LOS per admission vs per stay",
            "For admissions that had at least one ICU stay, compute the average total ICU length of stay per hospital admission (summing ICU LOS across multiple stays in the same admission first). Return icu_admission_count and avg_total_icu_los_per_adm rounded to 2 decimal places.",
            """
            WITH adm_los AS (
                SELECT hadm_id, SUM(los) AS total_los
                FROM mimiciv_icu.icustays
                GROUP BY hadm_id
            )
            SELECT COUNT(*) AS icu_admission_count,
                   ROUND(AVG(total_los)::numeric, 2) AS avg_total_icu_los_per_adm
            FROM adm_los
            """,
        ),
        _q(
            37,
            "grain_fanout",
            "moderate",
            "Avoiding diagnoses_icd fan-out when computing ICU LOS",
            "Compare the average ICU stay length of stay (days) between ICU stays whose hospital admission has a Sepsis diagnosis (ICD long_title matching 'sepsis' or 'septic shock') and those without. Count each ICU stay exactly once. Return has_sepsis, stay_count, and avg_los_days rounded to 2 decimal places, ordered by has_sepsis.",
            """
            WITH sepsis_hadms AS (
                SELECT DISTINCT d.hadm_id
                FROM mimiciv_hosp.diagnoses_icd d
                JOIN mimiciv_hosp.d_icd_diagnoses dd
                  ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
                WHERE LOWER(dd.long_title) LIKE '%sepsis%'
                   OR LOWER(dd.long_title) LIKE '%septic shock%'
            )
            SELECT (sh.hadm_id IS NOT NULL) AS has_sepsis,
                   COUNT(*) AS stay_count,
                   ROUND(AVG(i.los)::numeric, 2) AS avg_los_days
            FROM mimiciv_icu.icustays i
            LEFT JOIN sepsis_hadms sh ON i.hadm_id = sh.hadm_id
            GROUP BY has_sepsis
            ORDER BY has_sepsis ASC
            """,
        ),
        _q(
            38,
            "grain_fanout",
            "moderate",
            "Patient-level admission count distribution without event join fan-out",
            "For each gender ('F', 'M'), report unique patient count, total hospital admissions, and average admissions per patient. Return gender, patient_count, admission_count, and avg_admissions_per_patient rounded to 2 decimal places, ordered by gender.",
            """
            WITH pat_adm AS (
                SELECT p.subject_id, p.gender, COUNT(a.hadm_id) AS adm_cnt
                FROM mimiciv_hosp.patients p
                LEFT JOIN mimiciv_hosp.admissions a ON p.subject_id = a.subject_id
                GROUP BY p.subject_id, p.gender
            )
            SELECT gender,
                   COUNT(*) AS patient_count,
                   SUM(adm_cnt)::integer AS admission_count,
                   ROUND(AVG(adm_cnt)::numeric, 2) AS avg_admissions_per_patient
            FROM pat_adm
            GROUP BY gender
            ORDER BY gender ASC
            """,
        ),
        _q(
            39,
            "grain_fanout",
            "moderate",
            "Avoiding labevents fan-out on stay mortality",
            "Among ICU stays with at least one Blood Lactate measurement > 2.0 mmol/L during the ICU stay, count each ICU stay once and compute how many belonged to admissions where the patient died in hospital. Return elevated_lactate_stays and in_hospital_deaths.",
            """
            WITH lac_stays AS (
                SELECT DISTINCT i.stay_id, i.hadm_id
                FROM mimiciv_icu.icustays i
                JOIN mimiciv_hosp.labevents le
                  ON i.subject_id = le.subject_id
                 AND le.itemid = 50813
                 AND le.valuenum > 2.0
                 AND le.charttime >= i.intime
                 AND le.charttime <= COALESCE(i.outtime, i.intime + INTERVAL '30 days')
            )
            SELECT COUNT(*) AS elevated_lactate_stays,
                   SUM(a.hospital_expire_flag)::integer AS in_hospital_deaths
            FROM lac_stays ls
            JOIN mimiciv_hosp.admissions a ON ls.hadm_id = a.hadm_id
            """,
        ),
        _q(
            40,
            "grain_fanout",
            "moderate",
            "Avoiding prescriptions fan-out when counting ICU stays per antibiotic",
            "Count distinct ICU admissions that received Vancomycin in prescriptions, and report their average hospital length of stay in days (dischtime - admittime). Count each admission once. Return admission_count and avg_hosp_los_days rounded to 2 decimal places.",
            """
            WITH vanc_hadm AS (
                SELECT DISTINCT pr.hadm_id
                FROM mimiciv_hosp.prescriptions pr
                JOIN mimiciv_icu.icustays i ON pr.hadm_id = i.hadm_id
                WHERE LOWER(pr.drug) LIKE '%vancomycin%'
            )
            SELECT COUNT(*) AS admission_count,
                   ROUND(AVG(EXTRACT(EPOCH FROM (a.dischtime - a.admittime)) / 86400.0)::numeric, 2)
                       AS avg_hosp_los_days
            FROM mimiciv_hosp.admissions a
            JOIN vanc_hadm vh ON a.hadm_id = vh.hadm_id
            WHERE a.dischtime IS NOT NULL
            """,
        ),
        _q(
            41,
            "grain_fanout",
            "hard",
            "Patient-level 28-day mortality anchored to first ICU stay vs stay-level count",
            "Report both the patient-level 28-day mortality count (anchored strictly to each patient's first ICU stay intime) and the stay-level 28-day mortality event count (counting every ICU stay where death occurred within 28 days of intime). Return patient_28d_deaths and stay_level_28d_events.",
            """
            WITH first_icu AS (
                SELECT DISTINCT ON (subject_id) subject_id, stay_id, intime
                FROM mimiciv_icu.icustays
                ORDER BY subject_id, intime ASC
            )
            SELECT
                (SELECT COUNT(*)
                 FROM first_icu f
                 JOIN mimiciv_hosp.patients p ON f.subject_id = p.subject_id
                 WHERE p.dod IS NOT NULL AND p.dod::timestamp <= f.intime + INTERVAL '28 days')
                    AS patient_28d_deaths,
                (SELECT COUNT(*)
                 FROM mimiciv_icu.icustays i
                 JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id
                 WHERE p.dod IS NOT NULL AND p.dod::timestamp <= i.intime + INTERVAL '28 days')
                    AS stay_level_28d_events
            """,
        ),
        _q(
            42,
            "grain_fanout",
            "hard",
            "Pre-aggregated intake, output, and peak lactate at stay_id grain",
            "Across all 140 ICU stays, compute mean total stay fluid intake (mL), mean total stay fluid output (mL), and mean peak ICU Blood Lactate (mmol/L) without any join fan-out. Return mean_intake_ml, mean_output_ml, and mean_peak_lactate rounded to 2 decimal places.",
            """
            WITH intake AS (
                SELECT stay_id, SUM(amount) AS intake_ml
                FROM mimiciv_icu.inputevents
                WHERE LOWER(amountuom) = 'ml' AND stay_id IS NOT NULL
                GROUP BY stay_id
            ),
            outtake AS (
                SELECT stay_id, SUM(value) AS output_ml
                FROM mimiciv_icu.outputevents
                WHERE LOWER(valueuom) = 'ml' AND stay_id IS NOT NULL
                GROUP BY stay_id
            ),
            peak_lac AS (
                SELECT i.stay_id, MAX(le.valuenum) AS peak_lac
                FROM mimiciv_icu.icustays i
                JOIN mimiciv_hosp.labevents le
                  ON i.subject_id = le.subject_id
                 AND le.itemid = 50813
                 AND le.valuenum IS NOT NULL
                 AND le.charttime >= i.intime
                 AND le.charttime <= COALESCE(i.outtime, i.intime + INTERVAL '30 days')
                GROUP BY i.stay_id
            )
            SELECT ROUND(AVG(COALESCE(in1.intake_ml, 0))::numeric, 2) AS mean_intake_ml,
                   ROUND(AVG(COALESCE(out1.output_ml, 0))::numeric, 2) AS mean_output_ml,
                   ROUND(AVG(pl.peak_lac)::numeric, 2) AS mean_peak_lactate
            FROM mimiciv_icu.icustays i
            LEFT JOIN intake in1 ON i.stay_id = in1.stay_id
            LEFT JOIN outtake out1 ON i.stay_id = out1.stay_id
            LEFT JOIN peak_lac pl ON i.stay_id = pl.stay_id
            """,
        ),
        _q(
            43,
            "grain_fanout",
            "hard",
            "Patient-level total ICU days across multiple stays vs first ICU stay",
            "Find the top 5 patients by cumulative ICU length of stay across all their ICU stays. Return subject_id, icu_stay_count, and total_icu_los_days rounded to 2 decimal places, ordered by total_icu_los_days descending, subject_id ascending.",
            """
            SELECT subject_id,
                   COUNT(*) AS icu_stay_count,
                   ROUND(SUM(los)::numeric, 2) AS total_icu_los_days
            FROM mimiciv_icu.icustays
            GROUP BY subject_id
            ORDER BY total_icu_los_days DESC, subject_id ASC
            LIMIT 5
            """,
        ),
        _q(
            44,
            "grain_fanout",
            "hard",
            "Avoiding chartevents x inputevents fan-out for HR + Norepinephrine stays",
            "For ICU stays that received Norepinephrine (itemid 221906), compute each stay's mean Heart Rate (chartevents itemid 220045) and total Norepinephrine amount delivered in mg without cross-joining chartevents and inputevents. Return the top 5 stays by total Norepinephrine mg: stay_id, mean_hr (rounded to 2 decimal places), and total_norepi_mg (rounded to 2 decimal places), ordered by total_norepi_mg descending, stay_id ascending.",
            """
            WITH ne AS (
                SELECT stay_id, SUM(amount) AS total_norepi_mg
                FROM mimiciv_icu.inputevents
                WHERE itemid = 221906 AND LOWER(amountuom) = 'mg' AND stay_id IS NOT NULL
                GROUP BY stay_id
            ),
            hr AS (
                SELECT stay_id, AVG(valuenum) AS mean_hr
                FROM mimiciv_icu.chartevents
                WHERE itemid = 220045 AND valuenum IS NOT NULL AND stay_id IS NOT NULL
                GROUP BY stay_id
            )
            SELECT ne.stay_id,
                   ROUND(hr.mean_hr::numeric, 2) AS mean_hr,
                   ROUND(ne.total_norepi_mg::numeric, 2) AS total_norepi_mg
            FROM ne
            JOIN hr ON ne.stay_id = hr.stay_id
            ORDER BY total_norepi_mg DESC, ne.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            45,
            "grain_fanout",
            "hard",
            "Avoiding multi-stay admission duplication when counting distinct ICU patients by careunit",
            "For each first_careunit in icustays, return total stay_count, distinct_patient_count, and mean_stay_los_days rounded to 2 decimal places, ordered by stay_count descending, first_careunit ascending.",
            """
            SELECT first_careunit,
                   COUNT(*) AS stay_count,
                   COUNT(DISTINCT subject_id) AS distinct_patient_count,
                   ROUND(AVG(los)::numeric, 2) AS mean_stay_los_days
            FROM mimiciv_icu.icustays
            GROUP BY first_careunit
            ORDER BY stay_count DESC, first_careunit ASC
            """,
        ),

        # =====================================================================
        # Category 4: clinical_logic (Q46 - Q60)
        # =====================================================================
        _q(
            46,
            "clinical_logic",
            "simple",
            "First-24h net fluid balance median across all ICU stays",
            "Compute the mean first-24h net fluid balance (mL intake minus mL output within 24 hours of icustays.intime) across all 140 ICU stays. Return stay_count and mean_first_24h_net_balance_ml rounded to 2 decimal places.",
            """
            WITH intake_24h AS (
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
            SELECT COUNT(*) AS stay_count,
                   ROUND(AVG(in24.intake_ml - out24.output_ml)::numeric, 2)
                       AS mean_first_24h_net_balance_ml
            FROM intake_24h in24
            JOIN output_24h out24 USING (stay_id)
            """,
        ),
        _q(
            47,
            "clinical_logic",
            "simple",
            "Invasive mechanical ventilation duration summary",
            "How many ICU stays had Invasive Ventilation (procedureevents), and what is their average total ventilation duration in hours? Return ventilated_stays and avg_vent_hours rounded to 2 decimal places.",
            """
            WITH per_stay AS (
                SELECT stay_id,
                       SUM(EXTRACT(EPOCH FROM (endtime - starttime)) / 3600.0) AS vent_hours
                FROM mimiciv_icu.procedureevents
                WHERE itemid = 225792 AND stay_id IS NOT NULL AND endtime > starttime
                GROUP BY stay_id
            )
            SELECT COUNT(*) AS ventilated_stays,
                   ROUND(AVG(vent_hours)::numeric, 2) AS avg_vent_hours
            FROM per_stay
            """,
        ),
        _q(
            48,
            "clinical_logic",
            "simple",
            "30-day ICU readmission count",
            "How many ICU stays are readmissions occurring within 30 days of a prior ICU discharge (outtime) for the same patient? Return readmission_30d_stays.",
            """
            WITH ordered AS (
                SELECT stay_id,
                       intime,
                       LAG(outtime) OVER (PARTITION BY subject_id ORDER BY intime) AS prev_outtime
                FROM mimiciv_icu.icustays
            )
            SELECT COUNT(*) AS readmission_30d_stays
            FROM ordered
            WHERE prev_outtime IS NOT NULL AND intime <= prev_outtime + INTERVAL '30 days'
            """,
        ),
        _q(
            49,
            "clinical_logic",
            "simple",
            "Patient-level index ICU 28-day mortality percentage",
            "What is the patient-level 28-day mortality percentage anchored to each patient's first ICU admission intime across all 100 patients? Return total_patients, deaths_28d, and mortality_28d_pct rounded to 2 decimal places.",
            """
            WITH index_icu AS (
                SELECT DISTINCT ON (subject_id) subject_id, intime
                FROM mimiciv_icu.icustays
                ORDER BY subject_id, intime ASC
            )
            SELECT COUNT(*) AS total_patients,
                   COUNT(*) FILTER (
                       WHERE p.dod IS NOT NULL AND p.dod::timestamp <= idx.intime + INTERVAL '28 days'
                   ) AS deaths_28d,
                   ROUND(100.0 * AVG(
                       CASE WHEN p.dod IS NOT NULL AND p.dod::timestamp <= idx.intime + INTERVAL '28 days'
                            THEN 1.0 ELSE 0.0 END
                   )::numeric, 2) AS mortality_28d_pct
            FROM index_icu idx
            JOIN mimiciv_hosp.patients p ON idx.subject_id = p.subject_id
            """,
        ),
        _q(
            50,
            "clinical_logic",
            "moderate",
            "KDIGO creatinine AKI Stage >= 1 count using 7d baseline and 48h rise",
            "Using KDIGO creatinine criteria (7-day rolling minimum baseline >= 1.5x OR 48-hour rolling minimum rise >= 0.3 mg/dL on Blood Creatinine from 7 days pre-ICU through ICU discharge), how many ICU stays meet KDIGO creatinine AKI Stage >= 1? Return kdigo_aki_stays.",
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
            flags AS (
                SELECT stay_id,
                       BOOL_OR((valuenum - min_48h) >= 0.3 OR valuenum >= 1.5 * base_7d) AS aki
                FROM cr_win
                GROUP BY stay_id
            )
            SELECT COUNT(*) FILTER (WHERE aki) AS kdigo_aki_stays
            FROM flags
            """,
        ),
        _q(
            51,
            "clinical_logic",
            "moderate",
            "First-24h peak blood lactate distribution across ICU stays",
            "Find the top 5 ICU stays with the highest peak Blood Lactate (mmol/L) within the first 24 hours of ICU admission. Return stay_id and first_24h_peak_lactate rounded to 2 decimal places, ordered by first_24h_peak_lactate descending, stay_id ascending.",
            """
            SELECT i.stay_id,
                   ROUND(MAX(le.valuenum)::numeric, 2) AS first_24h_peak_lactate
            FROM mimiciv_icu.icustays i
            JOIN mimiciv_hosp.labevents le
              ON i.subject_id = le.subject_id
             AND le.itemid = 50813
             AND le.valuenum IS NOT NULL
             AND le.charttime >= i.intime
             AND le.charttime < i.intime + INTERVAL '24 hours'
            GROUP BY i.stay_id
            ORDER BY first_24h_peak_lactate DESC, i.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            52,
            "clinical_logic",
            "moderate",
            "Sepsis ICU cohort: ICD sepsis + IV antibiotics + microbiology culture",
            "How many ICU stays meet all three sepsis criteria: an ICD diagnosis of sepsis/septic shock during the admission, IV antibiotics in inputevents ('08-Antibiotics (IV)'), and at least one microbiology culture during the admission? Return sepsis_triad_stays.",
            """
            WITH sepsis_hadms AS (
                SELECT DISTINCT d.hadm_id
                FROM mimiciv_hosp.diagnoses_icd d
                JOIN mimiciv_hosp.d_icd_diagnoses dd
                  ON d.icd_code = dd.icd_code AND d.icd_version = dd.icd_version
                WHERE LOWER(dd.long_title) LIKE '%sepsis%'
                   OR LOWER(dd.long_title) LIKE '%septic shock%'
            ),
            iv_abx AS (
                SELECT DISTINCT stay_id FROM mimiciv_icu.inputevents
                WHERE ordercategoryname = '08-Antibiotics (IV)' AND stay_id IS NOT NULL
            ),
            micro AS (
                SELECT DISTINCT hadm_id FROM mimiciv_hosp.microbiologyevents WHERE hadm_id IS NOT NULL
            )
            SELECT COUNT(*) AS sepsis_triad_stays
            FROM mimiciv_icu.icustays i
            JOIN sepsis_hadms sh ON i.hadm_id = sh.hadm_id
            JOIN iv_abx abx ON i.stay_id = abx.stay_id
            JOIN micro m ON i.hadm_id = m.hadm_id
            """,
        ),
        _q(
            53,
            "clinical_logic",
            "moderate",
            "First-24h net fluid balance comparing hospital survivors vs non-survivors",
            "Compare the average first-24h net fluid balance (mL) between ICU stays whose admission ended in hospital survival (hospital_expire_flag = 0) and those ending in in-hospital death (hospital_expire_flag = 1). Return hospital_expire_flag, stay_count, and avg_net_fluid_ml rounded to 2 decimal places, ordered by hospital_expire_flag.",
            """
            WITH intake_24h AS (
                SELECT i.stay_id, i.hadm_id, COALESCE(SUM(ie.amount), 0) AS intake_ml
                FROM mimiciv_icu.icustays i
                LEFT JOIN mimiciv_icu.inputevents ie
                  ON i.stay_id = ie.stay_id
                 AND LOWER(ie.amountuom) = 'ml'
                 AND ie.starttime >= i.intime
                 AND ie.starttime < i.intime + INTERVAL '24 hours'
                GROUP BY i.stay_id, i.hadm_id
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
            SELECT a.hospital_expire_flag,
                   COUNT(*) AS stay_count,
                   ROUND(AVG(in24.intake_ml - out24.output_ml)::numeric, 2) AS avg_net_fluid_ml
            FROM intake_24h in24
            JOIN output_24h out24 USING (stay_id)
            JOIN mimiciv_hosp.admissions a ON in24.hadm_id = a.hadm_id
            GROUP BY a.hospital_expire_flag
            ORDER BY a.hospital_expire_flag ASC
            """,
        ),
        _q(
            54,
            "clinical_logic",
            "moderate",
            "Top 5 ICU stays by longest Invasive Ventilation duration",
            "List the top 5 ICU stays by total Invasive Ventilation duration in hours. Return stay_id and vent_hours rounded to 2 decimal places, ordered by vent_hours descending, stay_id ascending.",
            """
            SELECT stay_id,
                   ROUND(SUM(EXTRACT(EPOCH FROM (endtime - starttime)) / 3600.0)::numeric, 2)
                       AS vent_hours
            FROM mimiciv_icu.procedureevents
            WHERE itemid = 225792 AND stay_id IS NOT NULL AND endtime > starttime
            GROUP BY stay_id
            ORDER BY vent_hours DESC, stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            55,
            "clinical_logic",
            "moderate",
            "KDIGO creatinine AKI vs non-AKI ICU length of stay",
            "Compare mean ICU length of stay (days) between ICU stays with KDIGO creatinine AKI Stage >= 1 and those without (among stays with at least one creatinine measurement). Return aki_flag, stay_count, and avg_los_days rounded to 2 decimal places, ordered by aki_flag.",
            """
            WITH cr_win AS (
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
            SELECT aki_flag,
                   COUNT(*) AS stay_count,
                   ROUND(AVG(los)::numeric, 2) AS avg_los_days
            FROM flags
            GROUP BY aki_flag
            ORDER BY aki_flag ASC
            """,
        ),
        _q(
            56,
            "clinical_logic",
            "hard",
            "ICD-coded Sepsis ICU stays with first-24h net fluid balance and 28-day mortality",
            "For ICU stays with an ICD-coded sepsis diagnosis, compute the stay count, mean first-24h net fluid balance in mL (rounded to 2 decimal places), and number of stays where death occurred within 28 days of ICU intime. Return sepsis_stay_count, avg_first_24h_net_ml, and stay_28d_deaths.",
            """
            WITH sepsis_hadms AS (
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
            SELECT COUNT(*) AS sepsis_stay_count,
                   ROUND(AVG(in24.intake_ml - out24.output_ml)::numeric, 2) AS avg_first_24h_net_ml,
                   COUNT(*) FILTER (
                       WHERE p.dod IS NOT NULL AND p.dod::timestamp <= i.intime + INTERVAL '28 days'
                   ) AS stay_28d_deaths
            FROM mimiciv_icu.icustays i
            JOIN sepsis_hadms sh ON i.hadm_id = sh.hadm_id
            JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id
            JOIN intake_24h in24 ON i.stay_id = in24.stay_id
            JOIN output_24h out24 ON i.stay_id = out24.stay_id
            """,
        ),
        _q(
            57,
            "clinical_logic",
            "hard",
            "KDIGO AKI + Vasopressor double-burden ICU stays",
            "How many ICU stays both met KDIGO creatinine AKI Stage >= 1 and received at least one vasopressor infusion (Norepinephrine, Epinephrine, Phenylephrine, Dopamine, or Vasopressin), and what is their mean ICU length of stay in days? Return aki_vasopressor_stays and avg_los_days rounded to 2 decimal places.",
            """
            WITH cr_win AS (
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
            aki_stays AS (
                SELECT stay_id, MAX(los) AS los
                FROM cr_win
                GROUP BY stay_id
                HAVING BOOL_OR((valuenum - min_48h) >= 0.3 OR valuenum >= 1.5 * base_7d)
            ),
            vaso_stays AS (
                SELECT DISTINCT stay_id
                FROM mimiciv_icu.inputevents
                WHERE itemid IN (221906, 221289, 221749, 221662, 222315)
                  AND stay_id IS NOT NULL
            )
            SELECT COUNT(*) AS aki_vasopressor_stays,
                   ROUND(AVG(a.los)::numeric, 2) AS avg_los_days
            FROM aki_stays a
            JOIN vaso_stays v ON a.stay_id = v.stay_id
            """,
        ),
        _q(
            58,
            "clinical_logic",
            "hard",
            "First-24h hypotension (MAP < 65) + elevated lactate (> 2.0) shock cohort",
            "How many ICU stays experienced hypotension (at least one Arterial or NIBP mean pressure < 65 mmHg in chartevents) AND Blood Lactate > 2.0 mmol/L both within the first 24 hours of ICU admission? Return shock_stays.",
            """
            WITH map_low AS (
                SELECT DISTINCT i.stay_id
                FROM mimiciv_icu.icustays i
                JOIN mimiciv_icu.chartevents ce ON i.stay_id = ce.stay_id
                WHERE ce.itemid IN (220052, 220181)
                  AND ce.valuenum > 0 AND ce.valuenum < 65
                  AND ce.charttime >= i.intime
                  AND ce.charttime < i.intime + INTERVAL '24 hours'
            ),
            lac_hi AS (
                SELECT DISTINCT i.stay_id
                FROM mimiciv_icu.icustays i
                JOIN mimiciv_hosp.labevents le ON i.subject_id = le.subject_id
                WHERE le.itemid = 50813
                  AND le.valuenum > 2.0
                  AND le.charttime >= i.intime
                  AND le.charttime < i.intime + INTERVAL '24 hours'
            )
            SELECT COUNT(*) AS shock_stays
            FROM map_low JOIN lac_hi USING (stay_id)
            """,
        ),
        _q(
            59,
            "clinical_logic",
            "hard",
            "Positive blood culture + Invasive Ventilation + ICU mortality",
            "Among ICU admissions that had BOTH a positive blood culture organism in microbiologyevents (org_name IS NOT NULL) and Invasive Ventilation in procedureevents, report admission_count and hospital_deaths (sum of hospital_expire_flag).",
            """
            WITH pos_blood AS (
                SELECT DISTINCT hadm_id
                FROM mimiciv_hosp.microbiologyevents
                WHERE UPPER(spec_type_desc) = 'BLOOD CULTURE'
                  AND org_name IS NOT NULL AND hadm_id IS NOT NULL
            ),
            vent_hadm AS (
                SELECT DISTINCT hadm_id
                FROM mimiciv_icu.procedureevents
                WHERE itemid = 225792
            )
            SELECT COUNT(*) AS admission_count,
                   SUM(a.hospital_expire_flag)::integer AS hospital_deaths
            FROM mimiciv_hosp.admissions a
            JOIN pos_blood pb ON a.hadm_id = pb.hadm_id
            JOIN vent_hadm vh ON a.hadm_id = vh.hadm_id
            """,
        ),
        _q(
            60,
            "clinical_logic",
            "hard",
            "30-day ICU readmission patients vs non-readmitted ICU length of stay",
            "Compare the average ICU length of stay (days) between 30-day ICU readmission stays and non-readmission stays. Return readmission_30d_flag, stay_count, and avg_los_days rounded to 2 decimal places, ordered by readmission_30d_flag.",
            """
            WITH ordered AS (
                SELECT stay_id, los, intime,
                       LAG(outtime) OVER (PARTITION BY subject_id ORDER BY intime) AS prev_outtime
                FROM mimiciv_icu.icustays
            ),
            classified AS (
                SELECT stay_id, los,
                       (prev_outtime IS NOT NULL AND intime <= prev_outtime + INTERVAL '30 days')
                           AS readmission_30d_flag
                FROM ordered
            )
            SELECT readmission_30d_flag,
                   COUNT(*) AS stay_count,
                   ROUND(AVG(los)::numeric, 2) AS avg_los_days
            FROM classified
            GROUP BY readmission_30d_flag
            ORDER BY readmission_30d_flag ASC
            """,
        ),

        # =====================================================================
        # Category 5: cross_schema_fhir (Q61 - Q75)
        # =====================================================================
        _q(
            61,
            "cross_schema_fhir",
            "simple",
            "1:1 reconciliation check between fhir_patient and mimiciv_hosp.patients",
            "Using fhir_r4.fhir_patient joined to mimiciv_hosp.patients, count patients grouped by US Core race. Return race and patient_count ordered by patient_count descending, race ascending.",
            """
            SELECT fp.race, COUNT(*) AS patient_count
            FROM fhir_r4.fhir_patient fp
            JOIN mimiciv_hosp.patients p ON fp.mimic_subject_id = p.subject_id
            GROUP BY fp.race
            ORDER BY patient_count DESC, fp.race ASC
            """,
        ),
        _q(
            62,
            "cross_schema_fhir",
            "simple",
            "FHIR ED encounter count by admit_source",
            "Count FHIR ED encounters in fhir_r4.fhir_encounter_ed by admit_source. Return admit_source and ed_visit_count ordered by ed_visit_count descending, admit_source ascending.",
            """
            SELECT admit_source, COUNT(*) AS ed_visit_count
            FROM fhir_r4.fhir_encounter_ed
            GROUP BY admit_source
            ORDER BY ed_visit_count DESC, admit_source ASC
            """,
        ),
        _q(
            63,
            "cross_schema_fhir",
            "simple",
            "FHIR Condition profile split (MimicCondition vs MimicConditionED)",
            "Count rows and distinct patients in fhir_r4.fhir_condition grouped by source_profile. Return source_profile, condition_rows, and distinct_patients ordered by source_profile.",
            """
            SELECT source_profile,
                   COUNT(*) AS condition_rows,
                   COUNT(DISTINCT patient_fhir_id) AS distinct_patients
            FROM fhir_r4.fhir_condition
            GROUP BY source_profile
            ORDER BY source_profile ASC
            """,
        ),
        _q(
            64,
            "cross_schema_fhir",
            "simple",
            "FHIR ED vitals LOINC observation counts",
            "For each LOINC vital sign in fhir_r4.fhir_observation_vitals_ed with numeric measurements (value_num > 0), return loinc_code, display, obs_count, and mean_value rounded to 2 decimal places, ordered by obs_count descending, loinc_code ascending.",
            """
            SELECT loinc_code,
                   display,
                   COUNT(*) AS obs_count,
                   ROUND(AVG(value_num)::numeric, 2) AS mean_value
            FROM fhir_r4.fhir_observation_vitals_ed
            WHERE value_num IS NOT NULL AND value_num > 0
            GROUP BY loinc_code, display
            ORDER BY obs_count DESC, loinc_code ASC
            """,
        ),
        _q(
            65,
            "cross_schema_fhir",
            "moderate",
            "ED arrival mode (AMBULANCE vs WALK IN) linked to ICU admissions at stay_id grain",
            "Among ICU stays that arrived through the Emergency Department (resolving 1 admitting ED encounter per hospital admission via fhir_encounter_ed -> fhir_encounter -> icustays), compare ICU stay count and average ICU LOS (days) by ED admit_source. Return admit_source, icu_stay_count, and avg_icu_los_days rounded to 2 decimal places, ordered by icu_stay_count descending, admit_source ascending.",
            """
            WITH ed_admitting AS (
                SELECT DISTINCT ON (fe.mimic_hadm_id)
                       fe.mimic_hadm_id AS hadm_id,
                       fed.admit_source
                FROM fhir_r4.fhir_encounter fe
                JOIN fhir_r4.fhir_encounter_ed fed
                  ON fed.part_of_encounter_fhir_id = fe.fhir_id
                WHERE fe.mimic_hadm_id IS NOT NULL
                ORDER BY fe.mimic_hadm_id,
                         (fed.discharge_disposition = 'ADMITTED') DESC,
                         fed.period_start DESC,
                         fed.fhir_id ASC
            )
            SELECT ea.admit_source,
                   COUNT(*) AS icu_stay_count,
                   ROUND(AVG(i.los)::numeric, 2) AS avg_icu_los_days
            FROM mimiciv_icu.icustays i
            JOIN ed_admitting ea ON i.hadm_id = ea.hadm_id
            GROUP BY ea.admit_source
            ORDER BY icu_stay_count DESC, ea.admit_source ASC
            """,
        ),
        _q(
            66,
            "cross_schema_fhir",
            "moderate",
            "Cross-schema ED Triage Shock Index across ICU stays",
            "Compute the ED triage Shock Index (mean ED Heart Rate LOINC '8867-4' / mean ED Systolic BP LOINC '8480-6') for ICU stays linked to their admitting ED visit, and list the top 5 ICU stays with the highest ED Shock Index. Return stay_id and ed_shock_index rounded to 2 decimal places, ordered by ed_shock_index descending, stay_id ascending.",
            """
            WITH ed_admitting AS (
                SELECT DISTINCT ON (fe.mimic_hadm_id)
                       fe.mimic_hadm_id AS hadm_id,
                       fed.fhir_id AS ed_encounter_fhir_id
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
            SELECT i.stay_id,
                   ROUND((hr.mean_hr / sbp.mean_sbp)::numeric, 2) AS ed_shock_index
            FROM mimiciv_icu.icustays i
            JOIN ed_admitting ea ON i.hadm_id = ea.hadm_id
            JOIN ed_hr hr ON hr.encounter_fhir_id = ea.ed_encounter_fhir_id
            JOIN ed_sbp sbp ON sbp.encounter_fhir_id = ea.ed_encounter_fhir_id
            ORDER BY ed_shock_index DESC, i.stay_id ASC
            LIMIT 5
            """,
        ),
        _q(
            67,
            "cross_schema_fhir",
            "moderate",
            "US Core Race (fhir_patient) vs ICU stay length & mortality",
            "Join fhir_r4.fhir_patient to mimiciv_icu.icustays and mimiciv_hosp.admissions to report ICU stay count, distinct patient count, and mean ICU LOS (days) by US Core race. Return race, stay_count, patient_count, and avg_icu_los_days rounded to 2 decimal places, ordered by stay_count descending, race ascending.",
            """
            SELECT fp.race,
                   COUNT(*) AS stay_count,
                   COUNT(DISTINCT fp.mimic_subject_id) AS patient_count,
                   ROUND(AVG(i.los)::numeric, 2) AS avg_icu_los_days
            FROM fhir_r4.fhir_patient fp
            JOIN mimiciv_icu.icustays i ON fp.mimic_subject_id = i.subject_id
            GROUP BY fp.race
            ORDER BY stay_count DESC, fp.race ASC
            """,
        ),
        _q(
            68,
            "cross_schema_fhir",
            "moderate",
            "ED hypoxia (SpO2 < 92%) in FHIR vitals vs Invasive Ventilation in ICU",
            "How many ICU stays had at least one ED triage SpO2 measurement (LOINC '2708-6') < 92% in fhir_observation_vitals_ed, and how many of those required Invasive Ventilation (itemid 225792) in mimiciv_icu.procedureevents? Return hypoxic_ed_icu_stays and ventilated_count.",
            """
            WITH hypoxic_ed AS (
                SELECT DISTINCT i.stay_id
                FROM mimiciv_icu.icustays i
                JOIN fhir_r4.fhir_encounter fe ON i.hadm_id = fe.mimic_hadm_id
                JOIN fhir_r4.fhir_encounter_ed fed ON fed.part_of_encounter_fhir_id = fe.fhir_id
                JOIN fhir_r4.fhir_observation_vitals_ed fv ON fv.encounter_fhir_id = fed.fhir_id
                WHERE fv.loinc_code = '2708-6' AND fv.value_num > 0 AND fv.value_num < 92
            ),
            vent AS (
                SELECT DISTINCT stay_id FROM mimiciv_icu.procedureevents WHERE itemid = 225792
            )
            SELECT COUNT(*) AS hypoxic_ed_icu_stays,
                   COUNT(v.stay_id) AS ventilated_count
            FROM hypoxic_ed h
            LEFT JOIN vent v ON h.stay_id = v.stay_id
            """,
        ),
        _q(
            69,
            "cross_schema_fhir",
            "moderate",
            "FHIR ICU MedicationAdministration vs mimiciv_icu.inputevents consistency",
            "Using fhir_r4.fhir_med_admin_icu joined to fhir_r4.fhir_encounter_icu and mimiciv_icu.icustays, list the top 5 medications (medication_display) by distinct ICU stay count. Return medication_display and distinct_stays ordered by distinct_stays descending, medication_display ascending.",
            """
            SELECT fma.medication_display,
                   COUNT(DISTINCT fei.mimic_stay_id) AS distinct_stays
            FROM fhir_r4.fhir_med_admin_icu fma
            JOIN fhir_r4.fhir_encounter_icu fei ON fma.encounter_fhir_id = fei.fhir_id
            GROUP BY fma.medication_display
            ORDER BY distinct_stays DESC, fma.medication_display ASC
            LIMIT 5
            """,
        ),
        _q(
            70,
            "cross_schema_fhir",
            "moderate",
            "ED length of stay (hours) from fhir_encounter_ed for ICU-admitted vs non-ICU patients",
            "Compare the average ED encounter duration in hours (period_end - period_start) between ED visits that resulted in an ICU stay and ED visits that did not. Return led_to_icu, ed_visit_count, and avg_ed_hours rounded to 2 decimal places, ordered by led_to_icu.",
            """
            WITH ed_icu AS (
                SELECT DISTINCT fed.fhir_id
                FROM fhir_r4.fhir_encounter_ed fed
                JOIN fhir_r4.fhir_encounter fe ON fed.part_of_encounter_fhir_id = fe.fhir_id
                JOIN mimiciv_icu.icustays i ON fe.mimic_hadm_id = i.hadm_id
            )
            SELECT (ei.fhir_id IS NOT NULL) AS led_to_icu,
                   COUNT(*) AS ed_visit_count,
                   ROUND(AVG(EXTRACT(EPOCH FROM (fed.period_end - fed.period_start)) / 3600.0)::numeric, 2)
                       AS avg_ed_hours
            FROM fhir_r4.fhir_encounter_ed fed
            LEFT JOIN ed_icu ei ON fed.fhir_id = ei.fhir_id
            WHERE fed.period_end IS NOT NULL AND fed.period_start IS NOT NULL
            GROUP BY led_to_icu
            ORDER BY led_to_icu ASC
            """,
        ),
        _q(
            71,
            "cross_schema_fhir",
            "hard",
            "Elevated ED Shock Index (>= 1.0) vs < 1.0 ICU mortality and fluid balance",
            "Among ICU stays with a computable ED triage Shock Index (HR 8867-4 / SBP 8480-6 on their admitting ED encounter), compare stays with Shock Index >= 1.0 against < 1.0 on stay count, mean first-24h net fluid balance (mL), and in-hospital mortality percentage. Return high_shock_index, stay_count, avg_first_24h_net_ml, and hospital_mortality_pct rounded to 2 decimal places, ordered by high_shock_index.",
            """
            WITH ed_admitting AS (
                SELECT DISTINCT ON (fe.mimic_hadm_id)
                       fe.mimic_hadm_id AS hadm_id,
                       fed.fhir_id AS ed_encounter_fhir_id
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
            ),
            stay_si AS (
                SELECT i.stay_id, i.hadm_id, (hr.mean_hr / sbp.mean_sbp) >= 1.0 AS high_shock_index
                FROM mimiciv_icu.icustays i
                JOIN ed_admitting ea ON i.hadm_id = ea.hadm_id
                JOIN ed_hr hr ON hr.encounter_fhir_id = ea.ed_encounter_fhir_id
                JOIN ed_sbp sbp ON sbp.encounter_fhir_id = ea.ed_encounter_fhir_id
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
            SELECT s.high_shock_index,
                   COUNT(*) AS stay_count,
                   ROUND(AVG(in24.intake_ml - out24.output_ml)::numeric, 2) AS avg_first_24h_net_ml,
                   ROUND(100.0 * AVG(a.hospital_expire_flag)::numeric, 2) AS hospital_mortality_pct
            FROM stay_si s
            JOIN mimiciv_hosp.admissions a ON s.hadm_id = a.hadm_id
            JOIN intake_24h in24 ON s.stay_id = in24.stay_id
            JOIN output_24h out24 ON s.stay_id = out24.stay_id
            GROUP BY s.high_shock_index
            ORDER BY s.high_shock_index ASC
            """,
        ),
        _q(
            72,
            "cross_schema_fhir",
            "hard",
            "ED fever (> 100.4 F) in FHIR vitals vs positive blood cultures in hosp",
            "How many ED visits had fever (Body temperature LOINC '8310-5' > 100.4 F) in fhir_observation_vitals_ed and were subsequently admitted to the hospital with a positive blood culture in mimiciv_hosp.microbiologyevents? Return febrile_ed_bacteremia_adms.",
            """
            WITH febrile_hadm AS (
                SELECT DISTINCT fe.mimic_hadm_id AS hadm_id
                FROM fhir_r4.fhir_observation_vitals_ed fv
                JOIN fhir_r4.fhir_encounter_ed fed ON fv.encounter_fhir_id = fed.fhir_id
                JOIN fhir_r4.fhir_encounter fe ON fed.part_of_encounter_fhir_id = fe.fhir_id
                WHERE fv.loinc_code = '8310-5' AND fv.value_num > 100.4
                  AND fe.mimic_hadm_id IS NOT NULL
            )
            SELECT COUNT(DISTINCT fh.hadm_id) AS febrile_ed_bacteremia_adms
            FROM febrile_hadm fh
            JOIN mimiciv_hosp.microbiologyevents mb ON fh.hadm_id = mb.hadm_id
            WHERE UPPER(mb.spec_type_desc) = 'BLOOD CULTURE' AND mb.org_name IS NOT NULL
            """,
        ),
        _q(
            73,
            "cross_schema_fhir",
            "hard",
            "ED hypotension (SBP < 90) vs ICU vasopressor requirement",
            "Among ICU stays linked to their admitting ED visit, compare the percentage requiring any ICU vasopressor (Norepinephrine, Epinephrine, Phenylephrine, Dopamine, or Vasopressin) between stays with ED Systolic BP < 90 mmHg (LOINC '8480-6') and those with ED SBP >= 90 mmHg. Count each ICU stay once. Return ed_hypotensive, stay_count, and vasopressor_pct rounded to 2 decimal places, ordered by ed_hypotensive.",
            """
            WITH ed_admitting AS (
                SELECT DISTINCT ON (fe.mimic_hadm_id)
                       fe.mimic_hadm_id AS hadm_id,
                       fed.fhir_id AS ed_encounter_fhir_id
                FROM fhir_r4.fhir_encounter fe
                JOIN fhir_r4.fhir_encounter_ed fed
                  ON fed.part_of_encounter_fhir_id = fe.fhir_id
                WHERE fe.mimic_hadm_id IS NOT NULL
                ORDER BY fe.mimic_hadm_id,
                         (fed.discharge_disposition = 'ADMITTED') DESC,
                         fed.period_start DESC,
                         fed.fhir_id ASC
            ),
            ed_min_sbp AS (
                SELECT encounter_fhir_id, MIN(value_num) AS min_sbp
                FROM fhir_r4.fhir_observation_vitals_ed
                WHERE loinc_code = '8480-6' AND value_num > 0
                GROUP BY encounter_fhir_id
            ),
            vaso_stays AS (
                SELECT DISTINCT stay_id FROM mimiciv_icu.inputevents
                WHERE itemid IN (221906, 221289, 221749, 221662, 222315) AND stay_id IS NOT NULL
            )
            SELECT (ems.min_sbp < 90.0) AS ed_hypotensive,
                   COUNT(*) AS stay_count,
                   ROUND(100.0 * AVG(CASE WHEN vs.stay_id IS NOT NULL THEN 1.0 ELSE 0.0 END)::numeric, 2)
                       AS vasopressor_pct
            FROM mimiciv_icu.icustays i
            JOIN ed_admitting ea ON i.hadm_id = ea.hadm_id
            JOIN ed_min_sbp ems ON ems.encounter_fhir_id = ea.ed_encounter_fhir_id
            LEFT JOIN vaso_stays vs ON i.stay_id = vs.stay_id
            GROUP BY ed_hypotensive
            ORDER BY ed_hypotensive ASC
            """,
        ),
        _q(
            74,
            "cross_schema_fhir",
            "hard",
            "FHIR ED diagnosis (MimicConditionED) vs ICU sepsis reconciliation",
            "List the top 5 most common ED diagnosis displays (source_profile = 'MimicConditionED') among ED encounters that led to an ICU stay. Return display and ed_icu_count ordered by ed_icu_count descending, display ascending.",
            """
            WITH icu_ed AS (
                SELECT DISTINCT fed.fhir_id AS ed_fhir_id
                FROM fhir_r4.fhir_encounter_ed fed
                JOIN fhir_r4.fhir_encounter fe ON fed.part_of_encounter_fhir_id = fe.fhir_id
                JOIN mimiciv_icu.icustays i ON fe.mimic_hadm_id = i.hadm_id
            )
            SELECT fc.display, COUNT(*) AS ed_icu_count
            FROM fhir_r4.fhir_condition fc
            JOIN icu_ed ie ON fc.encounter_fhir_id = ie.ed_fhir_id
            WHERE fc.source_profile = 'MimicConditionED' AND fc.display IS NOT NULL
            GROUP BY fc.display
            ORDER BY ed_icu_count DESC, fc.display ASC
            LIMIT 5
            """,
        ),
        _q(
            75,
            "cross_schema_fhir",
            "hard",
            "Cross-schema Norepinephrine count parity: fhir_med_admin_icu vs inputevents",
            "Verify cross-schema medication parity: count distinct ICU stays receiving Norepinephrine (itemid 221906) in mimiciv_icu.inputevents versus mimic_itemid = 221906 in fhir_r4.fhir_med_admin_icu (via fhir_encounter_icu). Return mimic_inputevents_stays and fhir_med_admin_stays.",
            """
            SELECT
                (SELECT COUNT(DISTINCT stay_id)
                 FROM mimiciv_icu.inputevents
                 WHERE itemid = 221906 AND stay_id IS NOT NULL) AS mimic_inputevents_stays,
                (SELECT COUNT(DISTINCT fei.mimic_stay_id)
                 FROM fhir_r4.fhir_med_admin_icu fma
                 JOIN fhir_r4.fhir_encounter_icu fei ON fma.encounter_fhir_id = fei.fhir_id
                 WHERE fma.mimic_itemid = 221906) AS fhir_med_admin_stays
            """,
        ),
    ]


def write_benchmark_files(out_dir: Path = DATASET_DIR) -> tuple[Path, Path]:
    items = get_benchmark_items()
    assert len(items) == 75, f"Expected 75 benchmark items, got {len(items)}"
    diff_counts = Counter(item["difficulty"] for item in items)
    cat_counts = Counter(item["category"] for item in items)
    assert diff_counts == {"simple": 20, "moderate": 30, "hard": 25}, diff_counts
    assert all(v == 15 for v in cat_counts.values()) and len(cat_counts) == 5, cat_counts

    out_dir.mkdir(parents=True, exist_ok=True)
    eval_path = out_dir / "evaluation.json"
    tax_path = out_dir / "question_taxonomy.json"

    eval_records = [
        {
            "question_id": item["question_id"],
            "db_id": item["db_id"],
            "question": item["question"],
            "evidence": item["evidence"],
            "SQL": item["SQL"],
            "difficulty": item["difficulty"],
        }
        for item in items
    ]
    tax_records = [
        {
            "question_id": item["question_id"],
            "category": item["category"],
            "difficulty": item["difficulty"],
            "trap_summary": item["trap_summary"],
        }
        for item in items
    ]

    eval_path.write_text(json.dumps(eval_records, indent=2) + "\n", encoding="utf-8")
    tax_path.write_text(json.dumps(tax_records, indent=2) + "\n", encoding="utf-8")
    return eval_path, tax_path


if __name__ == "__main__":
    ep, tp = write_benchmark_files()
    print(f"Wrote 75 benchmark questions -> {ep}")
    print(f"Wrote taxonomy metadata -> {tp}")
