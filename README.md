# ChartSpec

**Certified Clinical Cohort & ICU Analytics Layer on NVIDIA Auto Ontology (with Deterministic 3-Arm Evaluation)**

ChartSpec grounds LLM Text-to-SQL agents over messy, multi-schema ICU and FHIR R4 clinical data (`mimiciv_hosp`, `mimiciv_icu`, and `fhir_r4` inside PostgreSQL 17) using a clinician-certified semantic ontology, a provenance-first **3-Pane Verification Workspace**, read-only **MCP integration (`auto-ontology-mcp`)**, a **SQL-on-FHIR ViewDefinition bridge**, a **CI schema-drift guardrail**, and a **75-question deterministic benchmark** built for `NVIDIA/auto-ontology-eval`.

---

## Deterministic 3-Arm Evaluation Scorecard (`NVIDIA/auto-ontology-eval`)

All 75 benchmark questions (`20 simple`, `30 moderate`, `25 hard`; `15` per silent clinical error category) are verified live against `chartspec_clinical` (75/75 gold SQL queries passing, max runtime `56.37 ms`) and evaluated with exact execution-match (`NeMo Gym` `pass@1`, `--eval-workers 3`, zero `--ignore-health` overrides).

- **Models tested:** `claude-sonnet-5-5` (`medium` reasoning effort) for both reasoning & non-reasoning chat, OpenAI `text-embedding-3-large` (`2048` dimensions), and local cosine rerank (`services/model_gateway/app.py`).

| Arm | Grounding Source | Overall Accuracy | Simple (20) | Moderate (30) | Hard (25) | Broken-Run % |
|---|---|---:|---:|---:|---:|---:|
| **Arm 0:** `schema_only_sql` (Control) | Frozen raw PostgreSQL DDL (`frozen_control_schema.sql`) | `61/75` (`81.33%`) | `18/20` (`90.0%`) | `27/30` (`90.0%`) | `16/25` (`64.0%`) | `0.0%` |
| **Arm 1:** `auto_ontology_sql` (Baseline) | Stock Auto Ontology auto-compilation (`38` uncertified terms) | `61/75` (`81.33%`) | `19/20` (`95.0%`) | `27/30` (`90.0%`) | `15/25` (`60.0%`) | `0.0%` |
| **Arm 2:** `auto_ontology_sql` (Certified) | **ChartSpec Certified Clinical Ontology Pack** (`22` certified terms, `10` SQL attributes) | **`69/75` (`92.00%`)** | **`20/20` (`100.0%`)** | **`29/30` (`96.7%`)** | **`20/25` (`80.0%`)** | **`0.0%`** |

- **Net Lift (Arm 2 vs. Arm 0 & Arm 1):** **`+10.67 pts`** overall (**`8` fixed, `0` broken**), **`+16.0 pts`** on `hard` questions vs. Control (`+20.0 pts` vs. Stock Auto-Compiled), with fewer average agent calls (`4.23` vs. `4.45`) and fewer tokens (`33,293` vs. `33,812`) than Stock.
- **Why 3 Arms Matter:** Stock auto-compilation alone yielded **`+0.0 pts`** net lift (`2` fixed, `2` broken) — certifying clinical units, grain rules, and validated SQL attributes drove every point of gain.

### Accuracy Across the 5 Silent Clinical Error Categories (15 Questions Each)

| Category | Total | Arm 0 (DDL Control) | Arm 1 (Stock Auto-Compiled) | Arm 2 (Certified Pack) | Arm 2 vs. Arm 0 |
|---|---:|---:|---:|---:|---:|
| `unit_normalization` | 15 | `12` (`80.0%`) | `12` (`80.0%`) | **`15` (`100.0%`)** | **`+20.0 pts`** |
| `clinical_logic` | 15 | `11` (`73.3%`) | `10` (`66.7%`) | **`14` (`93.3%`)** | **`+20.0 pts`** |
| `grain_fanout` | 15 | `13` (`86.7%`) | `13` (`86.7%`) | **`14` (`93.3%`)** | **`+6.7 pts`** |
| `cryptic_lookup` | 15 | `13` (`86.7%`) | `14` (`93.3%`) | **`14` (`93.3%`)** | **`+6.7 pts`** |
| `cross_schema_fhir` | 15 | `12` (`80.0%`) | `12` (`80.0%`) | `12` (`80.0%`) | `+0.0 pts` |

Full breakdown & per-question diagnostics: [eval/results/silent_error_report.md](eval/results/silent_error_report.md) and [eval/results/silent_error_report.json](eval/results/silent_error_report.json).

### 3 Real Silent Clinical SQL Bugs Caught Only by Arm 2 (Both Arm 0 & Arm 1 Failed)

<details>
<summary>1. Q28 (Hard, Unit Normalization): Oliguria (&lt; 0.5 mL/kg/hr) Mortality — Arm 0 &amp; Arm 1 guessed partial itemid lists and picked single weight rows</summary>

- **Question:** Compare in-hospital mortality percentage between ICU stays with oliguric first-24h urine output (`< 0.5 mL/kg/hr` using Admission Weight) and those with `>= 0.5 mL/kg/hr`.
- **Silent Wrong vs. Certified Result (Live `chartspec_clinical`):**
  - **Arm 0 Control (Wrong):** `31` oliguric stays (`29.03%` mortality), `98` non-oliguric stays (`7.14%` mortality) — falsely flagged `13` extra stays as oliguric.
  - **Arm 2 Certified (Right):** **`18` oliguric stays (`27.78%` mortality), `108` non-oliguric stays (`9.26%` mortality)**.
- **Why Arm 0 & Arm 1 failed silently:** Both filtered `outputevents` to a hardcoded 12-`itemid` list with negative-sign overrides and used `DISTINCT ON (stay_id)` for weight instead of the certified stay-mean Admission Weight (`itemid = 226512`) and uniform `LOWER(valueuom) = 'ml'` rule.

```sql
-- Arm 0 Control SQL (Silent Wrong Cohort & Mortality)
WITH w AS (
  SELECT DISTINCT ON (stay_id) stay_id, valuenum AS weight
  FROM mimiciv_icu.chartevents
  WHERE itemid = 226512 AND valuenum > 0
  ORDER BY stay_id, charttime
),
uo AS (
  SELECT i.stay_id,
         COALESCE(SUM(CASE WHEN o.itemid = 227488 THEN -o.value ELSE o.value END), 0) AS total_uo
  FROM mimiciv_icu.icustays i
  LEFT JOIN mimiciv_icu.outputevents o
    ON o.stay_id = i.stay_id
   AND o.itemid IN (226559,226560,226561,226584,226563,226564,226565,226567,226557,226558,227488,227489)
   AND o.charttime >= i.intime AND o.charttime < i.intime + interval '24 hours'
  GROUP BY i.stay_id
) ...
```

```sql
-- Arm 2 Certified Ontology SQL (Exact Match via first_24h_weight_normalized_urine_output_ml_kg_hr)
WITH uo AS (
  SELECT i.stay_id, i.hadm_id, SUM(oe.value) AS u
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_icu.outputevents oe
    ON i.stay_id = oe.stay_id
   AND LOWER(oe.valueuom) = 'ml'
   AND oe.charttime >= i.intime AND oe.charttime < i.intime + INTERVAL '24 hours'
  GROUP BY i.stay_id, i.hadm_id
),
wt AS (
  SELECT stay_id, AVG(valuenum) AS w
  FROM mimiciv_icu.chartevents
  WHERE itemid = 226512 AND valuenum > 0
  GROUP BY stay_id
),
r AS (
  SELECT uo.stay_id, uo.hadm_id, (uo.u / (wt.w * 24.0)) < 0.5 AS oliguria_flag
  FROM uo JOIN wt ON wt.stay_id = uo.stay_id
)
SELECT r.oliguria_flag, COUNT(*) AS stay_count,
       ROUND(100.0 * AVG(a.hospital_expire_flag)::numeric, 2) AS hospital_mortality_pct
FROM r JOIN mimiciv_hosp.admissions a ON a.hadm_id = r.hadm_id
GROUP BY r.oliguria_flag ORDER BY r.oliguria_flag
```

</details>

<details>
<summary>2. Q42 (Hard, Grain Fan-Out + Code Lookup): Mean Intake, Output, &amp; Peak Lactate — Arm 0 missed labevents Lactate (50813); Arm 1 used case-sensitive amountuom = 'ml'</summary>

- **Question:** Across all 140 ICU stays, compute mean total stay fluid intake (mL), mean total stay fluid output (mL), and mean peak ICU Blood Lactate (mmol/L) without any join fan-out.
- **Silent Wrong vs. Certified Result (Live `chartspec_clinical`):**
  - **Arm 0 Control (Wrong):** `mean_peak_lactate = 2.85 mmol/L` (mean intake `11582.60 mL`, output `9423.26 mL`).
  - **Arm 2 Certified (Right):** **`mean_peak_lactate = 2.91 mmol/L`** (exact Blood Lactate `labevents` `itemid = 50813`).
- **Why Arm 0 & Arm 1 failed silently:** Arm 0 looked for lactate in `mimiciv_icu.chartevents` instead of `mimiciv_hosp.labevents` (`itemid = 50813`), and Arm 1 filtered `WHERE amountuom = 'ml'` case-sensitively (`inputevents` uses `'mL'`/`'ml'`).

```sql
-- Arm 2 Certified Ontology SQL (Exact Match across stay_id grain CTEs)
WITH i AS (SELECT stay_id, subject_id, intime, outtime FROM mimiciv_icu.icustays),
inp AS (SELECT stay_id, SUM(amount) s FROM mimiciv_icu.inputevents WHERE LOWER(amountuom) = 'ml' GROUP BY 1),
outp AS (SELECT stay_id, SUM(value) s FROM mimiciv_icu.outputevents WHERE LOWER(valueuom) = 'ml' GROUP BY 1),
lac AS (
  SELECT i.stay_id, MAX(le.valuenum) m
  FROM i
  JOIN mimiciv_hosp.labevents le
    ON le.subject_id = i.subject_id AND le.itemid = 50813
   AND le.valuenum IS NOT NULL
   AND le.charttime >= i.intime AND le.charttime <= i.outtime
  GROUP BY 1
)
SELECT ROUND(CAST(AVG(COALESCE(inp.s, 0)) AS numeric), 2) mean_intake_ml,
       ROUND(CAST(AVG(COALESCE(outp.s, 0)) AS numeric), 2) mean_output_ml,
       ROUND(CAST(AVG(lac.m) AS numeric), 2) mean_peak_lactate
FROM i LEFT JOIN inp USING(stay_id) LEFT JOIN outp USING(stay_id) LEFT JOIN lac USING(stay_id)
```

</details>

<details>
<summary>3. Q57 (Hard, Clinical Logic): KDIGO AKI + Vasopressor Double-Burden Stays — Arm 0 &amp; Arm 1 mis-specified the 7-day/48h KDIGO rolling baseline</summary>

- **Question:** How many ICU stays both met KDIGO creatinine AKI Stage `>= 1` and received at least one vasopressor infusion, and what is their mean ICU length of stay in days?
- **Silent Wrong vs. Certified Result (Live `chartspec_clinical`):**
  - **Arm 0 Control (Wrong):** `29` stays (`7.59` mean ICU LOS days) — silently dropped 3 true KDIGO AKI + vasopressor stays.
  - **Arm 2 Certified (Right):** **`32` stays (`7.17` mean ICU LOS days)**.
- **Why Arm 0 & Arm 1 failed silently:** Ad-hoc correlated subqueries (`charttime < c.charttime` or omitting `intime - INTERVAL '7 days'` baseline bounds) misclassified borderline stays, whereas Arm 2 reused the certified `kdigo_creatinine_aki_flag` SQL Attribute window function.

```sql
-- Arm 2 Certified Ontology SQL (Exact Match via kdigo_creatinine_aki_flag)
WITH cr AS (
  SELECT i.stay_id, le.valuenum,
         MIN(le.valuenum) OVER (PARTITION BY i.stay_id ORDER BY le.charttime RANGE BETWEEN INTERVAL '7 days' PRECEDING AND CURRENT ROW) AS b7,
         MIN(le.valuenum) OVER (PARTITION BY i.stay_id ORDER BY le.charttime RANGE BETWEEN INTERVAL '48 hours' PRECEDING AND CURRENT ROW) AS m48
  FROM mimiciv_icu.icustays i
  JOIN mimiciv_hosp.labevents le
    ON i.subject_id = le.subject_id AND le.itemid = 50912
   AND le.valuenum IS NOT NULL
   AND le.charttime >= i.intime - INTERVAL '7 days' AND le.charttime <= i.outtime
),
aki AS (SELECT DISTINCT stay_id FROM cr WHERE valuenum - m48 >= 0.3 OR valuenum >= 1.5 * b7),
vp AS (SELECT DISTINCT stay_id FROM mimiciv_icu.inputevents WHERE itemid IN (229617,221662,222315,229630,221906,221289,229631,221749,229632))
SELECT COUNT(*) AS aki_vasopressor_stays, ROUND(AVG(i.los)::numeric, 2) AS avg_los_days
FROM mimiciv_icu.icustays i JOIN aki USING(stay_id) JOIN vp USING(stay_id)
```

</details>

**Remaining 6 Misses on Arm 2 (Transparent Failure Analysis):** `Q15` (`hard`, `cryptic_lookup`), `Q44` (`hard`, `grain_fanout`), `Q56` (`hard`, `clinical_logic`), and `Q65`/`Q71`/`Q73` (`cross_schema_fhir`, `80.0%`). Three of the six remaining misses occur on multi-hop ED FHIR ↔ ICU reconciliation (`fhir_encounter_ed -> fhir_encounter -> icustays`), showing the clearest next frontier for certified cross-schema bridge attributes.

---

## Interactive 3-Pane Verification Workspace

Instead of a bare chat box, the [Next.js clinical workspace](web/) renders **Cohort Result & Chart** alongside the **Verified SQL & Join Path Graph** and **Certified Clinical Definitions** so clinicians and analysts can inspect table grains, unit filters, and ontology provenance before trusting any number:

![ChartSpec 3-Pane Clinical Verification Workspace](docs/assets/chartspec-workspace.png)

---

## Portable Ontology & Architecture Artifacts

- **Live Native Export:** [ontology/exports/clinical-ontology.native.yaml](ontology/exports/clinical-ontology.native.yaml)
- **Live Apache Ossie ZIP Export:** [ontology/exports/clinical-ontology.ossie.zip](ontology/exports/clinical-ontology.ossie.zip)
- **Live Export Receipt (SHA-256):** [ontology/provenance_receipt.json](ontology/provenance_receipt.json)
- **Starter SQL-on-FHIR Ossie YAML:** [ontology/exports/fhir_r4.starter.ossie.yaml](ontology/exports/fhir_r4.starter.ossie.yaml)

```mermaid
flowchart LR
  subgraph db["Single Source Postgres: chartspec_clinical (100% Patient Overlap)"]
    hosp["mimiciv_hosp\n(MIMIC-IV Demo v2.2)"]
    icu["mimiciv_icu\n(MIMIC-IV Demo v2.2)"]
    fhir["fhir_r4\n(MIMIC-IV FHIR Demo v2.1.0 + ED)"]
  end

  subgraph mgw["Model Gateway (:4000)"]
    chat["OpenAI / Claude Sonnet 5.5 Chat"]
    emb["OpenAI 2048-d Embed"]
    rrk["Cosine Rerank Shim"]
  end

  subgraph ao["NVIDIA Auto Ontology"]
    pg[("Postgres + pgvector halfvec(2048)")]
    ing["Ingestion & Compilation (:3002)"]
    be["Text-to-SQL Agent (:3001)"]
    gw["Next.js Gateway (:3000)"]
    mcp["auto-ontology-mcp (:3003)"]
  end

  hosp & icu & fhir --> ing --> pg
  hosp & icu & fhir <--> be
  ing & be <--> mgw
  pg <--> be <--> gw <--> mcp
```

Key components in this repo:
- **OpenAI + Claude Model Gateway** ([services/model_gateway/app.py](services/model_gateway/app.py)): Routes chat to **OpenAI** or native **Anthropic `/v1/messages`** (`claude-sonnet-5-5` with `effort="medium"`), forces `dimensions=2048` on `text-embedding-3-large` to match Auto Ontology's fixed `halfvec(2048)` vector column, and implements NIM's rerank API locally.
- **SQL-on-FHIR ViewDefinition Bridge** ([chartspec/fhir_bridge/view_runner.py](chartspec/fhir_bridge/view_runner.py), [data/view_definitions/](data/view_definitions)): Flattens FHIR R4 NDJSON into `fhir_r4` tables and emits starter Apache Ossie YAML.
- **Certified Clinical Ontology Pack** ([ontology/clinical_pack.spec.yaml](ontology/clinical_pack.spec.yaml)): 22 curated Terms, 8 canonical Semantic FKs, and 10 live-verified SQL attributes, provisioned via REST (`apply_clinical_ontology.py`) and exported to Native & Apache Ossie formats (`export_ontology_artifacts.py`).
- **3-Pane Clinical Verification Workspace** ([web/](web)): Cohort Result & Chart | Verified SQL & Join Path Graph | Certified Clinical Definitions & SHA-256 Attestation Receipt.
- **CI Schema-Drift Guardrail** ([scripts/check_ontology_drift.py](scripts/check_ontology_drift.py), [.github/workflows/ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml)): Uses `sqlglot` AST lineage to catch breaking DDL migrations before they silently break clinical metrics.

---

## 5-Minute Quickstart (No PhysioNet Credentials Required)

1. **Configure keys & bootstrap upstream NVIDIA repos:**
   ```bash
   cp .env.example .env
   # Add OPENAI_API_KEY and ANTHROPIC_API_KEY (configured for aws/anthropic/claude-sonnet-5-5 @ medium)
   ./scripts/bootstrap_upstream.sh
   ```

2. **Start Postgres + Auto Ontology + Model Gateway & seed open-access MIMIC-IV + FHIR demos:**
   ```bash
   docker compose up -d --build
   uv sync
   uv run python scripts/seed_clinical_db.py --drop
   ```

3. **Compile, certify, and launch MCP / UI / 3-Arm Eval:**
   ```bash
   # Enable Semantic Compilation once in http://localhost:3000 (Settings -> Semantic Compilation), then:
   uv run python scripts/apply_clinical_ontology.py --run-probes
   uv run python scripts/export_ontology_artifacts.py

   # Optional: run MCP server on :3003 (config in mcp.json)
   ./scripts/run_mcp.sh

   # Optional: run 3-Pane Clinical Workspace UI on :3010
   set -a && source .env && set +a && cd web && npm install && npm run dev -- -p 3010

   # Run deterministic 3-Arm benchmark (use --smoke for 10 questions first)
   ./scripts/run_three_arm_eval.sh --smoke
   ```

---

## Verification & Checks

- `uv run pytest -v` — unit & live-Postgres integration tests (`model-gateway`, `fhir_bridge`, `clinical_pack`, `eval`, and `drift` guardrail).
- `uv run ruff check services/ chartspec/ scripts/ tests/` — static lint check (`0` errors).
- `uv run python -m chartspec.eval.verify_gold_sql` — executes all 75 gold SQL queries against `chartspec_clinical` (`75/75` pass).
- `uv run python scripts/check_ontology_drift.py --check-live-db` — verifies live DDL parity against `clinical_pack.spec.yaml`.
