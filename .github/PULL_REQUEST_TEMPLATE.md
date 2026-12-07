## Summary

Briefly describe what this pull request changes and why.

## Clinical Safety, Grain & Contract Checklist

*(Check all items that apply; mark N/A if your PR does not touch ontology packs, SQL, or FHIR views.)*

- [ ] **No Real PHI or Secrets:** Confirmed zero real patient PHI, zero credentialed PhysioNet rows (only open-access 100-patient MIMIC-IV Demo v2.2 / FHIR Demo v2.1.0), and zero API keys or `.env` values are committed.
- [ ] **Explicit `grain_key` Uniqueness:** Every added or modified `sql_attributes` entry declares an explicit non-empty `grain_key` (e.g., `[stay_id]` or `[subject_id]`) and satisfies `COUNT(*) == COUNT(DISTINCT grain_key)` on `chartspec_clinical`.
- [ ] **Clinical Unit & Dictionary Safety:** Verified case-insensitive unit filters (e.g., `LOWER(amountuom) = 'ml'`), composite ICD joins `(icd_code, icd_version)`, separate `d_items` vs `d_labitems` dictionaries, and physiological artifact bounds.
- [ ] **Causal Baseline & Multi-Encounter Joins:** Verified pre-admission `labevents` baselines join on `subject_id` (not `hadm_id`), and FHIR R4 ED-to-ICU bridges deduplicate multi-ED admissions cleanly.
- [ ] **Declarative Clinical Contracts Updated:** Added or updated corresponding static AST and live Postgres bounds in `ontology/clinical_contracts.yaml`.
- [ ] **Governance & PHI Projection Policy:** Confirmed attested queries run read-only (`SELECT` only) and project zero unapproved restricted PHI columns (`dod`, `birth_date`, `deathtime`, `anchor_year`).

## Verification Executed

- [ ] `uv run ruff check chartspec/ scripts/ services/ tests/` (`0` errors)
- [ ] `uv run pytest -v` (all offline + live Postgres tests passing)
- [ ] `uv run chartspec drift --check-contracts` (and `--check-live-db` if Postgres is running)
- [ ] `cd web && npm run build` (if `web/` or `demoPresets.json` changed)
