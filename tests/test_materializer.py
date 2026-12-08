"""Unit and live-Postgres tests for certified clinical view materialization."""

from __future__ import annotations

from pathlib import Path

import psycopg
import pytest
import sqlglot

from chartspec.governance.zones_and_pii import build_readonly_db_url
from chartspec.ontology.materializer import (
    _unique_index_name,
    apply_certified_views,
    benchmark_view_speedup,
    compile_certified_views_sql,
)
from chartspec.ontology.pack import load_clinical_pack, merge_clinical_packs
from scripts.seed_clinical_db import _default_db_url

ROOT_DIR = Path(__file__).resolve().parent.parent
BASE_PACK_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"
SEPSIS_PACK_PATH = ROOT_DIR / "ontology" / "packs" / "sepsis3_sofa.spec.yaml"
PACK_PATHS = [BASE_PACK_PATH, SEPSIS_PACK_PATH]


def test_compile_certified_views_sql_covers_all_14_attributes_and_indexes():
    ddl = compile_certified_views_sql(PACK_PATHS, schema="chartspec_views", materialized=True)

    merged = merge_clinical_packs(
        load_clinical_pack(BASE_PACK_PATH),
        [load_clinical_pack(SEPSIS_PACK_PATH)],
    )
    attrs = merged["sql_attributes"]
    assert len(attrs) == 14

    assert "CREATE SCHEMA IF NOT EXISTS chartspec_views;" in ddl
    for attr in attrs:
        name = attr["name"]
        grain_cols = ", ".join(attr["grain_key"])
        idx_name = _unique_index_name(name)
        assert len(idx_name) <= 63
        assert f"CREATE MATERIALIZED VIEW IF NOT EXISTS chartspec_views.{name} AS" in ddl
        expected_idx_sql = (
            f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} "
            f"ON chartspec_views.{name} ({grain_cols});"
        )
        assert expected_idx_sql in ddl

    assert "GRANT USAGE ON SCHEMA chartspec_views TO chartspec_readonly;" in ddl
    assert "GRANT SELECT ON ALL TABLES IN SCHEMA chartspec_views TO chartspec_readonly;" in ddl

    parsed = sqlglot.parse(ddl, read="postgres")
    assert len(parsed) >= 29


def test_compile_certified_views_sql_non_materialized_and_identifier_guard():
    ddl = compile_certified_views_sql(PACK_PATHS, schema="custom_views", materialized=False)
    assert "CREATE SCHEMA IF NOT EXISTS custom_views;" in ddl
    assert "CREATE OR REPLACE VIEW custom_views.first_24h_sofa_score_breakdown AS" in ddl
    assert "CREATE MATERIALIZED VIEW" not in ddl
    assert "CREATE UNIQUE INDEX" not in ddl

    with pytest.raises(ValueError):
        compile_certified_views_sql(PACK_PATHS, schema="bad-schema; DROP TABLE x")


@pytest.mark.live_postgres
def test_live_postgres_apply_certified_views_parity_indexes_readonly_and_speedup():
    db_url = _default_db_url()
    try:
        report = apply_certified_views(
            db_url,
            PACK_PATHS,
            schema="chartspec_views",
            refresh=True,
        )
    except psycopg.OperationalError as exc:
        pytest.skip(f"Live PostgreSQL unavailable ({exc})")

    assert report["schema"] == "chartspec_views"
    assert report["view_count"] == 14
    assert report["parity_verified"] is True
    assert report["readonly_granted"] is True

    by_name = {v["name"]: v for v in report["views"]}
    assert by_name["first_24h_sofa_score_breakdown"]["row_count"] == 140
    assert by_name["sepsis3_physiological_vs_icd_cohort"]["row_count"] == 140
    assert by_name["ed_admitting_encounter_to_icu_bridge"]["row_count"] == 77
    assert by_name["ed_to_icu_triage_shock_index"]["row_count"] == 69
    assert all(v["row_count"] == v["raw_row_count"] > 0 for v in report["views"])

    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.relname AS view_name, i.relname AS index_name, ix.indisunique
            FROM pg_class t
            JOIN pg_namespace n ON n.oid = t.relnamespace
            JOIN pg_index ix ON ix.indrelid = t.oid
            JOIN pg_class i ON i.oid = ix.indexrelid
            WHERE n.nspname = 'chartspec_views'
              AND t.relkind = 'm'
            """
        )
        idx_rows = cur.fetchall()
    unique_indexed_views = {row[0] for row in idx_rows if row[2] is True}
    assert unique_indexed_views == set(by_name.keys())

    # Verify least-privilege chartspec_readonly role can query materialized views
    readonly_url = build_readonly_db_url(db_url)
    with psycopg.connect(readonly_url) as ro_conn, ro_conn.cursor() as ro_cur:
        ro_cur.execute("SELECT COUNT(*) FROM chartspec_views.sepsis3_physiological_vs_icd_cohort;")
        assert ro_cur.fetchone()[0] == 140

    bench = benchmark_view_speedup(db_url, PACK_PATHS, schema="chartspec_views", iterations=5)
    assert bench["view_count"] == 14
    assert bench["median_view_ms"] < bench["median_raw_ms"]
    assert bench["speedup_factor"] > 1.0
