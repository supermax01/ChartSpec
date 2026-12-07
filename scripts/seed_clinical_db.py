"""Download open-access MIMIC-IV Demo v2.2 & MIMIC-IV FHIR Demo v2.1.0, verify SHA-256,
and load mimiciv_hosp, mimiciv_icu, and fhir_r4 into a single Postgres database.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import psycopg
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.fhir_bridge import (  # noqa: E402
    extract_rows,
    generate_postgres_ddl,
    generate_starter_ossie_yaml,
    load_view_definitions,
)

MIMIC_BASE_URL = "https://physionet.org/files/mimic-iv-demo/2.2"
FHIR_BASE_URL = "https://physionet.org/files/mimic-iv-fhir-demo/2.1.0"

MIMIC_FILES = [
    # hosp (parent reference / dictionary tables first)
    "hosp/patients.csv.gz",
    "hosp/admissions.csv.gz",
    "hosp/d_hcpcs.csv.gz",
    "hosp/d_icd_diagnoses.csv.gz",
    "hosp/d_icd_procedures.csv.gz",
    "hosp/d_labitems.csv.gz",
    "hosp/provider.csv.gz",
    "hosp/diagnoses_icd.csv.gz",
    "hosp/drgcodes.csv.gz",
    "hosp/emar.csv.gz",
    "hosp/emar_detail.csv.gz",
    "hosp/hcpcsevents.csv.gz",
    "hosp/labevents.csv.gz",
    "hosp/microbiologyevents.csv.gz",
    "hosp/omr.csv.gz",
    "hosp/pharmacy.csv.gz",
    "hosp/poe.csv.gz",
    "hosp/poe_detail.csv.gz",
    "hosp/prescriptions.csv.gz",
    "hosp/procedures_icd.csv.gz",
    "hosp/services.csv.gz",
    "hosp/transfers.csv.gz",
    # icu
    "icu/caregiver.csv.gz",
    "icu/d_items.csv.gz",
    "icu/icustays.csv.gz",
    "icu/chartevents.csv.gz",
    "icu/datetimeevents.csv.gz",
    "icu/ingredientevents.csv.gz",
    "icu/inputevents.csv.gz",
    "icu/outputevents.csv.gz",
    "icu/procedureevents.csv.gz",
]

FHIR_FILES = [
    "fhir/MimicPatient.ndjson.gz",
    "fhir/MimicEncounter.ndjson.gz",
    "fhir/MimicEncounterED.ndjson.gz",
    "fhir/MimicEncounterICU.ndjson.gz",
    "fhir/MimicCondition.ndjson.gz",
    "fhir/MimicConditionED.ndjson.gz",
    "fhir/MimicObservationVitalSignsED.ndjson.gz",
    "fhir/MimicMedicationAdministrationICU.ndjson.gz",
]


def _default_db_url() -> str:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    user = os.environ.get("POSTGRES_USER") or cfg.get("POSTGRES_USER") or "postgres"
    password = (
        os.environ.get("POSTGRES_PASSWORD")
        or cfg.get("POSTGRES_PASSWORD")
        or "chartspec-dev-password"
    )
    port = os.environ.get("POSTGRES_PORT") or cfg.get("POSTGRES_PORT") or "5432"
    db_name = (
        os.environ.get("CLINICAL_DB_NAME")
        or cfg.get("CLINICAL_DB_NAME")
        or "chartspec_clinical"
    )
    return f"postgresql://{user}:{password}@localhost:{port}/{db_name}"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_sha256sums(text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        digest, rel = line.split(None, 1)
        sums[rel.strip()] = digest.strip().lower()
    return sums


def download_and_verify(
    client: httpx.Client,
    base_url: str,
    rel_files: list[str],
    dest_root: Path,
) -> None:
    dest_root.mkdir(parents=True, exist_ok=True)
    sums_path = dest_root / "SHA256SUMS.txt"
    resp = client.get(f"{base_url}/SHA256SUMS.txt")
    resp.raise_for_status()
    sums_path.write_text(resp.text, encoding="utf-8")
    expected = _parse_sha256sums(resp.text)

    for rel in rel_files:
        if rel not in expected:
            raise RuntimeError(
                f"Missing expected SHA-256 entry for {rel} in {base_url}/SHA256SUMS.txt"
            )
        out_path = dest_root / rel
        out_path.parent.mkdir(parents=True, exist_ok=True)

        if out_path.exists() and _sha256_file(out_path) == expected[rel]:
            print(f"  [cached ok] {rel}")
            continue

        print(f"  [downloading] {rel}...")
        with client.stream("GET", f"{base_url}/{rel}") as r:
            r.raise_for_status()
            with out_path.open("wb") as f:
                for chunk in r.iter_bytes(chunk_size=65536):
                    f.write(chunk)

        actual = _sha256_file(out_path)
        if actual != expected[rel]:
            out_path.unlink(missing_ok=True)
            raise RuntimeError(
                f"SHA-256 mismatch for {rel}: expected {expected[rel]}, got {actual}"
            )
        print(f"  [verified]    {rel} ({actual[:12]}...)")


def _copy_csv_gz(conn: psycopg.Connection, schema: str, table: str, csv_gz_path: Path) -> int:
    with gzip.open(csv_gz_path, "rt", encoding="utf-8", newline="") as f:
        header_line = f.readline().strip()
        if not header_line:
            return 0
        cols = [c.strip() for c in next(csv.reader([header_line]))]
        col_list = ", ".join(cols)
        f.seek(0)
        copy_sql = (
            f"COPY {schema}.{table} ({col_list}) FROM STDIN "
            "WITH (FORMAT csv, HEADER true, NULL '')"
        )
        with conn.cursor() as cur:
            with cur.copy(copy_sql) as copy:
                while chunk := f.read(1024 * 512):
                    copy.write(chunk)
            cur.execute(f"SELECT COUNT(*) FROM {schema}.{table}")
            return int(cur.fetchone()[0])


def _copy_rows(
    conn: psycopg.Connection,
    schema: str,
    table: str,
    columns: list[str],
    rows: list[dict[str, Any]],
) -> int:
    if not rows:
        return 0
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: ("" if row.get(k) is None else row[k]) for k in columns})
    buf.seek(0)
    col_list = ", ".join(columns)
    copy_sql = (
        f"COPY {schema}.{table} ({col_list}) FROM STDIN "
        "WITH (FORMAT csv, HEADER true, NULL '')"
    )
    with conn.cursor() as cur:
        with cur.copy(copy_sql) as copy:
            copy.write(buf.getvalue())
        cur.execute(f"SELECT COUNT(*) FROM {schema}.{table}")
        return int(cur.fetchone()[0])


def _run_sql_file(conn: psycopg.Connection, sql_path: Path) -> None:
    sql_text = sql_path.read_text(encoding="utf-8")
    with conn.cursor() as cur:
        cur.execute(sql_text)


def seed_database(
    *,
    db_url: str,
    mimic_dir: Path,
    fhir_dir: Path,
    drop: bool,
) -> dict[str, int]:
    ddl_dir = ROOT_DIR / "data" / "ddl"
    vd_dir = ROOT_DIR / "data" / "view_definitions"
    view_defs = load_view_definitions(vd_dir)

    # Generate fhir_r4.sql & starter Ossie YAML deterministically from ViewDefinitions
    fhir_ddl_path = ddl_dir / "fhir_r4.sql"
    fhir_ddl_path.write_text(generate_postgres_ddl(view_defs), encoding="utf-8")

    exports_dir = ROOT_DIR / "ontology" / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    (exports_dir / "fhir_r4.starter.ossie.yaml").write_text(
        generate_starter_ossie_yaml(view_defs), encoding="utf-8"
    )

    counts: dict[str, int] = {}
    with psycopg.connect(db_url, autocommit=True) as conn:
        if drop:
            with conn.cursor() as cur:
                cur.execute("DROP SCHEMA IF EXISTS fhir_r4 CASCADE;")
                cur.execute("DROP SCHEMA IF EXISTS mimiciv_icu CASCADE;")
                cur.execute("DROP SCHEMA IF EXISTS mimiciv_hosp CASCADE;")

        print("\nCreating schemas & tables...")
        _run_sql_file(conn, ddl_dir / "mimiciv_hosp.sql")
        _run_sql_file(conn, ddl_dir / "mimiciv_icu.sql")
        _run_sql_file(conn, fhir_ddl_path)

        print("\nLoading MIMIC-IV Demo v2.2 CSVs...")
        for rel in MIMIC_FILES:
            schema_prefix, filename = rel.split("/", 1)
            schema = "mimiciv_hosp" if schema_prefix == "hosp" else "mimiciv_icu"
            table = filename.removesuffix(".csv.gz")
            n = _copy_csv_gz(conn, schema, table, mimic_dir / rel)
            counts[f"{schema}.{table}"] = n
            print(f"  {schema}.{table:<30} {n:>8,} rows")

        print("\nFlattening & loading MIMIC-IV FHIR Demo v2.1.0 via ViewDefinitions...")
        for vd in view_defs:
            schema = vd.get("schema", "fhir_r4")
            table = vd["name"]
            cols = [c["name"] for c in vd["columns"]]
            pk_cols = vd.get("primary_key") or []
            seen_pks: set[tuple[Any, ...]] = set()
            all_rows: list[dict[str, Any]] = []

            for rel_file in vd["source_files"]:
                source_tag = Path(rel_file).name.removesuffix(".ndjson.gz")
                with gzip.open(fhir_dir / rel_file, "rt", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        resource = json.loads(line)
                        for row in extract_rows(vd, resource, source_tag=source_tag):
                            if pk_cols:
                                pk_key = tuple(row.get(k) for k in pk_cols)
                                if pk_key in seen_pks:
                                    continue
                                seen_pks.add(pk_key)
                            all_rows.append(row)

            n = _copy_rows(conn, schema, table, cols, all_rows)
            counts[f"{schema}.{table}"] = n
            print(f"  {schema}.{table:<30} {n:>8,} rows")

        _verify_integrity(conn, counts)
    return counts


def _verify_integrity(conn: psycopg.Connection, counts: dict[str, int]) -> None:
    print("\nRunning integrity checks...")
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM mimiciv_hosp.patients;")
        hosp_patients = int(cur.fetchone()[0])
        cur.execute("SELECT COUNT(*) FROM fhir_r4.fhir_patient;")
        fhir_patients = int(cur.fetchone()[0])
        cur.execute(
            """
            SELECT COUNT(*)
            FROM mimiciv_hosp.patients p
            JOIN fhir_r4.fhir_patient fp ON p.subject_id = fp.mimic_subject_id;
            """
        )
        overlap = int(cur.fetchone()[0])

        cur.execute(
            """
            SELECT COUNT(DISTINCT i.stay_id)
            FROM mimiciv_icu.icustays i
            JOIN fhir_r4.fhir_encounter fe ON i.hadm_id = fe.mimic_hadm_id
            JOIN fhir_r4.fhir_encounter_ed fed ON fed.part_of_encounter_fhir_id = fe.fhir_id
            JOIN fhir_r4.fhir_observation_vitals_ed fv ON fv.encounter_fhir_id = fed.fhir_id;
            """
        )
        ed_icu_linked = int(cur.fetchone()[0])

    assert hosp_patients == 100, f"Expected 100 mimiciv_hosp.patients, got {hosp_patients}"
    assert fhir_patients == 100, f"Expected 100 fhir_r4.fhir_patient, got {fhir_patients}"
    assert overlap == 100, f"Expected 100% patient overlap, got {overlap}"
    for required in (
        "mimiciv_icu.icustays",
        "mimiciv_icu.chartevents",
        "mimiciv_icu.inputevents",
        "mimiciv_icu.outputevents",
        "mimiciv_hosp.labevents",
        "fhir_r4.fhir_encounter_ed",
        "fhir_r4.fhir_observation_vitals_ed",
        "fhir_r4.fhir_condition",
        "fhir_r4.fhir_med_admin_icu",
    ):
        assert counts.get(required, 0) > 0, f"Expected non-zero rows in {required}"
    assert ed_icu_linked > 0, "Expected non-zero ED-to-ICU FHIR vital sign linkage"
    print(
        f"  OK: 100/100 patient overlap | {ed_icu_linked} ICU stays linked to ED FHIR triage vitals"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--drop", action="store_true", help="Drop & recreate clinical schemas first"
    )
    parser.add_argument(
        "--skip-download", action="store_true", help="Use cached files in data/raw/"
    )
    parser.add_argument(
        "--download-only", action="store_true", help="Download & verify SHA-256 only"
    )
    parser.add_argument(
        "--db-url", default=_default_db_url(), help="Target Postgres connection URL"
    )
    args = parser.parse_args()

    raw_dir = ROOT_DIR / "data" / "raw"
    mimic_dir = raw_dir / "mimic-iv-demo-2.2"
    fhir_dir = raw_dir / "mimic-iv-fhir-demo-2.1.0"

    if not args.skip_download:
        with httpx.Client(timeout=120.0, follow_redirects=True) as client:
            print("Fetching & verifying MIMIC-IV Clinical Database Demo v2.2...")
            download_and_verify(client, MIMIC_BASE_URL, MIMIC_FILES, mimic_dir)
            print("Fetching & verifying MIMIC-IV Clinical Database Demo on FHIR v2.1.0...")
            download_and_verify(client, FHIR_BASE_URL, FHIR_FILES, fhir_dir)

    if args.download_only:
        print("Download & SHA-256 verification complete.")
        return

    seed_database(
        db_url=args.db_url,
        mimic_dir=mimic_dir,
        fhir_dir=fhir_dir,
        drop=args.drop,
    )


if __name__ == "__main__":
    main()
