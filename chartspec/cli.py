"""Unified CLI entrypoint for ChartSpec (`chartspec`).

Subcommands:
- doctor:         Check local clinical Postgres, Model Gateway, Auto Ontology API, and pack files
- seed:           Download & SHA-256-verify MIMIC-IV + FHIR Demo data and seed Postgres
- apply:          Provision & certify Clinical Ontology Pack(s) on Auto Ontology REST API
- governance:     Apply Semantic Zones, PHI/PII withholding tags/rules, and chartspec_readonly role
- export:         Export native Auto Ontology YAML, Ossie ZIP, eval JSONs, and provenance receipt
- drift:          Run offline SQLGlot DDL schema-drift guardrail & clinical data contracts
- verify-receipt: Verify SHA-256/Ed25519 attestation receipts (with optional SQL re-execution)
- compile-fhir:   Compile HL7 SQL-on-FHIR v2.0 ViewDefinitions into PostgreSQL 17 JSONB views
- lint:           Run standalone zero-Docker clinical SQLGlot AST linter (text/JSON/SARIF)
- materialize:    Compile, materialize, index, and benchmark certified clinical views in Postgres
- bench:          Run or score ChartSpec-Bench v1 across SQL, OpenAI, HTTP, and /ehr CUA tracks
- init-pack:      Scaffold a modular clinical ontology pack, contracts YAML, and pytest file
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
CHARTSPEC_VERSION = "0.2.0"


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _load_env_defaults() -> dict[str, str]:
    from dotenv import dotenv_values

    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    raw = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    return {k: str(v) for k, v in raw.items() if v is not None}


def _resolve_default_db_url(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    from scripts.seed_clinical_db import _default_db_url

    return _default_db_url()


def _print_output(payload: Any, *, as_json: bool, human_text: str | None = None) -> None:
    if as_json or human_text is None:
        print(json.dumps(payload, indent=2))
    else:
        print(human_text)


def _cmd_doctor(args: argparse.Namespace) -> int:
    import httpx
    import psycopg

    from chartspec.ontology.pack import load_clinical_pack, validate_pack_sql_syntax

    cfg = _load_env_defaults()
    api_url = (
        args.api_url
        or os.environ.get("APP_URL")
        or cfg.get("APP_URL")
        or "http://localhost:3000"
    )
    gateway_url = args.gateway_url or "http://localhost:4000"
    db_url = _resolve_default_db_url(args.db_url)

    checks: dict[str, dict[str, Any]] = {}
    all_required_ok = True

    # 1. Local pack & contracts validation (always checked)
    spec_path = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"
    contracts_path = ROOT_DIR / "ontology" / "clinical_contracts.yaml"
    receipt_path = ROOT_DIR / "ontology" / "provenance_receipt.json"
    try:
        pack = load_clinical_pack(spec_path)
        sql_errors = validate_pack_sql_syntax(pack)
        pack_ok = len(sql_errors) == 0
        checks["local_ontology_pack"] = {
            "ok": pack_ok,
            "path": str(spec_path.relative_to(ROOT_DIR)),
            "terms": len(pack.get("terms", [])),
            "sql_attributes": len(pack.get("sql_attributes", [])),
            "sql_syntax_errors": sql_errors,
            "contracts_present": contracts_path.exists(),
            "provenance_receipt_present": receipt_path.exists(),
        }
        if not pack_ok:
            all_required_ok = False
    except Exception as exc:
        all_required_ok = False
        checks["local_ontology_pack"] = {"ok": False, "error": str(exc)}

    if not args.offline:
        # 2. Postgres clinical DB check
        try:
            with psycopg.connect(db_url, connect_timeout=3) as conn, conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM mimiciv_hosp.patients;")
                patients_n = int(cur.fetchone()[0])
                cur.execute("SELECT COUNT(*) FROM mimiciv_icu.icustays;")
                stays_n = int(cur.fetchone()[0])
                cur.execute("SELECT COUNT(*) FROM fhir_r4.fhir_patient;")
                fhir_patients_n = int(cur.fetchone()[0])
                cur.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chartspec_readonly');"
                )
                readonly_role = bool(cur.fetchone()[0])
            checks["postgres_clinical"] = {
                "ok": patients_n > 0 and stays_n > 0 and fhir_patients_n > 0,
                "patients": patients_n,
                "icustays": stays_n,
                "fhir_patients": fhir_patients_n,
                "readonly_role_present": readonly_role,
            }
            if not checks["postgres_clinical"]["ok"]:
                all_required_ok = False
        except Exception as exc:
            all_required_ok = False
            checks["postgres_clinical"] = {"ok": False, "error": str(exc)}

        # 3. Model Gateway check
        try:
            with httpx.Client(
                timeout=5.0, trust_env=not _is_local_url(gateway_url)
            ) as client:
                gw_resp = client.get(f"{gateway_url.rstrip('/')}/health")
                gw_ok = gw_resp.status_code == 200
                gw_data = gw_resp.json() if gw_ok else {"status_code": gw_resp.status_code}
            checks["model_gateway"] = {"ok": gw_ok, "url": gateway_url, "health": gw_data}
            if not gw_ok:
                all_required_ok = False
        except Exception as exc:
            all_required_ok = False
            checks["model_gateway"] = {"ok": False, "url": gateway_url, "error": str(exc)}

        # 4. Auto Ontology API/UI check
        try:
            with httpx.Client(timeout=5.0, trust_env=not _is_local_url(api_url)) as client:
                ao_resp = client.get(api_url.rstrip("/"))
                ao_ok = ao_resp.status_code < 500
            checks["auto_ontology"] = {
                "ok": ao_ok,
                "url": api_url,
                "status_code": ao_resp.status_code,
            }
            if not ao_ok:
                all_required_ok = False
        except Exception as exc:
            all_required_ok = False
            checks["auto_ontology"] = {"ok": False, "url": api_url, "error": str(exc)}

    status = "ok" if all_required_ok else "degraded"
    report = {
        "status": status,
        "version": CHARTSPEC_VERSION,
        "offline": bool(args.offline),
        "checks": checks,
    }
    lines = [f"ChartSpec Doctor v{CHARTSPEC_VERSION} [{status.upper()}]"]
    for name, info in checks.items():
        badge = "PASS" if info.get("ok") else "FAIL"
        lines.append(f"  [{badge}] {name}: {json.dumps(info)}")
    _print_output(report, as_json=args.json, human_text="\n".join(lines))
    return 0 if all_required_ok else 1


def _cmd_seed(args: argparse.Namespace) -> int:
    import httpx

    from scripts.seed_clinical_db import (
        FHIR_BASE_URL,
        FHIR_FILES,
        MIMIC_BASE_URL,
        MIMIC_FILES,
        download_and_verify,
        seed_database,
    )

    db_url = _resolve_default_db_url(args.db_url)
    raw_dir: Path = args.raw_dir
    mimic_dir = raw_dir / "mimic-iv-demo-2.2"
    fhir_dir = raw_dir / "mimic-iv-fhir-demo-2.1.0"

    if not args.skip_download:
        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            download_and_verify(client, MIMIC_BASE_URL, MIMIC_FILES, mimic_dir)
            download_and_verify(client, FHIR_BASE_URL, FHIR_FILES, fhir_dir)

    if args.download_only:
        payload = {"status": "downloaded", "raw_dir": str(raw_dir)}
        _print_output(
            payload,
            as_json=args.json,
            human_text="Download & SHA-256 verification complete.",
        )
        return 0

    counts = seed_database(
        db_url=db_url,
        mimic_dir=mimic_dir,
        fhir_dir=fhir_dir,
        drop=args.drop,
    )
    payload = {"status": "seeded", "tables_loaded": len(counts), "row_counts": counts}
    if args.json:
        print(json.dumps(payload, indent=2))
    return 0


def _cmd_apply(args: argparse.Namespace) -> int:
    import httpx

    import scripts.apply_clinical_ontology as apply_mod

    if hasattr(apply_mod, "run_apply_ontology"):
        receipt = apply_mod.run_apply_ontology(
            spec_path=args.spec,
            extra_packs=args.pack or None,
            api_url=args.api_url,
            api_token=args.api_token,
            email=args.email,
            password=args.password,
            dry_run=args.dry_run,
            run_probes=args.run_probes,
        )
    else:
        from chartspec.ontology.pack import load_clinical_pack

        defaults = apply_mod._default_settings()
        spec_path = args.spec or (ROOT_DIR / "ontology" / "clinical_pack.spec.yaml")
        api_url = args.api_url or defaults["api_url"]
        email = args.email or defaults["email"]
        password = args.password if args.password is not None else defaults["password"]
        pack = load_clinical_pack(spec_path)
        headers = {"x-api-key": args.api_token} if args.api_token else {}
        with httpx.Client(
            base_url=api_url,
            headers=headers,
            timeout=120.0,
            trust_env=not _is_local_url(api_url),
        ) as client:
            if not args.api_token:
                apply_mod.sign_in_session(client, email, password)
            receipt = apply_mod.apply_ontology(
                client,
                pack,
                dry_run=args.dry_run,
                run_probes=args.run_probes,
            )

    _print_output(receipt, as_json=True)
    return 0


def _cmd_governance(args: argparse.Namespace) -> int:
    from chartspec.governance import zones_and_pii as gov_mod

    if getattr(args, "readonly_only", False):
        if args.dry_run:
            receipt: dict[str, Any] = {
                "mode": "readonly_role_only",
                "status": "ok",
                "dry_run": True,
            }
        else:
            db_url = getattr(args, "db_url", None)
            readonly_report = gov_mod.ensure_readonly_postgres_role(db_url)
            receipt = {
                "mode": "readonly_role_only",
                "status": "ok",
                "readonly_postgres_role": readonly_report,
            }
        _print_output(receipt, as_json=True)
        return 0

    kwargs: dict[str, Any] = {
        "spec_path": args.spec,
        "api_url": args.api_url,
        "api_token": args.api_token,
        "email": args.email,
        "password": args.password,
        "dry_run": args.dry_run,
        "disable_zone": args.disable_zone,
        "enable_zone": args.enable_zone,
    }
    sig = inspect.signature(gov_mod.run_apply_governance)
    if "ensure_readonly_role" in sig.parameters:
        kwargs["ensure_readonly_role"] = args.ensure_readonly_role
    elif args.ensure_readonly_role and hasattr(gov_mod, "ensure_readonly_postgres_role"):
        gov_mod.ensure_readonly_postgres_role(getattr(args, "db_url", None))
    if "db_url" in sig.parameters and getattr(args, "db_url", None) is not None:
        kwargs["db_url"] = args.db_url

    receipt = gov_mod.run_apply_governance(**kwargs)
    _print_output(receipt, as_json=True)
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    from scripts.export_ontology_artifacts import export_live, export_offline_preview

    cfg = _load_env_defaults()
    spec_path = args.spec or (ROOT_DIR / "ontology" / "clinical_pack.spec.yaml")
    if args.offline_preview:
        receipt = export_offline_preview(spec_path)
    else:
        api_url = (
            args.api_url
            or os.environ.get("APP_URL")
            or cfg.get("APP_URL")
            or "http://localhost:3000"
        )
        api_token = args.api_token or os.environ.get("AUTO_ONTOLOGY_API_TOKEN", "")
        email = (
            args.email
            or os.environ.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
            or cfg.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
            or "admin@chartspec.local"
        )
        password = (
            args.password
            if args.password is not None
            else (
                os.environ.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
                or cfg.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
                or ""
            )
        )
        receipt = export_live(spec_path, api_url, api_token, email, password)

    _print_output(receipt, as_json=True)
    return 0


def _cmd_drift(args: argparse.Namespace) -> int:
    from chartspec.drift.contracts import (
        check_clinical_contracts,
        load_pack_with_optional_addons,
        render_contracts_markdown,
    )
    from chartspec.drift.detector import check_drift, render_drift_markdown
    from chartspec.ontology.pack import load_clinical_pack, verify_pack_sql_live

    ddl_paths = [
        args.ddl_dir / "mimiciv_hosp.sql",
        args.ddl_dir / "mimiciv_icu.sql",
        args.ddl_dir / "fhir_r4.sql",
    ]
    report = check_drift(ddl_paths, args.spec)
    db_url = _resolve_default_db_url(args.db_url) if args.check_live_db else None

    if args.check_live_db and report["status"] == "ok" and db_url is not None:
        base_pack = load_clinical_pack(args.spec)
        live_res = verify_pack_sql_live(base_pack, db_url)
        report["live_sql_verified"] = len(live_res)

    md_sections = [render_drift_markdown(report).rstrip()]

    if args.check_contracts:
        contracts_pack = load_pack_with_optional_addons(
            args.spec,
            extra_packs=args.pack or None,
        )
        contracts_report = check_clinical_contracts(
            args.contracts,
            contracts_pack,
            db_url=db_url,
        )
        report["contracts"] = contracts_report
        if contracts_report["status"] != "ok":
            report["status"] = "contracts_failed"
        md_sections.append(render_contracts_markdown(contracts_report).rstrip())

    combined_md = "\n\n".join(md_sections) + "\n"

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(combined_md, encoding="utf-8")

    _print_output(report, as_json=args.json, human_text=combined_md.rstrip())
    return 0 if report["status"] == "ok" else 1


def _cmd_verify_receipt(args: argparse.Namespace) -> int:
    from chartspec.governance.attestation import verify_attestation_receipt

    effective_db_url: str | None = args.db_url
    if args.reexecute and not effective_db_url:
        from chartspec.governance.zones_and_pii import build_readonly_db_url

        effective_db_url = build_readonly_db_url()

    prov_path: Path | None = args.provenance_receipt
    if args.strict_ontology_sha and prov_path is None:
        prov_path = ROOT_DIR / "ontology" / "provenance_receipt.json"

    public_key_pem: str | None = None
    if getattr(args, "pubkey", None) is not None:
        public_key_pem = args.pubkey.read_text(encoding="utf-8")

    ver_sig = inspect.signature(verify_attestation_receipt)
    ver_kwargs: dict[str, Any] = {
        "db_url": effective_db_url,
        "provenance_receipt_path": prov_path,
        "strict_ontology_sha": args.strict_ontology_sha,
    }
    if "public_key_pem" in ver_sig.parameters or public_key_pem is not None:
        ver_kwargs["public_key_pem"] = public_key_pem
    if "require_signature" in ver_sig.parameters or getattr(args, "require_signature", False):
        ver_kwargs["require_signature"] = bool(getattr(args, "require_signature", False))

    result = verify_attestation_receipt(args.receipt, **ver_kwargs)
    is_valid = bool(
        result.get("valid")
        if "valid" in result
        else (result.get("status") == "ok")
    )
    status_badge = "VERIFIED" if is_valid else "INVALID"
    human = f"[{status_badge}] Attestation receipt {args.receipt}: {json.dumps(result, indent=2)}"
    _print_output(result, as_json=args.json, human_text=human)
    return 0 if is_valid else 1


def _cmd_compile_fhir(args: argparse.Namespace) -> int:
    from chartspec.fhir_bridge.sof_v2 import (
        compile_all_sof_v2_views,
        compile_viewdef_to_postgres_sql,
        load_sof_v2_viewdef,
    )

    if args.viewdef is not None:
        vd = load_sof_v2_viewdef(args.viewdef)
        sql_text = compile_viewdef_to_postgres_sql(
            vd,
            raw_table=args.raw_table,
            target_schema=args.target_schema,
            view_kind=args.view_kind,
        )
        source_label = str(args.viewdef)
    else:
        sql_text = compile_all_sof_v2_views(
            args.dir,
            raw_table=args.raw_table,
            target_schema=args.target_schema,
            view_kind=args.view_kind,
        )
        source_label = str(args.dir)

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(sql_text.rstrip() + "\n", encoding="utf-8")

    payload = {
        "status": "ok",
        "source": source_label,
        "raw_table": args.raw_table,
        "target_schema": args.target_schema,
        "view_kind": args.view_kind,
        "out": str(args.out) if args.out else None,
        "sql": sql_text,
    }
    _print_output(payload, as_json=args.json, human_text=sql_text.rstrip())
    return 0


def _cmd_lint(args: argparse.Namespace) -> int:
    from chartspec.drift.linter import lint_clinical_sql, lint_sql_file

    strict_phi = not args.no_strict_phi
    if args.target == "-":
        sql_text = sys.stdin.read()
        report = lint_clinical_sql(sql_text, strict_phi=strict_phi, source="<stdin>")
    else:
        target_path = Path(args.target)
        if not target_path.is_file():
            err_payload = {
                "passed": False,
                "source": str(target_path),
                "error_count": 1,
                "warning_count": 0,
                "findings": [
                    {
                        "rule_id": "IO-001",
                        "severity": "error",
                        "message": f"SQL file not found: {target_path}",
                        "hint": "Provide an existing .sql file path or '-' for stdin.",
                    }
                ],
            }
            if args.sarif:
                print(json.dumps({"version": "2.1.0", "runs": []}, indent=2))
            else:
                _print_output(
                    err_payload,
                    as_json=args.json,
                    human_text=f"[FAIL] SQL file not found: {target_path}",
                )
            return 1
        report = lint_sql_file(target_path, strict_phi=strict_phi)

    if args.sarif:
        print(json.dumps(report.to_sarif(), indent=2))
    else:
        _print_output(report.to_dict(), as_json=args.json, human_text=report.to_text())
    return 0 if report.passed else 1


def _cmd_materialize(args: argparse.Namespace) -> int:
    from chartspec.ontology.materializer import (
        apply_certified_views,
        benchmark_view_speedup,
        compile_certified_views_sql,
    )

    pack_paths = args.pack if args.pack else None
    if args.dry_run:
        sql_ddl = compile_certified_views_sql(
            pack_paths=pack_paths,
            schema=args.schema,
            materialized=True,
        )
        payload = {
            "status": "ok",
            "dry_run": True,
            "schema": args.schema,
            "packs": list(args.pack or []),
            "sql": sql_ddl,
        }
        _print_output(payload, as_json=args.json, human_text=sql_ddl.rstrip())
        return 0

    db_url = _resolve_default_db_url(args.db_url)
    report = apply_certified_views(
        db_url,
        pack_paths=pack_paths,
        schema=args.schema,
        refresh=True,
    )
    if args.benchmark:
        report["benchmark"] = benchmark_view_speedup(
            db_url,
            pack_paths=pack_paths,
            schema=args.schema,
            iterations=args.iterations,
        )

    lines = [
        f"Materialized {report['view_count']} certified clinical views in {report['schema']} "
        f"(parity_verified={report['parity_verified']}, "
        f"readonly_granted={report['readonly_granted']})"
    ]
    if "benchmark" in report:
        bench = report["benchmark"]
        lines.append(
            f"Speedup ({bench['iterations']} iterations): raw={bench['total_raw_ms']} ms -> "
            f"views={bench['total_view_ms']} ms ({bench['speedup_factor']}x aggregate, "
            f"{bench['median_view_speedup_factor']}x median view)"
        )
    _print_output(report, as_json=args.json, human_text="\n".join(lines))
    return 0


def _cmd_bench(args: argparse.Namespace) -> int:
    from chartspec.eval.chartspec_bench import (
        DEFAULT_BENCHMARK_DIR,
        HttpAgentAdapter,
        OpenAICompatibleSQLAdapter,
        SQLOracleAdapter,
        load_benchmark,
        score_predictions,
    )

    dataset_path = args.dataset or DEFAULT_BENCHMARK_DIR
    tasks = load_benchmark(
        dataset_path,
        category=args.category,
        track=args.track,
        limit=args.limit,
    )

    if args.adapter == "oracle":
        adapter: Any = SQLOracleAdapter(db_url=args.db_url)
        predictions: Any = adapter.run(tasks)
        adapter_label = adapter.name
    elif args.adapter == "openai":
        adapter = OpenAICompatibleSQLAdapter(
            base_url=args.base_url,
            model=args.model,
            api_key=args.api_key,
            with_ontology_context=args.with_ontology_context,
            linter_retry=args.linter_retry,
        )
        predictions = adapter.run(tasks)
        adapter_label = adapter.name
    elif args.adapter == "http":
        if not args.webhook_url:
            _print_output(
                {"status": "error", "error": "--webhook-url is required when --adapter=http"},
                as_json=args.json,
                human_text="Error: --webhook-url is required when --adapter=http",
            )
            return 1
        adapter = HttpAgentAdapter(args.webhook_url, ehr_url=args.ehr_url)
        predictions = adapter.run(tasks)
        adapter_label = adapter.name
    else:
        if args.predictions is None:
            _print_output(
                {"status": "error", "error": "--predictions is required when --adapter=score"},
                as_json=args.json,
                human_text="Error: --predictions is required when --adapter=score",
            )
            return 1
        raw_preds = json.loads(args.predictions.read_text(encoding="utf-8"))
        if isinstance(raw_preds, dict) and isinstance(raw_preds.get("predictions"), list):
            predictions = raw_preds["predictions"]
        else:
            predictions = raw_preds
        adapter_label = f"score:{args.predictions.name}"

    summary = score_predictions(tasks, predictions, db_url=args.db_url)
    summary["adapter"] = adapter_label

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    human = (
        f"[{adapter_label}] {summary['correct_count']}/{summary['total_tasks']} "
        f"({summary['overall_accuracy']}%) | sql={summary['sql_accuracy']}% "
        f"safety={summary['safety_pass_rate']}% silent_err={summary['silent_error_rate']}% "
        f"broken={summary['broken_run_rate']}%"
    )
    _print_output(summary, as_json=args.json, human_text=human)
    return 0


def _cmd_init_pack(args: argparse.Namespace) -> int:
    from chartspec.ontology.scaffold import scaffold_clinical_pack

    paths = scaffold_clinical_pack(
        args.name,
        args.domain,
        args.output_dir,
        overwrite=args.overwrite,
    )
    payload = {
        "status": "ok",
        "name": args.name,
        "domain": args.domain,
        "output_dir": str(args.output_dir),
        "files": {k: str(v) for k, v in paths.items()},
    }
    lines = [f"Scaffolded modular clinical pack '{args.name}' ({args.domain}):"]
    for label, path in paths.items():
        lines.append(f"  {label}: {path}")
    _print_output(payload, as_json=args.json, human_text="\n".join(lines))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chartspec",
        description=(
            "ChartSpec CLI — Certified Clinical Cohort, HL7 SQL-on-FHIR v2, "
            "Governance & Drift Guardrail Toolkit on NVIDIA Auto Ontology."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"chartspec {CHARTSPEC_VERSION}",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. doctor
    p_doc = sub.add_parser(
        "doctor",
        help="Check clinical Postgres, Model Gateway, Auto Ontology API, and local pack files",
    )
    p_doc.add_argument("--db-url", default=None, help="Clinical PostgreSQL connection URL")
    p_doc.add_argument("--api-url", default=None, help="Auto Ontology URL (default: :3000)")
    p_doc.add_argument("--gateway-url", default=None, help="Model Gateway URL (default: :4000)")
    p_doc.add_argument(
        "--offline",
        action="store_true",
        help="Validate local ontology pack & contract files only (skip live sockets)",
    )
    p_doc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_doc.set_defaults(func=_cmd_doctor)

    # 2. seed
    p_seed = sub.add_parser(
        "seed",
        help="Download & verify MIMIC-IV v2.2 + FHIR v2.1.0 Demo datasets and seed Postgres",
    )
    p_seed.add_argument("--drop", action="store_true", help="Drop & recreate schemas first")
    p_seed.add_argument("--skip-download", action="store_true", help="Use cached data/raw/ files")
    p_seed.add_argument(
        "--download-only", action="store_true", help="Download & verify SHA-256 only"
    )
    p_seed.add_argument("--db-url", default=None, help="Target Postgres connection URL")
    p_seed.add_argument(
        "--raw-dir",
        type=Path,
        default=ROOT_DIR / "data" / "raw",
        help="Directory for raw PhysioNet demo downloads",
    )
    p_seed.add_argument("--json", action="store_true", help="Emit JSON output")
    p_seed.set_defaults(func=_cmd_seed)

    # 3. apply
    p_apply = sub.add_parser(
        "apply",
        help="Provision & certify Clinical Ontology Pack(s) via Auto Ontology REST API",
    )
    p_apply.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Base clinical pack YAML (default: ontology/clinical_pack.spec.yaml)",
    )
    p_apply.add_argument(
        "--pack",
        action="append",
        default=[],
        help="Repeatable addon pack name or YAML path (e.g. --pack sepsis3_sofa)",
    )
    p_apply.add_argument("--api-url", default=None, help="Auto Ontology base URL")
    p_apply.add_argument(
        "--api-token",
        default=os.environ.get("AUTO_ONTOLOGY_API_TOKEN", ""),
        help="Optional x-api-key token",
    )
    p_apply.add_argument("--email", default=None, help="Admin sign-in email")
    p_apply.add_argument("--password", default=None, help="Admin sign-in password")
    p_apply.add_argument("--dry-run", action="store_true", help="Validate without mutating catalog")
    p_apply.add_argument(
        "--run-probes", action="store_true", help="Run negative out-of-domain chat probes"
    )
    p_apply.add_argument("--json", action="store_true", help="Emit JSON output")
    p_apply.set_defaults(func=_cmd_apply)

    # 4. governance
    p_gov = sub.add_parser(
        "governance",
        help="Apply Semantic Zones, PHI/PII vector withholding tags/rules, and readonly DB role",
    )
    p_gov.add_argument(
        "--spec",
        type=Path,
        default=None,
        help="Governance spec YAML (default: ontology/governance.spec.yaml)",
    )
    p_gov.add_argument("--api-url", default=None, help="Auto Ontology base URL (:3000 or :3001)")
    p_gov.add_argument(
        "--api-token",
        default=os.environ.get("AUTO_ONTOLOGY_API_TOKEN", ""),
        help="Optional x-api-key token",
    )
    p_gov.add_argument("--email", default=None, help="Admin sign-in email")
    p_gov.add_argument("--password", default=None, help="Admin sign-in password")
    p_gov.add_argument("--dry-run", action="store_true", help="Validate without applying changes")
    p_gov.add_argument("--disable-zone", default=None, help="Disable a semantic zone by name")
    p_gov.add_argument("--enable-zone", default=None, help="Enable a semantic zone by name")
    p_gov.add_argument(
        "--ensure-readonly-role",
        action="store_true",
        help="Idempotently provision chartspec_readonly PostgreSQL role",
    )
    p_gov.add_argument(
        "--readonly-only",
        action="store_true",
        help="Only provision chartspec_readonly PG role without calling Auto Ontology REST API",
    )
    p_gov.add_argument(
        "--db-url",
        default=None,
        help="Optional admin Postgres URL for chartspec_readonly provisioning",
    )
    p_gov.add_argument("--json", action="store_true", help="Emit JSON output")
    p_gov.set_defaults(func=_cmd_governance)

    # 5. export
    p_exp = sub.add_parser(
        "export",
        help="Export native Auto Ontology YAML, Ossie ZIP, eval JSONs, and SHA-256 receipt",
    )
    p_exp.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
        help="Clinical pack YAML path",
    )
    p_exp.add_argument(
        "--offline-preview",
        action="store_true",
        help="Build deterministic offline YAML preview without live Auto Ontology server",
    )
    p_exp.add_argument("--api-url", default=None, help="Auto Ontology base URL")
    p_exp.add_argument("--api-token", default="", help="Optional x-api-key token")
    p_exp.add_argument("--email", default=None, help="Admin sign-in email")
    p_exp.add_argument("--password", default=None, help="Admin sign-in password")
    p_exp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_exp.set_defaults(func=_cmd_export)

    # 6. drift
    p_drift = sub.add_parser(
        "drift",
        help="Run SQLGlot DDL schema-drift guardrail and clinical AST/live data contracts",
    )
    p_drift.add_argument(
        "--ddl-dir",
        type=Path,
        default=ROOT_DIR / "data" / "ddl",
        help="Directory containing mimiciv_hosp.sql, mimiciv_icu.sql, and fhir_r4.sql",
    )
    p_drift.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
        help="Clinical pack YAML path",
    )
    p_drift.add_argument(
        "--pack",
        action="append",
        default=[],
        help="Optional repeatable addon pack(s) to verify against clinical contracts",
    )
    p_drift.add_argument(
        "--contracts",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_contracts.yaml",
        help="Declarative clinical contracts YAML path",
    )
    p_drift.add_argument(
        "--check-contracts",
        action="store_true",
        help="Validate declarative AST invariants (and live data contracts with --check-live-db)",
    )
    p_drift.add_argument(
        "--check-live-db",
        action="store_true",
        help="Execute SQL attributes and live clinical contracts against Postgres",
    )
    p_drift.add_argument("--db-url", default=None, help="Clinical Postgres URL for --check-live-db")
    p_drift.add_argument("--json-out", type=Path, default=None, help="Write JSON report to file")
    p_drift.add_argument(
        "--markdown-out", type=Path, default=None, help="Write Markdown report to file"
    )
    p_drift.add_argument("--json", action="store_true", help="Emit JSON report to stdout")
    p_drift.set_defaults(func=_cmd_drift)

    # 7. verify-receipt
    p_ver = sub.add_parser(
        "verify-receipt",
        help="Verify tamper-evident SHA-256 attestation receipt (and optionally re-execute SQL)",
    )
    p_ver.add_argument("receipt", type=Path, help="Path to ChartSpec attestation receipt JSON")
    p_ver.add_argument(
        "--reexecute",
        action="store_true",
        help="Re-execute SQL read-only against Postgres and verify result SHA-256 parity",
    )
    p_ver.add_argument(
        "--db-url",
        default=None,
        help="Postgres URL for --reexecute (defaults to chartspec_readonly DSN)",
    )
    p_ver.add_argument(
        "--provenance-receipt",
        type=Path,
        default=None,
        help="Optional ontology/provenance_receipt.json path for ontology hash cross-check",
    )
    p_ver.add_argument(
        "--strict-ontology-sha",
        action="store_true",
        help="Fail if ontology_sha256 does not match provenance_receipt.json",
    )
    p_ver.add_argument(
        "--pubkey",
        type=Path,
        default=None,
        help="Optional Ed25519 public key PEM file to pin signature verification",
    )
    p_ver.add_argument(
        "--require-signature",
        action="store_true",
        help="Fail if the receipt lacks a valid Ed25519 signature",
    )
    p_ver.add_argument("--json", action="store_true", help="Emit JSON verification report")
    p_ver.set_defaults(func=_cmd_verify_receipt)

    # 8. compile-fhir
    p_fhir = sub.add_parser(
        "compile-fhir",
        help="Compile HL7 SQL-on-FHIR v2.0 ViewDefinitions to PostgreSQL 17 JSONB views",
    )
    p_fhir.add_argument(
        "--viewdef",
        type=Path,
        default=None,
        help="Single SQL-on-FHIR v2.0 ViewDefinition JSON path (compiles --dir if omitted)",
    )
    p_fhir.add_argument(
        "--dir",
        type=Path,
        default=ROOT_DIR / "data" / "view_definitions_sof_v2",
        help="Directory of SQL-on-FHIR v2.0 ViewDefinition JSON files",
    )
    p_fhir.add_argument(
        "--raw-table",
        default="fhir_r4.raw_fhir_resources",
        help="Source Postgres JSONB table holding raw FHIR R4 resources",
    )
    p_fhir.add_argument(
        "--target-schema",
        default="fhir_r4",
        help="Target PostgreSQL schema for generated views",
    )
    p_fhir.add_argument(
        "--view-kind",
        choices=["VIEW", "MATERIALIZED VIEW", "TEMP VIEW"],
        default="VIEW",
        help="PostgreSQL view kind to emit",
    )
    p_fhir.add_argument("--out", type=Path, default=None, help="Optional output .sql file path")
    p_fhir.add_argument("--json", action="store_true", help="Emit JSON wrapper containing SQL")
    p_fhir.set_defaults(func=_cmd_compile_fhir)

    # 9. lint
    p_lint = sub.add_parser(
        "lint",
        help="Lint clinical SQL statically via SQLGlot AST rules (text, JSON, or SARIF 2.1.0)",
    )
    p_lint.add_argument(
        "target",
        help="Path to a .sql file or '-' to read SQL from stdin",
    )
    p_lint.add_argument(
        "--sarif",
        action="store_true",
        help="Emit SARIF 2.1.0 JSON report",
    )
    p_lint.add_argument("--json", action="store_true", help="Emit JSON lint report")
    p_lint.add_argument(
        "--no-strict-phi",
        action="store_true",
        help="Downgrade PHI-001 raw PHI column projection checks from error to warning",
    )
    p_lint.set_defaults(func=_cmd_lint)

    # 10. materialize
    p_mat = sub.add_parser(
        "materialize",
        help="Compile, materialize, index, and benchmark certified clinical views in PostgreSQL",
    )
    p_mat.add_argument(
        "--pack",
        action="append",
        default=[],
        help="Optional repeatable pack name or YAML path (defaults to base + sepsis3_sofa)",
    )
    p_mat.add_argument(
        "--schema",
        default="chartspec_views",
        help="Target PostgreSQL schema for materialized views (default: chartspec_views)",
    )
    p_mat.add_argument(
        "--benchmark",
        action="store_true",
        help="Benchmark raw CTE vs. materialized view query latency after applying",
    )
    p_mat.add_argument(
        "--iterations",
        type=int,
        default=5,
        help="Number of benchmark iterations per view (default: 5)",
    )
    p_mat.add_argument(
        "--dry-run",
        action="store_true",
        help="Compile and print idempotent PostgreSQL DDL without connecting to Postgres",
    )
    p_mat.add_argument("--db-url", default=None, help="Optional target Postgres connection URL")
    p_mat.add_argument("--json", action="store_true", help="Emit JSON output")
    p_mat.set_defaults(func=_cmd_materialize)

    # 11. bench
    p_bench = sub.add_parser(
        "bench",
        help="Run or score ChartSpec-Bench v1 across SQL, OpenAI, HTTP, and /ehr CUA tracks",
    )
    p_bench.add_argument(
        "--adapter",
        choices=("oracle", "openai", "http", "score"),
        default="oracle",
        help="Evaluation adapter or offline 'score' mode (default: oracle)",
    )
    p_bench.add_argument(
        "--dataset",
        type=Path,
        default=None,
        help="Benchmark directory or tasks.json path (default: eval/datasets/chartspec_bench_v1)",
    )
    p_bench.add_argument(
        "--base-url",
        default="http://localhost:4000/v1",
        help="OpenAI-compatible /v1 base URL (default: http://localhost:4000/v1)",
    )
    p_bench.add_argument("--model", default="gpt-4o", help="Model name for --adapter openai")
    p_bench.add_argument("--api-key", default="no-key", help="API key for --adapter openai")
    p_bench.add_argument(
        "--predictions",
        type=Path,
        default=None,
        help="Predictions JSON file path (required for --adapter score)",
    )
    p_bench.add_argument(
        "--webhook-url",
        default=None,
        help="External agent webhook URL (required for --adapter http)",
    )
    p_bench.add_argument(
        "--ehr-url",
        default="http://localhost:3000/ehr",
        help="EHR sandbox URL forwarded to HTTP/CUA agents (default: http://localhost:3000/ehr)",
    )
    p_bench.add_argument(
        "--track",
        choices=("sql", "ehr_cua"),
        default=None,
        help="Optional benchmark track filter",
    )
    p_bench.add_argument("--category", default=None, help="Optional task category filter")
    p_bench.add_argument("--limit", type=int, default=None, help="Limit number of tasks evaluated")
    p_bench.add_argument(
        "--with-ontology-context",
        action="store_true",
        help="Inject certified clinical ontology context into OpenAI system prompt",
    )
    p_bench.add_argument(
        "--linter-retry",
        action="store_true",
        help="Retry OpenAI completions once when chartspec lint flags clinical SQL issues",
    )
    p_bench.add_argument("--db-url", default=None, help="Optional read-only Postgres URL")
    p_bench.add_argument("--out", type=Path, default=None, help="Write JSON summary report to file")
    p_bench.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bench.set_defaults(func=_cmd_bench)

    # 12. init-pack
    p_init = sub.add_parser(
        "init-pack",
        help="Scaffold a modular clinical ontology pack, AST contracts YAML, and pytest file",
    )
    p_init.add_argument("name", help="Pack identifier slug (e.g. cardiac_biomarkers)")
    p_init.add_argument(
        "--domain",
        default="Clinical Analytics",
        help="Clinical domain label for the scaffolded pack",
    )
    p_init.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT_DIR / "ontology" / "packs",
        help="Directory where pack files will be created (default: ontology/packs)",
    )
    p_init.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing scaffold files if already present",
    )
    p_init.add_argument("--json", action="store_true", help="Emit JSON output")
    p_init.set_defaults(func=_cmd_init_pack)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
