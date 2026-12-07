# ChartSpec

**Clinician-Certified Semantic Ontology, HL7 SQL-on-FHIR v2.0 Compiler, PHI Governance & 3-Pane Provenance Platform for Clinical Text-to-SQL on NVIDIA Auto Ontology**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Benchmark: 75 Clinical SQL Tasks](https://img.shields.io/badge/Eval-71%2F75_(94.67%25)_%7C_0%25_Broken-059669)](eval/results/silent_error_report.md)
[![FHIR Parity: HL7 SQL-on-FHIR v2.0](https://img.shields.io/badge/SQL--on--FHIR_v2.0-33%2C207_Rows_(0_Diff)-7c3aed)](data/view_definitions_sof_v2/)
[![Clinical Data: MIMIC-IV v2.2 + FHIR R4 v2.1.0](https://img.shields.io/badge/Data-MIMIC--IV_Demo_%2B_FHIR_R4_(ODbL--1.0)-0284c7)](ontology/clinical_pack.spec.yaml)

ChartSpec is a production-ready open-source clinical analytics, semantic governance, and verification platform built on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) and evaluated deterministically with [NVIDIA Auto Ontology Eval](https://github.com/NVIDIA/auto-ontology-eval) (`NeMo Gym`). It grounds LLM Text-to-SQL agents over multi-schema hospital EHR and HL7 FHIR R4 data (`mimiciv_hosp`, `mimiciv_icu`, and `fhir_r4` inside PostgreSQL 17), enforces **Semantic Zones**, **pgvector PII withholding**, and **`chartspec_readonly`** isolation, compiles **HL7 SQL-on-FHIR v2.0** `ViewDefinition`s directly to native PostgreSQL 17 `JSONB` views, pairs every cohort answer with an interactive **3-Pane Clinical Verification Workspace** and **SHA-256 Attestation Receipt**, and blocks silent clinical regressions via **SQLGlot AST + Live Data Contracts** in CI.

- **Deep Architecture Reference:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- **Clinical SQL & Sepsis-3 / KDIGO / NEE Methodology:** [docs/CLINICAL_METHODOLOGY.md](docs/CLINICAL_METHODOLOGY.md)
- **Contributing & Modular Pack Guide:** [CONTRIBUTING.md](CONTRIBUTING.md) • **Security & PHI Policy:** [SECURITY.md](SECURITY.md)

---

## The Problem: Why Clinical Text-to-SQL Fails Silently

In hospital and ICU databases, the most dangerous LLM SQL bugs **do not raise PostgreSQL syntax or runtime errors**. They execute cleanly in milliseconds and return plausible-looking cohort counts, fluid balances, organ failure scores, and mortality rates that silently invert clinical conclusions.

Across open-access **MIMIC-IV Clinical Database Demo v2.2** (`100` patients, `275` hospital admissions, `140` ICU stays) reconciled `100%` with **MIMIC-IV on FHIR Demo v2.1.0** (`222` ED visits, `7,560` LOINC vital signs, `20,404` ICU medication administrations — `33,207` SQL-on-FHIR v2.0 primary profile rows / `33,752` total materialized `fhir_r4` rows including `545` `MimicConditionED` diagnoses), frontier LLMs repeatedly hit five structural traps:

1. **Mixed Clinical Units, Case-Sensitive Unit Filters & Bedside Monitor Artifacts:**
   - `mimiciv_icu.inputevents.amountuom` mixes **9 distinct units** across `20,404` rows (`10,676` `'ml'`, `4,907` `'mg'`, `1,868` `'dose'`, `1,120` `'units'`, `822` `'mcg'`, `433` `'grams'`, `412` `'mEq'`, `105` `'mEq.'`, `61` `'mmol'`). Summing `amount` without `LOWER(amountuom) = 'ml'` adds milligrams of medication to milliliters of fluid; filtering `amountuom = 'mL'` case-sensitively zeroes out every lowercase `'ml'` infusion row and flips net resuscitation balance negative (`Q53`).
   - Vasopressin (`itemid = 222315`) is charted in `'units/hour'` while catecholamines (`Norepinephrine`, `Epinephrine`, `Phenylephrine`, `Dopamine`) use `'mcg/kg/min'`, `FiO2` (`223835`) mixes percentages (`21..100`) with zero artifacts, arterial `MAP` (`220052`) contains line-flush spikes (`-23..801 mmHg`), and `outputevents` mixes urinary catheters with chest/surgical drains and instilled GU irrigant (`227488`).
2. **Missing Encounter Keys on Outpatient Baselines & Causal Clinical Windows:**
   - Pre-admission outpatient and ED labs in `mimiciv_hosp.labevents` (`107,727` rows) carry `hadm_id IS NULL`. Joining `icustays` to `labevents` on `hadm_id` instead of `subject_id` across `[intime - 7 days, outtime]` silently drops 7-day baseline serum creatinine (`itemid = 50912`) measurements and undercounts KDIGO Acute Kidney Injury by up to `18.8%` (`Q55`).
3. **Administrative Billing Codes Missing Bedside Physiological Syndromes:**
   - Querying `mimiciv_hosp.diagnoses_icd` for sepsis ICD-9/ICD-10 billing codes identifies only **`26` ICU stays (`18.6%`)**, whereas physiological **Sepsis-3 criteria** (`Seymour et al., JAMA 2016` `[-24h, +72h]` antibiotic-culture pairing + first-24h 6-organ `SOFA >= 2`) identifies **`83` ICU stays (`59.3%`)** — leaving **`59` physiological Sepsis-3 ICU stays (`71.1%`) invisible to ICD-only queries**.
4. **Multi-Episode & Susceptibility-Row Grain Fan-Out:**
   - `48` patients have multiple hospital admissions, `26` have multiple ICU stays, and `9` admissions contain multiple ICU stays. Joining `inputevents` directly to `outputevents` or `diagnoses_icd` without stay-grain pre-aggregation causes M:N Cartesian explosion (inflating top 24-hour fluid balance from `+10,283.19 mL` to `+275,478.14 mL`), while `COUNT(*)` on `mimiciv_hosp.microbiologyevents` counts per-antibiotic susceptibility rows rather than distinct `(micro_specimen_id, isolate_num)` organism isolates (`Q8`).
5. **Disconnected EHR Relational Tables vs. Multi-Visit FHIR R4 Encounters:**
   - Linking ED triage vitals (`fhir_r4.fhir_observation_vitals_ed`, where Blood Pressure FHIR panels `85354-9` must be exploded into systolic `8480-6` and diastolic `8462-4` components) to ICU outcomes requires a 3-hop cross-schema bridge (`fhir_observation_vitals_ed -> fhir_encounter_ed -> fhir_encounter -> mimiciv_icu.icustays`). When a hospital admission links to multiple ED encounters (`hadm_id = 29079034` / `stay_id = 39553978`), unguarded joins duplicate ICU stays across cohorts (`Q65`, `Q73`).

> **Why auto-generated semantic layers alone are not enough:** In our 3-arm benchmark below, **Stock Auto-Compilation (`Arm 1`) regressed `-4.0 pts` on `hard` clinical questions (`88.0% -> 84.0%`)** and introduced a **10x vasopressor Norepinephrine-Equivalent (NEE) dose error (`Q26`)**. Statistical schema profiling discovers join keys, but cannot infer pharmacological potency weights (`0.1x` Phenylephrine, `0.01x` Dopamine, `(rate / 60.0) * 2.5` Vasopressin), Sepsis-3 6-organ SOFA thresholds, or KDIGO rolling baseline rules without clinician certification.

---

## System Architecture

```mermaid
flowchart LR
  subgraph db["PostgreSQL 17: chartspec_clinical (100% Patient Overlap)"]
    hosp["mimiciv_hosp\n(MIMIC-IV Demo v2.2)"]
    icu["mimiciv_icu\n(MIMIC-IV Demo v2.2)"]
    fhir["fhir_r4\n(SQL-on-FHIR v2.0: 33,207 Rows\nMaterialized: 33,752 Rows)"]
    ro["chartspec_readonly\n(SELECT-Only PG Role)"]
  end

  subgraph mgw["Model Gateway v2 (:4000)"]
    chat["OpenAI / Claude / Gemini\n(Incremental SSE + Prompt Cache)"]
    emb["OpenAI 2048-d Embed\n+ SHA-256 LRU Cache"]
    rrk["Cosine Rerank Shim\n(/v1/rerank + /v1/ranking)"]
  end

  subgraph ao["NVIDIA Auto Ontology + Certified Packs & Governance"]
    pg[("Catalog + pgvector\nhalfvec(2048) + PII Withheld")]
    ing["Ingestion & Compiler (:3002)"]
    be["Text-to-SQL & Zones API (:3001)"]
    gw["Next.js Auth Gateway (:3000)"]
    mcp["auto-ontology-mcp (:3003)"]
  end

  subgraph ui["Verification, CLI & CI Contracts"]
    cli["Unified chartspec CLI\n(8 Subcommands)"]
    ws["3-Pane Clinical Workspace (:3010)\n(Zones + SVG Lineage + v2 Receipt)"]
    ci["SQLGlot AST + Live Data Contracts\n(GitHub Actions CI)"]
  end

  hosp & icu & fhir --> ing --> pg
  hosp & icu & fhir <--> ro <--> be
  ing & be <--> chat & emb
  emb <--> rrk
  pg <--> be <--> gw
  gw <--> mcp
  gw <--> ws
  cli --> gw & ci
  ws -.->|"verify-receipt --reexecute"| ro
```

### Core Platform Capabilities

1. **Clinician-Certified Base & Modular Clinical Ontology Packs** ([ontology/clinical_pack.spec.yaml](ontology/clinical_pack.spec.yaml), [ontology/packs/sepsis3_sofa.spec.yaml](ontology/packs/sepsis3_sofa.spec.yaml), [chartspec/ontology/pack.py](chartspec/ontology/pack.py)): Codifies **22 certified Terms**, **207 certified ColumnAttributes**, **8 cross-schema Semantic FKs**, **14 grain-enforced SQL Attributes & CustomAnalyses** (`11` core ICU/FHIR metrics + `3` modular Sepsis-3 / 6-organ SOFA metrics, live-verified via `COUNT(*) == COUNT(DISTINCT grain_key)`), and **3 negative out-of-scope probes** (DICOM MRI, BRCA1 genomics, Medicare dollar billing).
2. **Enterprise Semantic Governance, PII Vector Withholding & `chartspec_readonly`** ([ontology/governance.spec.yaml](ontology/governance.spec.yaml), [chartspec/governance/zones_and_pii.py](chartspec/governance/zones_and_pii.py), [chartspec/governance/attestation.py](chartspec/governance/attestation.py)): Enforces **3 Semantic Zones** (`ICU Clinical Core`, `FHIR R4 Interoperability`, `Hospital Administrative & Billing`), attaches Auto Ontology's system-protected `PII` tag and 3 auto-tagging rules to scrub `sample_values` and `pgvector` embeddings on sensitive temporal columns (`dod`, `deathtime`, `birth_date`), enforces `SELECT`-only database execution via `chartspec_readonly`, and verifies tamper-evident SHA-256 receipts (`chartspec verify-receipt --reexecute`).
3. **Official HL7 SQL-on-FHIR v2.0 PostgreSQL 17 `JSONB` Compiler** ([chartspec/fhir_bridge/sof_v2.py](chartspec/fhir_bridge/sof_v2.py), [data/view_definitions_sof_v2/](data/view_definitions_sof_v2/)): Validates official HL7 `ViewDefinition` resources (`forEach`, `forEachOrNull`, `constant`, `where`, `unionAll`) and compiles them into native PostgreSQL 17 `JSONB` SQL views with **zero symmetric set differences (`0` diff across all `33,207` flattened rows)** against materialized `fhir_r4` tables.
4. **OpenAI + Claude + Optional Gemini Model Gateway v2** ([services/model_gateway/app.py](services/model_gateway/app.py)): Translates OpenAI chat/tool requests to native Anthropic `/v1/messages` (`aws/anthropic/claude-sonnet-5-5` at `effort="medium"`) with **incremental SSE streaming** and **3-breakpoint ephemeral prompt caching**, supports optional Google Gemini native `v1beta` tool/SSE translation, enforces `dimensions=2048` on `text-embedding-3-large` to match `halfvec(2048)`, and accelerates `/v1/rerank` + NIM `/v1/ranking` via an in-memory SHA-256 `EmbeddingLRUCache`.
5. **Declarative SQLGlot AST & Live PostgreSQL Data Contracts** ([ontology/clinical_contracts.yaml](ontology/clinical_contracts.yaml), [chartspec/drift/contracts.py](chartspec/drift/contracts.py), [chartspec/drift/detector.py](chartspec/drift/detector.py)): Enforces `38`-table DDL lineage across all certified attributes and `75` benchmark gold queries plus **14 static clinical AST contracts**, **14 live physiological & grain bounds**, and **3 live relational invariants** on every change.

---

## Deterministic 75-Question 3-Arm Evaluation Scorecard (`NVIDIA/auto-ontology-eval`)

All **75 benchmark questions** (`20 simple`, `30 moderate`, `25 hard`; `15` per silent clinical error category in [eval/datasets/mimic_icu_clinical/](eval/datasets/mimic_icu_clinical/)) execute live against `chartspec_clinical` (`75/75` gold SQL queries passing, max runtime `59.13 ms`) and are scored deterministically via `NeMo Gym` exact execution-match (`pass@1`, `--eval-workers 3`, **`0.0%` broken runs across all three arms**).

- **Models evaluated:** `aws/anthropic/claude-sonnet-5-5` (`claude-sonnet-5-5`, `medium` reasoning effort) for both reasoning & non-reasoning chat, OpenAI `text-embedding-3-large` (`2048` dimensions), and local cosine rerank (`cosine-embed-2048`) via [services/model_gateway/app.py](services/model_gateway/app.py).

| Arm | Grounding Source | Overall (`n=75`) | Simple (`20`) | Moderate (`30`) | Hard (`25`) | Broken-Run % |
|---|---|---:|---:|---:|---:|---:|
| **Arm 0:** `schema_only_sql` (Control) | Frozen raw PostgreSQL DDL (`frozen_control_schema.sql`) | `68/75` (`90.67%`) | `19/20` (`95.0%`) | `27/30` (`90.0%`) | `22/25` (`88.0%`) | `0.0%` |
| **Arm 1:** `auto_ontology_sql` (Stock) | Uncertified Auto Ontology compilation (`38` tables, `79` auto FKs) | `69/75` (`92.00%`) | `19/20` (`95.0%`) | `29/30` (`96.7%`) | `21/25` (`84.0%`) | `0.0%` |
| **Arm 2:** `auto_ontology_sql` (Certified v2) | **ChartSpec Certified Clinical Pack** (`22` Terms, `207` cols, `11` base SQL attrs) | **`71/75` (`94.67%`)** | **`20/20` (`100.0%`)** | **`29/30` (`96.7%`)** | **`22/25` (`88.0%`)** | **`0.0%`** |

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

Instead of asking clinicians or data engineers to trust a bare chat box, the [Next.js 15 Verification Workspace](web/) renders **Cohort Result & Outcome-Stratified Chart**, **SVG Semantic Join Path & SQL Comparator**, and **Semantic Governance, PHI Policy & SHA-256 Attestation** side-by-side across **7 live-verified clinical presets** and custom live queries:

![ChartSpec 3-Pane Clinical Verification Workspace](docs/assets/chartspec-workspace.png)

- **Pane 1 — Outcome-Stratified Cohort Chart & Scope Guardrails** ([CohortResultPane.tsx](web/src/components/CohortResultPane.tsx)): Excludes identifier columns (`stay_id`, `subject_id`, `hadm_id`) from bar heights, colors cohort bars by clinical outcomes (`died_28d` mortality legend & row badges), renders KPI tiles for single-row aggregates, and surfaces **Ontology Scope Guardrail / Refusal** explanations when out-of-scope queries return zero SQL rows.
- **Pane 2 — Interactive SVG Join Path Diagram & Naive Bug Toggle** ([SqlJoinGraphPane.tsx](web/src/components/SqlJoinGraphPane.tsx)): Draws directed, schema-colored table lineage (`mimiciv_hosp`, `mimiciv_icu`, `fhir_r4`) with `Cross-Schema` and `FHIR Bridge` badges; clicking any table node highlights its incident join edges and matching SQL lines; includes an interactive **`Certified SQL` vs. `Naive Control Bug`** toggle across all 7 verified presets.
- **Pane 3 — Semantic Zones, PHI Governance & Auditable `v2` Attestation** ([ProvenancePane.tsx](web/src/components/ProvenancePane.tsx), [sqlLineage.ts](web/src/lib/sqlLineage.ts)): Syncs live **Semantic Zones** (`ICU Clinical Core`, `FHIR R4 Interoperability`, `Hospital Administrative & Billing`), **PHI Withholding Policy** (`3 PII rules active`), and **`chartspec_readonly`** enforcement from `/api/ontology`, traces dynamic PostgreSQL CTE lineage on live queries, exports signed `chartspec-attestation-v2` JSON receipts, and provides a one-click copyable `uv run chartspec verify-receipt <file> --reexecute` verification command.

---

## Enterprise Semantic Governance, PHI Protection & Receipt Verification

Configured declaratively in [ontology/governance.spec.yaml](ontology/governance.spec.yaml) and applied idempotently via `uv run chartspec governance --ensure-readonly-role`:

1. **Semantic Zones (`/api/zones`):** Scopes the 38-table clinical catalog into `ICU Clinical Core` (`#0ea5e9`), `FHIR R4 Interoperability` (`#8b5cf6`), and `Hospital Administrative & Billing` (`#f97316`), supporting instant zone activation or isolation (`--disable-zone` / `--enable-zone`).
2. **Automated PII Sample & `pgvector` Redaction (`/api/tags` & `/api/rules`):** Attaches Auto Ontology's system-protected `PII` and `PHI-Quasi-Identifier` tags (plus 3 automated column rules for `birth_date`, `death`, and `anchor_year`) to `mimiciv_hosp.patients.dod`, `mimiciv_hosp.admissions.deathtime`, and `fhir_r4.fhir_patient.birth_date` — triggering `withhold_pii_column_values()` to null `sample_values` and scrub sample-value embeddings from `pgvector`.
3. **Least-Privilege `chartspec_readonly` PostgreSQL Role:** Enforces `SELECT`-only access across `mimiciv_hosp`, `mimiciv_icu`, and `fhir_r4` with `ALTER ROLE chartspec_readonly SET default_transaction_read_only = on` ([data/ddl/00_create_clinical_db.sql](data/ddl/00_create_clinical_db.sql)).
4. **Offline & Live Attestation Verification (`chartspec verify-receipt`):** Validates `sql_sha256`, `result_sha256`, `ontology_sha256` (against [ontology/provenance_receipt.json](ontology/provenance_receipt.json)), SQLGlot read-only & unapproved-PHI column projection safety, and optional live read-only PostgreSQL re-execution (`--reexecute`).

---

## HL7 SQL-on-FHIR v2.0 `JSONB` Compiler & Modular Clinical Packs

### Official HL7 SQL-on-FHIR v2.0 PostgreSQL 17 Transpiler
[chartspec/fhir_bridge/sof_v2.py](chartspec/fhir_bridge/sof_v2.py) compiles all 7 official HL7 SQL-on-FHIR v2.0 `ViewDefinition` specs in [data/view_definitions_sof_v2/](data/view_definitions_sof_v2/) (`fhir_patient`, `fhir_encounter`, `fhir_encounter_ed`, `fhir_encounter_icu`, `fhir_condition`, `fhir_observation_vitals_ed` with `forEachOrNull: "component"`, and `fhir_med_admin_icu`) directly into native PostgreSQL 17 `JSONB` views (`VIEW`, `MATERIALIZED VIEW`, or `TEMP VIEW`):

```bash
uv run chartspec compile-fhir --view-kind VIEW --out /tmp/fhir_r4_sof_v2_views.sql
```

Verified live against real `mimic-iv-fhir-demo-2.1.0` NDJSON resources loaded into PostgreSQL 17 `(resource JSONB)` with **0 symmetric set differences (`EXCEPT` both directions `== 0`) across all `33,207` flattened rows**.

### Modular Sepsis-3 & 6-Organ SOFA Pack (`--pack sepsis3_sofa`)
[ontology/packs/sepsis3_sofa.spec.yaml](ontology/packs/sepsis3_sofa.spec.yaml) layers three `stay_id`-grain certified SQL attributes onto `ICU Stay` (`first_24h_sofa_score_breakdown`, `sepsis3_suspected_infection_onset`, `sepsis3_physiological_vs_icd_cohort`) implementing `Singer & Seymour et al. (JAMA 2016)`:
- Uncovers **`83` physiological Sepsis-3 ICU stays** (`mean_sofa_24h`: `9.30`) vs **`26` administrative ICD-coded sepsis stays**: **`24` concordant** (`92.3%` sensitivity against ICD sepsis, `33.3%` 28-day mortality), **`59` under-coded physiological Sepsis-3 stays** missed by ICD billing codes (`mean_sofa_24h`: `8.95`, `15.3%` 28-day mortality), `2` ICD-only stays, and `55` non-sepsis stays.
- Full organ-by-organ SOFA, KDIGO 2012, NEE vasopressor, and MIT-LCP urine output methodology: [docs/CLINICAL_METHODOLOGY.md](docs/CLINICAL_METHODOLOGY.md).

---

## Unified `chartspec` CLI Reference

Installed automatically via `uv sync` ([pyproject.toml](pyproject.toml), [chartspec/cli.py](chartspec/cli.py)); every subcommand supports `--json` for CI and automation pipelines:

| Command | Purpose | Example |
|---|---|---|
| `chartspec doctor` | Health-check local packs, contracts, clinical Postgres (`chartspec_readonly`), Model Gateway (`:4000`), and Auto Ontology (`:3000`) | `uv run chartspec doctor` |
| `chartspec seed` | Download & SHA-256-verify open-access MIMIC-IV v2.2 + FHIR v2.1.0 demos and seed PostgreSQL 17 | `uv run chartspec seed --drop` |
| `chartspec apply` | Provision & certify base + modular `--pack` clinical ontologies over REST (supports `--dry-run` & `--run-probes`) | `uv run chartspec apply --pack sepsis3_sofa --run-probes` |
| `chartspec governance` | Apply Semantic Zones, PII/PHI `pgvector` withholding tags/rules, and `chartspec_readonly` role | `uv run chartspec governance --ensure-readonly-role` |
| `chartspec export` | Export live Native YAML ([clinical-ontology.native.yaml](ontology/exports/clinical-ontology.native.yaml)), Apache Ossie ZIP ([clinical-ontology.ossie.zip](ontology/exports/clinical-ontology.ossie.zip)), and [provenance_receipt.json](ontology/provenance_receipt.json) | `uv run chartspec export` |
| `chartspec drift` | Run SQLGlot 38-table DDL schema-drift guardrail plus declarative AST & live PostgreSQL clinical contracts | `uv run chartspec drift --check-live-db --check-contracts` |
| `chartspec verify-receipt` | Verify SHA-256 attestation receipts, SQLGlot PHI projection firewall, and live read-only SQL re-execution | `uv run chartspec verify-receipt receipt.json --reexecute` |
| `chartspec compile-fhir` | Compile HL7 SQL-on-FHIR v2.0 `ViewDefinition` JSONs into native PostgreSQL 17 `JSONB` SQL views | `uv run chartspec compile-fhir` |

---

## 5-Minute Quickstart (No PhysioNet Credentials Required)

**Prerequisites:** Docker Compose, Python `3.12` or `3.13` with [`uv`](https://docs.astral.sh/uv/), Node.js `22+` (for local UI builds), `OPENAI_API_KEY` (`2048`-d embeddings + rerank), and `ANTHROPIC_API_KEY` (`claude-sonnet-5-5` chat; optional `GEMINI_API_KEY` also supported).

1. **Configure `.env`, clone pinned upstream NVIDIA repos, and install the `chartspec` CLI:**
   ```bash
   cp .env.example .env
   # Edit .env and set your OPENAI_API_KEY and ANTHROPIC_API_KEY
   ./scripts/bootstrap_upstream.sh
   uv sync
   ```
   *(Pinned defaults: `NVIDIA/auto-ontology @ 67251317` and `NVIDIA/auto-ontology-eval @ 871bb924`.)*

2. **Start Postgres, seed open-access MIMIC-IV + FHIR demos, and launch Auto Ontology + Model Gateway v2:**
   ```bash
   docker compose up -d postgres
   uv run chartspec seed --drop
   docker compose up -d --build
   uv run chartspec doctor
   ```

3. **Compile Catalog & Apply Certified Clinical Packs + Semantic Governance:**
   - Open `http://localhost:3000`, sign in with the bootstrap admin credentials from `.env` (`admin@chartspec.local` / `chartspec-admin-123`), navigate to **Settings -> Semantic Compilation**, trigger compilation on `chartspec_clinical`, and wait for compilation across the 38 tables to finish.
   - Apply the base + Sepsis-3 SOFA packs, Semantic Zones & PII withholding governance, export portable artifacts, and verify all AST + live data contracts:
     ```bash
     uv run chartspec apply --pack sepsis3_sofa --run-probes
     uv run chartspec governance --ensure-readonly-role
     uv run chartspec export
     uv run chartspec drift --check-live-db --check-contracts
     ```

4. **Launch the 3-Pane Clinical Verification Workspace (`:3010`) or Read-Only MCP (`:3003`):**
   ```bash
   # Local Next.js UI on http://localhost:3010 (sources root .env automatically)
   make ui-dev

   # Containerized Next.js UI on http://localhost:3010
   make ui-docker

   # Read-only MCP server on http://localhost:3003/mcp (config in mcp.json)
   ./scripts/run_mcp.sh
   ```

5. **Reproduce the Deterministic 3-Arm Benchmark (`NVIDIA/auto-ontology-eval`):**
   ```bash
   # 10-question smoke check or full 75-question 3-arm run:
   ./scripts/run_three_arm_eval.sh --smoke
   ```

---

## Verification, Contracts & CI Quality Gate

Every pull request runs [.github/workflows/ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml) (`ruff`, `chartspec --help`, offline `pytest`, SQLGlot DDL drift + 14 static clinical AST contracts, Next.js production build, and `docker compose` validation):

```bash
uv run ruff check chartspec/ scripts/ services/ tests/
uv run pytest -v
uv run chartspec doctor
uv run chartspec drift --check-live-db --check-contracts
cd web && npm run build
```

---

## Community, Governance & License

- **Documentation:** [System Architecture](docs/ARCHITECTURE.md) • [Clinical Methodology](docs/CLINICAL_METHODOLOGY.md)
- **Open-Source Governance:** [Contributing Guide](CONTRIBUTING.md) • [Security & PHI Policy](SECURITY.md) • [Code of Conduct](CODE_OF_CONDUCT.md)
- **License:** Code, clinical contracts, and ontology specifications are licensed under the [Apache License 2.0](LICENSE).
- **Clinical Demo Datasets:** [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) and [MIMIC-IV Clinical Database Demo on FHIR v2.1.0](https://physionet.org/content/mimic-iv-fhir-demo/2.1.0/) are open-access PhysioNet datasets distributed under the **Open Data Commons Open Database License v1.0 (ODbL-1.0)** (fetched dynamically by `uv run chartspec seed`; raw PhysioNet archives are never redistributed in git).
