"""Unit and live-SQL verification tests for the ChartSpec Clinical Ontology Pack."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import psycopg
import pytest

from chartspec.ontology.pack import (
    build_eval_custom_analyses_json,
    build_eval_metadata_json,
    load_clinical_pack,
    validate_pack_sql_syntax,
    verify_pack_sql_live,
)
from scripts.apply_clinical_ontology import apply_ontology
from scripts.seed_clinical_db import _default_db_url

ROOT_DIR = Path(__file__).resolve().parent.parent
SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"


def test_clinical_pack_structure_and_sql_syntax():
    pack = load_clinical_pack(SPEC_PATH)
    assert len(pack["terms"]) == 22
    assert len(pack["sql_attributes"]) == 11
    assert len(pack["negative_probes"]) == 3

    schemas = {t["target_table"].split(".")[0] for t in pack["terms"]}
    assert schemas == {"mimiciv_hosp", "mimiciv_icu", "fhir_r4"}
    assert all(a.get("grain_key") for a in pack["sql_attributes"])

    errors = validate_pack_sql_syntax(pack)
    assert errors == [], f"SQL syntax errors: {errors}"

    meta = build_eval_metadata_json(pack)
    assert "icustays" in meta
    assert "fhir_observation_vitals_ed" in meta
    assert all("." not in k for k in meta)
    analyses = build_eval_custom_analyses_json(pack)
    assert len(analyses) == 11


def test_all_10_certified_sql_attributes_execute_on_live_postgres():
    pack = load_clinical_pack(SPEC_PATH)
    try:
        results = verify_pack_sql_live(pack, _default_db_url())
    except psycopg.OperationalError as exc:
        pytest.skip(
            f"Live PostgreSQL unavailable ({exc}); start Docker Compose and seed_clinical_db.py "
            "to execute live Postgres attribute checks."
        )
    assert len(results) == 11
    for r in results:
        assert r["row_count"] > 0
        assert r["row_count"] == r["distinct_grain_count"]
        assert r["elapsed_ms"] < 2000.0


def test_apply_ontology_certifies_validates_and_updates_idempotently():
    pack = load_clinical_pack(SPEC_PATH)
    calls: list[tuple[str, str]] = []

    # Build minimal mock term graph covering all 22 tables
    terms_payload = []
    nodes = []
    edges = []
    for idx, term in enumerate(pack["terms"], start=1):
        tid = f"term-{idx}"
        tbl_id = f"table-{idx}"
        schema, table = term["target_table"].split(".", 1)
        terms_payload.append({"id": tid, "name": term["name"]})
        nodes.append({"id": tid, "type": "Term", "label": term["name"]})
        nodes.append({"id": tbl_id, "type": "Table", "schema": schema, "name": table})
        edges.append({"source": tid, "target": tbl_id})

    existing_icu_attr = {"id": "attr-existing-1", "name": "first_24h_net_fluid_balance_ml"}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        calls.append((request.method, path))

        if request.method == "GET" and path == "/api/terms":
            return httpx.Response(200, json={"items": terms_payload})
        if request.method == "GET" and path == "/api/exploration/graph":
            return httpx.Response(200, json={"nodes": nodes, "edges": edges})
        if request.method == "PATCH" and path.startswith("/api/nodes/"):
            body = json.loads(request.content.decode())
            assert body["description_certified"] is True
            return httpx.Response(200, json={"ok": True})
        if request.method == "GET" and path.endswith("/column-attributes"):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "ca-col-1",
                            "source_column": "subject_id",
                            "primary_column": {"id": "col-node-1", "column_name": "subject_id"},
                        }
                    ]
                },
            )
        if request.method == "PATCH" and "/column-attributes/" in path:
            body = json.loads(request.content.decode())
            assert body["certified"] is True
            return httpx.Response(200, json={"ok": True})
        if request.method == "PATCH" and path.startswith("/api/terms/"):
            body = json.loads(request.content.decode())
            assert body["name_certified"] is True
            assert body["description_certified"] is True
            return httpx.Response(200, json={"ok": True})
        if request.method == "POST" and path == "/api/sql-attributes/validate":
            return httpx.Response(200, json={"valid": True})
        if request.method == "GET" and path.endswith("/sql-attributes"):
            if "/term-10/" in path:
                return httpx.Response(200, json={"items": [existing_icu_attr]})
            return httpx.Response(200, json={"items": []})
        if request.method == "PUT" and path.startswith("/api/sql-attributes/"):
            return httpx.Response(200, json={"ok": True})
        if request.method == "POST" and path == "/api/sql-attributes":
            return httpx.Response(201, json={"data": {"id": "new-attr"}})
        if request.method == "PATCH" and path.startswith("/api/sql-attributes/"):
            body = json.loads(request.content.decode())
            assert body["certified"] is True
            return httpx.Response(200, json={"ok": True})
        if request.method == "GET" and path == "/api/custom-analyses":
            return httpx.Response(200, json={"data": []})
        if request.method == "POST" and path == "/api/custom-analyses/validate":
            return httpx.Response(200, json={"valid": True})
        if request.method == "POST" and path == "/api/custom-analyses":
            return httpx.Response(201, json={"id": "ca-1"})
        return httpx.Response(404, json={"detail": f"Unhandled {request.method} {path}"})

    with httpx.Client(base_url="http://mock.ao", transport=httpx.MockTransport(handler)) as client:
        receipt = apply_ontology(client, pack)

    assert receipt["certified_terms_count"] == 22
    assert receipt["certified_column_attributes_count"] == 22
    assert receipt["hydrated_table_nodes_count"] == 22
    assert receipt["unmatched_terms"] == []
    assert len(receipt["sql_attributes"]) == 11
    actions = {a["name"]: a["action"] for a in receipt["sql_attributes"]}
    assert actions["first_24h_net_fluid_balance_ml"] == "updated"
    assert actions["ed_admitting_encounter_to_icu_bridge"] == "created"
    assert actions["ed_to_icu_triage_shock_index"] == "created"


def test_apply_ontology_fails_fast_on_422_sql_validation():
    pack = load_clinical_pack(SPEC_PATH)
    pack = {
        **pack,
        "terms": [pack["terms"][0]],
        "sql_attributes": [
            {
                "name": "bad_attr",
                "term_name": pack["terms"][0]["name"],
                "target_table": pack["terms"][0]["target_table"],
                "description": "invalid",
                "expression": "SELECT * FROM mimiciv_hosp.patients",
            }
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/terms":
            return httpx.Response(200, json=[{"id": "term-1", "name": "Patient"}])
        if path == "/api/exploration/graph":
            return httpx.Response(200, json={"nodes": [], "edges": []})
        if request.method == "PATCH":
            return httpx.Response(200, json={"ok": True})
        if path == "/api/sql-attributes/validate":
            return httpx.Response(422, json={"detail": "Column not found in catalog"})
        return httpx.Response(500)

    with httpx.Client(base_url="http://mock.ao", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match="failed validation \\(422\\)"):
            apply_ontology(client, pack)
