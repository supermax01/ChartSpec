"""Tests for ChartSpec CI Schema-Drift & Metric Governance Guardrail."""

from __future__ import annotations

import shutil
from pathlib import Path

from chartspec.drift.detector import check_drift, render_drift_markdown

ROOT_DIR = Path(__file__).resolve().parent.parent
DDL_DIR = ROOT_DIR / "data" / "ddl"
SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"


def test_clean_repo_passes_drift_check():
    ddl_paths = [
        DDL_DIR / "mimiciv_hosp.sql",
        DDL_DIR / "mimiciv_icu.sql",
        DDL_DIR / "fhir_r4.sql",
    ]
    report = check_drift(ddl_paths, SPEC_PATH)
    assert report["status"] == "ok", report["findings"]
    assert report["findings"] == []
    assert report["checked_terms"] == 22
    assert report["checked_fks"] == 8
    assert report["checked_sql_attributes"] == 10
    assert "match the DDL cleanly" in render_drift_markdown(report)


def test_simulated_breaking_migration_catches_impacted_metrics(tmp_path: Path):
    for name in ("mimiciv_hosp.sql", "mimiciv_icu.sql", "fhir_r4.sql"):
        shutil.copy2(DDL_DIR / name, tmp_path / name)

    icu_sql = (tmp_path / "mimiciv_icu.sql").read_text(encoding="utf-8")
    # Simulate breaking migration: rename stay_id on icustays & drop amountuom on inputevents
    icu_sql = icu_sql.replace(
        "    stay_id INTEGER NOT NULL,\n",
        "    icu_stay_id INTEGER NOT NULL,\n",
        1,
    )
    icu_sql = icu_sql.replace("    amountuom VARCHAR(20),\n", "")
    (tmp_path / "mimiciv_icu.sql").write_text(icu_sql, encoding="utf-8")

    report = check_drift(
        [tmp_path / "mimiciv_hosp.sql", tmp_path / "mimiciv_icu.sql", tmp_path / "fhir_r4.sql"],
        SPEC_PATH,
    )
    assert report["status"] == "drift_detected"
    assert len(report["findings"]) > 0
    assert "first_24h_net_fluid_balance_ml" in report["impacted_sql_attributes"]
    codes = {f["code"] for f in report["findings"]}
    assert "MISSING_COLUMN" in codes
    assert "BROKEN_SEMANTIC_FK" in codes
    md = render_drift_markdown(report)
    assert "Breaking Drift Findings" in md
    assert "first_24h_net_fluid_balance_ml" in md
