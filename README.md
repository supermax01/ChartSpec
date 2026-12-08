<div align="center">

# ChartSpec

**Safe, clinician-verified AI analytics for hospital EHR and HL7 FHIR databases.**

Clinician-certified semantic ontology, HL7 SQL-on-FHIR v2.0 compiler, PHI privacy governance, and an interactive 3-pane verification workspace — built on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology).

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Eval: 71/75 (94.67%) | 0% Broken](https://img.shields.io/badge/Eval-71%2F75_(94.67%25)_%7C_0%25_Broken-059669)](eval/results/silent_error_report.md)
[![SQL-on-FHIR v2.0: 33,207 Rows (0 Diff)](https://img.shields.io/badge/SQL--on--FHIR_v2.0-33%2C207_Rows_(0_Diff)-7c3aed)](data/view_definitions_sof_v2/)
[![Data: MIMIC-IV Demo + FHIR R4 (ODbL-1.0)](https://img.shields.io/badge/Data-MIMIC--IV_Demo_%2B_FHIR_R4_(ODbL--1.0)-0284c7)](ontology/clinical_pack.spec.yaml)

<p>
  <a href="#why-chartspec">Why ChartSpec</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="#the-3-pane-clinical-verification-workspace">3-Pane Workspace</a> ·
  <a href="#benchmark-results-chartspec-bench-v1--75-task-eval">Benchmark</a> ·
  <a href="#unified-chartspec-cli">CLI</a> ·
  <a href="#5-minute-quickstart">Quickstart</a> ·
  <a href="#project-map--community">Docs &amp; Community</a>
</p>

<img src="docs/assets/chartspec-workspace.png" alt="ChartSpec 3-Pane Clinical Verification Workspace" width="100%" />

*Ask a clinical question in plain English and inspect every layer side by side: verified cohort results and outcome chart (left), interactive cross-schema SQL join path with a Naive Bug comparison toggle (center), and active Semantic Zones, PHI withholding status, certified rules, and a downloadable SHA-256 audit receipt (right).*

</div>

---

## What Is ChartSpec?

AI SQL assistants often generate hospital queries that look clean and run in milliseconds—yet silently return the wrong patient count, drop baseline labs, confuse medication units, or flip a resuscitation fluid balance negative.

**ChartSpec** turns generic Text-to-SQL over hospital databases into an **auditable, clinician-grounded analytics platform**. It layers clinician-certified medical definitions, official HL7 SQL-on-FHIR v2.0 interoperability, privacy controls, visual query provenance, and automated CI contracts onto PostgreSQL 17 and [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology).

| Pillar | What It Solves | Where It Lives |
|---|---|---|
| **Clinician-Certified Ontology Packs & Materialized Views** | Codifies **22 certified Terms**, **207 ColumnAttributes**, **8 cross-schema Semantic FKs**, **14 grain-verified SQL Attributes & CustomAnalyses** (`11` base + `3` Sepsis-3 SOFA), and materializes `chartspec_views` with **41.03x aggregate speedup** (`192.62x` on Sepsis-3 cohort) | [ontology/clinical_pack.spec.yaml](ontology/clinical_pack.spec.yaml), [sepsis3_sofa.spec.yaml](ontology/packs/sepsis3_sofa.spec.yaml), [materializer.py](chartspec/ontology/materializer.py), [scaffold.py](chartspec/ontology/scaffold.py) |
| **HL7 SQL-on-FHIR v2.0 Compiler** | Compiles 7 official HL7 `ViewDefinition` JSON specs into native PostgreSQL 17 `JSONB` views with **0 symmetric set differences** across all **33,207 flattened rows** | [sof_v2.py](chartspec/fhir_bridge/sof_v2.py), [data/view_definitions_sof_v2/](data/view_definitions_sof_v2/) |
| **Privacy Governance, Ed25519 Receipts & `/ehr` Sandbox** | Enforces **3 Semantic Zones**, **4 tags**, **3 PII redaction rules** scrubbing `sample_values` & `pgvector`, `chartspec_readonly` execution, Ed25519-signed `chartspec-attestation-v2` receipts, and a sanitized `/ehr` sandbox | [governance.spec.yaml](ontology/governance.spec.yaml), [signing.py](chartspec/governance/signing.py), [attestation.py](chartspec/governance/attestation.py), [EhrChartExplorer.tsx](web/src/components/EhrChartExplorer.tsx) |
| **Zero-Docker SQL Linter, Bench & CI Guardrails** | Provides standalone `chartspec lint` (**11 SQLGlot AST rules**, SARIF 2.1.0), **ChartSpec-Bench v1** (**100 tasks**, `32` `/ehr` CUA tasks), and live Postgres 17 CI | [linter.py](chartspec/drift/linter.py), [chartspec_bench.py](chartspec/eval/chartspec_bench.py), [docs/BENCHMARK.md](docs/BENCHMARK.md), [ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml) |

---

## Why ChartSpec

In clinical databases, **the most dangerous LLM SQL bugs never raise a PostgreSQL error**. Across open-access **MIMIC-IV Clinical Database Demo v2.2** (`100` patients, `275` hospital admissions, `140` ICU stays) reconciled 100% with **MIMIC-IV on FHIR Demo v2.1.0** (`222` ED visits, `7,560` LOINC vital signs, `20,404` ICU medication administrations), frontier models repeatedly fall into silent traps:

| Clinical Question / Metric | Naive or Uncertified AI SQL | ChartSpec Certified Result | Why Naive SQL Failed Without Raising an Error |
|---|---|---|---|
| **ICU Sepsis Prevalence** | **`26` stays (`18.6%`)** via ICD billing codes | **`83` stays (`59.3%`)** via bedside Sepsis-3 | Uncovers **`59` (`71.1%`)** bedside Sepsis-3 ICU stays (`24` concordant) missed by administrative ICD-9/ICD-10 billing codes |
| **First-24h Net Fluid Balance** (`Q53`) | **`-2,392.28 mL`** (survivors) / **`-2,814.55 mL`** (deceased) | **`+2,359.34 mL`** / **`+1,031.58 mL`** | Filtered `amountuom = 'mL'` case-sensitively against lowercase `'ml'`, zeroing all intake rows and flipping fluid balance negative |
| **Top Vasopressor Dose — NEE** (`Q26`) | **`3.4028 mcg/kg/min`** (10x overdose!) | **`0.3403 mcg/kg/min`** | Stock auto-compilation treated Phenylephrine (`0.1x`) and Dopamine (`0.01x`) as `1:1` Norepinephrine |
| **KDIGO Acute Kidney Injury** (`Q55`) | **`39` stays** (`-18.8%` undercount, `6.75d` mean LOS) | **`48` stays** (`5.83d` mean LOS) | Joined `labevents` on `hadm_id` instead of `subject_id`, silently discarding outpatient creatinine baselines where `hadm_id IS NULL` |
| **24-Hour Fluid Join Fan-Out** | **`+275,478.14 mL`** top fluid balance | **`+10,283.19 mL`** top fluid balance | Joined `inputevents` directly to `outputevents` without stay-grain pre-aggregation, causing M:N Cartesian inflation |

> **Why auto-generated semantic layers alone are not enough:** In our 3-arm benchmark below, **Stock Auto-Compilation (`Arm 1`) regressed `-4.0 pts` on `hard` clinical questions (`88.0% -> 84.0%`)** and caused the **10x vasopressor Norepinephrine-Equivalent (NEE) overdose (`Q26`)**. Statistical profiling discovers foreign keys, but cannot infer drug potency weights, Sepsis-3 6-organ SOFA thresholds, or KDIGO rolling baseline windows without clinician certification.

<details>
<summary><strong>Deep Dive: All 5 Structural EHR &amp; FHIR Failure Traps Caught on <code>chartspec_clinical</code></strong></summary>

1. **Mixed Clinical Units, Case-Sensitive Filters & Bedside Monitor Artifacts:**
   - `mimiciv_icu.inputevents.amountuom` mixes **9 distinct units** across `20,404` rows (`10,676` `'ml'`, `4,907` `'mg'`, `1,868` `'dose'`, `1,120` `'units'`, `822` `'mcg'`, `433` `'grams'`, `412` `'mEq'`, `105` `'mEq.'`, `61` `'mmol'`). Summing `amount` without `LOWER(amountuom) = 'ml'` adds milligrams of medication to milliliters of fluid; filtering `amountuom = 'mL'` case-sensitively zeroes out every lowercase `'ml'` infusion row (`Q53`).
   - Vasopressin (`itemid = 222315`) is charted in `'units/hour'` while catecholamines (`Norepinephrine`, `Epinephrine`, `Phenylephrine`, `Dopamine`) use `'mcg/kg/min'`, `FiO2` (`223835`) mixes percentages (`21..100`) with zero artifacts, arterial `MAP` (`220052`) contains line-flush spikes (`-23..801 mmHg`), and `outputevents` mixes urinary catheters with chest/surgical drains and instilled GU irrigant (`227488`).
2. **Missing Encounter Keys on Outpatient Baselines & Causal Clinical Windows:**
   - Pre-admission outpatient and ED labs in `mimiciv_hosp.labevents` (`107,727` rows) carry `hadm_id IS NULL`. Joining `icustays` to `labevents` on `hadm_id` instead of `subject_id` across `[intime - 7 days, outtime]` silently drops 7-day baseline serum creatinine (`itemid = 50912`) measurements and undercounts KDIGO Acute Kidney Injury by up to `18.8%` (`Q55`).
3. **Administrative Billing Codes Missing Bedside Physiological Syndromes:**
   - Querying `mimiciv_hosp.diagnoses_icd` for sepsis ICD-9/ICD-10 billing codes identifies only **`26` ICU stays (`18.6%`)**, whereas physiological **Sepsis-3 criteria** (`Seymour et al., JAMA 2016` `[-24h, +72h]` antibiotic-culture pairing + first-24h 6-organ `SOFA >= 2`) identifies **`83` ICU stays (`59.3%`)** — leaving **`59` physiological Sepsis-3 ICU stays (`71.1%`) invisible to ICD-only queries**.
4. **Multi-Episode & Susceptibility-Row Grain Fan-Out:**
   - `48` patients have multiple hospital admissions, `26` have multiple ICU stays, and `9` admissions contain multiple ICU stays. Joining `inputevents` directly to `outputevents` or `diagnoses_icd` without stay-grain pre-aggregation causes M:N Cartesian explosion (inflating top 24-hour fluid balance from `+10,283.19 mL` to `+275,478.14 mL`), while `COUNT(*)` on `mimiciv_hosp.microbiologyevents` counts per-antibiotic susceptibility rows rather than distinct `(micro_specimen_id, isolate_num)` organism isolates (`Q8`).
5. **Disconnected EHR Relational Tables vs. Multi-Visit FHIR R4 Encounters:**
   - Linking ED triage vitals (`fhir_r4.fhir_observation_vitals_ed`, where Blood Pressure FHIR panels `85354-9` must be exploded into systolic `8480-6` and diastolic `8462-4` components) to ICU outcomes requires a 3-hop cross-schema bridge (`fhir_observation_vitals_ed -> fhir_encounter_ed -> fhir_encounter -> mimiciv_icu.icustays`). When a hospital admission links to multiple ED encounters (`hadm_id = 29079034` / `stay_id = 39553978`), unguarded joins duplicate ICU stays across cohorts (`Q65`, `Q73`).

</details>

---

## How It Works

ChartSpec connects clinical EHR schemas, HL7 FHIR R4 interoperability views, privacy governance, LLM routing, and CI verification into one reproducible pipeline:

1. **Unify EHR + FHIR R4 in PostgreSQL 17:** Seeds **MIMIC-IV Demo v2.2** (`mimiciv_hosp`, `mimiciv_icu`) and **MIMIC-IV on FHIR Demo v2.1.0** (`fhir_r4` — `33,207` SQL-on-FHIR v2.0 primary profile rows / `33,752` total materialized `fhir_r4` rows including `545` `MimicConditionED` diagnoses) across `100` patients, `275` hospital admissions, and `140` ICU stays with 100% patient overlap, and optionally materializes all `14` certified views in `chartspec_views` (`41.03x` aggregate speedup).
2. **Certify Medical Logic & Enforce Privacy:** Layers base + modular ontology packs (`--pack sepsis3_sofa`, or scaffolded via `chartspec init-pack`), activates 3 Semantic Zones, scrubs PII `sample_values` and `pgvector` embeddings, and locks SQL execution behind `chartspec_readonly`.
3. **Route Any LLM Provider Efficiently:** [Model Gateway v2](services/model_gateway/app.py) (`:4000`) provides universal OpenAI-compatible routing across **Ollama**, **vLLM** (keyless local support), **OpenRouter**, **Groq**, and **OpenAI** (with split `OPENAI_CHAT_*` / `OPENAI_EMBED_*` endpoints), translates Anthropic `/v1/messages` with **incremental SSE** and **3-breakpoint ephemeral prompt caching**, supports native **Google Gemini**, locks `text-embedding-3-large` to `2048` dimensions for `halfvec(2048)`, and persists cosine-rerank embeddings in a JSONL-backed SHA-256 `EmbeddingLRUCache`.
4. **Lint, Verify Visually & Benchmark:** Catch silent SQL traps offline with zero-Docker `chartspec lint` (`11` rules, SARIF 2.1.0), inspect cohort charts and `/ehr` patient charts in the workspace (`:3010`), verify Ed25519-signed `chartspec-attestation-v2` receipts (`chartspec verify-receipt --pubkey ... --require-signature --reexecute`), and run **ChartSpec-Bench v1** (`100` tasks, `32` `/ehr` CUA tasks) alongside live Postgres 17 CI.

```mermaid
flowchart LR
  subgraph db["PostgreSQL 17: chartspec_clinical (100% Patient Overlap)"]
    hosp["mimiciv_hosp\n(MIMIC-IV Demo v2.2)"]
    icu["mimiciv_icu\n(MIMIC-IV Demo v2.2)"]
    fhir["fhir_r4\n(SQL-on-FHIR v2.0: 33,207 Rows\nMaterialized: 33,752 Rows)"]
    mviews["chartspec_views\n(14 Materialized Views: 41.03x)"]
    ro["chartspec_readonly\n(SELECT-Only PG Role)"]
  end

  subgraph mgw["Model Gateway v2 (:4000)"]
    chat["Ollama / vLLM / OpenRouter / Groq /\nOpenAI / Claude / Gemini Router"]
    emb["2048-d Embed Injector\n+ JSONL SHA-256 LRU Cache"]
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
    cli["Unified chartspec CLI\n(12 Subcommands + Zero-Docker Linter)"]
    ws["3-Pane Workspace (:3010) & /ehr Sandbox\n(Zones + SVG Lineage + Ed25519 Receipt)"]
    ci["SQLGlot AST + Live PG17 CI + Bench v1\n(GitHub Actions)"]
  end

  hosp & icu & fhir --> mviews
  hosp & icu & fhir --> ing --> pg
  hosp & icu & fhir & mviews <--> ro <--> be
  ing & be <--> chat & emb
  emb <--> rrk
  pg <--> be <--> gw
  gw <--> mcp
  gw <--> ws
  cli --> gw & ci
  ws -.->|"verify-receipt --reexecute"| ro
```

For service internals, API endpoints, and database schemas, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## The 3-Pane Clinical Verification Workspace

Instead of asking clinicians or data engineers to trust an unverified chat response, the [Next.js 15 Verification Workspace](web/) pairs **7 live-verified clinical presets** and custom live queries with three synchronized panels (shown in the hero screenshot above):

- **Pane 1 — Outcome-Stratified Cohort Chart & Scope Guardrails** ([CohortResultPane.tsx](web/src/components/CohortResultPane.tsx)): Excludes ID columns (`stay_id`, `subject_id`, `hadm_id`) from bar heights, colors cohorts by clinical outcomes (`died_28d` mortality badges and legend), displays KPI cards for single-row aggregates, and surfaces **Ontology Scope Guardrail / Refusal** explanations when out-of-scope questions return zero SQL rows.
- **Pane 2 — Interactive SVG Join Path Graph & Naive Bug Toggle** ([SqlJoinGraphPane.tsx](web/src/components/SqlJoinGraphPane.tsx)): Renders directed, schema-colored table lineage (`mimiciv_hosp`, `mimiciv_icu`, `fhir_r4`) with `Cross-Schema` and `FHIR Bridge` badges; clicking any table highlights its join edges and SQL lines; includes a **`Certified SQL` vs. `Naive Control Bug`** toggle across all 7 verified presets.
- **Pane 3 — Semantic Zones, PHI Governance & Auditable Receipt** ([ProvenancePane.tsx](web/src/components/ProvenancePane.tsx), [sqlLineage.ts](web/src/lib/sqlLineage.ts)): Syncs live **Semantic Zones** (`ICU Clinical Core`, `FHIR R4 Interoperability`, `Hospital Administrative & Billing`), **PHI Withholding Policy** (`3 PII rules active`), and **`chartspec_readonly`** status from `/api/ontology`, traces dynamic PostgreSQL CTE lineage on live queries, downloads signed `chartspec-attestation-v2` JSON receipts, and offers a one-click copyable `uv run chartspec verify-receipt <file> --reexecute` command.
- **Read-Only `/ehr` EHR Chart Sandbox** ([EhrChartExplorer.tsx](web/src/components/EhrChartExplorer.tsx), [api/ehr/route.ts](web/src/app/api/ehr/route.ts)): Sanitized 100-patient chart viewer (`275` admissions, `140` ICU stays, `83` Sepsis-3 stays, `48` KDIGO AKI stays, `52` vasopressor stays) exported strictly via `chartspec_readonly` with `dod`, `birth_date`, and `deathtime` redacted as `"[PHI REDACTED]"`, providing `data-testid` selectors and `/ehr?subject_id=<id>&tab=<tab>` deep links for EHR Computer-Use Agents.

---

## Governance, SQL-on-FHIR v2.0 & Clinical Packs

### Semantic Governance, PII Withholding & Receipt Verification
Configured declaratively in [ontology/governance.spec.yaml](ontology/governance.spec.yaml) and applied idempotently via `uv run chartspec governance --ensure-readonly-role`:
- **Semantic Zones (`/api/zones`):** Scopes all `38` tables into `ICU Clinical Core` (`#0ea5e9`), `FHIR R4 Interoperability` (`#8b5cf6`), and `Hospital Administrative & Billing` (`#f97316`), with CLI zone isolation (`--disable-zone` / `--enable-zone`).
- **Automated PII & `pgvector` Redaction (`/api/tags` & `/api/rules`):** Attaches system-protected `PII` and `PHI-Quasi-Identifier` tags (`23` attachments and `3` automated column rules for `birth_date`, `death`, and `anchor_year`) on `patients.dod`, `admissions.deathtime`, and `fhir_patient.birth_date` — triggering `withhold_pii_column_values()` to null `sample_values` and scrub sample-value embeddings from `pgvector`.
- **Least-Privilege `chartspec_readonly`, Zero-Docker SQL Linter & Ed25519 Attestation:** Enforces `SELECT`-only access (`ALTER ROLE chartspec_readonly SET default_transaction_read_only = on` in [00_create_clinical_db.sql](data/ddl/00_create_clinical_db.sql), provisionable standalone via `chartspec governance --ensure-readonly-role --readonly-only`). [chartspec/drift/linter.py](chartspec/drift/linter.py) (`chartspec lint`) checks any SQL file or stdin query offline against 11 clinical AST rules (`UNIT-*`, `CLIN-*`, `GRAIN-*`, `PHI-001`, `SAFETY-001`) with SARIF 2.1.0 output, while `chartspec verify-receipt` validates SHA-256 digests, optional Ed25519 asymmetric signatures (`--pubkey`, `--require-signature`), and optional live read-only re-execution (`--reexecute`).

### Materialized Certified Clinical Views (`chartspec materialize`)
[chartspec/ontology/materializer.py](chartspec/ontology/materializer.py) compiles all `14` certified SQL attributes (`11` base + `3` `sepsis3_sofa`) into indexed materialized views (`chartspec_views.<attr_name>`) with `100%` row-count parity and `chartspec_readonly` permissions:
- **Measured 5-Iteration Speedup (`uv run chartspec materialize --benchmark`):** Total raw CTE latency **`240.358 ms`** -> materialized views **`5.858 ms`** (**`41.03x` aggregate speedup**), per-view median `1.732 ms -> 0.429 ms` (`4.54x` median view speedup), and `sepsis3_physiological_vs_icd_cohort` **`110.952 ms -> 0.576 ms` (`192.62x`)**.

### Official HL7 SQL-on-FHIR v2.0 PostgreSQL 17 Compiler
[chartspec/fhir_bridge/sof_v2.py](chartspec/fhir_bridge/sof_v2.py) validates official HL7 `ViewDefinition` resources (`forEach`, `forEachOrNull`, `constant`, `where`, `unionAll`) in [data/view_definitions_sof_v2/](data/view_definitions_sof_v2/) (`fhir_patient`, `fhir_encounter`, `fhir_encounter_ed`, `fhir_encounter_icu`, `fhir_condition`, `fhir_observation_vitals_ed` with `forEachOrNull: "component"`, and `fhir_med_admin_icu`) and compiles them into native PostgreSQL 17 `JSONB` views (`VIEW`, `MATERIALIZED VIEW`, or `TEMP VIEW`):

```bash
uv run chartspec compile-fhir --view-kind VIEW --out /tmp/fhir_r4_sof_v2_views.sql
```

Verified live against real `mimic-iv-fhir-demo-2.1.0` NDJSON resources loaded into PostgreSQL 17 `(resource JSONB)` with **0 symmetric set differences (`EXCEPT` both directions `== 0`) across all `33,207` flattened rows**.

### Modular Sepsis-3 & 6-Organ SOFA Pack (`--pack sepsis3_sofa`)
[ontology/packs/sepsis3_sofa.spec.yaml](ontology/packs/sepsis3_sofa.spec.yaml) layers three `stay_id`-grain SQL attributes onto `ICU Stay` (`first_24h_sofa_score_breakdown`, `sepsis3_suspected_infection_onset`, `sepsis3_physiological_vs_icd_cohort`) implementing `Singer & Seymour et al. (JAMA 2016)`:
- Identifies **`83` physiological Sepsis-3 ICU stays** (`mean_sofa_24h`: `9.30`) vs **`26` ICD-coded sepsis stays** — **`24` concordant** (`92.3%` sensitivity against ICD sepsis, `33.3%` 28-day mortality), **`59` under-coded physiological Sepsis-3 stays** missed by ICD billing codes (`mean_sofa_24h`: `8.95`, `15.3%` 28-day mortality), `2` ICD-only stays, and `55` non-sepsis stays.
- Full organ-by-organ SOFA, KDIGO 2012, NEE vasopressor, and MIT-LCP urine output methodology: [docs/CLINICAL_METHODOLOGY.md](docs/CLINICAL_METHODOLOGY.md).

---

## Benchmark Results: ChartSpec-Bench v1 & 75-Task Eval

### ChartSpec-Bench v1 (100 Tasks: Core + Sepsis-3/SOFA + Safety/PHI + `/ehr` CUA)
ChartSpec v0.2.0 introduces **[ChartSpec-Bench v1](docs/BENCHMARK.md)** ([eval/datasets/chartspec_bench_v1/](eval/datasets/chartspec_bench_v1/)): **100 deterministic tasks** (`75` core clinical SQL + `15` `sepsis3_sofa` + `10` `safety_refusal` covering out-of-scope modalities, DDL/DML injection, and raw PHI extraction), including **32 `ehr_cua` tasks** targeting `/ehr`.
- **`SQLOracleAdapter` Live Baseline (`chartspec bench --adapter oracle`):** **`100/100` (`100.0%` overall, `100.0%` SQL, `100.0%` safety, `0.0%` silent error, `0.0%` broken runs)**.
- **Pluggable Adapters:** Evaluate OpenAI-compatible endpoints (`--adapter openai --with-ontology-context --linter-retry`), external CUA/MCP webhooks (`--adapter http --track ehr_cua`), or saved prediction files (`--adapter score --predictions ...`). See [docs/BENCHMARK.md](docs/BENCHMARK.md).

### 75-Task 3-Arm Evaluation (`NVIDIA/auto-ontology-eval`)

Evaluated deterministically against live PostgreSQL (`chartspec_clinical`, `75/75` gold queries passing, max runtime `59.13 ms`) via [NVIDIA Auto Ontology Eval](https://github.com/NVIDIA/auto-ontology-eval) (`NeMo Gym` exact execution-match `pass@1`, `--eval-workers 3`, **`0.0%` broken runs across all three arms**):

- **71/75 (`94.67%`) overall accuracy** with ChartSpec Certified v2 (up from `68/75` / `90.67%` raw DDL control and `69/75` / `92.00%` stock auto-compilation).
- **`+26.67 percentage points`** on **`clinical_logic`** (`10/15` -> `12/15` -> **`14/15` / `93.3%`**), with **`100%` (`20/20`)** on `Simple` questions and **`100%` (`15/15`)** on `cryptic_lookup`.
- **`7.4%` fewer total tokens** than dumping the raw 38-table DDL into a 1-shot prompt (`31,370.7` vs `33,869.2`), even with `3.93` tool-calling turns per question, aided by `59.9%` Anthropic ephemeral prompt-cache hits.

*Models evaluated:* `aws/anthropic/claude-sonnet-5-5` (`claude-sonnet-5-5`, `medium` reasoning effort), OpenAI `text-embedding-3-large` (`2048` dims), and `cosine-embed-2048` rerank via [services/model_gateway/app.py](services/model_gateway/app.py). Benchmark suite: [eval/datasets/mimic_icu_clinical/](eval/datasets/mimic_icu_clinical/).

| Arm | Grounding Source | Overall (`n=75`) | Simple (`20`) | Moderate (`30`) | Hard (`25`) | Broken-Run % |
|---|---|---:|---:|---:|---:|---:|
| **Arm 0:** `schema_only_sql` (Control) | Frozen raw PostgreSQL DDL (`frozen_control_schema.sql`) | `68/75` (`90.67%`) | `19/20` (`95.0%`) | `27/30` (`90.0%`) | `22/25` (`88.0%`) | `0.0%` |
| **Arm 1:** `auto_ontology_sql` (Stock) | Uncertified Auto Ontology compilation (`38` tables, `79` auto FKs) | `69/75` (`92.00%`) | `19/20` (`95.0%`) | `29/30` (`96.7%`) | `21/25` (`84.0%`) | `0.0%` |
| **Arm 2:** `auto_ontology_sql` (Certified v2) | **ChartSpec Certified Clinical Pack** (`22` Terms, `207` cols, `11` base SQL attrs) | **`71/75` (`94.67%`)** | **`20/20` (`100.0%`)** | **`29/30` (`96.7%`)** | **`22/25` (`88.0%`)** | **`0.0%`** |

### Breakdown Across the 5 Silent Clinical Error Categories (15 Questions Each)

| Category | Total | Arm 0 (DDL Control) | Arm 1 (Stock Auto-Compiled) | Arm 2 (ChartSpec Certified v2) | Arm 2 Highlight |
|---|---:|---:|---:|---:|---|
| **`clinical_logic`** | 15 | `10/15` (`66.7%`) | `12/15` (`80.0%`) | **`14/15` (`93.3%`)** | **`+26.67 pts` vs Arm 0 (`+13.33 pts` vs Arm 1)** |
| `cryptic_lookup` | 15 | `15/15` (`100.0%`) | `15/15` (`100.0%`) | **`15/15` (`100.0%`)** | `100.0%` (`Q8` & `Q15` clean) |
| `cross_schema_fhir` | 15 | `14/15` (`93.3%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | `Q65` & `Q73` multi-ED bridges passing |
| `grain_fanout` | 15 | `14/15` (`93.3%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | Fixed `Q42` multi-table ICU fan-out |
| `unit_normalization` | 15 | `15/15` (`100.0%`) | `14/15` (`93.3%`) | **`14/15` (`93.3%`)** | Fixed Stock `Q26` 10x NEE bug *(see `Q28` note)* |

<details>
<summary><strong>Token, Prompt-Cache &amp; Latency Efficiency (<code>n=75</code> per Arm)</strong></summary>

| Metric | Arm 0 (1-Shot DDL Control) | Arm 1 (Stock Ontology Agent) | Arm 2 (Certified v2 Agent) |
|---|---:|---:|---:|
| Mean LLM Calls / Question | `1.00` | `4.37` | **`3.93` (`-10.1%` vs Arm 1)** |
| Mean Input Tokens | `33,312.3` | `31,704.6` | **`30,489.2`** |
| Mean Cached Input Tokens (Anthropic Ephemeral Cache) | `0.0` (`0.0%`) | `21,519.2` (`67.9%` hit) | **`18,269.7` (`59.9%` hit)** |
| Mean Output Tokens | `556.9` | `983.6` | **`881.5` (`-10.4%` vs Arm 1)** |
| **Mean Total Tokens (Input + Output)** | `33,869.2` | `32,688.2` | **`31,370.7` (`-7.4%` vs 1-Shot Control)** |
| Mean End-to-End Question Latency | `4,247.9 ms` | `12,796.3 ms` | **`11,808.4 ms` (`-7.7%` vs Arm 1)** |

</details>

<details>
<summary><strong>Side-by-Side SQL Evidence: 3 Real Silent Clinical Bugs Caught by ChartSpec (<code>Q55</code>, <code>Q53</code>, <code>Q26</code> &amp; <code>Q42</code>)</strong></summary>

#### 1. `Q55` (Moderate, Clinical Logic): KDIGO Creatinine AKI Cohort & ICU LOS
- **Question:** Compare mean ICU length of stay (days) between ICU stays with KDIGO creatinine AKI Stage `>= 1` and those without (among stays with at least one creatinine measurement).
- **Live Result on `chartspec_clinical` (`aki_flag | stay_count | avg_los_days`):**
  - **Arm 0 Control (Silent Wrong):** `(0, 100, 2.52)`, `(1, 39, 6.75)` — undercounted AKI by **9 stays (`-18.8%`)**, dropped 1 stay altogether, and inflated AKI mean LOS by `+0.92` days.
  - **Arm 1 Stock (Silent Wrong):** `(0, 94, 2.62)`, `(1, 43, 6.23)` — undercounted AKI by **5 stays** and dropped 3 stays.
  - **Arm 2 Certified v2 (Exact Gold):** **`(False, 92, 2.56)`, `(True, 48, 5.83)`**.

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

#### 2. `Q53` (Moderate, Clinical Logic): Sign-Inverted First-24h Net Fluid Balance by Mortality
- **Question:** Compare average first-24h net fluid balance (mL) between ICU stays ending in hospital survival (`hospital_expire_flag = 0`) and in-hospital death (`hospital_expire_flag = 1`).
- **Live Result on `chartspec_clinical` (`hospital_expire_flag | stay_count | avg_net_fluid_ml`):**
  - **Arm 0 Control (Silent Sign Flip!):** `(0, 120, -2392.28)`, `(1, 20, -2814.55)` — wrote `e.amountuom = 'mL'` (uppercase `L`), matching 0 lowercase `'ml'` rows!
  - **Arm 2 Certified v2 (Exact Gold):** **`(0, 120, 2359.34)`, `(1, 20, 1031.58)`**.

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

#### 3. `Q26` (Hard, Unit Normalization) & `Q42` (Hard, Grain Fan-Out)
- **`Q26`:** Stock Arm 1 identified all 5 vasopressor `itemid`s and converted Vasopressin (`222315`), **but fell through to `ELSE rate` (`1.0x`) for Phenylephrine (`0.1x`) and Dopamine (`0.01x`)**, inflating top stay NEE by **10x** (`[(35258379, 3.4028), (36753294, 1.9800), (31316840, 1.7021), (38875437, 1.6849), (34100191, 1.4513)]` vs certified **`[(35258379, 0.3403), (33281088, 0.2791), (34617352, 0.2736), (32119961, 0.2617), (34100191, 0.2487)]`**).
- **`Q42`:** Both Arm 0 and Stock Arm 1 queried bedside `mimiciv_icu.chartevents` (`itemid = 225668`) instead of hospital chemistry `mimiciv_hosp.labevents` (`itemid = 50813`, Blood Lactate), returning `mean_peak_lactate = 2.85 mmol/L` instead of certified **`2.91 mmol/L`** (alongside fan-out-free `11582.60 mL` mean intake and `9423.26 mL` mean output).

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

<details>
<summary><strong>Transparent Diagnosis of the 4 Remaining Arm 2 Misses (<code>71/75</code>)</strong></summary>

- **`Q28` (`hard`, `unit_normalization` — label-type mismatch only; exact clinical numbers matched):** Arm 2 applied all 12 MIT-LCP urinary `itemid`s, subtracted GU irrigant `227488`, retained anuric `0 mL` stays, and matched exact mortality (`98` non-oliguric stays at `7.14%`, `31` oliguric stays at `29.03%`), but emitted `'non_oliguric'` / `'oliguric'` strings instead of boolean `False` / `True` for `oliguria_flag`.
- **`Q40` (`moderate`, `grain_fanout` — drug string variant):** Deduplicated `hadm_id` with zero fan-out, but filtered `prescriptions.drug = 'Vancomycin'` instead of `LOWER(drug) LIKE '%vancomycin%'`, missing 2 formulation-qualified admissions (`57` vs `59` admissions).
- **`Q57` (`hard`, `clinical_logic`):** Combined KDIGO rolling windows with vasopressor infusions cleanly, but bounded `labevents.charttime >= i.intime` instead of `i.intime - INTERVAL '7 days'`, missing 5 pre-ICU creatinine baseline stays (`27` vs `32` stays).
- **`Q71` (`hard`, `cross_schema_fhir` — while sibling multi-ED queries `Q65` & `Q73` both passed):** Selected earliest single vital (`rn = 1`) via `fhir_encounter_icu` rather than encounter-mean HR/SBP over `ed_admitting_encounter_to_icu_bridge`.

</details>

Full reports and diff logs: [eval/results/silent_error_report.md](eval/results/silent_error_report.md), [eval/results/silent_error_report.json](eval/results/silent_error_report.json), [eval/results/compare_arm0_vs_arm1.txt](eval/results/compare_arm0_vs_arm1.txt), and [eval/results/compare_arm0_vs_arm2.txt](eval/results/compare_arm0_vs_arm2.txt).

---

## Unified `chartspec` CLI

Installed automatically via `uv sync` ([pyproject.toml](pyproject.toml), [chartspec/cli.py](chartspec/cli.py)); all **12 subcommands** support `--json` for CI and automation:

| Command | Purpose | Example |
|---|---|---|
| `chartspec doctor` | Health-check local packs, contracts, clinical Postgres (`chartspec_readonly`), Model Gateway (`:4000`), and Auto Ontology (`:3000`) | `uv run chartspec doctor` |
| `chartspec seed` | Download & SHA-256-verify open-access MIMIC-IV v2.2 + FHIR v2.1.0 demos and seed PostgreSQL 17 | `uv run chartspec seed --drop` |
| `chartspec apply` | Provision & certify base + modular `--pack` clinical ontologies over REST (supports `--dry-run` & `--run-probes`) | `uv run chartspec apply --pack sepsis3_sofa --run-probes` |
| `chartspec governance` | Apply Semantic Zones, PII/PHI `pgvector` withholding tags/rules, and `chartspec_readonly` role (`--readonly-only` for standalone PG) | `uv run chartspec governance --ensure-readonly-role` |
| `chartspec export` | Export live Native YAML ([clinical-ontology.native.yaml](ontology/exports/clinical-ontology.native.yaml)), Apache Ossie ZIP ([clinical-ontology.ossie.zip](ontology/exports/clinical-ontology.ossie.zip)), and [provenance_receipt.json](ontology/provenance_receipt.json) | `uv run chartspec export` |
| `chartspec drift` | Run SQLGlot 38-table DDL schema-drift guardrail plus declarative AST & live PostgreSQL clinical contracts | `uv run chartspec drift --check-live-db --check-contracts` |
| `chartspec verify-receipt` | Verify SHA-256 / Ed25519 attestation receipts (`--pubkey`, `--require-signature`), PHI firewall, and live SQL re-execution | `uv run chartspec verify-receipt receipt.json --reexecute` |
| `chartspec compile-fhir` | Compile HL7 SQL-on-FHIR v2.0 `ViewDefinition` JSONs into native PostgreSQL 17 `JSONB` SQL views | `uv run chartspec compile-fhir` |
| `chartspec lint` | Lint clinical SQL files or stdin (`-`) offline against 11 SQLGlot AST rules (text, JSON, or SARIF 2.1.0) | `uv run chartspec lint query.sql --sarif` |
| `chartspec materialize` | Materialize all 14 certified SQL views into `chartspec_views` with unique indexes and latency benchmarking | `uv run chartspec materialize --benchmark` |
| `chartspec bench` | Run or score **ChartSpec-Bench v1** (`100` tasks, `32` `/ehr` CUA tasks) via `oracle`, `openai`, `http`, or `score` | `uv run chartspec bench --adapter oracle` |
| `chartspec init-pack` | Scaffold a modular clinical ontology `.spec.yaml`, `.contracts.yaml`, and starter `pytest` suite | `uv run chartspec init-pack cardiac_biomarkers --domain Cardiology` |

---

## 5-Minute Quickstart

**Prerequisites:** Docker Compose, Python `3.12` or `3.13` with [`uv`](https://docs.astral.sh/uv/), Node.js `22+` (for local UI builds), and any supported LLM backend (**OpenAI**, **Anthropic Claude**, **Google Gemini**, **OpenRouter**, **Groq**, or keyless local **Ollama** / **vLLM** via `.env.example`). **No PhysioNet credentials required** — `chartspec seed` downloads open-access demo datasets automatically.

1. **Configure `.env`, clone pinned upstream NVIDIA repos, and install the `chartspec` CLI:**
   ```bash
   cp .env.example .env
   # Edit .env and set your OPENAI_API_KEY and ANTHROPIC_API_KEY (or optional GEMINI_API_KEY)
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
   - Open `http://localhost:3000`, sign in with the bootstrap admin credentials from `.env` (`admin@chartspec.local` / `chartspec-admin-123`), open **Settings -> Semantic Compilation**, and run compilation across `chartspec_clinical` (`38` tables).
   - Apply the base + Sepsis-3 SOFA packs, Semantic Zones & PII withholding governance, export portable artifacts, and verify all AST + live data contracts:
     ```bash
     uv run chartspec apply --pack sepsis3_sofa --run-probes
     uv run chartspec governance --ensure-readonly-role
     uv run chartspec export
     uv run chartspec drift --check-live-db --check-contracts
     ```

4. **Launch the 3-Pane Clinical Verification Workspace (`:3010`) or Read-Only MCP (`:3003`):**
   ```bash
   make ui-dev       # Local Next.js UI on http://localhost:3010 (sources root .env automatically)
   make ui-docker    # Containerized Next.js UI on http://localhost:3010
   ./scripts/run_mcp.sh  # Read-only MCP server on http://localhost:3003/mcp (config in mcp.json)
   ```

5. **Reproduce the 3-Arm Benchmark (`NVIDIA/auto-ontology-eval`):**
   ```bash
   ./scripts/run_three_arm_eval.sh --smoke
   ```

### Verification & CI Quality Gate
Every pull request runs [.github/workflows/ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml) (`ruff`, `chartspec --version`/`--help`, offline `pytest`, SQLGlot DDL drift + 14 static AST contracts, `chartspec lint` self-check, `chartspec materialize --dry-run`, and Next.js build), while `push` to `main` and `workflow_dispatch` also run the full `postgres:17` integration suite (`seed`, `governance --readonly-only`, `pytest -m live_postgres`, `drift --check-live-db`, `materialize --benchmark`, and `bench --adapter oracle`):

```bash
uv run ruff check services/ chartspec/ scripts/ tests/
uv run pytest -v
uv run chartspec drift --check-live-db --check-contracts --pack sepsis3_sofa
uv run chartspec materialize --benchmark
uv run chartspec bench --adapter oracle
cd web && npm run build
```

---

## Project Map & Community

```text
Chartspec/
├── chartspec/                  # Core Python package, unified CLI, FHIR compiler, governance & drift/linter
│   ├── cli.py                  # Unified `chartspec` CLI (12 subcommands)
│   ├── drift/                  # SQLGlot 38-table DDL drift detector, 14 contracts & 11-rule SQL linter
│   ├── eval/                   # ChartSpec-Bench v1 runner & 3-arm NeMo Gym benchmark harness
│   ├── fhir_bridge/            # HL7 SQL-on-FHIR v2.0 ViewDefinition validator & PG17 JSONB compiler
│   ├── governance/             # Semantic Zones, PII pgvector redaction & Ed25519/SHA-256 attestation receipts
│   └── ontology/               # Modular pack loader, view materializer (41.03x speedup) & pack scaffolder
├── data/
│   ├── ddl/                    # PostgreSQL 17 schemas, FKs & chartspec_readonly role setup
│   └── view_definitions_sof_v2/# 7 HL7 SQL-on-FHIR v2.0 ViewDefinition JSON specs
├── docs/                       # Architecture, ChartSpec-Bench v1 guide, clinical methodology & UI screenshot
├── eval/                       # ChartSpec-Bench v1 (100 tasks), mimic_icu_clinical (75 tasks) & reports
├── ontology/                   # Certified base pack, modular packs (sepsis3_sofa), governance & exports
├── scripts/                    # Bootstrap, seeding, provisioning, EHR fixture generator, MCP & eval scripts
├── services/model_gateway/     # Universal OpenAI-compatible (Ollama/vLLM/OpenRouter/Groq/OpenAI) + Claude + Gemini Gateway v2
├── tests/                      # Comprehensive offline & live PostgreSQL unit + contract test suite
└── web/                        # Next.js 15 3-Pane Verification Workspace (:3010) & /ehr Chart Sandbox
```

- **Architecture, Benchmark & Methodology:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/BENCHMARK.md](docs/BENCHMARK.md) · [docs/CLINICAL_METHODOLOGY.md](docs/CLINICAL_METHODOLOGY.md) · [CHANGELOG.md](CHANGELOG.md)
- **Community & Security:** [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- **License:** Code, clinical contracts, and ontology specifications are licensed under the [Apache License 2.0](LICENSE).
- **Clinical Demo Datasets:** [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) and [MIMIC-IV Clinical Database Demo on FHIR v2.1.0](https://physionet.org/content/mimic-iv-fhir-demo/2.1.0/) are open-access PhysioNet datasets distributed under the **Open Data Commons Open Database License v1.0 (ODbL-1.0)** (fetched dynamically by `uv run chartspec seed`; raw PhysioNet archives are never redistributed in git).
