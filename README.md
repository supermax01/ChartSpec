# ChartSpec

**Clinician-Certified Semantic Ontology, Provenance Workspace & Deterministic 3-Arm Benchmark for Clinical Text-to-SQL on NVIDIA Auto Ontology**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Benchmark: 75 Clinical SQL Tasks](https://img.shields.io/badge/Eval-71%2F75_(94.67%25)_%7C_0%25_Broken-059669)](eval/results/silent_error_report.md)
[![Clinical Data: MIMIC-IV v2.2 + FHIR R4 v2.1.0](https://img.shields.io/badge/Data-MIMIC--IV_Demo_%2B_FHIR_R4_(ODbL--1.0)-0284c7)](ontology/clinical_pack.spec.yaml)

ChartSpec is an open-source clinical analytics and verification layer built on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) and evaluated deterministically with [NVIDIA Auto Ontology Eval](https://github.com/NVIDIA/auto-ontology-eval) (`NeMo Gym`). It grounds LLM Text-to-SQL agents over multi-schema hospital EHR and HL7 FHIR R4 data (`mimiciv_hosp`, `mimiciv_icu`, and `fhir_r4` inside PostgreSQL 17), pairs every cohort answer with an interactive **3-Pane Clinical Verification Workspace** and **SHA-256 Attestation Receipt**, and enforces **AST-level schema-drift guardrails** in CI.

---

## The Problem: Why Clinical Text-to-SQL Fails Silently

In hospital and ICU databases, the most dangerous LLM SQL bugs **do not raise PostgreSQL syntax or runtime errors**. They execute cleanly in milliseconds and return plausible-looking cohort counts, fluid balances, and mortality rates that silently invert clinical conclusions.

Across open-access **MIMIC-IV Clinical Database Demo v2.2** (`100` patients, `275` hospital admissions, `140` ICU stays) reconciled `100%` with **MIMIC-IV on FHIR Demo v2.1.0** (`222` ED visits, `7,560` LOINC vital signs, `20,404` ICU medication administrations), frontier LLMs repeatedly hit four structural traps:

1. **Mixed Clinical Units & Case-Sensitive Unit Filters:**
   - `mimiciv_icu.inputevents.amountuom` mixes **9 distinct units** across `20,404` rows (`10,676` `'ml'`, `4,907` `'mg'`, `1,868` `'dose'`, `1,120` `'units'`, `822` `'mcg'`, `433` `'grams'`, `412` `'mEq'`, `105` `'mEq.'`, `61` `'mmol'`). Summing `amount` without `LOWER(amountuom) = 'ml'` adds milligrams of medication to milliliters of fluid; filtering `amountuom = 'mL'` case-sensitively zeroes out every lowercase `'ml'` infusion row and flips net resuscitation balance negative (`Q53`).
   - Vasopressin (`itemid = 222315`) is charted in `'units/hour'` while catecholamines (`Norepinephrine`, `Epinephrine`, `Phenylephrine`, `Dopamine`) use `'mcg/kg/min'`, and `outputevents` mixes urinary catheters with chest/surgical drains, gastric suction, and instilled GU irrigant (`227488`).
2. **Missing Encounter Keys on Outpatient Baselines & Causal Clinical Windows:**
   - Pre-admission outpatient and ED labs in `mimiciv_hosp.labevents` (`107,727` rows) carry `hadm_id IS NULL`. Joining `icustays` to `labevents` on `hadm_id` instead of `subject_id` across `[intime - 7 days, outtime]` silently drops 7-day baseline serum creatinine (`itemid = 50912`) measurements and undercounts KDIGO Acute Kidney Injury (`Q55`).
3. **Multi-Episode & Susceptibility-Row Grain Fan-Out:**
   - `48` patients have multiple hospital admissions, `26` have multiple ICU stays, and `9` admissions contain multiple ICU stays. Joining `inputevents` directly to `outputevents` or `diagnoses_icd` without stay-grain pre-aggregation causes M:N Cartesian explosion (inflating top 24-hour fluid balance from `+10,283.19 mL` to `+275,478.14 mL`), while `COUNT(*)` on `mimiciv_hosp.microbiologyevents` counts per-antibiotic susceptibility rows rather than distinct `(micro_specimen_id, isolate_num)` organism isolates (`Q8`).
4. **Disconnected EHR Relational Tables vs. Multi-Visit FHIR R4 Encounters:**
   - Linking ED triage vitals (`fhir_r4.fhir_observation_vitals_ed`, where Blood Pressure FHIR panels `85354-9` must be exploded into systolic `8480-6` and diastolic `8462-4` components) to ICU outcomes requires a 3-hop cross-schema bridge (`fhir_observation_vitals_ed -> fhir_encounter_ed -> fhir_encounter -> mimiciv_icu.icustays`). When a hospital admission links to multiple ED encounters (`hadm_id = 29079034` / `stay_id = 39553978`), unguarded joins duplicate ICU stays across cohorts (`Q65`, `Q73`).

> **Why auto-generated semantic layers alone are not enough:** In our 3-arm benchmark below, **Stock Auto-Compilation (`Arm 1`) regressed `-4.0 pts` on `hard` clinical questions (`88.0% -> 84.0%`)** and introduced a **10x vasopressor Norepinephrine-Equivalent (NEE) dose error (`Q26`)**. Statistical schema profiling discovers join keys, but cannot infer pharmacological potency weights (`0.1x` Phenylephrine, `0.01x` Dopamine, `(rate / 60.0) * 2.5` Vasopressin) or KDIGO rolling baseline definitions without clinician certification.

---

## How ChartSpec Solves It

```mermaid
flowchart LR
  subgraph db["Single Source Postgres 17: chartspec_clinical (100% Patient Overlap)"]
    hosp["mimiciv_hosp\n(MIMIC-IV Demo v2.2)"]
    icu["mimiciv_icu\n(MIMIC-IV Demo v2.2)"]
    fhir["fhir_r4\n(MIMIC-IV FHIR v2.1.0 + ED)"]
  end

  subgraph mgw["Model Gateway v2 (:4000)"]
    chat["OpenAI / Claude Sonnet 5.5\n(Incremental SSE + Prompt Cache)"]
    emb["OpenAI 2048-d Embed\n+ SHA-256 LRU Cache"]
    rrk["Cosine Rerank Shim\n(/v1/rerank + /v1/ranking)"]
  end

  subgraph ao["NVIDIA Auto Ontology + Certified Clinical Pack"]
    pg[("Catalog + pgvector\nhalfvec(2048)")]
    ing["Ingestion & Compilation (:3002)"]
    be["Text-to-SQL Agent (:3001)"]
    gw["Next.js API Gateway (:3000)"]
    mcp["auto-ontology-mcp (:3003)"]
  end

  subgraph ui["Verification & Governance"]
    ws["3-Pane Clinical Workspace (:3010)\n(SVG Lineage + SHA-256 Receipt)"]
    ci["SQLGlot AST Drift Guardrail\n(GitHub Actions CI)"]
  end

  hosp & icu & fhir --> ing --> pg
  hosp & icu & fhir <--> be
  ing & be <--> mgw
  pg <--> be <--> gw
  gw <--> mcp
  gw <--> ws
  hosp & icu & fhir -.-> ci
```

1. **Clinician-Certified Clinical Ontology Pack** ([ontology/clinical_pack.spec.yaml](ontology/clinical_pack.spec.yaml), [chartspec/ontology/pack.py](chartspec/ontology/pack.py)): Codifies **22 certified Terms**, **207 certified ColumnAttributes**, **8 cross-schema Semantic FKs**, **11 grain-enforced SQL Attributes & CustomAnalyses** (live-verified via `COUNT(*) == COUNT(DISTINCT grain_key)`), and **3 negative out-of-scope probes** (DICOM MRI, BRCA1 genomics, Medicare dollar billing). Provisioned idempotently over REST ([scripts/apply_clinical_ontology.py](scripts/apply_clinical_ontology.py)) and exported to Native & Apache Ossie bundles ([scripts/export_ontology_artifacts.py](scripts/export_ontology_artifacts.py)).
2. **OpenAI + Claude Model Gateway v2** ([services/model_gateway/app.py](services/model_gateway/app.py)): Translates OpenAI chat/tool requests to native Anthropic `/v1/messages` (`aws/anthropic/claude-sonnet-5-5` at `effort="medium"`) with **true incremental SSE streaming** and **3-breakpoint ephemeral prompt caching**, enforces `dimensions=2048` on `text-embedding-3-large` to match Auto Ontology's `halfvec(2048)` pgvector store, and accelerates `/v1/rerank` + NIM `/v1/ranking` via a shared SHA-256 `EmbeddingLRUCache`.
3. **3-Pane Clinical Verification Workspace** ([web/](web/)): Renders outcome-stratified cohort charts and scope-refusal guardrails alongside an interactive **SVG Semantic Join Path Diagram**, a **Certified SQL vs. Naive Control Bug** comparator, dynamic live-query SQL lineage ([web/src/lib/sqlLineage.ts](web/src/lib/sqlLineage.ts)), and downloadable **SHA-256 Attestation Receipts**.
4. **Declarative FHIR R4 Flattening Bridge & Read-Only MCP** ([chartspec/fhir_bridge/view_runner.py](chartspec/fhir_bridge/view_runner.py), [data/view_definitions/](data/view_definitions/), [scripts/run_mcp.sh](scripts/run_mcp.sh), [mcp.json](mcp.json)): Flattens FHIR R4 NDJSON bundles (exploding multi-component vital sign panels) into typed `fhir_r4` tables + starter Apache Ossie YAML, and exposes the certified semantic layer over MCP (`auto-ontology-mcp`).
5. **SQLGlot AST Schema-Drift CI Guardrail** ([chartspec/drift/detector.py](chartspec/drift/detector.py), [scripts/check_ontology_drift.py](scripts/check_ontology_drift.py), [.github/workflows/ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml)): Qualifies single-table and multi-CTE column lineage across all 11 certified SQL attributes and all 75 benchmark gold queries, blocking breaking DDL changes alongside offline unit tests and Next.js production builds on every PR.

---

## Deterministic 75-Question 3-Arm Evaluation Scorecard (`NVIDIA/auto-ontology-eval`)

All **75 benchmark questions** (`20 simple`, `30 moderate`, `25 hard`; `15` per silent clinical error category in [eval/datasets/mimic_icu_clinical/](eval/datasets/mimic_icu_clinical/)) execute live against `chartspec_clinical` (`75/75` gold SQL queries passing, max runtime `59.13 ms`) and are scored deterministically via `NeMo Gym` exact execution-match (`pass@1`, `--eval-workers 3`, **`0.0%` broken runs across all three arms**).

- **Models evaluated:** `aws/anthropic/claude-sonnet-5-5` (`claude-sonnet-5-5`, `medium` reasoning effort) for both reasoning & non-reasoning chat, OpenAI `text-embedding-3-large` (`2048` dimensions), and local cosine rerank (`cosine-embed-2048`) via `services/model_gateway/app.py`.

| Arm | Grounding Source | Overall (`n=75`) | Simple (`20`) | Moderate (`30`) | Hard (`25`) | Broken-Run % |
|---|---|---:|---:|---:|---:|---:|
| **Arm 0:** `schema_only_sql` (Control) | Frozen raw PostgreSQL DDL (`frozen_control_schema.sql`) | `68/75` (`90.67%`) | `19/20` (`95.0%`) | `27/30` (`90.0%`) | `22/25` (`88.0%`) | `0.0%` |
| **Arm 1:** `auto_ontology_sql` (Stock) | Uncertified Auto Ontology compilation (`38` tables, `79` auto FKs) | `69/75` (`92.00%`) | `19/20` (`95.0%`) | `29/30` (`96.7%`) | `21/25` (`84.0%`) | `0.0%` |
| **Arm 2:** `auto_ontology_sql` (Certified v2) | **ChartSpec Certified Clinical Pack** (`22` Terms, `207` cols, `11` SQL attrs) | **`71/75` (`94.67%`)** | **`20/20` (`100.0%`)** | **`29/30` (`96.7%`)** | **`22/25` (`88.0%`)** | **`0.0%`** |

### Accuracy Across the 5 Silent Clinical Error Categories (15 Questions Each)

| Category | Total | Arm 0 (DDL Control) | Arm 1 (Stock Auto-Compiled) | Arm 2 (ChartSpec Certified v2) | Arm 2 Delta |
|---|---:|---:|---:|---:|---:|
| **`clinical_logic`** | 15 | `10/15` (`66.7%`) | `12/15` (`80.0%`) | **`14/15` (`93.3%`)** | **`+26.67 pts` vs Arm 0 (`+13.33 pts` vs Arm 1)** |
| `cryptic_lookup` | 15 | `15/15` (`100.0%`) | `15/15` (`100.0%`) | **`15/15` (`100.0%`)** | `100.0%` (`Q8` & `Q15` clean) |
| `cross_schema_fhir` | 15 | `14/15` (`93.3%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | `Q65` & `Q73` multi-ED bridges passing |
| `grain_fanout` | 15 | `14/15` (`93.3%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | Fixed `Q42` multi-table ICU fan-out |
| `unit_normalization` | 15 | `15/15` (`100.0%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | Fixed Stock `Q26` 10x NEE bug *(see `Q28` note)* |

### Model Gateway v2 Prompt-Caching, Token & Latency Efficiency (`n=75` per Arm)

| Metric | Arm 0 (1-Shot DDL Control) | Arm 1 (Stock Ontology Agent) | Arm 2 (Certified v2 Agent) |
|---|---:|---:|---:|
| Mean LLM Calls / Question | `1.00` | `4.37` | **`3.93` (`-10.1%` vs Arm 1)** |
| Mean Input Tokens | `33,312.3` | `31,704.6` | **`30,489.2`** |
| Mean Cached Input Tokens (Anthropic Ephemeral Cache) | `0.0` (`0.0%`) | `21,519.2` (`67.9%` hit) | **`18,269.7` (`59.9%` hit)** |
| Mean Output Tokens | `556.9` | `983.6` | **`881.5` (`-10.4%` vs Arm 1)** |
| **Mean Total Tokens (Input + Output)** | `33,869.2` | `32,688.2` | **`31,370.7` (`-7.4%` vs 1-Shot Control)** |
| Mean End-to-End Question Latency | `4,247.9 ms` | `12,796.3 ms` | **`11,808.4 ms` (`-7.7%` vs Arm 1)** |

Despite executing `3.93` multi-turn retrieval and live SQL verification tool calls per question, **Arm 2 consumes `7.4%` fewer total tokens than dumping the raw 38-table DDL into a single-shot prompt (`31,370.7` vs `33,869.2`)**, with `59.9%` of input tokens served directly from Anthropic's ephemeral prompt cache.

Full diagnostics & comparison logs: [eval/results/silent_error_report.md](eval/results/silent_error_report.md), [eval/results/silent_error_report.json](eval/results/silent_error_report.json), [eval/results/compare_arm0_vs_arm1.txt](eval/results/compare_arm0_vs_arm1.txt), and [eval/results/compare_arm0_vs_arm2.txt](eval/results/compare_arm0_vs_arm2.txt).

### 3 Real Silent Clinical SQL Bugs Caught by ChartSpec Certified v2

<details>
<summary>1. Q55 (Moderate, Clinical Logic): KDIGO Creatinine AKI Cohort &amp; ICU LOS — Both Arm 0 &amp; Stock Arm 1 joined labevents on hadm_id and dropped pre-ICU outpatient baselines</summary>

- **Question:** Compare mean ICU length of stay (days) between ICU stays with KDIGO creatinine AKI Stage `>= 1` and those without (among stays with at least one creatinine measurement).
- **Live Result on `chartspec_clinical` (`aki_flag | stay_count | avg_los_days`):**
  - **Arm 0 Control (Silent Wrong):** `(0, 100, 2.52)`, `(1, 39, 6.75)` — undercounted AKI by **9 stays (`-18.8%`)**, dropped 1 stay altogether, and inflated AKI mean LOS by `+0.92` days.
  - **Arm 1 Stock (Silent Wrong):** `(0, 94, 2.62)`, `(1, 43, 6.23)` — undercounted AKI by **5 stays** and dropped 3 stays.
  - **Arm 2 Certified v2 (Exact Gold):** **`(False, 92, 2.56)`, `(True, 48, 5.83)`**.
- **Why Arm 0 & Arm 1 failed without SQL errors:** Both joined `mimiciv_hosp.labevents` on `hadm_id` instead of `subject_id` across `[intime - 7 days, outtime]`, silently discarding outpatient/pre-admission baseline serum creatinine rows where `hadm_id IS NULL`. Arm 2 applied the certified `kdigo_creatinine_aki_flag` `RANGE` window over `subject_id`.

```sql
-- Arm 0 Control SQL (Silent Wrong: joins labevents on hadm_id, losing pre-admission baselines)
WITH cr AS (
  SELECT s.stay_id, s.los, l.charttime, l.valuenum AS cr
  FROM mimiciv_icu.icustays s
  JOIN mimiciv_hosp.labevents l
    ON l.hadm_id = s.hadm_id AND l.itemid = 50912 AND l.valuenum IS NOT NULL
   AND l.charttime >= s.intime - interval '7 days' AND l.charttime <= s.outtime
) ...
```

```sql
-- Arm 2 Certified v2 SQL (Exact Match via kdigo_creatinine_aki_flag)
WITH cr AS (
  SELECT i.stay_id, i.los, le.valuenum,
    MIN(le.valuenum) OVER (PARTITION BY i.stay_id ORDER BY le.charttime RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW) b7,
    MIN(le.valuenum) OVER (PARTITION BY i.stay_id ORDER BY le.charttime RANGE BETWEEN INTERVAL '48 hours' PRECEDING AND CURRENT ROW) m48
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.labevents le
    ON i.subject_id = le.subject_id AND le.itemid = 50912 AND le.valuenum IS NOT NULL
   AND le.charttime >= i.intime - INTERVAL '7 days' AND le.charttime <= i.outtime
), f AS (
  SELECT stay_id, MAX(los) los, BOOL_OR(valuenum - m48 >= 0.3 OR valuenum >= 1.5 * b7) aki
  FROM cr GROUP BY stay_id
)
SELECT aki AS aki_flag, COUNT(*) stay_count, ROUND(CAST(AVG(los) AS NUMERIC), 2) avg_los_days
FROM f GROUP BY aki ORDER BY aki;
```

</details>

<details>
<summary>2. Q53 (Moderate, Clinical Logic): Sign-Inverted First-24h Net Fluid Balance by Mortality — Arm 0 filtered amountuom = 'mL' case-sensitively and zeroed all fluid intake</summary>

- **Question:** Compare the average first-24h net fluid balance (mL) between ICU stays whose admission ended in hospital survival (`hospital_expire_flag = 0`) and those ending in in-hospital death (`hospital_expire_flag = 1`).
- **Live Result on `chartspec_clinical` (`hospital_expire_flag | stay_count | avg_net_fluid_ml`):**
  - **Arm 0 Control (Silent Sign Flip!):** `(0, 120, -2392.28)`, `(1, 20, -2814.55)` — reported negative fluid balance for both cohorts and inverted their relative magnitude.
  - **Arm 2 Certified v2 (Exact Gold):** **`(0, 120, 2359.34)`, `(1, 20, 1031.58)`**.
- **Why Arm 0 failed without SQL errors:** Arm 0 wrote `AND e.amountuom = 'mL'` (uppercase `L`), whereas `mimiciv_icu.inputevents` stores `'ml'` lowercase. Every patient's 24-hour fluid intake evaluated to `NULL -> 0`, leaving `0 - total_out`! Arm 2 enforced `LOWER(ie.amountuom) = 'ml'` and `LOWER(oe.valueuom) = 'ml'` via `first_24h_net_fluid_balance_ml`.

```sql
-- Arm 0 Control SQL (Silent Sign Inversion: e.amountuom = 'mL' matches 0 rows!)
WITH inp AS (
  SELECT i.stay_id, SUM(e.amount) AS total_in
  FROM mimiciv_icu.icustays i JOIN mimiciv_icu.inputevents e ON e.stay_id = i.stay_id
  WHERE e.starttime >= i.intime AND e.starttime < i.intime + interval '24 hours'
    AND e.amountuom = 'mL'
  GROUP BY i.stay_id
) ...
```

```sql
-- Arm 2 Certified v2 SQL (Exact Match via first_24h_net_fluid_balance_ml)
WITH n AS (
  SELECT i.stay_id, i.hadm_id,
    COALESCE((SELECT SUM(ie.amount) FROM mimiciv_icu.inputevents ie
              WHERE ie.stay_id = i.stay_id AND LOWER(ie.amountuom) = 'ml'
                AND ie.starttime >= i.intime AND ie.starttime < i.intime + INTERVAL '24 hours'), 0)
    - COALESCE((SELECT SUM(oe.value) FROM mimiciv_icu.outputevents oe
                WHERE oe.stay_id = i.stay_id AND LOWER(oe.valueuom) = 'ml'
                  AND oe.charttime >= i.intime AND oe.charttime < i.intime + INTERVAL '24 hours'), 0) AS net
  FROM mimiciv_icu.icustays i
)
SELECT a.hospital_expire_flag, COUNT(*) AS stay_count, ROUND(CAST(AVG(n.net) AS NUMERIC), 2) AS avg_net_fluid_ml
FROM n JOIN mimiciv_hosp.admissions a ON a.hadm_id = n.hadm_id
GROUP BY a.hospital_expire_flag ORDER BY a.hospital_expire_flag;
```

</details>

<details>
<summary>3. Q26 (Hard, Unit Normalization) &amp; Q42 (Hard, Grain Fan-Out): Stock Arm 1 10x Vasopressor NEE Overdose Bug &amp; Wrong Lactate Source Table</summary>

- **`Q26` (Why Stock Auto-Compilation Regressed on Hard Clinical Queries):** Stock Arm 1 identified all 5 vasopressor `itemid`s (`221906, 221289, 221749, 221662, 222315`) and converted Vasopressin (`222315`), **but fell through to `ELSE rate` (`1.0x`) for Phenylephrine (`0.1x`) and Dopamine (`0.01x`)**, inflating top stay NEE by **10x** and corrupting the top-5 ICU ranking:
  - **Stock Arm 1 (10x Overdose & Wrong Cohort):** `[(35258379, 3.4028), (36753294, 1.9800), (31316840, 1.7021), (38875437, 1.6849), (34100191, 1.4513)]`
  - **Arm 2 Certified v2 (`normalized_vasopressor_nee_mcg_kg_min`):** **`[(35258379, 0.3403), (33281088, 0.2791), (34617352, 0.2736), (32119961, 0.2617), (34100191, 0.2487)]`**
- **`Q42` (Failed by BOTH Arm 0 & Stock Arm 1; Passed by Arm 2):** Across all 140 ICU stays, both Arm 0 and Stock Arm 1 queried bedside `mimiciv_icu.chartevents` (`itemid = 225668`) instead of hospital chemistry `mimiciv_hosp.labevents` (`itemid = 50813`, Blood Lactate), returning `mean_peak_lactate = 2.85 mmol/L` instead of certified **`2.91 mmol/L`** (alongside fan-out-free `11582.60 mL` mean intake and `9423.26 mL` mean output).

```sql
-- Stock Arm 1 Wrong SQL on Q26 (Treats Phenylephrine 221749 & Dopamine 221662 as 1:1 Norepinephrine!)
SELECT stay_id,
       ROUND(CAST(AVG(CASE WHEN itemid = 222315 THEN (rate / 60.0) * 2.5 ELSE rate END) AS NUMERIC), 4) AS avg_nee_mcg_kg_min
FROM mimiciv_icu.inputevents
WHERE itemid IN (221906, 221289, 221749, 221662, 222315) AND rate IS NOT NULL
GROUP BY stay_id ORDER BY 2 DESC, stay_id LIMIT 5;
```

```sql
-- Arm 2 Certified v2 SQL on Q26 (Exact Match via normalized_vasopressor_nee_mcg_kg_min)
SELECT stay_id,
       ROUND(CAST(AVG(CASE itemid
           WHEN 221906 THEN rate
           WHEN 221289 THEN rate
           WHEN 221749 THEN rate * 0.1
           WHEN 221662 THEN rate * 0.01
           WHEN 222315 THEN (rate / 60.0) * 2.5
       END) AS NUMERIC), 4) AS avg_nee_mcg_kg_min
FROM mimiciv_icu.inputevents
WHERE itemid IN (221906, 221289, 221749, 221662, 222315) AND rate IS NOT NULL
GROUP BY stay_id ORDER BY 2 DESC, 1 LIMIT 5;
```

</details>

**Transparent Diagnosis of the 4 Remaining Arm 2 Misses (`71/75`):**
- **`Q28` (`hard`, `unit_normalization` — label-type mismatch only; exact clinical numbers matched):** Arm 2 applied all 12 MIT-LCP urinary `itemid`s, subtracted GU irrigant `227488`, retained anuric `0 mL` stays, and matched exact mortality (`98` non-oliguric stays at `7.14%`, `31` oliguric stays at `29.03%`), but emitted `'non_oliguric'` / `'oliguric'` strings instead of boolean `False` / `True` for `oliguria_flag`.
- **`Q40` (`moderate`, `grain_fanout` — drug string variant):** Deduplicated `hadm_id` with zero fan-out, but filtered `prescriptions.drug = 'Vancomycin'` instead of `LOWER(drug) LIKE '%vancomycin%'`, missing 2 formulation-qualified admissions (`57` vs `59` admissions).
- **`Q57` (`hard`, `clinical_logic`):** Combined KDIGO rolling windows with vasopressor infusions cleanly, but bounded `labevents.charttime >= i.intime` instead of `i.intime - INTERVAL '7 days'`, missing 5 pre-ICU creatinine baseline stays (`27` vs `32` stays).
- **`Q71` (`hard`, `cross_schema_fhir` — while sibling multi-ED queries `Q65` & `Q73` both passed):** Selected earliest single vital (`rn = 1`) via `fhir_encounter_icu` rather than encounter-mean HR/SBP over `ed_admitting_encounter_to_icu_bridge`.

---

## Interactive 3-Pane Clinical Verification Workspace

Instead of asking clinicians or data engineers to trust a bare chat box, the [Next.js 15 Verification Workspace](web/) renders **Cohort Result & Outcome-Stratified Chart**, **SVG Semantic Join Path & SQL Comparator**, and **Certified Clinical Provenance & SHA-256 Attestation** side-by-side:

![ChartSpec 3-Pane Clinical Verification Workspace](docs/assets/chartspec-workspace.png)

- **Dual Header Provenance Badges:** Explicitly distinguishes cached `Verified Preset Fixture` sessions from `Live Query Execution` sessions alongside authenticated `Live Auto Ontology (:3000)` health.
- **Pane 1 — Outcome-Stratified Cohort Chart & Scope Guardrails** ([CohortResultPane.tsx](web/src/components/CohortResultPane.tsx)): Automatically excludes identifier columns (`stay_id`, `subject_id`, `hadm_id`) from bar heights, colors cohort bars by clinical outcomes (`died_28d` mortality legend & row badges), renders KPI summary tiles for single-row aggregates, and surfaces **Ontology Scope Guardrail / Refusal** explanations when out-of-scope questions (e.g., brain MRI DICOM or genomic variants) return zero SQL rows.
- **Pane 2 — Interactive SVG Join Path Diagram & Naive Bug Toggle** ([SqlJoinGraphPane.tsx](web/src/components/SqlJoinGraphPane.tsx)): Draws directed, schema-colored table lineage (`mimiciv_hosp`, `mimiciv_icu`, `fhir_r4`) with `Cross-Schema` and `FHIR Bridge` badges; clicking any table node highlights its incident join edges and matching SQL lines; includes an interactive **`Certified SQL` vs. `Naive Control Bug`** toggle across all 6 verified presets.
- **Pane 3 — Dynamic Live SQL Lineage & SHA-256 Attestation** ([ProvenancePane.tsx](web/src/components/ProvenancePane.tsx), [sqlLineage.ts](web/src/lib/sqlLineage.ts)): Live custom queries dynamically parse executed PostgreSQL CTEs and joins against `/api/ontology` so live sessions never carry over stale preset metadata, and export a cryptographic `chartspec-attestation-*.json` receipt binding `ontology_sha256`, `sql_sha256`, `result_sha256`, `join_graph`, and `definitions_used`.

---

## Clinical Scope & Standards Notes

- **Administrative ICD-Coded Sepsis vs. Physiological Sepsis-3:** `sepsis_icu_cohort_flag` and UI Preset #1 explicitly label **ICD-Coded Sepsis** (`diagnoses_icd` + `d_icd_diagnoses` discharge codes alongside IV antibiotics and blood/fluid cultures) to distinguish administrative billing cohorts from physiological Sepsis-3 criteria (suspected infection onset window + acute `ΔSOFA >= 2`).
- **True Urinary Output vs. Total Fluid Output:** `first_24h_weight_normalized_urine_output_ml_kg_hr` filters `mimiciv_icu.outputevents` strictly to the 12 canonical MIT-LCP urinary `itemid`s (subtracting instilled GU irrigant `227488` and using `LEFT JOIN` + `COALESCE(..., 0)` so anuric stays are retained), whereas `first_24h_net_fluid_balance_ml` sums all mL fluid outputs against mL fluid inputs.
- **Declarative FHIR Flattening DSL:** [data/view_definitions/](data/view_definitions/) uses a lightweight declarative JSON flattening schema (`explode_path`, `fallback_path`, `ref_id`) inspired by SQL-on-FHIR to flatten `MimicPatient`, `MimicEncounter*`, `MimicCondition*`, `MimicObservationVitalSignsED`, and `MimicMedicationAdministrationICU` NDJSON archives deterministically into PostgreSQL DDL ([data/ddl/fhir_r4.sql](data/ddl/fhir_r4.sql)) and starter Apache Ossie YAML.

## Portable Ontology Artifacts

- **Live Native Auto Ontology Export:** [ontology/exports/clinical-ontology.native.yaml](ontology/exports/clinical-ontology.native.yaml)
- **Live Apache Ossie ZIP Export:** [ontology/exports/clinical-ontology.ossie.zip](ontology/exports/clinical-ontology.ossie.zip) (`semantic_model.yaml`, `ontology.yaml`, `mapping.yaml`)
- **Starter FHIR R4 Apache Ossie YAML:** [ontology/exports/fhir_r4.starter.ossie.yaml](ontology/exports/fhir_r4.starter.ossie.yaml)
- **SHA-256 Provenance Receipt:** [ontology/provenance_receipt.json](ontology/provenance_receipt.json)

---

## Quickstart (No PhysioNet Credentials Required)

**Prerequisites:** Docker Compose, Python `3.12` or `3.13` with [`uv`](https://docs.astral.sh/uv/), Node.js `22+` (optional for local UI dev), and both `OPENAI_API_KEY` (2048-d embeddings + rerank) and `ANTHROPIC_API_KEY` (`claude-sonnet-5-5` chat).

1. **Configure `.env` & clone pinned upstream NVIDIA repos:**
   ```bash
   cp .env.example .env
   # Edit .env and set your real OPENAI_API_KEY and ANTHROPIC_API_KEY
   ./scripts/bootstrap_upstream.sh
   uv sync
   ```
   *(Pinned defaults: `NVIDIA/auto-ontology @ 67251317` and `NVIDIA/auto-ontology-eval @ 871bb924`.)*

2. **Start Postgres, seed open-access MIMIC-IV + FHIR demos, and launch Auto Ontology + Model Gateway v2:**
   ```bash
   docker compose up -d postgres
   uv run python scripts/seed_clinical_db.py --drop
   docker compose up -d --build
   ```
   *(`seed_clinical_db.py` downloads open-access MIMIC-IV Demo v2.2 & MIMIC-IV FHIR Demo v2.1.0 directly from PhysioNet, verifies `SHA256SUMS.txt`, and asserts `100/100` patient overlap.)*

3. **Enable Semantic Compilation & apply the Certified Clinical Ontology Pack:**
   - Open `http://localhost:3000`, sign in with the bootstrap admin credentials from `.env` (`admin@chartspec.local` / `chartspec-admin-123`), navigate to **Settings -> Semantic Compilation**, trigger compilation on `chartspec_clinical`, and wait for compilation across the 38 tables to complete.
   - Provision all 22 certified Terms, 207 ColumnAttributes, and 11 grain-verified SQL Attributes + run the 3 negative behavioral probes:
     ```bash
     uv run python scripts/apply_clinical_ontology.py --run-probes
     uv run python scripts/export_ontology_artifacts.py
     ```

4. **Launch the 3-Pane Clinical Verification Workspace (`:3010`) or MCP Server (`:3003`):**
   ```bash
   # Local Next.js UI on http://localhost:3010 (sources root .env automatically)
   make ui-dev

   # Containerized Next.js UI on http://localhost:3010
   make ui-docker

   # Read-only MCP server on http://localhost:3003/mcp (config in mcp.json)
   # First tool call in Cursor / Claude Desktop opens browser OAuth login to http://localhost:3000
   ./scripts/run_mcp.sh
   ```

5. **Reproduce the Deterministic 3-Arm Benchmark (`NVIDIA/auto-ontology-eval`):**
   ```bash
   # Smoke check (10 questions) or full 75-question 3-arm run:
   ./scripts/run_three_arm_eval.sh --smoke
   ```
   *(Note: `run_three_arm_eval.sh` first re-ingests & compiles an uncertified catalog to score Stock Arm 1 fairly, then re-applies `apply_clinical_ontology.py` to score Certified Arm 2.)*

---

## Verification & CI Checks

- `uv run pytest -v` — offline unit suite (`model_gateway` v2 caching/SSE/rerank, `fhir_bridge`, `clinical_pack`, `eval` taxonomy, and `drift` AST mutations) plus live-Postgres grain & SQL execution tests (auto-skips live-DB test cleanly when Postgres is offline).
- `uv run ruff check services/ chartspec/ scripts/ tests/` — Python lint check (`0` errors).
- `uv run python -m chartspec.eval.verify_gold_sql --no-write` — executes all 75 gold SQL queries against `chartspec_clinical` without dirtying git (`75/75` pass).
- `uv run python scripts/check_ontology_drift.py --check-live-db` — verifies qualified AST column lineage across all 11 certified SQL attributes and 75 benchmark queries against DDL + live Postgres.
- `cd web && npm run build` — strict TypeScript + ESLint + Next.js standalone production build.

---

## License & Data Attribution

- **Code & Ontology Specification:** Licensed under the [Apache License 2.0](LICENSE).
- **Clinical Demo Datasets:** [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) and [MIMIC-IV Clinical Database Demo on FHIR v2.1.0](https://physionet.org/content/mimic-iv-fhir-demo/2.1.0/) are open-access PhysioNet datasets distributed under the **Open Data Commons Open Database License v1.0 (ODbL-1.0)** (fetched dynamically by `scripts/seed_clinical_db.py`; raw PhysioNet archives are not redistributed in git).
