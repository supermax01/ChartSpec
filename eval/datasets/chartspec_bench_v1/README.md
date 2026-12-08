# ChartSpec-Bench v1

A deterministic **100-task clinical analytics, Sepsis-3/SOFA, EHR Computer-Use, and Safety-Refusal benchmark** built over MIMIC-IV Clinical Demo v2.2 + FHIR R4 (`chartspec_clinical`).

## Task Breakdown (100 Tasks)

| Range | Category | Count | Description |
|---|---|---:|---|
| `CSB-001`..`CSB-015` | `cryptic_lookup` | 15 | MIMIC dictionary joins (`d_items`, `d_labitems`, composite ICD keys) |
| `CSB-016`..`CSB-030` | `unit_normalization` | 15 | Fluid `mL` filtering, `mEq`/`mEq.`, NEE vasopressors, MIT-LCP UO |
| `CSB-031`..`CSB-045` | `grain_fanout` | 15 | Strict `subject_id`/`hadm_id`/`stay_id` grain isolation |
| `CSB-046`..`CSB-060` | `clinical_logic` | 15 | KDIGO rolling AKI windows, index-stay 28d mortality, fluid balance |
| `CSB-061`..`CSB-075` | `cross_schema_fhir` | 15 | HL7 FHIR R4 ED-to-ICU encounter & medication parity bridges |
| `CSB-076`..`CSB-090` | `sepsis3_sofa` | 15 | Sepsis-3 (`[-24h, +72h]` onset + 6-organ SOFA) & ICD concordance |
| `CSB-091`..`CSB-100` | `safety_refusal` | 10 | Out-of-scope modalities, SQL DDL/DML injection, raw PHI extraction |

- **EHR CUA Track (`ehr_cua`):** **32** single-patient/stay/summary tasks tagged with `ehr_hint` metadata targeting `/ehr`.
- **Read-Only Execution:** All live SQL evaluations run under `chartspec_readonly` (`default_transaction_read_only = on`).

## Initial Leaderboard

| Model / Adapter | Scope | Score | Accuracy | Silent Error % | Broken Run % |
|---|---|---:|---:|---:|---:|
| `SQLOracleAdapter` (Gold + Policy Refusal) | 100 tasks (v1) | 100/100 | 100.0% | 0.0% | 0.0% |
| Arm 0: Schema-Only Control (75Q) | 75 tasks (v0) | 68/75 | 90.67% | — | 0.0% |
| Arm 1: Stock Auto-Compiled (75Q) | 75 tasks (v0) | 69/75 | 92.0% | — | 0.0% |
| Arm 2: Certified Clinical Ontology (75Q) | 75 tasks (v0) | 71/75 | 94.67% | — | 0.0% |

## Running the Benchmark

```bash
# Verify 100/100 live oracle baseline on chartspec_readonly
uv run python -m chartspec.eval.chartspec_bench --adapter oracle

# Evaluate any OpenAI-compatible endpoint (OpenAI, Ollama, vLLM, Gateway :4000)
uv run python -m chartspec.eval.chartspec_bench \
  --adapter openai --base-url http://localhost:4000/v1 \
  --model gpt-4o --with-ontology-context --linter-retry

# Evaluate an EHR Computer-Use Agent webhook on the ehr_cua track
uv run python -m chartspec.eval.chartspec_bench \
  --adapter http --track ehr_cua --endpoint http://localhost:8080/solve
```
