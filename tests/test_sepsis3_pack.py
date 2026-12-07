"""Tests for modular clinical ontology pack merging and the Sepsis-3 / 6-organ SOFA pack."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import psycopg
import pytest

from chartspec.ontology.pack import (
    build_eval_custom_analyses_json,
    load_clinical_pack,
    load_clinical_pack_with_addons,
    merge_clinical_packs,
    resolve_pack_path,
    validate_pack_sql_syntax,
    verify_pack_sql_live,
)
from scripts.apply_clinical_ontology import apply_ontology
from scripts.seed_clinical_db import _default_db_url

ROOT_DIR = Path(__file__).resolve().parent.parent
BASE_SPEC_PATH = ROOT_DIR / "ontology" / "clinical_pack.spec.yaml"
SEPSIS3_SPEC_PATH = ROOT_DIR / "ontology" / "packs" / "sepsis3_sofa.spec.yaml"


def test_resolve_pack_path_and_sepsis3_sql_syntax():
    resolved = resolve_pack_path("sepsis3_sofa", root_dir=ROOT_DIR)
    assert resolved == SEPSIS3_SPEC_PATH.resolve()
    assert resolve_pack_path(SEPSIS3_SPEC_PATH) == SEPSIS3_SPEC_PATH.resolve()

    with pytest.raises(FileNotFoundError):
        resolve_pack_path("nonexistent_clinical_pack_xyz", root_dir=ROOT_DIR)

    sepsis_pack = load_clinical_pack(SEPSIS3_SPEC_PATH)
    assert len(sepsis_pack["sql_attributes"]) == 3
    attr_names = [a["name"] for a in sepsis_pack["sql_attributes"]]
    assert attr_names == [
        "first_24h_sofa_score_breakdown",
        "sepsis3_suspected_infection_onset",
        "sepsis3_physiological_vs_icd_cohort",
    ]
    for attr in sepsis_pack["sql_attributes"]:
        assert attr["term_name"] == "ICU Stay"
        assert attr["target_table"] == "mimiciv_icu.icustays"
        assert attr["grain_key"] == ["stay_id"]
        assert attr["certified"] is True

    errors = validate_pack_sql_syntax(sepsis_pack)
    assert errors == [], f"SQLGlot syntax errors in sepsis3_sofa.spec.yaml: {errors}"


def test_modular_pack_merge_backward_compatibility_and_idempotence():
    base_only = load_clinical_pack(BASE_SPEC_PATH)
    base_via_addons_none = load_clinical_pack_with_addons(BASE_SPEC_PATH, None)
    assert base_via_addons_none == base_only
    assert len(base_via_addons_none["terms"]) == 22
    assert len(base_via_addons_none["sql_attributes"]) == 11

    merged = load_clinical_pack_with_addons(BASE_SPEC_PATH, ["sepsis3_sofa"])
    assert len(merged["terms"]) == 22
    assert len(merged["sql_attributes"]) == 14
    assert len(build_eval_custom_analyses_json(merged)) == 14
    assert validate_pack_sql_syntax(merged) == []
    assert merged.get("addon_packs") == ["ChartSpec Sepsis-3 & 6-Organ SOFA Modular Pack"]

    # Base pack must not have been mutated in place
    assert len(base_only["sql_attributes"]) == 11

    # Duplicate --pack reference deduplicates idempotently to 14 attributes
    merged_twice = load_clinical_pack_with_addons(
        BASE_SPEC_PATH, ["sepsis3_sofa", "sepsis3_sofa"]
    )
    assert len(merged_twice["sql_attributes"]) == 14

    # Empty extra_packs list leaves base pack untouched
    assert merge_clinical_packs(base_only, []) == base_only


def test_apply_ontology_with_merged_sepsis3_pack_mock_transport():
    merged = load_clinical_pack_with_addons(BASE_SPEC_PATH, ["sepsis3_sofa"])

    terms_payload = []
    nodes = []
    edges = []
    for idx, term in enumerate(merged["terms"], start=1):
        tid = f"term-{idx}"
        tbl_id = f"table-{idx}"
        schema, table = term["target_table"].split(".", 1)
        terms_payload.append({"id": tid, "name": term["name"]})
        nodes.append({"id": tid, "type": "Term", "label": term["name"]})
        nodes.append({"id": tbl_id, "type": "Table", "schema": schema, "name": table})
        edges.append({"source": tid, "target": tbl_id})

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path == "/api/terms":
            return httpx.Response(200, json={"items": terms_payload})
        if request.method == "GET" and path == "/api/exploration/graph":
            return httpx.Response(200, json={"nodes": nodes, "edges": edges})
        if request.method == "PATCH" and path.startswith("/api/nodes/"):
            return httpx.Response(200, json={"ok": True})
        if request.method == "GET" and path.endswith("/column-attributes"):
            return httpx.Response(200, json={"data": []})
        if request.method == "PATCH" and path.startswith("/api/terms/"):
            return httpx.Response(200, json={"ok": True})
        if request.method == "GET" and path.endswith("/sql-attributes"):
            return httpx.Response(200, json={"items": []})
        if request.method == "POST" and path == "/api/sql-attributes/validate":
            body = json.loads(request.content.decode())
            assert body["expression"]
            return httpx.Response(200, json={"valid": True})
        if request.method == "POST" and path == "/api/sql-attributes":
            return httpx.Response(201, json={"data": {"id": "new-attr"}})
        if request.method == "PATCH" and path.startswith("/api/sql-attributes/"):
            return httpx.Response(200, json={"ok": True})
        if request.method == "GET" and path == "/api/custom-analyses":
            return httpx.Response(200, json={"data": []})
        if request.method == "POST" and path == "/api/custom-analyses/validate":
            return httpx.Response(200, json={"valid": True})
        if request.method == "POST" and path == "/api/custom-analyses":
            return httpx.Response(201, json={"id": "ca-1"})
        return httpx.Response(404, json={"detail": f"Unhandled {request.method} {path}"})

    with httpx.Client(base_url="http://mock.ao", transport=httpx.MockTransport(handler)) as client:
        receipt = apply_ontology(client, merged)

    assert receipt["certified_terms_count"] == 22
    assert receipt["unmatched_terms"] == []
    assert len(receipt["sql_attributes"]) == 14
    attr_names = {a["name"] for a in receipt["sql_attributes"]}
    assert {
        "first_24h_sofa_score_breakdown",
        "sepsis3_suspected_infection_onset",
        "sepsis3_physiological_vs_icd_cohort",
    }.issubset(attr_names)


@pytest.mark.live_postgres
def test_live_postgres_sepsis3_and_6_organ_sofa_pack():
    sepsis_pack = load_clinical_pack(SEPSIS3_SPEC_PATH)
    db_url = _default_db_url()
    try:
        results = verify_pack_sql_live(sepsis_pack, db_url)
    except psycopg.OperationalError as exc:
        pytest.skip(f"Live PostgreSQL unavailable ({exc})")

    assert len(results) == 3
    for res in results:
        assert res["row_count"] == 140
        assert res["distinct_grain_count"] == 140
        assert res["elapsed_ms"] < 2000.0

    attrs_by_name = {a["name"]: a["expression"] for a in sepsis_pack["sql_attributes"]}
    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        # 1. Verify 6-organ SOFA breakdown bounds & cohort counts
        cur.execute(attrs_by_name["first_24h_sofa_score_breakdown"])
        sofa_rows = cur.fetchall()
        assert len(sofa_rows) == 140
        for row in sofa_rows:
            _, resp, coag, liver, cv, cns, renal, total = row
            for organ_score in (resp, coag, liver, cv, cns, renal):
                assert 0 <= organ_score <= 4
            assert total == resp + coag + liver + cv + cns + renal
            assert 0 <= total <= 24

        assert sum(r[1] > 0 for r in sofa_rows) == 87
        assert sum(r[2] > 0 for r in sofa_rows) == 49
        assert sum(r[3] > 0 for r in sofa_rows) == 18
        assert sum(r[4] > 0 for r in sofa_rows) == 121
        assert sum(r[5] > 0 for r in sofa_rows) == 93
        assert sum(r[6] > 0 for r in sofa_rows) == 59

        # 2. Verify Sepsis-3 suspected infection onset (89/140 stays)
        cur.execute(attrs_by_name["sepsis3_suspected_infection_onset"])
        inf_rows = cur.fetchall()
        assert len(inf_rows) == 140
        assert sum(bool(r[1]) for r in inf_rows) == 89
        assert all((r[2] is not None) == bool(r[1]) for r in inf_rows)

        # 3. Verify Physiological Sepsis-3 (83) vs ICD-Coded Sepsis (26) discordance
        cur.execute(attrs_by_name["sepsis3_physiological_vs_icd_cohort"])
        cohort_rows = cur.fetchall()
        assert len(cohort_rows) == 140
        sepsis3_count = sum(bool(r[3]) for r in cohort_rows)
        icd_count = sum(bool(r[4]) for r in cohort_rows)
        assert sepsis3_count == 83
        assert icd_count == 26

        categories: dict[str, int] = {}
        for row in cohort_rows:
            cat = str(row[5])
            categories[cat] = categories.get(cat, 0) + 1
        assert categories == {
            "Concordant Sepsis-3 & ICD": 24,
            "Undercoded Sepsis-3 (No ICD)": 59,
            "ICD-Only (SOFA<2 or Late)": 2,
            "Non-Sepsis": 55,
        }
