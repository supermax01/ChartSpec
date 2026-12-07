"""CLI entrypoint for ChartSpec CI Schema-Drift & Metric Governance Guardrail."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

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
    parser.add_argument("--check-live-db", action="store_true")
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--markdown-out", type=Path, default=None)
    args = parser.parse_args()

    ddl_paths = [
        args.ddl_dir / "mimiciv_hosp.sql",
        args.ddl_dir / "mimiciv_icu.sql",
        args.ddl_dir / "fhir_r4.sql",
    ]
    report = check_drift(ddl_paths, args.spec)

    if args.check_live_db and report["status"] == "ok":
        pack = load_clinical_pack(args.spec)
        live_res = verify_pack_sql_live(pack, _default_db_url())
        report["live_sql_verified"] = len(live_res)

    md = render_drift_markdown(report)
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
