# ChartSpec System Architecture

ChartSpec is a clinician-certified semantic ontology, governance, and provenance platform built on [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology) and evaluated deterministically with [NVIDIA Auto Ontology Eval](https://github.com/NVIDIA/auto-ontology-eval) (`NeMo Gym`). This document details how data flows from raw PhysioNet EHR tables and HL7 FHIR R4 NDJSON bundles through semantic compilation, multi-provider LLM translation, governance enforcement, and CI contract verification.

---

## 1. End-to-End Topology

```mermaid
flowchart TB
  subgraph data["Clinical Data Plane (PostgreSQL 17: chartspec_clinical)"]
    rawfhir["FHIR R4 NDJSON Bundles\n(MimicPatient, Encounter*, VitalSignsED, MedAdminICU)"]
    sofv2["HL7 SQL-on-FHIR v2.0\nEvaluator & PG17 JSONB Compiler\n(chartspec/fhir_bridge/sof_v2.py)"]
    hosp["mimiciv_hosp\n(22 tables, 100 pts, 275 adm)"]
    icu["mimiciv_icu\n(9 tables, 140 ICU stays)"]
    fhir["fhir_r4\n(7 views/tables: 33,207 SOF v2\n/ 33,752 materialized rows)"]
    ro["chartspec_readonly Role\n(SELECT-only + default_transaction_read_only=on)"]
    mviews["chartspec_views Materialized Views\n(14 certified views, 41.03x speedup)"]
  end

  subgraph ao["Semantic & Agent Plane (NVIDIA Auto Ontology)"]
    ing["Ingestion & Semantic Compiler (:3002)"]
    cat[("Metadata Catalog + pgvector\nhalfvec(2048) + PII Withholding")]
    api["FastAPI Agent & Governance API (:3001)"]
    proxy["Next.js Auth Gateway (:3000)\n(Better Auth + x-auto-ontology-user-id)"]
    mcp["Read-Only MCP Server (:3003)"]
  end

  subgraph mgw["Model Gateway v2 (:4000)"]
    router["OpenAI-Compatible / Claude / Gemini Router\n(Ollama, vLLM, OpenRouter, Groq, OpenAI, Claude, Gemini)"]
    pcache["Anthropic 3-Breakpoint\nEphemeral Prompt Cache"]
    ecache["2048-d Embedding Injector\n+ JSONL-Backed EmbeddingLRUCache"]
    rerank["Cosine Rerank Shim\n(/v1/rerank + /v1/ranking)"]
  end

  subgraph cli_ui["Verification, Governance & CI Plane"]
    cli["Unified chartspec CLI (12 Subcommands)\n(doctor, seed, apply, governance, export, drift,\nverify-receipt, compile-fhir, lint, materialize, bench, init-pack)"]
    ws["3-Pane Workspace (:3010) & /ehr CUA Sandbox\n(Cohort Chart + SVG Join Graph + Ed25519 Receipt)"]
    contracts["Zero-Docker Linter (11 AST Rules) & Contracts\n(ontology/clinical_contracts.yaml)"]
  end

  rawfhir --> sofv2 --> fhir
  hosp & icu & fhir --> mviews
  hosp & icu & fhir --> ing --> cat
  hosp & icu & fhir & mviews <--> ro <--> api
  cat <--> api <--> proxy
  ing & api <--> router
  router --> pcache
  ing & api <--> ecache <--> rerank
  proxy <--> mcp
  proxy <--> ws
  cli --> proxy
  cli --> contracts
  ws -.->|"verify-receipt --reexecute"| ro
```

### Runtime Service Ports

| Service | Default Port | Implementation | Responsibility |
|---|---:|---|---|
| `postgres` | `:5432` | PostgreSQL 17 + `pgvector` | Hosts `chartspec_clinical` (`mimiciv_hosp`, `mimiciv_icu`, `fhir_r4`, `chartspec_views`, `chartspec_readonly`) and Auto Ontology's `halfvec(2048)` catalog |
| `model-gateway` | `:4000` | [../services/model_gateway/app.py](../services/model_gateway/app.py) | Universal OpenAI-compatible (Ollama/vLLM/OpenRouter/Groq/OpenAI) + Anthropic Claude + Google Gemini router, `2048`-d embeddings, JSONL LRU cache, and cosine rerank |
| `auto-ontology-ingestion` | `:3002` | `vendor/auto-ontology` | Schema profiling, column statistics, FK discovery, and initial semantic compilation |
| `auto-ontology-backend` | `:3001` | `vendor/auto-ontology` | FastAPI catalog DAL, Semantic Zones, PII withholding, rule engine, and LangGraph Text-to-SQL agent |
| `auto-ontology-frontend` | `:3000` | `vendor/auto-ontology` | Next.js Better Auth session gateway injecting `x-auto-ontology-user-id` into `:3001` |
| `auto-ontology-mcp` | `:3003` | [../scripts/run_mcp.sh](../scripts/run_mcp.sh) | Streamable HTTP Model Context Protocol endpoint (`/mcp`) for external coding/clinical assistants |
| `chartspec-ui` | `:3010` | [../web/](../web/) | Next.js 15 3-Pane Clinical Verification Workspace, `/ehr` Read-Only EHR Chart Sandbox, and SHA-256/Ed25519 attestation issuer |

---

## 2. Auto Ontology REST Lifecycle & Modular Pack Provisioning

Statistical schema compilation discovers table structures and syntactic foreign keys (`38` tables, `79` auto-detected FKs), but cannot infer clinical definitions such as Norepinephrine-Equivalent (NEE) potency weights, 7-day pre-admission KDIGO creatinine baselines, or Sepsis-3 SOFA thresholds. ChartSpec layers deterministic clinician certification on top of Auto Ontology's REST API via [../chartspec/ontology/pack.py](../chartspec/ontology/pack.py) and [../scripts/apply_clinical_ontology.py](../scripts/apply_clinical_ontology.py) (`uv run chartspec apply`):

1. **Pack Composition (`load_clinical_pack_with_addons`):**
   - Loads the base pack ([../ontology/clinical_pack.spec.yaml](../ontology/clinical_pack.spec.yaml): `22` certified Terms, `207` certified ColumnAttributes, `8` cross-schema Semantic FKs, `11` certified SQL Attributes) and merges any repeatable `--pack` add-ons from `ontology/packs/*.spec.yaml` (such as [../ontology/packs/sepsis3_sofa.spec.yaml](../ontology/packs/sepsis3_sofa.spec.yaml), bringing certified SQL Attributes to `14`).
   - Validates every SQL expression offline with SQLGlot (`read="postgres"`) before opening any HTTP connection.
2. **Idempotent Term, Column & Graph Hydration:**
   - Authenticates against `:3000` (`/api/auth/sign-in/email`) or via `x-api-key`, resolves existing Terms (`GET /api/terms`) and target catalog tables, updates Term descriptions and synonyms with `description_certified=True` and `name_certified=True`, and hydrates table/column graph linkages so Auto Ontology's retrieval graph links certified business terms directly to physical schemas.
3. **Dry-Run & Live SQL Attribute + CustomAnalysis Registration:**
   - Validates SQL expressions via Auto Ontology's validation endpoint (passing `attribute_id` on idempotent updates) and registers each certified metric both as a Term-bound **SQL Attribute** and as a retrievable **CustomAnalysis** (`GET /api/custom-analyses`), ensuring multi-turn agent retrieval discovers exact CTE templates.
4. **Negative Out-of-Scope Behavioral Probes (`--run-probes`):**
   - Streams live queries for out-of-domain requests (outpatient brain MRI DICOM series, BRCA1 variant allele frequencies, Medicare dollar reimbursements) and asserts that the agent refuses cleanly rather than hallucinating proxy columns.
5. **Portable Artifact Export (`uv run chartspec export`):**
   - Calls `POST /api/model/export` ([../scripts/export_ontology_artifacts.py](../scripts/export_ontology_artifacts.py)) to export both Native Auto Ontology YAML ([../ontology/exports/clinical-ontology.native.yaml](../ontology/exports/clinical-ontology.native.yaml)) and Apache Ossie ZIP bundles ([../ontology/exports/clinical-ontology.ossie.zip](../ontology/exports/clinical-ontology.ossie.zip)), recording SHA-256 digests in [../ontology/provenance_receipt.json](../ontology/provenance_receipt.json).

---

## 3. Model Gateway v2 (`services/model_gateway/app.py`)

NVIDIA Auto Ontology emits OpenAI-compatible `/v1/chat/completions`, `/v1/embeddings`, and NIM `/v1/ranking` calls and stores vectors in PostgreSQL `pgvector` columns typed strictly as `halfvec(2048)`. [../services/model_gateway/app.py](../services/model_gateway/app.py) bridges three frontier model ecosystems behind a single stateless FastAPI service on `:4000`:

### A. Multi-Provider Chat, Tool Calling & Universal OpenAI-Compatible Routing
- **Universal Split Chat & Embeddings Routing:** `OPENAI_CHAT_BASE_URL` / `OPENAI_CHAT_API_KEY` and `OPENAI_EMBED_BASE_URL` / `OPENAI_EMBED_API_KEY` independently configure chat and embeddings providers while falling back cleanly to `OPENAI_BASE_URL` / `OPENAI_API_KEY`. Any non-Claude, non-Gemini model forwards directly to the resolved OpenAI-compatible `/chat/completions` endpoint (OpenAI, **Ollama**, **vLLM**, **OpenRouter**, **Groq**).
- **Keyless Local Inference (`ALLOW_KEYLESS_LOCAL_OPENAI=true`):** Requests targeting local hosts (`localhost`, `127.0.0.1`, `::1`, `host.docker.internal`, `ollama`, `vllm`) omit the `Authorization` header when no API key is configured, enabling zero-key Ollama/vLLM deployments alongside optional `GATEWAY_FAST_MODEL` overrides.
- **Anthropic Claude Native Translation (`_is_claude_model`):**
  - Translates OpenAI messages, JSON schemas, and `tools` / `tool_calls` into native Anthropic `POST /v1/messages` payloads (`anthropic-version: 2023-06-01`) with `output_config: {"effort": "medium"}` (configurable via `ANTHROPIC_REASONING_EFFORT`).
  - Injects **3-breakpoint ephemeral prompt caching** (`cache_control: {"type": "ephemeral"}`) across the system prompt, the tool catalog tail, and the latest conversation turn prefix. In the 75-question 3-arm benchmark, this achieved a **`59.9%` cached input token hit rate** on Arm 2 (`18,269.7` of `30,489.2` mean input tokens cached), reducing total token consumption **7.4% below single-shot raw DDL prompting**.
  - Streams Anthropic `content_block_start` / `content_block_delta` / `message_delta` events incrementally as OpenAI `chat.completion.chunk` SSE frames.
- **Optional Google Gemini Native Translation (`_is_gemini_model`):**
  - Activated automatically for `gemini-*`, `google/gemini-*`, or `models/gemini-*` when `GEMINI_API_KEY` is configured (`"gemini_configured": true` in `GET /health`).
  - Translates system prompts into `systemInstruction`, sanitizes JSON tool schemas into `functionDeclarations`, round-trips `functionCall` / `functionResponse` parts, filters internal `thought` parts out of user-facing content, maps `cachedContentTokenCount` usage metrics, and streams `:streamGenerateContent?alt=sse` incrementally as OpenAI SSE chunks.

### B. 2048-d Embedding Enforcement, JSONL Persistence & Content-Addressed Reranker
- **`POST /v1/embeddings`:** Enforces `dimensions=2048` on OpenAI `text-embedding-3-large` so vectors match Auto Ontology's `halfvec(2048)` schema without dimension-mismatch errors.
- **`EmbeddingLRUCache` (with Optional JSONL Persistence):** Caches `(model, dimensions, text)` vectors in memory (`maxsize=4096`) and optionally persists entries to disk via `EMBED_CACHE_PATH` (JSONL), keyed by `SHA-256(model \0 dimensions \0 text)`. Batch requests fetch only cache misses and merge cached vectors in original index order.
- **`POST /v1/rerank`, `/v1/reranking`, `/v1/ranking`:** Computes exact cosine similarity over normalized `2048`-d vectors from `EmbeddingLRUCache`, eliminating external NIM reranker container dependencies during local development and CI benchmarking.
- **`GET /health` Telemetry:** Exposes `openai_chat_configured`, `openai_embed_configured`, `chat_base_url`, `embed_base_url`, `embed_cache_hits`, `embed_cache_misses`, and `embed_cache_size`.

---

## 4. HL7 SQL-on-FHIR v2.0 `JSONB` Compiler vs. Materialized Ingestion

Healthcare organizations store HL7 FHIR R4 data in two primary patterns: raw `JSONB` document stores (e.g., FHIR servers / lakehouse bronze tables) or flattened relational analytical schemas. ChartSpec supports **both** with bit-exact parity:

### Mode 1: Official HL7 SQL-on-FHIR v2.0 PostgreSQL 17 `JSONB` Compiler
Implemented in [../chartspec/fhir_bridge/sof_v2.py](../chartspec/fhir_bridge/sof_v2.py) with 7 canonical `ViewDefinition` specifications in [../data/view_definitions_sof_v2/](../data/view_definitions_sof_v2/) (`uv run chartspec compile-fhir`):
- **Strict Pydantic v2 Schema (`SofV2ViewDefinition`):** Validates official HL7 SQL-on-FHIR v2.0 `resourceType: "ViewDefinition"`, typed `constant` entries (`%source_profile`), top-level and nested `select` blocks, `column` paths/types, `forEach`, `forEachOrNull`, `unionAll`, and `where` FHIRPath predicates.
- **Dual Execution Engine:**
  1. `evaluate_sof_v2_viewdef()` evaluates FHIRPath v2 expressions in Python over raw FHIR R4 dictionaries.
  2. `compile_viewdef_to_postgres_sql()` transpiles the exact same `ViewDefinition` into native PostgreSQL 17 `JSONB` SQL (`CREATE OR REPLACE VIEW`, `MATERIALIZED VIEW`, or `TEMP VIEW`), translating `forEach` to `CROSS JOIN LATERAL jsonb_array_elements(...)`, `forEachOrNull` (such as exploding multi-component Blood Pressure panel `85354-9` observations in `06_fhir_observation_vitals_ed.json`) to `LEFT JOIN LATERAL jsonb_array_elements(...) ON TRUE`, `.where(url='...')` / `.where(system='...')` extensions to `jsonb_path_query_first`, `getReferenceKey()` regex extraction, and `ofType(Period)` / `ofType(dateTime)` union fallbacks.
- **Zero-Difference Live Parity:** Verified in `tests/test_sof_v2.py` against all **33,207 flattened rows** across the 7 primary FHIR profiles (`100` `fhir_patient`, `275` `fhir_encounter`, `222` `fhir_encounter_ed`, `140` `fhir_encounter_icu`, `4,506` `fhir_condition` [`source_profile = 'MimicCondition'`], `7,560` `fhir_observation_vitals_ed`, `20,404` `fhir_med_admin_icu`) loaded from real `mimic-iv-fhir-demo-2.1.0` NDJSON archives into a PostgreSQL 17 `(resource JSONB)` table — yielding **0 symmetric set differences (`EXCEPT` both directions == 0)** against `fhir_r4.*` (where materialized `fhir_r4.fhir_condition` additionally ingests `545` `MimicConditionED` rows for `5,051` condition rows / `33,752` total materialized rows).

### Mode 2: Deterministic Materialized Relational Ingestion
Implemented in [../chartspec/fhir_bridge/view_runner.py](../chartspec/fhir_bridge/view_runner.py) and [../scripts/seed_clinical_db.py](../scripts/seed_clinical_db.py) (`uv run chartspec seed`):
- Streams `.ndjson.gz` bundles once during database seeding into indexed, foreign-key-constrained `fhir_r4.*` tables ([../data/ddl/fhir_r4.sql](../data/ddl/fhir_r4.sql)) and asserts `100/100` patient reconciliation against `mimiciv_hosp.patients`, delivering sub-20 ms join latency during interactive agent queries and 75-question benchmark runs.

| Capability | SQL-on-FHIR v2.0 `JSONB` Views (`sof_v2.py`) | Materialized Relational Tables (`view_runner.py`) |
|---|---|---|
| Standard Specification | Official HL7 SQL-on-FHIR v2.0 `ViewDefinition` | Lightweight declarative flattening JSON |
| Source Storage | Live `(resource JSONB)` table in PostgreSQL 17 | `.ndjson.gz` bulk load at seed/ETL time |
| Schema Evolution | Instant `CREATE OR REPLACE VIEW` (`0` ETL copy) | Re-seed or incremental batch load |
| Query Performance | Fast (`MATERIALIZED VIEW` or GIN-indexed `JSONB`) | Fastest (`B-tree` indexed typed columns, `<20 ms`) |
| Row Parity on Demo | **33,207 / 33,207 exact row match (`0` diff across 7 primary profiles)** | **33,752 materialized rows (`33,207` primary + `545` `MimicConditionED`)** |

### Mode 3: Materialized Certified Clinical Views (`chartspec materialize`)
Implemented in [../chartspec/ontology/materializer.py](../chartspec/ontology/materializer.py), ChartSpec compiles all `14` certified SQL attributes (`11` base ICU/FHIR metrics + `3` Sepsis-3/SOFA metrics) into idempotent PostgreSQL materialized views under `chartspec_views.<attr_name>`, attaches unique `grain_key` indexes, grants `USAGE` and `SELECT` to `chartspec_readonly`, and verifies `100%` row-count parity (`14/14` views) against the raw CTE definitions:
- **Measured 5-Iteration Speedup (`benchmark_view_speedup`):** Total raw CTE latency **`240.358 ms`** vs. materialized views **`5.858 ms`** (**`41.03x` aggregate speedup**), per-view median `1.732 ms -> 0.429 ms` (`4.54x` median view speedup), and `sepsis3_physiological_vs_icd_cohort` **`110.952 ms -> 0.576 ms` (`192.62x`)**.

---

## 5. Semantic Governance, PII Vector Withholding & `chartspec_readonly`

Clinical analytics platforms must enforce least-privilege access, prevent raw PHI leakage into vector embeddings, and produce verifiable audit trails. ChartSpec codifies governance declaratively in [../ontology/governance.spec.yaml](../ontology/governance.spec.yaml) and enforces it across three layers (`uv run chartspec governance`):

### A. Semantic Zones (`/api/zones`)
[../chartspec/governance/zones_and_pii.py](../chartspec/governance/zones_and_pii.py) dynamically resolves the admin identity (`zone:manage` permission via `/api/owners`) and partitions `chartspec_clinical` into three Semantic Zones:
1. **`ICU Clinical Core` (`#0ea5e9`):** `mimiciv_icu` schema + 11 core `mimiciv_hosp` clinical/lab/microbiology/medication tables.
2. **`FHIR R4 Interoperability` (`#8b5cf6`):** `fhir_r4` schema (`7` FHIR R4 interoperability views/tables).
3. **`Hospital Administrative & Billing` (`#f97316`):** `admissions`, `diagnoses_icd`, `d_icd_diagnoses`, `drgcodes`, `hcpcsevents`, `d_hcpcs`, `procedures_icd`, `d_icd_procedures`, `services`, `transfers`, and `provider`.

Inside Auto Ontology's DAL (`resolve_accessible_catalog_ids(zone_ids)`), zone assignments enforce hard catalog scoping for zone-restricted users (`zone_ids=[]` denies all access; disabled zones via `chartspec governance --disable-zone <name>` are excluded from retrieval).

### B. Automated PII Sample & `pgvector` Withholding (`/api/tags` & `/api/rules`)
- Enforces Auto Ontology's `MAX_TAG_NAME_LENGTH = 25` constraint across four governance tags: `PII` (system-protected), `PHI-Quasi-Identifier`, `Clinician-Certified`, and `FHIR-Bridge`.
- Applies explicit `PII` column attachments (`mimiciv_hosp.patients.dod`, `mimiciv_hosp.admissions.deathtime`, `fhir_r4.fhir_patient.birth_date`) plus three `/api/rules` auto-tagging rules (`birth_date`, `death`, `anchor_year` over PascalCase `filters.objects: ["Column"]`).
- Attaching `PII` triggers Auto Ontology's `withhold_pii_column_values()`, which immediately sets `sample_values = NULL` on `catalog_column` and deletes/re-embeds `SAMPLE_VALUES_MARKER` vectors in `pgvector` so raw birth/death dates never appear in schema prompts or UI previews.

### C. Least-Privilege `chartspec_readonly` Role, Ed25519 Receipts & `/ehr` Sandbox
- **Database Enforcement:** [../data/ddl/00_create_clinical_db.sql](../data/ddl/00_create_clinical_db.sql) and `ensure_readonly_postgres_role()` (`uv run chartspec governance --ensure-readonly-role --readonly-only` standalone in CI) provision `chartspec_readonly` with `SELECT`-only privileges across `mimiciv_hosp`, `mimiciv_icu`, `fhir_r4`, and `chartspec_views` plus `ALTER ROLE chartspec_readonly SET default_transaction_read_only = on`.
- **Tamper-Evident Ed25519 Receipts (`chartspec-attestation-v2`):** [../chartspec/governance/attestation.py](../chartspec/governance/attestation.py), [../chartspec/governance/signing.py](../chartspec/governance/signing.py), and Pane 3 of the UI ([../web/src/components/ProvenancePane.tsx](../web/src/components/ProvenancePane.tsx)) bind `ontology_sha256`, `sql_sha256`, `result_sha256`, `row_count`, `join_graph`, `definitions_used`, and `governance` policy state into a downloadable JSON receipt supporting optional Ed25519 asymmetric signatures (`generate_ed25519_keypair`, `sign_attestation_receipt`, `verify_attestation_signature`).
- **Offline + Live Verification (`uv run chartspec verify-receipt <file> [--pubkey <pub.pem>] [--require-signature] [--reexecute]`):** Validates SHA-256 digests (supporting both V8 `JSON.stringify` integer-float normalization and Python sorted-key canonical JSON), verifies Ed25519 signatures (preserving backward compatibility for unsigned `v1`/`v2` receipts when `--require-signature` is unset), inspects the SQL AST with SQLGlot to block DDL/DML or raw PHI projection, and optionally re-executes `sql_code` read-only.
- **Sanitized Read-Only `/ehr` Sandbox:** [../scripts/generate_ehr_demo_fixtures.py](../scripts/generate_ehr_demo_fixtures.py) exports all `100` patients (`275` admissions, `140` ICU stays, `83` Sepsis-3 stays, `26` ICD sepsis stays, `48` KDIGO AKI stays, `52` vasopressor stays) strictly over `chartspec_readonly` into [../web/src/data/ehrDemoCharts.json](../web/src/data/ehrDemoCharts.json) with `dod`, `birth_date`, and `deathtime` redacted as `"[PHI REDACTED]"`, powering `/api/ehr` ([../web/src/app/api/ehr/route.ts](../web/src/app/api/ehr/route.ts)) and `/ehr` ([../web/src/components/EhrChartExplorer.tsx](../web/src/components/EhrChartExplorer.tsx)) for EHR Computer-Use Agents.

---

## 6. Zero-Docker SQL Linter, Drift Guardrail, Pack Scaffolder & Live Postgres 17 CI

Implemented in [../chartspec/drift/linter.py](../chartspec/drift/linter.py), [../chartspec/drift/detector.py](../chartspec/drift/detector.py), [../chartspec/drift/contracts.py](../chartspec/drift/contracts.py), [../chartspec/ontology/scaffold.py](../chartspec/ontology/scaffold.py), and [../ontology/clinical_contracts.yaml](../ontology/clinical_contracts.yaml), and executed in [../.github/workflows/ontology-guardrail.yml](../.github/workflows/ontology-guardrail.yml):

1. **Zero-Docker Clinical SQL Linter (`linter.py` — `chartspec lint`):**
   - Statically inspects arbitrary PostgreSQL `SELECT` / `WITH` queries or `.sql` files (`-` for stdin) via SQLGlot against 11 clinical rules (`UNIT-001`..`UNIT-003`, `CLIN-001`..`CLIN-003`, `GRAIN-001`..`GRAIN-003`, `PHI-001` with `--no-strict-phi`, and `SAFETY-001`), emitting human text, JSON, or **SARIF 2.1.0** (`--sarif`). All `14` certified SQL attributes pass with `0` errors and `0` warnings.
2. **DDL Schema-Drift Guardrail (`detector.py` — `chartspec drift`):**
   - Parses `data/ddl/{mimiciv_hosp,mimiciv_icu,fhir_r4}.sql` (`38` tables) with SQLGlot (`postgres` dialect) to build an authoritative schema catalog and qualifies references across all `22` certified Terms, `8` cross-schema Semantic FKs, all certified SQL Attributes, and all `75` benchmark gold queries in `<1 second`.
3. **Static Clinical AST Contracts & Pack Scaffolder (`contracts.py` & `scaffold.py`):**
   - Enforces structural safety rules on every SQL attribute AST, while `uv run chartspec init-pack <name>` scaffolds modular `.spec.yaml`, `.contracts.yaml`, and `pytest` files that pass `load_clinical_pack`, `check_clinical_contracts`, and `lint_clinical_sql` out of the box.
4. **Live PostgreSQL 17 Integration CI & ChartSpec-Bench v1 (`--check-live-db`, `chartspec bench`):**
   - On `push` to `main` and `workflow_dispatch`, GitHub Actions boots a `postgres:17` service container, seeds MIMIC-IV + FHIR Demo data (`chartspec seed --drop`), provisions `chartspec_readonly` (`chartspec governance --ensure-readonly-role --readonly-only`), runs `pytest -v -m live_postgres`, executes all `14` live attribute bounds + `3` relational invariants (`chartspec drift --check-live-db --check-contracts --pack sepsis3_sofa`), materializes & benchmarks all `14` views (`chartspec materialize --benchmark`), and verifies the `100/100` [ChartSpec-Bench v1](BENCHMARK.md) live oracle baseline (`chartspec bench --adapter oracle`).
