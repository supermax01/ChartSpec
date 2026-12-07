"""CLI verifier for tamper-evident ChartSpec SHA-256 clinical attestation receipts.

Supports both browser-downloaded `chartspec-attestation-v1` and Python `chartspec-attestation-v2`
receipts, with optional read-only PostgreSQL query re-execution (`--reexecute`) using the
least-privilege `chartspec_readonly` role and SQLGlot PHI column leakage checks.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.governance.attestation import verify_attestation_receipt  # noqa: E402
from chartspec.governance.zones_and_pii import build_readonly_db_url  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "receipt",
        type=Path,
        help="Path to ChartSpec attestation receipt JSON file",
    )
    parser.add_argument(
        "--reexecute",
        action="store_true",
        help="Re-execute sql_code in a read-only PostgreSQL transaction (chartspec_readonly)",
    )
    parser.add_argument(
        "--db-url",
        default=None,
        help="Explicit PostgreSQL URL for re-execution (defaults to chartspec_readonly DSN)",
    )
    parser.add_argument(
        "--provenance-receipt",
        type=Path,
        default=None,
        help="Optional path to ontology/provenance_receipt.json to verify ontology_sha256",
    )
    parser.add_argument(
        "--strict-ontology-sha",
        action="store_true",
        help="Fail verification if ontology_sha256 does not match provenance_receipt.json",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write verification report JSON",
    )
    args = parser.parse_args(argv)

    effective_db_url: str | None = args.db_url
    if args.reexecute and not effective_db_url:
        effective_db_url = build_readonly_db_url()

    prov_path = args.provenance_receipt
    if args.strict_ontology_sha and prov_path is None:
        default_prov = ROOT_DIR / "ontology" / "provenance_receipt.json"
        if default_prov.exists():
            prov_path = default_prov

    report = verify_attestation_receipt(
        args.receipt,
        db_url=effective_db_url,
        provenance_receipt_path=prov_path,
        strict_ontology_sha=args.strict_ontology_sha,
    )

    rendered = json.dumps(report, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
