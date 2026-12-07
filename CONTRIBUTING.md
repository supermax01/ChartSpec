# Contributing to ChartSpec

Thank you for contributing to ChartSpec! Our goal is to make clinical Text-to-SQL and EHR/FHIR cohort generation **auditable, grain-safe, and clinically accurate** — eliminating silent SQL bugs before they reach clinicians or researchers.

Before submitting an issue or pull request, please review our [Code of Conduct](CODE_OF_CONDUCT.md) and our strict clinical data rules in [SECURITY.md](SECURITY.md).

---

## 1. Local Development Setup

ChartSpec uses [`uv`](https://docs.astral.sh/uv/) for Python `3.12`/`3.13` dependency management, Docker Compose for PostgreSQL 17 + NVIDIA Auto Ontology + Model Gateway, and Node.js `22+` for the Next.js 15 3-Pane Clinical Verification Workspace.

```bash
# 1. Configure environment & clone pinned upstream repositories
cp .env.example .env
# Edit .env with your OPENAI_API_KEY and ANTHROPIC_API_KEY (and optional GEMINI_API_KEY)
./scripts/bootstrap_upstream.sh
uv sync

# 2. Boot Postgres, seed open-access MIMIC-IV v2.2 + FHIR v2.1.0 demos, and launch the stack
docker compose up -d postgres
uv run chartspec seed --drop
docker compose up -d --build

# 3. Verify stack health (:5432, :4000, :3000)
uv run chartspec doctor
```

---

## 2. Authoring a Modular Clinical Ontology Pack (`ontology/packs/`)

ChartSpec separates the base 22-Term ICU ontology ([ontology/clinical_pack.spec.yaml](ontology/clinical_pack.spec.yaml)) from domain-specific modular add-on packs stored under `ontology/packs/*.spec.yaml` (for example, [ontology/packs/sepsis3_sofa.spec.yaml](ontology/packs/sepsis3_sofa.spec.yaml)).

### Step-by-Step Guide

1. **Create a Pack Specification File:**
   Add `ontology/packs/<your_pack>.spec.yaml`:
   ```yaml
   version: "1.0.0"
   pack_name: ChartSpec <Domain> Modular Pack
   database_name: chartspec_clinical
   description: >
     Concise clinical rationale citing peer-reviewed consensus guidelines.

   terms: []

   sql_attributes:
     - name: your_certified_metric_name
       term_name: ICU Stay
       target_table: mimiciv_icu.icustays
       grain_key: [stay_id]
       certified: true
       description: >
         Exact clinical definition, itemids, unit conversions, and temporal window bounds.
       expression: |
         SELECT i.stay_id,
                ...
         FROM mimiciv_icu.icustays i
         ORDER BY i.stay_id
   ```

2. **Enforce `grain_key` Uniqueness & Clinical Safety Rules:**
   Every `sql_attributes` entry **must** follow five non-negotiable invariants:
   - **Explicit `grain_key`:** Declare a non-empty `grain_key` (such as `[stay_id]`, `[subject_id]`, or `[stay_id, itemid]`) and project those columns in the outer `SELECT`. Live verification enforces `COUNT(*) == COUNT(DISTINCT grain_key)` with a `5000 ms` execution budget.
   - **Case-Insensitive Unit Normalization:** Never write case-sensitive unit predicates (`amountuom = 'mL'`). Always normalize case (e.g., `LOWER(amountuom) = 'ml'`) and convert heterogeneous drug units explicitly (e.g., Vasopressin `itemid = 222315` from `units/hour` via `(rate / 60.0) * 2.5`).
   - **Causal Pre-Admission Baseline Joins:** Outpatient and ED labs in `mimiciv_hosp.labevents` have `hadm_id IS NULL`. Join `labevents` on `subject_id` + `charttime` window bounds — never on `hadm_id` — when computing pre-ICU baselines (such as 7-day KDIGO serum creatinine).
   - **Separate Pre-Aggregated CTEs (Zero M:N Fan-Out):** Never co-join two multi-row child event tables (e.g., `inputevents` and `outputevents`, or `diagnoses_icd` and `prescriptions`) in the same `SELECT` before aggregating each to `stay_id` or `hadm_id` grain.
   - **Cross-Schema FHIR R4 Encounter Disambiguation:** A single inpatient admission (`hadm_id`) can link to multiple FHIR ED visits (`fhir_r4.fhir_encounter_ed`). Use `DISTINCT ON (fe.mimic_hadm_id)` prioritizing `discharge_disposition = 'ADMITTED'` when bridging ED triage vitals to `icustays`.

3. **Add Declarative Clinical Contracts ([ontology/clinical_contracts.yaml](ontology/clinical_contracts.yaml)):**
   Register both **static SQLGlot AST contracts** (which run offline on every GitHub Actions PR) and **live PostgreSQL data contracts** (physiological `[min, max]` bounds, row-count bounds, and `0` `NaN`/`Infinity` checks):
   ```yaml
   ast_contracts:
     - attribute: your_certified_metric_name
       optional: true
       grain_key: [stay_id]
       rationale: Explain the clinical SQL trap this AST contract blocks.
       must_reference_tables:
         - mimiciv_icu.icustays
       must_contain_numeric_literals: [223835]

   live_attribute_contracts:
     your_certified_metric_name:
       optional: true
       min_rows: 140
       max_rows: 140
       column_bounds:
         metric_value:
           min: 0.0
           max: 100.0
   ```

4. **Validate Offline & Against Live PostgreSQL / Auto Ontology:**
   ```bash
   # Static SQLGlot DDL drift + AST contract check (offline)
   uv run chartspec drift --pack <your_pack> --check-contracts

   # Full live PostgreSQL grain uniqueness + physiological bounds check
   uv run chartspec drift --pack <your_pack> --check-contracts --check-live-db

   # Dry-run REST validation against Auto Ontology (:3000), then apply live
   uv run chartspec apply --pack <your_pack> --dry-run
   uv run chartspec apply --pack <your_pack> --run-probes
   ```

---

## 3. Working on the 3-Pane Clinical Verification Workspace (`web/`)

The Next.js 15 workspace lives in [web/](web/) and proxies authenticated SSE chat, live ontology catalog metadata, and Semantic Zone / PHI governance status from Auto Ontology (`:3000`).

```bash
# Regenerate live-verified cohort fixtures in web/src/data/demoPresets.json
# (validates graph node/edge integrity and executes both certified & naive control SQL)
uv run python scripts/generate_ui_demo_fixtures.py

# Launch local Next.js dev server on http://localhost:3010 (sources root .env automatically)
make ui-dev

# Run strict TypeScript + ESLint + Next.js standalone production build
cd web && npm run build
```

---

## 4. Running the Deterministic 3-Arm `NeMo Gym` Evaluation

ChartSpec evaluates semantic ontology changes across 75 clinical SQL tasks (`15` per silent error category in [eval/datasets/mimic_icu_clinical/](eval/datasets/mimic_icu_clinical/)) across three controlled arms:
- **Arm 0 (`schema_only_sql`):** Frozen raw 38-table PostgreSQL DDL control.
- **Arm 1 (`auto_ontology_sql` Stock):** Uncertified Auto Ontology compilation.
- **Arm 2 (`auto_ontology_sql` Certified):** ChartSpec Clinician-Certified Ontology Pack.

```bash
# Verify all 75 gold SQL queries execute deterministically against chartspec_clinical
uv run python -m chartspec.eval.verify_gold_sql --no-write

# Run a 10-question 3-arm smoke evaluation via NVIDIA/auto-ontology-eval (NeMo Gym)
make eval-smoke

# Run the full 75-question deterministic 3-arm evaluation
make eval
```

---

## 5. Pre-PR Quality Gate

Every pull request must pass all offline and live verification checks cleanly before review:

```bash
uv run ruff check chartspec/ scripts/ services/ tests/
uv run pytest -v
uv run chartspec doctor
uv run chartspec drift --check-live-db --check-contracts
cd web && npm run build
```
