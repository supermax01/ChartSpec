---
name: Clinical Ontology Pack Proposal
about: Propose a new modular clinical ontology pack under ontology/packs/ or a new certified SQL attribute
title: "[Clinical Pack] "
labels: ["clinical-ontology", "enhancement"]
---

> **Clinical Data Policy:** Only reference open-access MIMIC-IV Clinical Database Demo v2.2 (`100` patients / `140` ICU stays), MIMIC-IV FHIR Demo v2.1.0, or synthetic schemas. Never include real patient PHI or credentialed PhysioNet records.

## Clinical Domain & Consensus Reference

- **Proposed Pack Name:** `ontology/packs/<pack_name>.spec.yaml`
- **Clinical Domain:** (e.g., ARDS Berlin Criteria, Sepsis-3 SOFA, KDIGO AKI, Glycemic Control, Mechanical Ventilation Weaning)
- **Primary Peer-Reviewed Reference(s):** (e.g., Singer & Seymour et al., *JAMA* 2016; KDIGO 2012 Clinical Practice Guideline)

## Proposed Certified Terms or SQL Attributes

| Attribute / Term Name | Target Table | `grain_key` | Expected Unit(s) | Summary of Clinical Logic |
|---|---|---|---|---|
| `example_metric_name` | `mimiciv_icu.icustays` | `[stay_id]` | `mmHg` / boolean | Brief description |

## Silent Clinical SQL Traps Prevented

List the silent errors naive LLM SQL queries make on this phenotype:

1. **Unit Admixture / Scaling:** (e.g., `%` vs fraction `0.21..1.0` for `FiO2`, `mg` vs `ml` in `inputevents`, `units/hour` vs `mcg/kg/min`)
2. **Causal Temporal Window & Baseline Joins:** (e.g., joining `labevents` on `subject_id` rather than `hadm_id` so pre-admission baselines where `hadm_id IS NULL` are preserved)
3. **Entity Grain & Fan-Out Prevention:** (e.g., stay-level pre-aggregation before joining multi-row event tables; handling multi-stay patients or multi-ED admissions)
4. **Physiological Artifact Filtering:** (e.g., filtering negative or impossible monitor spikes such as `MAP BETWEEN 1 AND 300`)

## Proposed AST & Live Data Contracts (`ontology/clinical_contracts.yaml`)

- **Static AST Invariants:** Required tables, required unit-normalization literals/functions, forbidden joins (e.g., forbidding `hadm_id` join on `labevents` or forbidding co-joined M:N event tables).
- **Live PostgreSQL Bounds:** Expected row-count bounds on the 140-stay demo cohort, physiological `[min, max]` column bounds, and `COUNT(*) == COUNT(DISTINCT grain_key)` verification.
