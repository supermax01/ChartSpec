# Changelog

All notable changes to ChartSpec are documented in this file.

## [0.2.0] - 2026-12-08

### Added
- **Standalone Zero-Docker Clinical SQL Linter (`chartspec lint`):**
  - Added [chartspec/drift/linter.py](chartspec/drift/linter.py) with 11 SQLGlot AST clinical safety rules (`UNIT-001`..`UNIT-003`, `CLIN-001`..`CLIN-003`, `GRAIN-001`..`GRAIN-003`, `PHI-001` with `--no-strict-phi`, and `SAFETY-001`).
  - Added `chartspec lint <target|-> [--sarif] [--json] [--no-strict-phi]` outputting human text, JSON, or SARIF 2.1.0 diagnostics.
- **Materialized Certified Clinical Views (`chartspec materialize`):**
  - Added [chartspec/ontology/materializer.py](chartspec/ontology/materializer.py) compiling and materializing all 14 certified SQL attributes (`11` base + `3` `sepsis3_sofa`) into `chartspec_views.<attr_name>` with unique `grain_key` indexes and `chartspec_readonly` grants.
  - Measured `41.03x` aggregate speedup across all 14 views (`240.358 ms -> 5.858 ms`) and `192.62x` speedup on `sepsis3_physiological_vs_icd_cohort` (`110.952 ms -> 0.576 ms`).
  - Added `chartspec materialize [--pack ...] [--schema ...] [--benchmark] [--dry-run] [--json]`.
- **Ed25519 Asymmetric Receipt Signing & Verification:**
  - Added [chartspec/governance/signing.py](chartspec/governance/signing.py) (`generate_ed25519_keypair`, `canonical_receipt_signing_payload`, `sign_attestation_receipt`, `verify_attestation_signature`).
  - Extended `verify_attestation_receipt()` and `chartspec verify-receipt` with `--pubkey <pem>` and `--require-signature` while maintaining backward compatibility for unsigned `v1`/`v2` receipts.
  - Added `--readonly-only` on `chartspec governance` for standalone PostgreSQL role provisioning without an Auto Ontology server.
- **Modular Clinical Pack Scaffolder (`chartspec init-pack`):**
  - Added [chartspec/ontology/scaffold.py](chartspec/ontology/scaffold.py) and `chartspec init-pack <name> [--domain ...] [--output-dir ...] [--overwrite] [--json]` generating starter `.spec.yaml`, `.contracts.yaml`, and `pytest` files.
- **ChartSpec-Bench v1 & Pluggable Runner (`chartspec bench`):**
  - Added [eval/datasets/chartspec_bench_v1/](eval/datasets/chartspec_bench_v1/) (`100` tasks: `75` core + `15` Sepsis-3/SOFA + `10` safety/PHI refusal; `32` `ehr_cua` tasks) and [chartspec/eval/chartspec_bench.py](chartspec/eval/chartspec_bench.py) (`SQLOracleAdapter`, `OpenAICompatibleSQLAdapter`, `HttpAgentAdapter`, offline `score_predictions`).
  - Added `chartspec bench` CLI subcommand and [docs/BENCHMARK.md](docs/BENCHMARK.md).
- **Read-Only `/ehr` Chart Sandbox & `/api/ehr`:**
  - Added [scripts/generate_ehr_demo_fixtures.py](scripts/generate_ehr_demo_fixtures.py) generating sanitized [web/src/data/ehrDemoCharts.json](web/src/data/ehrDemoCharts.json) via `chartspec_readonly` (`100` patients, `275` admissions, `140` ICU stays, `83` Sepsis-3 stays, `[PHI REDACTED]` dates).
  - Added [web/src/app/api/ehr/route.ts](web/src/app/api/ehr/route.ts) and [web/src/app/ehr/page.tsx](web/src/app/ehr/page.tsx) with stable `data-testid` hooks for EHR Computer-Use Agents.
- **Universal OpenAI-Compatible Gateway Routing & Live Postgres 17 CI:**
  - Extended [services/model_gateway/app.py](services/model_gateway/app.py) with split `OPENAI_CHAT_*` / `OPENAI_EMBED_*` routing, keyless local Ollama/vLLM support, JSONL disk-backed `EmbeddingLRUCache` (`EMBED_CACHE_PATH`), and expanded `/health` telemetry.
  - Added `live-postgres-integration` job on `postgres:17` in [.github/workflows/ontology-guardrail.yml](.github/workflows/ontology-guardrail.yml) plus `chartspec lint` self-check on PRs.

### Changed
- Bumped package and CLI version from `0.1.0` to `0.2.0` (`12` CLI subcommands total).
- Updated [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [README.md](README.md) with materialized views, zero-Docker SQL linting, Ed25519 signing, universal OpenAI gateway routing, and ChartSpec-Bench v1.

## [0.1.0] - 2026-12-07

### Added
- Initial ChartSpec release on NVIDIA Auto Ontology (`clinical_pack.spec.yaml` with `22` Terms, `207` ColumnAttributes, `8` Semantic FKs, `11` certified SQL Attributes, plus modular `sepsis3_sofa` pack).
- HL7 SQL-on-FHIR v2.0 `JSONB` PostgreSQL 17 compiler (`chartspec compile-fhir`) verified at `33,207/33,207` row parity.
- Semantic Zones, PII/PHI `pgvector` sample withholding, `chartspec_readonly` role, and SHA-256 `chartspec-attestation-v2` receipts.
- 3-Pane Clinical Verification Workspace (`web/`) and Model Gateway (`services/model_gateway/app.py`).
- SQLGlot 38-table DDL drift detector, 14 clinical AST contracts + live data invariants, and 75-question 3-arm benchmark (`71/75` / `94.67%` vs `68/75` control).
