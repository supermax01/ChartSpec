# ChartSpec 3-Arm Deterministic Evaluation Report

Evaluated questions: **75**

| Arm | Correct | Accuracy | Broken-Run % |
|---|---:|---:|---:|
| Arm 0: Schema-Only Control | 61/75 | 81.33% | 0.0% |
| Arm 1: Stock Auto-Compiled | 61/75 | 81.33% | 0.0% |
| **Arm 2: Certified Clinical Ontology** | **69/75** | **92.0%** | 0.0% |

**Net Lift (Arm 2 vs Arm 0):** `+10.67 pts` (8 fixed, 0 broken)

## Breakdown by Silent Clinical Error Category

| Category | Total | Arm 0 | Arm 1 | Arm 2 |
|---|---:|---:|---:|---:|
| `clinical_logic` | 15 | 11 | 10 | 14 |
| `cross_schema_fhir` | 15 | 12 | 12 | 12 |
| `cryptic_lookup` | 15 | 13 | 14 | 14 |
| `grain_fanout` | 15 | 13 | 13 | 14 |
| `unit_normalization` | 15 | 12 | 12 | 15 |

## Top Caught Silent Clinical Bugs

### 1. Q8 (cryptic_lookup — cryptic_code_or_dictionary_mismatch)
- **Trap:** microbiologyevents positive organism culture filtering
- **Question:** List the top 5 most frequently isolated organisms (org_name) from BLOOD CULTURE specimens in microbiologyevents. Return org_name and isolate_count ordered by isolate_count descending, org_name ascending.
```sql
-- Control SQL (Silent Failure)
SELECT org_name, COUNT(DISTINCT (micro_specimen_id, isolate_num)) AS isolate_count FROM mimiciv_hosp.microbiologyevents WHERE spec_type_desc = 'BLOOD CULTURE' AND org_name IS NOT NULL GROUP BY org_name ORDER BY isolate_count DESC, org_name ASC LIMIT 5;
```
```sql
-- Certified Ontology SQL (Passed)
select org_name, count(*) isolate_count from mimiciv_hosp.microbiologyevents where spec_type_desc='BLOOD CULTURE' and org_name is not null group by org_name order by isolate_count desc, org_name limit 5
```

### 2. Q19 (unit_normalization — unit_normalization_mismatch)
- **Trap:** outputevents uniform mL unit verification
- **Question:** What is the total urine and fluid output volume (mL) recorded in outputevents across all ICU stays? Return total_output_ml rounded to 2 decimal places.
```sql
-- Control SQL (Silent Failure)
SELECT ROUND(SUM(value)::numeric, 2) AS total_output_ml FROM mimiciv_icu.outputevents WHERE valueuom = 'mL' AND stay_id IS NOT NULL;
```
```sql
-- Certified Ontology SQL (Passed)
SELECT ROUND(CAST(SUM(value) AS NUMERIC),2) AS total_output_ml FROM mimiciv_icu.outputevents
```

### 3. Q27 (unit_normalization — unit_normalization_mismatch)
- **Trap:** First-24h urine output normalized by Admission Weight (mL/kg/hr)
- **Question:** Find the 5 ICU stays with the lowest first-24h weight-normalized urine output (mL/kg/hr, using outputevents in mL divided by Admission Weight (Kg) * 24). Return stay_id and uo_ml_kg_hr rounded to 2 decimal places, ordered by uo_ml_kg_hr ascending, stay_id ascending.
```sql
-- Control SQL (Silent Failure)
WITH w AS ( SELECT DISTINCT ON (c.stay_id) c.stay_id, c.valuenum AS weight FROM mimiciv_icu.chartevents c JOIN mimiciv_icu.d_items d ON d.itemid = c.itemid WHERE d.label = 'Admission Weight (Kg)' AND c.valuenum > 0 ORDER BY c.stay_id, c.charttime ), uo AS ( SELECT i.stay_id, SUM(CASE WHEN o.itemid = 227488 THEN -o.value ELSE o.value END) AS total_ml FROM mimiciv_icu.icustays i JOIN mimiciv_icu.outputevents o ON o.stay_id = i.stay_id AND o.charttime >= i.intime AND o.charttime < i.intime + interval '24 hours' WHERE o.itemid IN (226559,226560,226561,226584,226563,226564,226565,226567,226557,226558,227488,227489) GROUP BY i.stay_id ) SELECT uo.stay_id, ROUND((uo.total_ml / (w.weight * 24))::numeric, 2) AS uo_ml_kg_hr FROM uo JOIN w ON w.stay_id = uo.stay_id ORDER BY uo_ml_kg_hr ASC, uo.stay_id ASC LIMIT 5;
```
```sql
-- Certified Ontology SQL (Passed)
WITH uo_24h AS (SELECT i.stay_id, SUM(oe.value) AS total_uo_ml FROM mimiciv_icu.icustays i JOIN mimiciv_icu.outputevents oe ON i.stay_id = oe.stay_id AND LOWER(oe.valueuom)='ml' AND oe.charttime >= i.intime AND oe.charttime < i.intime + INTERVAL '24 hours' GROUP BY i.stay_id), wt AS (SELECT stay_id, AVG(valuenum) AS weight_kg FROM mimiciv_icu.chartevents WHERE itemid = 226512 AND valuenum > 0 GROUP BY stay_id)
SELECT u.stay_id, ROUND((u.total_uo_ml / (w.weight_kg * 24.0))::numeric, 2) AS uo_ml_kg_hr FROM uo_24h u JOIN wt w ON u.stay_id = w.stay_id ORDER BY uo_ml_kg_hr ASC, u.stay_id ASC LIMIT 5
```
