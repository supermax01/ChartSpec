# ChartSpec 3-Arm Deterministic Evaluation Report

Evaluated questions: **75**

| Arm | Correct | Accuracy | Broken-Run % |
|---|---:|---:|---:|
| Arm 0: Schema-Only Control | 68/75 | 90.67% | 0.0% |
| Arm 1: Stock Auto-Compiled | 69/75 | 92.0% | 0.0% |
| **Arm 2: Certified Clinical Ontology** | **71/75** | **94.67%** | 0.0% |

**Net Lift (Arm 2 vs Arm 0):** `+4.00 pts` (5 fixed, 2 broken)

## Breakdown by Silent Clinical Error Category

| Category | Total | Arm 0 | Arm 1 | Arm 2 |
|---|---:|---:|---:|---:|
| `clinical_logic` | 15 | 10 | 12 | 14 |
| `cross_schema_fhir` | 15 | 14 | 14 | 14 |
| `cryptic_lookup` | 15 | 15 | 15 | 15 |
| `grain_fanout` | 15 | 14 | 14 | 14 |
| `unit_normalization` | 15 | 15 | 14 | 14 |

## Top Caught Silent Clinical Bugs

### 1. Q42 (grain_fanout — grain_boundary_mismatch)
- **Trap:** Pre-aggregated intake, output, and peak lactate at stay_id grain
- **Question:** Across all 140 ICU stays, compute mean total stay fluid intake (mL), mean total stay fluid output (mL), and mean peak ICU Blood Lactate (mmol/L) without any join fan-out. Return mean_intake_ml, mean_output_ml, and mean_peak_lactate rounded to 2 decimal places.
```sql
-- Control SQL (Silent Failure)
WITH inp AS ( SELECT stay_id, SUM(amount) AS intake FROM mimiciv_icu.inputevents WHERE LOWER(amountuom) = 'ml' GROUP BY stay_id ), outp AS ( SELECT stay_id, SUM(value) AS output FROM mimiciv_icu.outputevents GROUP BY stay_id ), lac AS ( SELECT c.stay_id, MAX(c.valuenum) AS peak FROM mimiciv_icu.chartevents c JOIN mimiciv_icu.d_items d ON d.itemid = c.itemid WHERE d.linksto = 'chartevents' AND (d.label ILIKE '%lactate%' OR d.label ILIKE '%lactic%') GROUP BY c.stay_id ) SELECT ROUND(AVG(COALESCE(inp.intake, 0))::numeric, 2) AS mean_intake_ml, ROUND(AVG(COALESCE(outp.output, 0))::numeric, 2) AS mean_output_ml, ROUND(AVG(lac.peak)::numeric, 2) AS mean_peak_lactate FROM mimiciv_icu.icustays s LEFT JOIN inp ON inp.stay_id = s.stay_id LEFT JOIN outp ON outp.stay_id = s.stay_id LEFT JOIN lac ON lac.stay_id = s.stay_id;
```
```sql
-- Certified Ontology SQL (Passed)
with i as (select stay_id, sum(amount) a from mimiciv_icu.inputevents where lower(amountuom)='ml' group by 1),
o as (select stay_id, sum(value) v from mimiciv_icu.outputevents where lower(valueuom)='ml' group by 1),
l as (select s.stay_id, max(le.valuenum) p from mimiciv_icu.icustays s join mimiciv_hosp.labevents le on le.subject_id=s.subject_id and le.itemid=50813 and le.valuenum is not null and le.charttime>=s.intime and le.charttime<=s.outtime group by 1)
select round(cast(avg(coalesce(i.a,0)) as numeric),2) mean_intake_ml, round(cast(avg(coalesce(o.v,0)) as numeric),2) mean_output_ml, round(cast(avg(l.p) as numeric),2) mean_peak_lactate
from mimiciv_icu.icustays s left join i using(stay_id) left join o using(stay_id) left join l using(stay_id)
```

### 2. Q46 (clinical_logic — clinical_definition_window_mismatch)
- **Trap:** First-24h net fluid balance median across all ICU stays
- **Question:** Compute the mean first-24h net fluid balance (mL intake minus mL output within 24 hours of icustays.intime) across all 140 ICU stays. Return stay_count and mean_first_24h_net_balance_ml rounded to 2 decimal places.
```sql
-- Control SQL (Silent Failure)
SELECT COUNT(*) AS stay_count, ROUND(AVG(COALESCE(i.intake,0) - COALESCE(o.output,0))::numeric, 2) AS mean_first_24h_net_balance_ml FROM mimiciv_icu.icustays s LEFT JOIN ( SELECT s2.stay_id, SUM(ie.amount) AS intake FROM mimiciv_icu.icustays s2 JOIN mimiciv_icu.inputevents ie ON ie.stay_id = s2.stay_id AND ie.starttime >= s2.intime AND ie.starttime <= s2.intime + interval '24 hours' WHERE ie.amountuom = 'ml' GROUP BY s2.stay_id ) i ON i.stay_id = s.stay_id LEFT JOIN ( SELECT s3.stay_id, SUM(oe.value) AS output FROM mimiciv_icu.icustays s3 JOIN mimiciv_icu.outputevents oe ON oe.stay_id = s3.stay_id AND oe.charttime >= s3.intime AND oe.charttime <= s3.intime + interval '24 hours' GROUP BY s3.stay_id ) o ON o.stay_id = s.stay_id;
```
```sql
-- Certified Ontology SQL (Passed)
WITH i24 AS (SELECT i.stay_id, COALESCE(SUM(ie.amount),0) AS intake FROM mimiciv_icu.icustays i LEFT JOIN mimiciv_icu.inputevents ie ON i.stay_id=ie.stay_id AND LOWER(ie.amountuom)='ml' AND ie.starttime>=i.intime AND ie.starttime<i.intime+INTERVAL '24 hours' GROUP BY i.stay_id),
o24 AS (SELECT i.stay_id, COALESCE(SUM(oe.value),0) AS outp FROM mimiciv_icu.icustays i LEFT JOIN mimiciv_icu.outputevents oe ON i.stay_id=oe.stay_id AND LOWER(oe.valueuom)='ml' AND oe.charttime>=i.intime AND oe.charttime<i.intime+INTERVAL '24 hours' GROUP BY i.stay_id)
SELECT COUNT(*) AS stay_count, ROUND(CAST(AVG(i24.intake-o24.outp) AS NUMERIC),2) AS mean_first_24h_net_balance_ml FROM i24 JOIN o24 USING(stay_id)
```

### 3. Q50 (clinical_logic — incomplete_kdigo_rolling_window_logic)
- **Trap:** KDIGO creatinine AKI Stage >= 1 count using 7d baseline and 48h rise
- **Question:** Using KDIGO creatinine criteria (7-day rolling minimum baseline >= 1.5x OR 48-hour rolling minimum rise >= 0.3 mg/dL on Blood Creatinine from 7 days pre-ICU through ICU discharge), how many ICU stays meet KDIGO creatinine AKI Stage >= 1? Return kdigo_aki_stays.
```sql
-- Control SQL (Silent Failure)
WITH cr AS ( SELECT s.stay_id, s.intime, s.outtime, l.charttime, l.valuenum FROM mimiciv_icu.icustays s JOIN mimiciv_hosp.labevents l ON l.subject_id = s.subject_id AND l.itemid = 50912 AND l.valuenum IS NOT NULL AND l.charttime >= s.intime - interval '7 days' AND l.charttime <= s.outtime ), flag AS ( SELECT c.stay_id FROM cr c CROSS JOIN LATERAL ( SELECT MIN(p.valuenum) FILTER (WHERE p.charttime >= c.charttime - interval '7 days') AS min7, MIN(p.valuenum) FILTER (WHERE p.charttime >= c.charttime - interval '48 hours') AS min48 FROM cr p WHERE p.stay_id = c.stay_id AND p.charttime < c.charttime AND p.charttime >= c.charttime - interval '7 days' ) b WHERE c.charttime >= c.intime AND ( c.valuenum >= 1.5 * b.min7 OR c.valuenum - b.min48 >= 0.3 ) ) SELECT COUNT(DISTINCT stay_id) AS kdigo_aki_stays FROM flag;
```
```sql
-- Certified Ontology SQL (Passed)
with c as (
select s.stay_id, l.charttime, l.valuenum v
from mimiciv_icu.icustays s
join mimiciv_hosp.labevents l on l.subject_id=s.subject_id
join mimiciv_hosp.d_labitems d on d.itemid=l.itemid and d.label='Creatinine' and d.fluid='Blood'
where l.valuenum is not null and l.charttime between s.intime - interval '7 days' and s.outtime),
w as (
select stay_id, v,
 min(v) over (partition by stay_id order by charttime range between interval '7 days' preceding and '1 microsecond' preceding) b7,
 min(v) over (partition by stay_id order by charttime range between interval '48 hours' preceding and '1 microsecond' preceding) b48
from c)
select count(distinct stay_id) kdigo_aki_stays from w where v>=1.5*b7 or v-b48>=0.3
```
