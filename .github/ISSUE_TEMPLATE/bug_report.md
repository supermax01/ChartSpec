---
name: Bug Report
about: Report a silent clinical SQL discrepancy, ontology drift issue, CLI bug, or UI defect
title: "[Bug] "
labels: ["bug"]
---

> **Clinical Data & Security Reminder:** Never paste real Protected Health Information (PHI), credentialed full MIMIC-IV rows (outside the open-access 100-patient MIMIC-IV Demo v2.2 / FHIR Demo v2.1.0), or `.env` API keys into GitHub issues. See `SECURITY.md`.

## Summary

A concise description of the bug or silent clinical SQL discrepancy.

## Affected Component

- [ ] Base Clinical Ontology Pack (`ontology/clinical_pack.spec.yaml`)
- [ ] Modular Add-on Pack (`ontology/packs/*.spec.yaml`)
- [ ] Governance, Semantic Zones, PII Withholding, or Attestation (`chartspec/governance/`)
- [ ] HL7 SQL-on-FHIR v2.0 Compiler or Flattening Bridge (`chartspec/fhir_bridge/`)
- [ ] Drift Detector & Clinical Contracts (`chartspec/drift/`, `ontology/clinical_contracts.yaml`)
- [ ] Model Gateway (`services/model_gateway/app.py`)
- [ ] 3-Pane Clinical Verification Workspace (`web/`)
- [ ] Unified `chartspec` CLI (`chartspec/cli.py`)
- [ ] 75-Question 3-Arm Benchmark (`eval/`)

## Reproduction Steps

1. Run `uv run chartspec doctor`
2. Execute command or SQL query:
   ```bash
   # exact command or query on open-access chartspec_clinical demo DB
   ```
3. Observe result vs. expected clinical/technical behavior.

## Expected Clinical / System Behavior

Describe the expected grain, unit normalization, temporal window, or API response (cite clinical consensus criteria such as Sepsis-3, KDIGO 2012, or LOINC/FHIR R4 where applicable).

## Actual Output / Logs

```text
Paste sanitized stack trace, SQL query, or open-access demo row counts here.
```

## `chartspec doctor` Output

```text
Paste output of `uv run chartspec doctor` (ensure zero API keys are included).
```
