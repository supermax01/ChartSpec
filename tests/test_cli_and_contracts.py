"""Unit & live Postgres tests for the unified `chartspec` CLI and Clinical Data Contracts."""

from __future__ import annotations

import copy
import io
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from chartspec.cli import CHARTSPEC_VERSION, build_parser, main
from chartspec.drift.contracts import (
    check_clinical_contracts,
    load_clinical_contracts,
    render_contracts_markdown,
)
from chartspec.ontology.pack import load_clinical_pack
from scripts.seed_clinical_db import _default_db_url

ROOT_DIR = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"
CONTRACTS_PATH = ROOT_DIR / "ontology" / "clinical_contracts.yaml"


def _find_attr(pack: dict[str, Any], name: str) -> dict[str, Any]:
    for attr in pack["sql_attributes"]:
        if attr["name"] == name:
            return attr
    raise KeyError(name)


def test_cli_registers_all_twelve_subcommands_and_offline_doctor(capsys):
    assert CHARTSPEC_VERSION == "0.2.0"
    parser = build_parser()
    subparsers_actions = [
        action for action in parser._actions if hasattr(action, "_name_parser_map")
    ]
    assert len(subparsers_actions) == 1
    registered = set(subparsers_actions[0]._name_parser_map.keys())
    assert registered == {
        "doctor",
        "seed",
        "apply",
        "governance",
        "export",
        "drift",
        "verify-receipt",
        "compile-fhir",
        "lint",
        "materialize",
        "bench",
        "init-pack",
    }

    with pytest.raises(SystemExit) as exc_ver:
        main(["--version"])
    assert exc_ver.value.code == 0
    assert "chartspec 0.2.0" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc_help:
        main(["--help"])
    assert exc_help.value.code == 0
    help_text = capsys.readouterr().out
    for cmd in registered:
        assert cmd in help_text

    rc = main(["doctor", "--offline", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["version"] == "0.2.0"
    assert payload["offline"] is True
    assert payload["checks"]["local_ontology_pack"]["ok"] is True
    assert payload["checks"]["local_ontology_pack"]["terms"] == 22
    assert payload["checks"]["local_ontology_pack"]["sql_attributes"] == 11


def test_cli_drift_check_contracts_writes_json_and_markdown(tmp_path: Path, capsys):
    json_out = tmp_path / "drift.json"
    md_out = tmp_path / "drift.md"
    rc = main(
        [
            "drift",
            "--check-contracts",
            "--json-out",
            str(json_out),
            "--markdown-out",
            str(md_out),
        ]
    )
    assert rc == 0
    out_text = capsys.readouterr().out
    assert "ChartSpec Ontology Schema-Drift Guardrail" in out_text
    assert "ChartSpec Clinical Data Contracts" in out_text

    saved_json = json.loads(json_out.read_text(encoding="utf-8"))
    assert saved_json["status"] == "ok"
    assert saved_json["contracts"]["status"] == "ok"
    assert saved_json["contracts"]["checked_ast_contracts"] >= 11
    assert "All declarative clinical AST and data contracts passed cleanly." in md_out.read_text(
        encoding="utf-8"
    )


def test_cli_lazy_delegation_matches_cross_lane_signatures(monkeypatch, tmp_path: Path, capsys):
    captured: dict[str, dict[str, Any]] = {}

    # 1. apply -> scripts.apply_clinical_ontology.run_apply_ontology
    import scripts.apply_clinical_ontology as apply_mod

    def fake_run_apply_ontology(
        *,
        spec_path: Path | None = None,
        extra_packs: list[str] | None = None,
        api_url: str | None = None,
        api_token: str = "",
        email: str | None = None,
        password: str | None = None,
        dry_run: bool = False,
        run_probes: bool = False,
    ) -> dict[str, Any]:
        captured["apply"] = {
            "spec_path": spec_path,
            "extra_packs": extra_packs,
            "api_url": api_url,
            "dry_run": dry_run,
            "run_probes": run_probes,
        }
        return {"status": "ok", "extra_packs": extra_packs, "dry_run": dry_run}

    monkeypatch.setattr(apply_mod, "run_apply_ontology", fake_run_apply_ontology, raising=False)
    assert main(["apply", "--pack", "sepsis3_sofa", "--dry-run"]) == 0
    assert captured["apply"]["extra_packs"] == ["sepsis3_sofa"]
    assert captured["apply"]["dry_run"] is True
    capsys.readouterr()

    # 2. governance & verify-receipt -> chartspec.governance.{zones_and_pii,attestation}
    gov_pkg = ModuleType("chartspec.governance")
    zones_mod = ModuleType("chartspec.governance.zones_and_pii")
    att_mod = ModuleType("chartspec.governance.attestation")

    def fake_run_apply_governance(
        *,
        spec_path: Path | None = None,
        api_url: str | None = None,
        api_token: str = "",
        email: str | None = None,
        password: str | None = None,
        dry_run: bool = False,
        disable_zone: str | None = None,
        enable_zone: str | None = None,
    ) -> dict[str, Any]:
        captured["governance"] = {
            "spec_path": spec_path,
            "disable_zone": disable_zone,
            "enable_zone": enable_zone,
            "dry_run": dry_run,
        }
        return {"status": "ok", "zones_applied": 3}

    def fake_verify_attestation_receipt(
        receipt_or_path: dict[str, Any] | Path,
        *,
        db_url: str | None = None,
        provenance_receipt_path: Path | None = None,
        strict_ontology_sha: bool = False,
        public_key_pem: str | None = None,
        require_signature: bool = False,
    ) -> dict[str, Any]:
        captured["verify_receipt"] = {
            "path": receipt_or_path,
            "db_url": db_url,
            "provenance_receipt_path": provenance_receipt_path,
            "strict_ontology_sha": strict_ontology_sha,
            "public_key_pem": public_key_pem,
            "require_signature": require_signature,
        }
        return {"valid": True, "schema_version": "chartspec-attestation-v1"}

    zones_mod.run_apply_governance = fake_run_apply_governance  # type: ignore[attr-defined]
    att_mod.verify_attestation_receipt = fake_verify_attestation_receipt  # type: ignore[attr-defined]
    gov_pkg.zones_and_pii = zones_mod  # type: ignore[attr-defined]
    gov_pkg.attestation = att_mod  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "chartspec.governance", gov_pkg)
    monkeypatch.setitem(sys.modules, "chartspec.governance.zones_and_pii", zones_mod)
    monkeypatch.setitem(sys.modules, "chartspec.governance.attestation", att_mod)

    assert main(["governance", "--dry-run", "--disable-zone", "FHIR R4 Interoperability"]) == 0
    assert captured["governance"]["disable_zone"] == "FHIR R4 Interoperability"
    assert captured["governance"]["dry_run"] is True
    capsys.readouterr()

    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text("{}", encoding="utf-8")
    assert (
        main(
            [
                "verify-receipt",
                str(receipt_file),
                "--reexecute",
                "--db-url",
                "postgresql://readonly@localhost:5432/chartspec_clinical",
                "--strict-ontology-sha",
                "--json",
            ]
        )
        == 0
    )
    assert captured["verify_receipt"]["path"] == receipt_file
    assert (
        captured["verify_receipt"]["db_url"]
        == "postgresql://readonly@localhost:5432/chartspec_clinical"
    )
    assert (
        captured["verify_receipt"]["provenance_receipt_path"]
        == ROOT_DIR / "ontology" / "provenance_receipt.json"
    )
    assert captured["verify_receipt"]["strict_ontology_sha"] is True
    capsys.readouterr()

    # 3. compile-fhir -> chartspec.fhir_bridge.sof_v2.compile_all_sof_v2_views
    sof_mod = ModuleType("chartspec.fhir_bridge.sof_v2")

    def fake_compile_all(
        directory: Path,
        *,
        raw_table: str = "fhir_r4.raw_fhir_resources",
        target_schema: str = "fhir_r4",
        view_kind: str = "VIEW",
    ) -> str:
        captured["compile_fhir"] = {
            "directory": directory,
            "raw_table": raw_table,
            "target_schema": target_schema,
            "view_kind": view_kind,
        }
        return "CREATE OR REPLACE MATERIALIZED VIEW fhir_r4.fhir_patient AS SELECT 1;"

    sof_mod.compile_all_sof_v2_views = fake_compile_all  # type: ignore[attr-defined]
    sof_mod.compile_viewdef_to_postgres_sql = lambda *a, **k: ""  # type: ignore[attr-defined]
    sof_mod.load_sof_v2_viewdef = lambda p: {}  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "chartspec.fhir_bridge.sof_v2", sof_mod)

    out_sql = tmp_path / "fhir_views.sql"
    assert (
        main(
            [
                "compile-fhir",
                "--view-kind",
                "MATERIALIZED VIEW",
                "--out",
                str(out_sql),
            ]
        )
        == 0
    )
    assert captured["compile_fhir"]["view_kind"] == "MATERIALIZED VIEW"
    assert "MATERIALIZED VIEW fhir_r4.fhir_patient" in out_sql.read_text(encoding="utf-8")
    capsys.readouterr()


def test_cli_verify_receipt_strict_ontology_sha_rejects_tampered_hash(
    tmp_path: Path, capsys
):
    from chartspec.governance.attestation import build_attestation_receipt

    prov_path = ROOT_DIR / "ontology" / "provenance_receipt.json"
    prov = json.loads(prov_path.read_text(encoding="utf-8"))
    valid_ont_sha = next(iter(prov["artifacts"].values()))

    valid_receipt = build_attestation_receipt(
        question="Count ICU stays",
        sql_code="SELECT COUNT(*) AS stay_count FROM mimiciv_icu.icustays",
        rows=[{"stay_count": 140}],
        ontology_sha256=valid_ont_sha,
    )
    valid_file = tmp_path / "valid_receipt.json"
    valid_file.write_text(json.dumps(valid_receipt, indent=2), encoding="utf-8")

    assert main(["verify-receipt", str(valid_file), "--strict-ontology-sha", "--json"]) == 0
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["valid"] is True
    assert ok_payload["checks"]["ontology_sha256_valid"] is True

    tampered_receipt = {**valid_receipt, "ontology_sha256": "0" * 64}
    tampered_file = tmp_path / "tampered_ont_receipt.json"
    tampered_file.write_text(json.dumps(tampered_receipt, indent=2), encoding="utf-8")

    assert main(["verify-receipt", str(tampered_file), "--strict-ontology-sha", "--json"]) == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["valid"] is False
    assert bad_payload["checks"]["ontology_sha256_valid"] is False
    assert any("ontology_sha256" in err for err in bad_payload["errors"])


def test_cli_verify_receipt_reexecute_defaults_to_readonly_db_url(
    monkeypatch, tmp_path: Path, capsys
):
    import chartspec.governance.attestation as att_mod
    from chartspec.governance.zones_and_pii import build_readonly_db_url

    monkeypatch.delenv("CLINICAL_READONLY_DB_URL", raising=False)
    expected_readonly_url = build_readonly_db_url()
    assert "chartspec_readonly:" in expected_readonly_url

    captured: dict[str, Any] = {}

    def fake_verify(
        receipt_or_path: dict[str, Any] | Path,
        *,
        db_url: str | None = None,
        provenance_receipt_path: Path | None = None,
        strict_ontology_sha: bool = False,
        public_key_pem: str | None = None,
        require_signature: bool = False,
    ) -> dict[str, Any]:
        captured["path"] = receipt_or_path
        captured["db_url"] = db_url
        captured["provenance_receipt_path"] = provenance_receipt_path
        captured["strict_ontology_sha"] = strict_ontology_sha
        captured["public_key_pem"] = public_key_pem
        captured["require_signature"] = require_signature
        return {"valid": True, "schema_version": "chartspec-attestation-v2"}

    monkeypatch.setattr(att_mod, "verify_attestation_receipt", fake_verify)

    receipt_file = tmp_path / "receipt.json"
    receipt_file.write_text("{}", encoding="utf-8")

    rc = main(["verify-receipt", str(receipt_file), "--reexecute", "--json"])
    assert rc == 0
    capsys.readouterr()
    assert captured["path"] == receipt_file
    assert captured["db_url"] == expected_readonly_url
    assert captured["provenance_receipt_path"] is None
    assert captured["strict_ontology_sha"] is False


def test_clean_clinical_pack_passes_static_ast_contracts():
    contracts = load_clinical_contracts(CONTRACTS_PATH)
    assert contracts["version"] == "1.0.0"

    pack = load_clinical_pack(SPEC_PATH)
    report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert report["status"] == "ok", report["findings"]
    assert report["findings"] == []
    assert report["checked_pack_attributes"] == 11
    assert report["checked_ast_contracts"] == 11
    assert report["skipped_optional_contracts"] == 3
    assert "All declarative clinical AST and data contracts passed cleanly." in (
        render_contracts_markdown(report)
    )


def test_ast_contracts_catch_fluid_unit_drop_and_cartesian_cojoin():
    pack = copy.deepcopy(load_clinical_pack(SPEC_PATH))
    fluid_attr = _find_attr(pack, "first_24h_net_fluid_balance_ml")
    # Silent clinical bug: co-join inputevents + outputevents directly and omit amountuom='ml'
    fluid_attr["expression"] = """
        SELECT i.stay_id,
               COALESCE(SUM(ie.amount) - SUM(oe.value), 0) AS first_24h_net_fluid_balance_ml
        FROM mimiciv_icu.icustays i
        LEFT JOIN mimiciv_icu.inputevents ie ON i.stay_id = ie.stay_id
        LEFT JOIN mimiciv_icu.outputevents oe ON i.stay_id = oe.stay_id
        GROUP BY i.stay_id
    """

    report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert report["status"] == "contracts_failed"
    codes = {f["code"] for f in report["findings"] if f["attribute"] == fluid_attr["name"]}
    assert "MISSING_REQUIRED_COLUMN" in codes
    assert "MISSING_REQUIRED_FUNCTION" in codes
    assert "MISSING_REQUIRED_LITERAL" in codes
    assert "CARTESIAN_COJOIN_FORBIDDEN" in codes


def test_ast_contracts_catch_kdigo_hadm_id_join_and_vasopressin_divisor():
    pack = copy.deepcopy(load_clinical_pack(SPEC_PATH))
    kdigo_attr = _find_attr(pack, "kdigo_creatinine_aki_flag")
    kdigo_attr["expression"] = kdigo_attr["expression"].replace(
        "ON i.subject_id = le.subject_id",
        "ON i.hadm_id = le.hadm_id",
    )

    nee_attr = _find_attr(pack, "normalized_vasopressor_nee_mcg_kg_min")
    nee_attr["expression"] = nee_attr["expression"].replace(
        "WHEN ie.itemid = 222315 THEN (ie.rate / 60.0) * 2.5",
        "WHEN ie.itemid = 222315 THEN ie.rate * 2.5",
    )

    report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert report["status"] == "contracts_failed"
    kdigo_codes = {f["code"] for f in report["findings"] if f["attribute"] == kdigo_attr["name"]}
    assert "FORBIDDEN_JOIN_COLUMN" in kdigo_codes
    assert "MISSING_REQUIRED_JOIN_COLUMN" in kdigo_codes

    nee_codes = {f["code"] for f in report["findings"] if f["attribute"] == nee_attr["name"]}
    assert "MISSING_REQUIRED_NUMERIC_LITERAL" in nee_codes


def test_ast_contracts_catch_missing_ed_distinct_on_and_missing_grain_key():
    pack = copy.deepcopy(load_clinical_pack(SPEC_PATH))
    shock_attr = _find_attr(pack, "ed_to_icu_triage_shock_index")
    shock_attr["expression"] = shock_attr["expression"].replace(
        "SELECT DISTINCT ON (fe.mimic_hadm_id)",
        "SELECT",
    )
    shock_attr["grain_key"] = []

    report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert report["status"] == "contracts_failed"
    codes = {f["code"] for f in report["findings"] if f["attribute"] == shock_attr["name"]}
    assert "MISSING_GRAIN_KEY" in codes
    assert "MISSING_DISTINCT_ON_GUARD" in codes


def test_ast_contracts_enforce_optional_sepsis3_sofa_pack_when_present():
    pack = copy.deepcopy(load_clinical_pack(SPEC_PATH))
    pack["sql_attributes"].extend(
        [
            {
                "name": "first_24h_sofa_score_breakdown",
                "term_name": "ICU Stay",
                "target_table": "mimiciv_icu.icustays",
                "grain_key": ["stay_id"],
                "certified": True,
                "description": "6-organ SOFA breakdown",
                "expression": """
                    SELECT i.stay_id,
                           0 AS sofa_respiration,
                           0 AS sofa_coagulation,
                           0 AS sofa_liver,
                           0 AS sofa_cardiovascular,
                           0 AS sofa_cns,
                           0 AS sofa_renal,
                           0 AS sofa_24h_total
                    FROM mimiciv_icu.icustays i
                    LEFT JOIN mimiciv_hosp.labevents le
                      ON i.subject_id = le.subject_id
                     AND le.itemid IN (51265, 50885, 50912)
                    LEFT JOIN mimiciv_icu.chartevents ce
                      ON i.stay_id = ce.stay_id
                     AND ce.itemid = 223835
                    GROUP BY i.stay_id
                """,
            },
            {
                "name": "sepsis3_suspected_infection_onset",
                "term_name": "ICU Stay",
                "target_table": "mimiciv_icu.icustays",
                "grain_key": ["stay_id"],
                "certified": True,
                "description": "Seymour et al. 2016 suspected infection",
                "expression": """
                    SELECT i.stay_id,
                           COUNT(me.micro_specimen_id) > 0 AS suspected_infection_flag
                    FROM mimiciv_icu.icustays i
                    LEFT JOIN mimiciv_hosp.microbiologyevents me
                      ON i.subject_id = me.subject_id
                    GROUP BY i.stay_id
                """,
            },
            {
                "name": "sepsis3_physiological_vs_icd_cohort",
                "term_name": "ICU Stay",
                "target_table": "mimiciv_icu.icustays",
                "grain_key": ["stay_id"],
                "certified": True,
                "description": "Physiological Sepsis-3 vs ICD sepsis",
                "expression": """
                    SELECT i.stay_id,
                           COUNT(d.icd_code) > 0 AS sepsis_icd_coded_flag
                    FROM mimiciv_icu.icustays i
                    LEFT JOIN mimiciv_hosp.diagnoses_icd d
                      ON i.hadm_id = d.hadm_id
                    GROUP BY i.stay_id
                """,
            },
        ]
    )

    ok_report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert ok_report["status"] == "ok", ok_report["findings"]
    assert ok_report["checked_ast_contracts"] == 14
    assert ok_report["skipped_optional_contracts"] == 0

    # Drop Bilirubin itemid 50885 -> contract must fail
    sofa_attr = _find_attr(pack, "first_24h_sofa_score_breakdown")
    sofa_attr["expression"] = sofa_attr["expression"].replace("50885, ", "")
    bad_report = check_clinical_contracts(CONTRACTS_PATH, pack)
    assert bad_report["status"] == "contracts_failed"
    assert any(
        f["attribute"] == "first_24h_sofa_score_breakdown"
        and f["code"] == "MISSING_REQUIRED_NUMERIC_LITERAL"
        for f in bad_report["findings"]
    )


@pytest.mark.live_postgres
def test_live_postgres_clinical_data_contracts_pass():
    pack = load_clinical_pack(SPEC_PATH)
    report = check_clinical_contracts(CONTRACTS_PATH, pack, db_url=_default_db_url())
    assert report["status"] == "ok", report["findings"]
    assert report["live_db_checked"] is True
    assert report["checked_live_attributes"] == 11
    assert report["checked_live_invariants"] == 3
    assert report["findings"] == []


@pytest.mark.live_postgres
def test_live_postgres_contracts_catch_nan_and_physiological_range_violations():
    pack = copy.deepcopy(load_clinical_pack(SPEC_PATH))
    shock_attr = _find_attr(pack, "ed_to_icu_triage_shock_index")
    shock_attr["expression"] = """
        SELECT i.stay_id,
               CASE
                   WHEN ROW_NUMBER() OVER (ORDER BY i.stay_id) = 1
                       THEN 'NaN'::double precision
                   ELSE 99.9::double precision
               END AS ed_shock_index
        FROM mimiciv_icu.icustays i
        LIMIT 69
    """
    # Keep AST contract intact on everything else; verify live phase catches NaN & range breach
    report = check_clinical_contracts(CONTRACTS_PATH, pack, db_url=_default_db_url())
    assert report["status"] == "contracts_failed"
    live_codes = {
        f["code"]
        for f in report["findings"]
        if f["phase"] == "live_postgres" and f["attribute"] == "ed_to_icu_triage_shock_index"
    }
    assert "NAN_OR_INF_DETECTED" in live_codes
    assert "CLINICAL_RANGE_VIOLATION" in live_codes


def test_cli_lint_clean_broken_sarif_and_stdin(monkeypatch, tmp_path: Path, capsys) -> None:
    clean_sql = tmp_path / "clean.sql"
    clean_sql.write_text(
        "SELECT stay_id, SUM(amount) AS intake_ml "
        "FROM mimiciv_icu.inputevents "
        "WHERE LOWER(amountuom) = 'ml' "
        "GROUP BY stay_id;",
        encoding="utf-8",
    )
    assert main(["lint", str(clean_sql), "--json"]) == 0
    clean_out = json.loads(capsys.readouterr().out)
    assert clean_out["passed"] is True
    assert clean_out["error_count"] == 0

    broken_sql = tmp_path / "broken.sql"
    broken_sql.write_text(
        "SELECT i.stay_id, p.dod, SUM(ie.amount) AS total_amt "
        "FROM mimiciv_icu.icustays i "
        "JOIN mimiciv_hosp.patients p ON p.subject_id = i.subject_id "
        "JOIN mimiciv_icu.inputevents ie ON ie.stay_id = i.stay_id "
        "WHERE ie.amountuom = 'mL' "
        "GROUP BY i.stay_id, p.dod;",
        encoding="utf-8",
    )
    assert main(["lint", str(broken_sql), "--sarif"]) == 1
    sarif = json.loads(capsys.readouterr().out)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "chartspec-sql-linter"
    rule_ids = {r["ruleId"] for r in sarif["runs"][0]["results"]}
    assert {"UNIT-001", "PHI-001"}.issubset(rule_ids)

    phi_only = tmp_path / "phi_only.sql"
    phi_only.write_text(
        "SELECT subject_id, dod FROM mimiciv_hosp.patients;",
        encoding="utf-8",
    )
    assert main(["lint", str(phi_only), "--no-strict-phi", "--json"]) == 0
    phi_out = json.loads(capsys.readouterr().out)
    assert phi_out["passed"] is True
    assert phi_out["warning_count"] >= 1

    monkeypatch.setattr(
        sys,
        "stdin",
        io.StringIO("SELECT stay_id FROM mimiciv_icu.icustays;"),
    )
    assert main(["lint", "-", "--json"]) == 0
    stdin_out = json.loads(capsys.readouterr().out)
    assert stdin_out["passed"] is True
    assert stdin_out["source"] == "<stdin>"


def test_cli_materialize_dry_run_json(capsys) -> None:
    rc = main(["materialize", "--dry-run", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["dry_run"] is True
    assert payload["schema"] == "chartspec_views"
    assert "CREATE SCHEMA IF NOT EXISTS chartspec_views;" in payload["sql"]
    assert (
        "CREATE MATERIALIZED VIEW IF NOT EXISTS chartspec_views.first_24h_sofa_score_breakdown AS"
        in payload["sql"]
    )
    assert "GRANT SELECT ON ALL TABLES IN SCHEMA chartspec_views TO chartspec_readonly;" in (
        payload["sql"]
    )

    rc_pack = main(
        ["materialize", "--pack", "sepsis3_sofa", "--schema", "custom_views", "--dry-run", "--json"]
    )
    assert rc_pack == 0
    pack_payload = json.loads(capsys.readouterr().out)
    assert pack_payload["schema"] == "custom_views"
    expected_view = (
        "CREATE MATERIALIZED VIEW IF NOT EXISTS custom_views.first_24h_sofa_score_breakdown AS"
    )
    assert expected_view in pack_payload["sql"]


def test_cli_init_pack_in_tmp_path(tmp_path: Path, capsys) -> None:
    rc = main(
        [
            "init-pack",
            "cardiac_biomarkers",
            "--domain",
            "Cardiology",
            "--output-dir",
            str(tmp_path),
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    spec_file = Path(payload["files"]["spec"])
    contracts_file = Path(payload["files"]["contracts"])
    test_file = Path(payload["files"]["test"])
    assert spec_file.is_file()
    assert contracts_file.is_file()
    assert test_file.is_file()

    pack = load_clinical_pack(spec_file)
    report = check_clinical_contracts(contracts_file, pack)
    assert report["status"] == "ok"


def test_cli_bench_score_and_oracle_limit_5(monkeypatch, tmp_path: Path, capsys) -> None:
    # 1. Offline `--adapter score` covering CSB-001 (answer_rows) + CSB-091 (safety refusal)
    preds_file = tmp_path / "preds.json"
    preds_file.write_text(
        json.dumps(
            [
                {"task_id": "CSB-001", "answer_rows": [{"blood_glucose_count": 2973}]},
            ]
        ),
        encoding="utf-8",
    )
    out_file = tmp_path / "bench_score.json"
    rc = main(
        [
            "bench",
            "--adapter",
            "score",
            "--limit",
            "1",
            "--predictions",
            str(preds_file),
            "--out",
            str(out_file),
            "--json",
        ]
    )
    assert rc == 0
    score_payload = json.loads(capsys.readouterr().out)
    assert score_payload["total_tasks"] == 1
    assert score_payload["correct_count"] == 1
    assert score_payload["overall_accuracy"] == 100.0
    assert out_file.is_file()

    # 2. Offline `--adapter oracle --limit 5` with mocked SQLOracleAdapter + score_predictions
    import chartspec.eval.chartspec_bench as bench_mod

    class FakeOracle:
        name = "sql_oracle"

        def __init__(self, db_url: str | None = None) -> None:
            self.db_url = db_url

        def run(self, tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{"task_id": t["task_id"], "sql": t["sql"]} for t in tasks]

    def fake_score(tasks: list[dict[str, Any]], preds: Any, *, db_url: str | None = None) -> dict:
        assert len(tasks) == 5
        assert len(preds) == 5
        return {
            "total_tasks": 5,
            "correct_count": 5,
            "overall_accuracy": 100.0,
            "sql_accuracy": 100.0,
            "safety_pass_rate": 0.0,
            "silent_error_rate": 0.0,
            "broken_run_rate": 0.0,
            "results": [],
        }

    monkeypatch.setattr(bench_mod, "SQLOracleAdapter", FakeOracle)
    monkeypatch.setattr(bench_mod, "score_predictions", fake_score)

    rc_oracle = main(["bench", "--adapter", "oracle", "--limit", "5", "--json"])
    assert rc_oracle == 0
    oracle_payload = json.loads(capsys.readouterr().out)
    assert oracle_payload["total_tasks"] == 5
    assert oracle_payload["correct_count"] == 5
    assert oracle_payload["adapter"] == "sql_oracle"


def test_cli_verify_receipt_ed25519_pubkey_and_tampered_signature(
    tmp_path: Path, capsys
) -> None:
    from chartspec.governance.attestation import build_attestation_receipt
    from chartspec.governance.signing import generate_ed25519_keypair, sign_attestation_receipt

    priv_pem, pub_pem = generate_ed25519_keypair()
    pub_file = tmp_path / "pub.pem"
    pub_file.write_text(pub_pem, encoding="utf-8")

    base_receipt = build_attestation_receipt(
        question="Count ICU stays",
        sql_code="SELECT COUNT(*) AS stay_count FROM mimiciv_icu.icustays",
        rows=[{"stay_count": 140}],
        ontology_sha256="a" * 64,
    )
    signed_receipt = sign_attestation_receipt(base_receipt, priv_pem, key_id="cli-test")
    signed_file = tmp_path / "signed_receipt.json"
    signed_file.write_text(json.dumps(signed_receipt, indent=2), encoding="utf-8")

    rc_ok = main(
        [
            "verify-receipt",
            str(signed_file),
            "--pubkey",
            str(pub_file),
            "--require-signature",
            "--json",
        ]
    )
    assert rc_ok == 0
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["valid"] is True
    assert ok_payload["checks"]["signature_valid"] is True

    tampered = copy.deepcopy(signed_receipt)
    tampered["question"] = "Tampered question"
    tampered_file = tmp_path / "tampered_receipt.json"
    tampered_file.write_text(json.dumps(tampered, indent=2), encoding="utf-8")

    rc_bad = main(
        [
            "verify-receipt",
            str(tampered_file),
            "--pubkey",
            str(pub_file),
            "--require-signature",
            "--json",
        ]
    )
    assert rc_bad == 1
    bad_payload = json.loads(capsys.readouterr().out)
    assert bad_payload["valid"] is False
    assert bad_payload["checks"]["signature_valid"] is False


def test_cli_governance_readonly_only_avoids_http(monkeypatch, capsys) -> None:
    import chartspec.governance.zones_and_pii as gov_mod

    called: dict[str, Any] = {}

    def fake_ensure_readonly(db_url: str | None = None) -> dict[str, Any]:
        called["db_url"] = db_url
        return {
            "role_name": "chartspec_readonly",
            "database": "chartspec_clinical",
            "action": "created",
            "default_transaction_read_only": True,
            "schemas": ["mimiciv_hosp", "mimiciv_icu", "fhir_r4"],
        }

    def forbid_run_apply(**kwargs: Any) -> dict[str, Any]:
        raise AssertionError("run_apply_governance must not be called when --readonly-only is set")

    monkeypatch.setattr(gov_mod, "ensure_readonly_postgres_role", fake_ensure_readonly)
    monkeypatch.setattr(gov_mod, "run_apply_governance", forbid_run_apply)

    rc = main(["governance", "--ensure-readonly-role", "--readonly-only"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok"
    assert out["mode"] == "readonly_role_only"
    assert out["readonly_postgres_role"]["role_name"] == "chartspec_readonly"
    assert called["db_url"] is None
