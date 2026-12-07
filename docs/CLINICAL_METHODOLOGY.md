# ChartSpec Clinical Methodology & Certified SQL Specifications

In critical care informatics, small SQL formulation choices silently shift cohort denominators, invert physiological balances, or misclassify organ dysfunction without raising database errors. This document specifies the peer-reviewed clinical rationale, MIMIC-IV / LOINC identifiers, artifact filters, and exact SQL patterns behind ChartSpec's certified ontology attributes ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml) and [../ontology/packs/sepsis3_sofa.spec.yaml](../ontology/packs/sepsis3_sofa.spec.yaml)).

All cohort counts below are deterministically verified against `chartspec_clinical` (**MIMIC-IV Clinical Database Demo v2.2**: `100` unique patients, `275` hospital admissions, `140` ICU stays; reconciled `100%` with **MIMIC-IV on FHIR Demo v2.1.0**: `222` ED encounters, `7,560` ED vital sign observations, `20,404` ICU medication administrations).

---

## 1. Physiological Sepsis-3 (6-Organ SOFA) vs. Administrative ICD-Coded Sepsis

**Certified Attributes:** `first_24h_sofa_score_breakdown`, `sepsis3_suspected_infection_onset`, `sepsis3_physiological_vs_icd_cohort` ([../ontology/packs/sepsis3_sofa.spec.yaml](../ontology/packs/sepsis3_sofa.spec.yaml)), and `sepsis_icu_cohort_flag` ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml))  
**Grain:** `1 row per stay_id` (`140 / 140` ICU stays)  
**Primary References:**
- Singer M, Deutschman CS, Seymour CW, et al. *The Third International Consensus Definitions for Sepsis and Septic Shock (Sepsis-3).* JAMA. 2016;315(8):801–810.
- Seymour CW, Liu VX, Iwashyna TJ, et al. *Assessment of Clinical Criteria for Sepsis: For the Third International Consensus Definitions for Sepsis and Septic Shock (Sepsis-3).* JAMA. 2016;315(8):762–774.
- Pandharipande PP, Shintani AK, Hagerman HE, et al. *Derivation and validation of Spo2/Fio2 ratio to impute for Pao2/Fio2 ratio in the respiratory component of the Sequential Organ Failure Assessment score.* Crit Care Med. 2009;37(4):1317–1321.

### Why Administrative ICD Codes Undercount Sepsis in the ICU
Hospital ICD-9/ICD-10 discharge diagnoses (`mimiciv_hosp.diagnoses_icd`) are assigned post-discharge for medical billing rather than bedside physiological surveillance. Across the `140` MIMIC-IV Demo ICU stays, querying administrative sepsis diagnosis codes captures **only `26` ICU stays**, whereas applying the consensus **Sepsis-3 physiological definition** (suspected infection onset window + acute first-24h 6-organ `SOFA >= 2`) identifies **`83` ICU stays** — revealing **`59` physiological Sepsis-3 ICU stays (`71.1%` of true Sepsis-3 episodes) missed completely by ICD billing codes**:

| Concordance Category (`cohort_concordance_category`) | Suspected Infection (`[-24h, +72h]`) | First-24h `SOFA >= 2` | ICD-9/10 Sepsis Coded | ICU Stays (`n = 140`) | Share of Cohort |
|---|---:|---:|---:|---:|---:|
| **`Concordant Sepsis-3 & ICD`** | Yes | Yes | Yes | **`24`** | `17.1%` (`92.3%` sensitivity vs ICD) |
| **`Undercoded Sepsis-3 (No ICD)`** | Yes | Yes | **No** | **`59`** | **`42.1%` (missed by billing codes)** |
| **`ICD-Only (SOFA<2 or Late)`** | No or `SOFA < 2` | `< 2` or unlinked | Yes | **`2`** | `1.4%` |
| **`Non-Sepsis`** | — | — | No | **`55`** | `39.3%` |
| **Total Physiological Sepsis-3** | **Yes (`89` stays)** | **Yes (`121` stays)** | — | **`83`** | **`59.3%`** |
| **Total ICD-Coded Sepsis** | — | — | **Yes (`26` stays)** | **`26`** | **`18.6%`** |

### First-24h 6-Organ SOFA Scoring Rules & Bedside Artifact Traps
Each organ system is pre-aggregated independently per `stay_id` over `[intime, intime + 24 hours)` (with `[intime - 6 hours, intime + 24 hours)` for arterial blood gases and chemistry labs drawn immediately prior to ICU transfer) so multi-table joins execute in `< 60 ms` with zero row fan-out:

| Organ System | MIMIC-IV Source & ItemIDs | Score Thresholds (`1 / 2 / 3 / 4` pts) | Critical Silent SQL Traps Handled | Demo Stays `> 0` |
|---|---|---|---|---:|
| **1. Respiration** | `labevents` PaO2 (`50821`), `chartevents` FiO2 (`223835`), `chartevents` SpO2 (`220277` `<= 97%`), `procedureevents` Vent (`225792`, `225794`) | `PaO2/FiO2 < 400 / < 300 / < 200+Vent / < 100+Vent` *(Pandharipande `SpO2/FiO2 < 357 / < 315 / < 221+Vent / < 148+Vent` fallback)* | `223835` contains `0` artifacts and percentage values (`21..100`): filter `valuenum > 0 AND valuenum <= 100`, scale `> 1.0` by `/ 100.0`, default room air `0.21`; require active invasive/NIV ventilation (`225792, 225794`) for `3–4` pts. | **`87 / 140`** |
| **2. Coagulation** | `labevents` Platelet Count (`51265`) | `< 150 / < 100 / < 50 / < 20` K/uL | Join `labevents` on `subject_id` (not `hadm_id`) and guard `valuenum > 0`. | **`49 / 140`** |
| **3. Liver** | `labevents` Bilirubin, Total (`50885`) | `>= 1.2 / >= 2.0 / >= 6.0 / >= 12.0` mg/dL | Pre-aggregate `MAX(valuenum)` per stay; unmeasured normal stays default to `0` pts via `LEFT JOIN`. | **`18 / 140`** |
| **4. Cardiovascular** | `chartevents` MAP (`220052`, `220181`); `inputevents` Dopamine (`221662`), Dobutamine (`221653`), Epinephrine (`221289`), Norepinephrine (`221906`), Phenylephrine (`221749`), Vasopressin (`222315`) | `MAP < 70` (1); `Dopamine <= 5` or any `Dobutamine` (2); `Dopamine > 5` or `NEE <= 0.1` (3); `Dopamine > 15` or `NEE > 0.1` (4) | Invasive arterial MAP (`220052`) contains line-flush/transducer artifacts (`-23..801 mmHg`): **must** filter `valuenum BETWEEN 1 AND 300` or damped zero-reads falsely score hypotension. Converts Phenylephrine (`* 0.1`) & Vasopressin (`(rate/60)*2.5`) to NEE. | **`121 / 140`** |
| **5. Central Nervous System (CNS)** | `chartevents` GCS Eye (`220739`), Verbal (`223900`), Motor (`223901`) | `13–14` (1); `10–12` (2); `6–9` (3); `< 6` (4) | GCS is charted as 3 separate rows per timestamp, not a single pre-summed itemid: group by `(stay_id, charttime)` first, then take `MIN` 24h total. | **`93 / 140`** |
| **6. Renal** | `labevents` Creatinine (`50912`) + `outputevents` 12 MIT-LCP urine itemids | `Cr >= 1.2 / >= 2.0 / >= 3.5 / >= 5.0` mg/dL, or 24h UO `< 500 mL` (3) / `< 200 mL` (4) | Takes `GREATEST(cr_score, uo_score)`; subtracts GU irrigant (`227488`) and requires `los >= 0.9` days + `uo_events > 0` before scoring oliguria so brief post-op transfers aren't misclassified as renal failure. | **`59 / 140`** |

### Seymour et al. (JAMA 2016) Suspected Infection Pairing Window (`[-24h, +72h]`)
`sepsis3_suspected_infection_onset` unions ICU IV antibiotics (`inputevents.ordercategoryname = '08-Antibiotics (IV)'`) with systemic inpatient IV/PO antimicrobial `prescriptions` (explicitly excluding non-absorbable `neomycin` and `vancomycin oral`), and pairs them against `microbiologyevents` specimen timestamps (`COALESCE(charttime, chartdate::timestamp)` because blood/urine cultures without exact draw times record `chartdate` only):
- If culture was drawn first, systemic antibiotic must start within **`[0, +72 hours]`** (`abx_time BETWEEN cult_time AND cult_time + INTERVAL '72 hours'`).
- If antibiotic was given first, culture must be drawn within **`[0, +24 hours]`** (`cult_time BETWEEN abx_time AND abx_time + INTERVAL '24 hours'`).
- Infection onset is `LEAST(abx_time, cult_time)` bounded within `[intime - 48 hours, outtime]` (`89 / 140` stays positive).

---

## 2. KDIGO 2012 Acute Kidney Injury (Causal 48h / 7d Creatinine Windows)

**Certified Attribute:** `kdigo_creatinine_aki_flag` ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml))  
**Grain:** `1 row per stay_id` (`134` stays with `>= 1` serum creatinine measurement in `[intime - 7d, outtime]`: **`48` AKI Stage `>= 1`** vs **`86` Non-AKI**; or `140` total stays when `LEFT JOIN`ed with `COALESCE(..., FALSE)` -> `48` AKI vs `92` Non-AKI)  
**Primary Reference:** Kidney Disease: Improving Global Outcomes (KDIGO) Acute Kidney Injury Work Group. *KDIGO Clinical Practice Guideline for Acute Kidney Injury.* Kidney Int Suppl. 2012;2(1):1–138.

### Two Silent SQL Failure Modes on KDIGO AKI
1. **Dropping Outpatient Baselines via `hadm_id` Join (`Q55`):**
   Pre-admission outpatient and ED chemistry draws in `mimiciv_hosp.labevents` (`itemid = 50912`, Serum Creatinine) carry `hadm_id IS NULL`. Joining `icustays` to `labevents` on `hadm_id` discards every pre-admission 7-day baseline measurement — causing Arm 0 Control (`39` AKI stays) and Stock Arm 1 (`43` AKI stays) to silently undercount true KDIGO AKI (`48` stays) by up to **18.8%**.
2. **Atemporal `MAX(cr) - MIN(cr)` Spread Misclassifying Recovery:**
   Naive queries that compute `MAX(valuenum) - MIN(valuenum) >= 0.3` across an ICU stay treat a patient admitted with elevated creatinine (`2.4 mg/dL`) who *improves* to `1.1 mg/dL` as having acute kidney injury (`55` false-inflated stays). KDIGO requires a **causal forward-looking rise** relative to a preceding baseline.

### Certified Causal PostgreSQL `RANGE` Window Pattern
```sql
WITH cr_win AS (
    SELECT i.stay_id,
           le.charttime,
           le.valuenum,
           MIN(le.valuenum) OVER (
               PARTITION BY i.stay_id
               ORDER BY le.charttime
               RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW
           ) AS baseline_7d,
           MIN(le.valuenum) OVER (
               PARTITION BY i.stay_id
               ORDER BY le.charttime
               RANGE BETWEEN INTERVAL '48 hours' PRECEDING AND CURRENT ROW
           ) AS min_prev_48h
    FROM mimiciv_icu.icustays i
    JOIN mimiciv_hosp.labevents le
      ON i.subject_id = le.subject_id
     AND le.itemid = 50912
     AND le.valuenum IS NOT NULL
     AND le.charttime >= i.intime - INTERVAL '7 days'
     AND le.charttime <= COALESCE(i.outtime, i.intime + INTERVAL '30 days')
)
SELECT stay_id,
       BOOL_OR(
           (valuenum - min_prev_48h) >= 0.3
           OR valuenum >= 1.5 * baseline_7d
       ) AS kdigo_aki_stage1_plus
FROM cr_win
GROUP BY stay_id;
```
*(Enforced in CI by `ontology/clinical_contracts.yaml`, which requires `subject_id` and explicitly forbids `hadm_id` in any `labevents` join condition on `kdigo_creatinine_aki_flag`.)*

---

## 3. Norepinephrine-Equivalent (NEE) Vasopressor Potency & Unit Normalization

**Certified Attribute:** `normalized_vasopressor_nee_mcg_kg_min` ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml))  
**Grain:** `1 row per (stay_id, itemid)`  
**Primary References:**
- Goradia S, Sardaneh AA, Narayan SW, Penm J, Patanwala AE. *Vasopressor dose equivalence: A scoping review and suggested formula.* J Crit Care. 2021;61:233–240.
- Kotani Y, Di Gioia A, Landoni G, Belletti A, Khanna AK. *An updated "norepinephrine equivalent" score in intensive care as a marker of shock severity.* Crit Care. 2023;27:29.

### Pharmacological Potency & Unit Conversion Table
In `mimiciv_icu.inputevents`, four catecholamine vasopressors are charted in `mcg/kg/min`, whereas **Vasopressin (`itemid = 222315`) is charted in `units/hour`**. Averaging raw `rate` across vasopressors (or omitting potency weights, as Stock Auto-Compiled Arm 1 did in `Q26`, producing a **10x overdose error** on `stay_id = 35258379`: `3.4028` vs `0.3403 mcg/kg/min`) invalidates shock severity rankings:

| Vasopressor (`d_items.label`) | `itemid` | Raw `rateuom` in `inputevents` | Conversion to `units/min` | NEE Formula (`mcg/kg/min` equivalent) | Demo Mean NEE |
|---|---:|---|---|---|---|
| **Norepinephrine** | `221906` | `mcg/kg/min` | — | `rate * 1.0` | `0.1891` |
| **Epinephrine** | `221289` | `mcg/kg/min` | — | `rate * 1.0` | `0.1041` |
| **Phenylephrine** | `221749` | `mcg/kg/min` | — | `rate * 0.1` | `0.1413` |
| **Vasopressin** | `222315` | **`units/hour`** | `rate / 60.0` (`units/min`) | **`(rate / 60.0) * 2.5`** | `0.0938` |
| **Dopamine** | `221662` | `mcg/kg/min` | — | `rate * 0.01` | `0.0341` |

*(Note: Dobutamine `itemid = 221653` is a pure inotrope rather than a vasoconstrictor; it is excluded from NEE vasoactive sums and scored directly at `2` points in the Cardiovascular SOFA component when `rate > 0`.)*

---

## 4. Canonical 12-ItemID MIT-LCP Urine Output vs. Total Net Fluid Balance

**Certified Attributes:** `first_24h_weight_normalized_urine_output_ml_kg_hr` and `first_24h_net_fluid_balance_ml` ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml))  
**Grain:** `1 row per stay_id`  
**Primary Reference:** Johnson AEW, Bulgarelli L, Shen L, et al. *MIMIC-IV, a freely accessible electronic health record dataset* & MIT Laboratory for Computational Physiology (`mimic-code` `urine_output.sql`). Sci Data. 2023;10:1.

### Separating True Renal Urine Output from Total Fluid Balance
`mimiciv_icu.outputevents` (`9,362` rows) records **all** bedside fluid outputs — mixing urinary catheters with chest tubes, Jackson-Pratt surgical drains, nasogastric suction, fecal bags, and continuous bladder irrigation. ChartSpec enforces two distinct certified definitions:

1. **Weight-Normalized True Urine Output (`first_24h_weight_normalized_urine_output_ml_kg_hr`):**
   - Restricts `outputevents` strictly to the **12 canonical MIT-LCP urinary `itemid`s**:
     - Positive urine volumes (`+oe.value`): `226559` (*Foley*), `226560` (*Void*), `226561` (*Condom Cath*), `226584` (*Ileoconduit*), `226563` (*Suprapubic*), `226564` (*R Nephrostomy*), `226565` (*L Nephrostomy*), `226567` (*Straight Cath*), `226557` (*R Ureteral Stent*), `226558` (*L Ureteral Stent*), `227489` (*GU Irrigant/Urine Volume Out*).
     - Subtracted bladder irrigant (`-oe.value`): **`227488` (*GU Irrigant Volume In*)**, so sterile saline instilled for continuous genitourinary irrigation is subtracted from total irrigant/urine outflow (`227489`).
   - Uses `LEFT JOIN` from `icustays` + `COALESCE(SUM(...), 0)` so **anuric ICU stays (`0 mL` urine output)** are preserved rather than silently dropped by an `INNER JOIN` (`Q28` oliguria `< 0.5 mL/kg/hr` cohort: `31` oliguric stays with `29.03%` mortality vs `98` non-oliguric stays with `7.14%` mortality across `129` weight-documented stays).
   - Divides net 24h urine mL by `(Admission Weight Kg [chartevents itemid = 226512] * 24.0)`.

2. **First-24h Total Net Fluid Balance (`first_24h_net_fluid_balance_ml`):**
   - Filters `inputevents` strictly with **`LOWER(ie.amountuom) = 'ml'`** (`10,676` fluid rows), excluding `9,728` non-volume medication rows (`mg`, `dose`, `units`, `mcg`, `grams`, `mEq`, `mEq.`, `mmol`) and preventing the case-sensitive `amountuom = 'mL'` trap that zeroed all fluid intake in Arm 0 Control (`Q53`).
   - Aggregates `inputevents` and `outputevents` (`LOWER(oe.valueuom) = 'ml'`) in **separate `stay_id`-grain CTEs/subqueries** before subtraction (preventing M:N Cartesian fan-out that otherwise inflates `stay_id = 39061571` from `+10,283.19 mL` to `+275,478.14 mL`).

---

## 5. Cross-Schema FHIR R4 ED-to-ICU Disambiguation & Multi-Episode Grain

**Certified Attributes:** `ed_admitting_encounter_to_icu_bridge`, `ed_to_icu_triage_shock_index`, `patient_first_stay_28d_mortality`, `icu_30d_readmission_flag` ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml))

### A. Multi-Component FHIR R4 Vital Panels & Multi-ED Admission Disambiguation
Linking Emergency Department triage physiology (`fhir_r4`) to downstream ICU trajectories (`mimiciv_icu`) involves two structural FHIR R4 hazards:
1. **Blood Pressure Component Explosion (`85354-9` -> `8480-6` / `8462-4`):**
   In `MimicObservationVitalSignsED`, Heart Rate (`LOINC 8867-4`), Respiratory Rate (`9279-1`), SpO2 (`2708-6`), and Temperature (`8310-5`) store `valueQuantity` at the Observation root, whereas Blood Pressure (`85354-9`) nests Systolic (`8480-6`) and Diastolic (`8462-4`) measurements inside `Observation.component[]`. Both `sof_v2.py` (`forEachOrNull: "component"`) and `view_runner.py` (`explode_path: "component"`) project a unified `(encounter_fhir_id, loinc_code, value_num)` table (`7,560` rows) where ratio metrics enforce `value_num > 0`.
2. **Multiple ED Encounters Linked to One Hospital Admission (`hadm_id = 29079034` / `stay_id = 39553978`):**
   In `mimic-iv-fhir-demo-2.1.0`, inpatient admission `hadm_id = 29079034` links via `part_of_encounter_fhir_id` to **two** ED encounters: an earlier ED visit discharged `'HOME'` (Shock Index `1.08`) and the subsequent `'ADMITTED'` ED visit (Shock Index `1.00`). An unguarded 3-hop join (`fhir_observation_vitals_ed -> fhir_encounter_ed -> fhir_encounter -> icustays`) emits `70` rows for `69` ICU stays (`Q65`, `Q73`). `ed_admitting_encounter_to_icu_bridge` enforces `1:1` admission binding:

```sql
SELECT DISTINCT ON (fe.mimic_hadm_id)
       fe.mimic_hadm_id AS hadm_id,
       fed.fhir_id AS ed_encounter_fhir_id,
       fed.admit_source,
       fed.discharge_disposition
FROM fhir_r4.fhir_encounter fe
JOIN fhir_r4.fhir_encounter_ed fed
  ON fed.part_of_encounter_fhir_id = fe.fhir_id
WHERE fe.mimic_hadm_id IS NOT NULL
ORDER BY fe.mimic_hadm_id,
         (fed.discharge_disposition = 'ADMITTED') DESC,
         fed.period_start DESC,
         fed.fhir_id ASC;
```

### B. Patient Grain (`100` `subject_id`s) vs. Admission (`275` `hadm_id`s) vs. ICU Stay (`140` `stay_id`s)
Because `48` patients have multiple hospital admissions, `26` patients have multiple ICU stays, and `9` admissions contain multiple ICU stays:
- **Patient-Level 28-Day Mortality (`patient_first_stay_28d_mortality`):** Deduplicates `icustays` to each patient's index (chronologically first) ICU stay via `DISTINCT ON (i.subject_id) ... ORDER BY i.subject_id, i.intime ASC, i.stay_id ASC` (`100` unique patients, `14` 28-day index deaths vs `24` stay-level 28-day death rows across readmitted stays — verified continuously by the live relational contract `patient_28d_deaths <= stay_28d_deaths`).
- **Microbiology Isolate Grain (`Q8`):** `mimiciv_hosp.microbiologyevents` stores one row per antibiotic susceptibility test (`ab_name`, `interpretation`), so organism isolate counts deduplicate on `COUNT(DISTINCT (micro_specimen_id, isolate_num))` rather than `COUNT(*)`.
