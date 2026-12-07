"""CLI entrypoint for ChartSpec CI Schema-Drift & Clinical Data Contracts Guardrail."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.drift.contracts import (  # noqa: E402
    check_clinical_contracts,
    load_pack_with_optional_addons,
    render_contracts_markdown,
)
from chartspec.drift.detector import check_drift, render_drift_markdown  # noqa: E402
from chartspec.ontology.pack import load_clinical_pack, verify_pack_sql_live  # noqa: E402
from scripts.seed_clinical_db import _default_db_url  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ddl-dir", type=Path, default=ROOT_DIR / "data" / "ddl")
    parser.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
    )
    parser.add_argument(
        "--pack",
        action="append",
        default=[],
        help="Optional repeatable addon clinical pack(s) to verify against contracts",
    )
    parser.add_argument(
        "--contracts",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_contracts.yaml",
        help="Declarative clinical contracts YAML path",
    )
    parser.add_argument("--check-contracts", action="store_true")
    parser.add_argument("--check-live-db", action="store_true")
    parser.add_argument("--db-url", default=None)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--markdown-out", type=Path, default=None)
    args = parser.parse_args()

    ddl_paths = [
        args.ddl_dir / "mimiciv_hosp.sql",
        args.ddl_dir / "mimiciv_icu.sql",
        args.ddl_dir / "fhir_r4.sql",
    ]
    report = check_drift(ddl_paths, args.spec)
    db_url = (args.db_url or _default_db_url()) if args.check_live_db else None

    if args.check_live_db and report["status"] == "ok" and db_url is not None:
        pack = load_clinical_pack(args.spec)
        live_res = verify_pack_sql_live(pack, db_url)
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

    md = "\n\n".join(md_sections) + "\n"
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.markdown_out:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")

    print(md)
    if report["status"] != "ok":
        sys.exit(1)


if __name__ == "__main__":
    main()
