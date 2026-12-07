# Security, Clinical Data Privacy & Attestation Policy

ChartSpec is designed for healthcare analytics and clinical decision-support environments where **patient privacy, read-only database isolation, and tamper-evident auditability** are mandatory.

---

## 1. Responsible Vulnerability Disclosure

**Please do NOT report security vulnerabilities or potential PHI exposure vectors through public GitHub issues or pull requests.**

To report a security vulnerability privately:
1. Open a private vulnerability report via GitHub's **Security -> Report a vulnerability** advisory tab on this repository.
2. Include affected component paths (e.g., `chartspec/governance/`, `services/model_gateway/`, `web/src/app/api/`), reproduction steps on synthetic or open-access demo data, and potential impact.
3. Maintainers will acknowledge receipt within **48 hours**, provide a remediation timeline within **5 business days**, and coordinate credit upon patched release.

---

## 2. Clinical Data & PhysioNet Data Use Agreement (DUA) Rules

1. **Zero Real PHI in Issues, PRs, Tests, or Fixtures:**
   - Never commit, paste, or upload real Protected Health Information (PHI), institutional EHR screenshots, or patient identifiers under HIPAA / GDPR.
2. **Credentialed PhysioNet Datasets Must Never Be Committed:**
   - ChartSpec exclusively downloads and tests against the **open-access** [MIMIC-IV Clinical Database Demo v2.2](https://physionet.org/content/mimic-iv-demo/2.2/) (`100` de-identified patients) and [MIMIC-IV Clinical Database Demo on FHIR v2.1.0](https://physionet.org/content/mimic-iv-fhir-demo/2.1.0/) under the **ODbL-1.0** license (`data/raw/` is git-ignored).
   - If you run ChartSpec internally against the **full credentialed MIMIC-IV** dataset or hospital EHR data, you are bound by the PhysioNet Credentialed Health Data Use Agreement (DUA) and institutional IRB policies: **never paste credentialed patient rows, cell values, or exported receipts containing row payloads into public GitHub issues or pull requests.**
3. **API Keys & Bootstrap Secrets:**
   - Never commit `.env` files or real `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY` tokens.
   - `services/model_gateway/app.py` rejects placeholder markers (`your-openai-key`, `your-anthropic-key`, `your-gemini-key`, `change-me`), and `.env.example` contains local-only development defaults that must be rotated before any shared deployment.

---

## 3. Built-In Technical Safeguards

### A. Least-Privilege `chartspec_readonly` PostgreSQL Role
Defined in [data/ddl/00_create_clinical_db.sql](data/ddl/00_create_clinical_db.sql) and enforced idempotently via `uv run chartspec governance --ensure-readonly-role` ([chartspec/governance/zones_and_pii.py](chartspec/governance/zones_and_pii.py)):
- Grants **only** `CONNECT` on `chartspec_clinical` and `USAGE` + `SELECT` across `mimiciv_hosp`, `mimiciv_icu`, and `fhir_r4`.
- Revokes `CREATE ON SCHEMA public` and sets `ALTER ROLE chartspec_readonly SET default_transaction_read_only = on`.
- Any `INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, or `CREATE TABLE` attempt is rejected at both the PostgreSQL transaction layer (`ReadOnlySqlTransaction`) and privilege layer (`InsufficientPrivilege`).

### B. Automated PII/PHI Sample & pgvector Withholding
Configured declaratively in [ontology/governance.spec.yaml](ontology/governance.spec.yaml) and applied via `uv run chartspec governance`:
- Partitions the 38-table clinical catalog into **3 Semantic Zones** (`ICU Clinical Core`, `FHIR R4 Interoperability`, `Hospital Administrative & Billing`) so non-admin users and service accounts can be scoped strictly to authorized zones.
- Attaches Auto Ontology's system-protected `PII` tag and `PHI-Quasi-Identifier` tag (plus `/api/rules` auto-tagging rules for `birth_date`, `death`, and `anchor_year`) to sensitive temporal/demographic columns (`mimiciv_hosp.patients.dod`, `mimiciv_hosp.admissions.deathtime`, `fhir_r4.fhir_patient.birth_date`).
- Attaching `PII` invokes `withhold_pii_column_values()` inside Auto Ontology, nulling `sample_values` in the relational catalog and scrubbing sample-value embeddings from `pgvector` (`halfvec(2048)`) so raw patient dates are never leaked into LLM retrieval prompts.

### C. SQLGlot PHI Projection Firewall & Tamper-Evident Attestation Receipts
Every cohort result exported from the 3-Pane Clinical Verification Workspace ([web/src/components/ProvenancePane.tsx](web/src/components/ProvenancePane.tsx)) or built via [chartspec/governance/attestation.py](chartspec/governance/attestation.py) produces a signed JSON receipt (`chartspec-attestation-v1` / `chartspec-attestation-v2`) binding:
- `ontology_sha256` (cross-checked against [ontology/provenance_receipt.json](ontology/provenance_receipt.json))
- `sql_sha256` (`SHA-256` over exact executed PostgreSQL query text)
- `result_sha256` (`SHA-256` over canonical serialized result rows and `row_count`)
- `governance` metadata (`active_zones`, `pii_columns_withheld`, `execution_role: "chartspec_readonly"`, `approved_phi_columns`)

You can verify any receipt offline — or re-execute its SQL inside a strictly read-only transaction to prove bit-exact reproducibility — using the unified CLI:

```bash
# Offline cryptographic + SQLGlot read-only & PHI projection audit
uv run chartspec verify-receipt chartspec-attestation-1234abcd.json \
  --provenance-receipt ontology/provenance_receipt.json

# Full audit + live read-only PostgreSQL re-execution parity check
uv run chartspec verify-receipt chartspec-attestation-1234abcd.json --reexecute
```

During verification, `detect_unapproved_phi_columns()` parses `sql_code` with SQLGlot (`postgres` dialect) to block:
1. Any non-`SELECT` or multi-statement DDL/DML payload.
2. Direct projections, aliases, casts, string formatting, or `SELECT *` wildcards exposing restricted PHI columns (`dod`, `birth_date`, `deathtime`, `anchor_year`, `anchor_year_group`, `ssn`, `mrn`, `patient_name`, `phone`, `email`, `address`), while permitting de-identified clinical endpoints (such as boolean 28-day mortality `(p.dod IS NOT NULL AND p.dod <= i.intime + INTERVAL '28 days')`).
