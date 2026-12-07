"""Idempotent REST & PostgreSQL provisioner for ChartSpec Clinical Governance.

Applies:
1. Optional idempotent PostgreSQL `chartspec_readonly` SELECT-only execution role
   (`--ensure-readonly-role`).
2. Auto Ontology Semantic Zones (`/api/zones` & `/api/zones/{id}/status`).
3. Clinical Governance Tags <= 25 chars (`/api/tags`), including system-protected `"PII"`.
4. Explicit PII / PHI-Quasi-Identifier / FHIR-Bridge / Clinician-Certified attachments
   (`/api/tags/{id}/targets`), verifying live `sample_values` withholding on PII columns.
5. Rule-based auto-tagging (`/api/rules` with PascalCase `filters.objects`).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.governance.zones_and_pii import (  # noqa: E402
    DEFAULT_GOVERNANCE_SPEC_PATH,
    apply_clinical_governance,
    ensure_readonly_postgres_role,
    run_apply_governance,
)

__all__ = [
    "apply_clinical_governance",
    "ensure_readonly_postgres_role",
    "main",
    "run_apply_governance",
]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--spec",
        type=Path,
        default=DEFAULT_GOVERNANCE_SPEC_PATH,
        help="Path to ontology/governance.spec.yaml",
    )
    parser.add_argument(
        "--api-url",
        default=None,
        help="Auto Ontology base URL (:3000 Next.js proxy or :3001 FastAPI backend)",
    )
    parser.add_argument(
        "--api-token",
        default=os.environ.get("AUTO_ONTOLOGY_API_TOKEN", ""),
        help="Optional API token (uses Better Auth email/password when omitted)",
    )
    parser.add_argument("--email", default=None, help="Admin email for :3000 sign-in")
    parser.add_argument("--password", default=None, help="Admin password for :3000 sign-in")
    parser.add_argument("--dry-run", action="store_true", help="Validate spec & catalog only")
    parser.add_argument(
        "--disable-zone",
        default=None,
        help="Disable a Semantic Zone by name or UUID via PATCH /api/zones/{id}/status",
    )
    parser.add_argument(
        "--enable-zone",
        default=None,
        help="Enable a Semantic Zone by name or UUID via PATCH /api/zones/{id}/status",
    )
    parser.add_argument(
        "--ensure-readonly-role",
        action="store_true",
        help="Idempotently provision SELECT-only chartspec_readonly role on PostgreSQL",
    )
    parser.add_argument(
        "--readonly-role-only",
        action="store_true",
        help="Only provision chartspec_readonly PostgreSQL role without calling Auto Ontology API",
    )
    parser.add_argument(
        "--db-url",
        default=None,
        help="Admin PostgreSQL URL for --ensure-readonly-role (defaults to CLINICAL_DB_URL / .env)",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional path to write JSON governance receipt",
    )
    args = parser.parse_args(argv)

    if args.readonly_role_only:
        receipt = {"readonly_postgres_role": ensure_readonly_postgres_role(args.db_url)}
    else:
        receipt = run_apply_governance(
            spec_path=args.spec,
            api_url=args.api_url,
            api_token=args.api_token,
            email=args.email,
            password=args.password,
            dry_run=args.dry_run,
            disable_zone=args.disable_zone,
            enable_zone=args.enable_zone,
            ensure_readonly_role=args.ensure_readonly_role,
            db_url=args.db_url,
        )

    rendered = json.dumps(receipt, indent=2)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
