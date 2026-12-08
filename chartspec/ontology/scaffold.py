"""Modular clinical ontology pack scaffolder for ChartSpec."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml


def _normalize_pack_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", (name or "").strip().lower()).strip("_")
    if not slug or not slug.isidentifier() or slug[0].isdigit():
        raise ValueError(
            f"Invalid clinical pack name {name!r}; expected a valid identifier slug "
            "(e.g. 'cardiac_biomarkers', 'aki_staging')."
        )
    return slug


def _build_starter_spec(slug: str, title: str, domain: str) -> dict[str, Any]:
    attr_name = f"{slug}_icu_stay_baseline"
    term_name = f"{title} Cohort Anchor"
    return {
        "version": "1.0.0",
        "pack_name": f"ChartSpec {title} ({domain}) Modular Pack",
        "database_name": "chartspec_clinical",
        "domain": domain,
        "description": (
            f"Modular clinical ontology add-on pack for {domain}, scaffolded by ChartSpec. "
            "Anchors cohort metrics at strict 1-row-per-stay_id grain on mimiciv_icu.icustays."
        ),
        "terms": [
            {
                "name": term_name,
                "target_table": "mimiciv_icu.icustays",
                "grain": "1 row per stay_id",
                "certified": True,
                "description": (
                    f"Starter clinical term for {domain} anchored at strict ICU stay_id grain."
                ),
                "synonyms": [slug, domain.lower()],
                "columns": [
                    {
                        "name": "stay_id",
                        "description": "Unique ICU stay identifier (1 row per stay_id).",
                    }
                ],
            }
        ],
        "sql_attributes": [
            {
                "name": attr_name,
                "term_name": term_name,
                "target_table": "mimiciv_icu.icustays",
                "grain_key": ["stay_id"],
                "certified": True,
                "description": (
                    f"Starter certified SQL attribute for {domain} at strict 1-row-per-stay_id "
                    "grain on mimiciv_icu.icustays."
                ),
                "expression": (
                    "SELECT i.stay_id,\n"
                    "       i.subject_id,\n"
                    "       i.hadm_id,\n"
                    "       i.intime,\n"
                    "       i.outtime,\n"
                    "       ROUND(i.los::numeric, 2) AS icu_los_days\n"
                    "FROM mimiciv_icu.icustays i\n"
                    "ORDER BY i.stay_id\n"
                ),
            }
        ],
    }


def _build_starter_contracts(slug: str, domain: str) -> dict[str, Any]:
    attr_name = f"{slug}_icu_stay_baseline"
    return {
        "version": "1.0.0",
        "description": f"Declarative clinical AST contracts for {domain} ({slug}).",
        "global_invariants": {
            "require_non_empty_grain_key": True,
            "require_grain_key_in_outer_projection": True,
            "require_certified_flag": True,
            "forbid_outer_select_star": True,
            "require_readonly_select_ast": True,
            "forbid_nan_or_infinity_live": True,
        },
        "ast_contracts": [
            {
                "attribute": attr_name,
                "optional": False,
                "grain_key": ["stay_id"],
                "rationale": (
                    f"Starter contract enforcing mimiciv_icu.icustays stay_id grain for {domain}."
                ),
                "must_reference_tables": ["mimiciv_icu.icustays"],
            }
        ],
    }


def _build_starter_test(slug: str, domain: str) -> str:
    return f'''"""Automated validation tests for the {slug} ({domain}) clinical ontology pack."""

from __future__ import annotations

from pathlib import Path

from chartspec.drift.contracts import check_clinical_contracts
from chartspec.drift.linter import lint_clinical_sql
from chartspec.ontology.pack import load_clinical_pack, validate_pack_sql_syntax

PACK_DIR = Path(__file__).resolve().parent
SPEC_PATH = PACK_DIR / "{slug}.spec.yaml"
CONTRACTS_PATH = PACK_DIR / "{slug}.contracts.yaml"


def test_{slug}_pack_loads_and_passes_contracts_and_linter() -> None:
    pack = load_clinical_pack(SPEC_PATH)
    assert pack["sql_attributes"], "Pack must define at least one certified sql_attribute"
    assert validate_pack_sql_syntax(pack) == []

    contracts_report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert contracts_report["status"] == "ok", contracts_report["findings"]

    for attr in pack["sql_attributes"]:
        lint_report = lint_clinical_sql(attr["expression"], source=attr["name"])
        assert lint_report.passed, lint_report.to_text()
'''


def scaffold_clinical_pack(
    name: str,
    domain: str,
    output_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[str, Path]:
    """Scaffold `<name>.spec.yaml`, `<name>.contracts.yaml`, and `test_<name>_pack.py`."""
    slug = _normalize_pack_slug(name)
    domain_clean = (domain or "").strip()
    if not domain_clean:
        raise ValueError("domain must be a non-empty string")

    out_dir = Path(output_dir)
    spec_path = out_dir / f"{slug}.spec.yaml"
    contracts_path = out_dir / f"{slug}.contracts.yaml"
    test_path = out_dir / f"test_{slug}_pack.py"

    targets = [spec_path, contracts_path, test_path]
    if not overwrite:
        existing = [p for p in targets if p.exists()]
        if existing:
            joined = ", ".join(str(p) for p in existing)
            raise FileExistsError(
                f"Refusing to overwrite existing scaffold file(s) without overwrite=True: {joined}"
            )

    out_dir.mkdir(parents=True, exist_ok=True)
    title = " ".join(part.capitalize() for part in slug.split("_"))

    spec_data = _build_starter_spec(slug, title, domain_clean)
    contracts_data = _build_starter_contracts(slug, domain_clean)
    test_source = _build_starter_test(slug, domain_clean)

    spec_path.write_text(
        yaml.safe_dump(spec_data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    contracts_path.write_text(
        yaml.safe_dump(contracts_data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    test_path.write_text(test_source, encoding="utf-8")

    return {
        "spec": spec_path,
        "contracts": contracts_path,
        "test": test_path,
    }
