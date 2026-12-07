"""Offline OpenAPI MockTransport, SQLGlot PHI/attestation, and live PostgreSQL governance tests."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from chartspec.governance import (
    apply_clinical_governance,
    build_attestation_receipt,
    build_readonly_db_url,
    compute_result_sha256,
    compute_sql_sha256,
    default_admin_db_url,
    detect_unapproved_phi_columns,
    ensure_readonly_postgres_role,
    load_governance_spec,
    set_zone_status,
    validate_governance_spec,
    verify_attestation_receipt,
)
from scripts import verify_attestation as verify_attestation_cli

ROOT_DIR = Path(__file__).resolve().parent.parent
GOV_SPEC_PATH = ROOT_DIR / "ontology" / "governance.spec.yaml"
DEMO_PRESETS_PATH = ROOT_DIR / "web" / "src" / "data" / "demoPresets.json"

ALL_MOCK_TABLES: dict[str, list[str]] = {
    "mimiciv_hosp": [
        "admissions",
        "d_hcpcs",
        "d_icd_diagnoses",
        "d_icd_procedures",
        "d_labitems",
        "diagnoses_icd",
        "drgcodes",
        "emar",
        "emar_detail",
        "hcpcsevents",
        "labevents",
        "microbiologyevents",
        "omr",
        "patients",
        "pharmacy",
        "poe",
        "poe_detail",
        "prescriptions",
        "procedures_icd",
        "provider",
        "services",
        "transfers",
    ],
    "mimiciv_icu": [
        "caregiver",
        "chartevents",
        "d_items",
        "datetimeevents",
        "icustays",
        "ingredientevents",
        "inputevents",
        "outputevents",
        "procedureevents",
    ],
    "fhir_r4": [
        "fhir_condition",
        "fhir_encounter",
        "fhir_encounter_ed",
        "fhir_encounter_icu",
        "fhir_med_admin_icu",
        "fhir_observation_vitals_ed",
        "fhir_patient",
    ],
}


def test_governance_spec_loads_and_validates_cleanly() -> None:
    spec = load_governance_spec(GOV_SPEC_PATH)
    assert validate_governance_spec(spec) == []

    zone_names = [z["name"] for z in spec["zones"]]
    assert zone_names == [
        "ICU Clinical Core",
        "FHIR R4 Interoperability",
        "Hospital Administrative & Billing",
    ]

    tag_names = [t["name"] for t in spec["tags"]]
    assert tag_names == [
        "PII",
        "PHI-Quasi-Identifier",
        "Clinician-Certified",
        "FHIR-Bridge",
    ]
    assert all(len(t) <= 25 for t in tag_names)
    assert all(r["filters"]["objects"] == ["Column"] for r in spec["rules"])


def test_validate_governance_spec_catches_openapi_contract_violations() -> None:
    base = load_governance_spec(GOV_SPEC_PATH)

    bad = copy.deepcopy(base)
    bad["tags"].append({"name": "Tag-Exceeding-TwentyFive-Chars-Limit"})
    bad["tag_attachments"].append(
        {"tag": "PII", "target_type": "Column", "targets": ["mimiciv_hosp.patients.dod"]}
    )
    bad["rules"].append(
        {
            "name": "Bad Lowercase Rule",
            "search_term": "**",
            "text_match_option": "exact",
            "filters": {"objects": ["column"], "tags": ["__untagged__"]},
            "tags": ["PII"],
        }
    )

    errors = validate_governance_spec(bad)
    joined = "\n".join(errors)
    assert "MAX_TAG_NAME_LENGTH" in joined
    assert "target_type 'Column'" in joined
    assert "must contain >= 1 token" in joined
    assert "text_match_option must be 'contains'" in joined
    assert "__untagged__" in joined
    assert "PascalCase" in joined


def _build_stateful_governance_mock(*, withhold_pii: bool = True) -> tuple[Any, dict[str, Any]]:
    """Build a stateful MockTransport enforcing :3001 Auto Ontology OpenAPI contracts."""
    admin_uid = "52941d8c-0da7-4d16-8672-3536047fd2ce"
    db_id = "db-chartspec-1"

    schemas = [
        {"id": f"sch-{sname}", "schema_name": sname} for sname in ALL_MOCK_TABLES
    ]
    tables_by_schema: dict[str, list[dict[str, Any]]] = {}
    columns_by_table_id: dict[str, dict[str, Any]] = {}
    col_lookup: dict[str, dict[str, Any]] = {}

    sample_cols_map = {
        "mimiciv_hosp.patients": [
            ("subject_id", ["10004235"]),
            ("dod", ["2180-08-12"]),
            ("anchor_year", ["2180"]),
            ("anchor_year_group", ["2014 - 2016"]),
        ],
        "mimiciv_hosp.admissions": [
            ("hadm_id", ["22595853"]),
            ("deathtime", ["2180-08-12 14:30:00"]),
        ],
        "fhir_r4.fhir_patient": [
            ("fhir_id", ["uuid-1"]),
            ("birth_date", ["1952-04-01"]),
            ("birth_sex", ["F"]),
        ],
    }

    for sname, tnames in ALL_MOCK_TABLES.items():
        sid = f"sch-{sname}"
        tables_by_schema[sid] = []
        for tname in tnames:
            tid = f"tbl-{sname}-{tname}"
            tables_by_schema[sid].append(
                {"id": tid, "name": tname, "schema_name": sname, "tags": []}
            )
            fq = f"{sname}.{tname}"
            cols = []
            for cname, samples in sample_cols_map.get(fq, [("id", ["1"])]):
                cid = f"col-{sname}-{tname}-{cname}"
                cobj = {
                    "id": cid,
                    "column_name": cname,
                    "sample_values": list(samples),
                    "tags": [],
                }
                cols.append(cobj)
                col_lookup[cid] = cobj
            columns_by_table_id[tid] = {"table_name": tname, "columns": cols}

    state: dict[str, Any] = {
        "admin_uid": admin_uid,
        "zones": {},
        "tags": {},
        "rules": {},
        "pii_deleted_or_patched": False,
        "requests": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        params = dict(request.url.params)
        state["requests"].append((method, path, params))

        if method == "GET" and path == "/api/owners":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": admin_uid,
                            "name": "admin@chartspec.local",
                            "kind": "user",
                            "permissions": ["zone:manage", "tag:manage", "catalog:edit"],
                        }
                    ]
                },
            )

        if method == "GET" and path == "/api/datasources/dbs":
            return httpx.Response(
                200, json={"data": [{"id": db_id, "name": "chartspec_clinical"}], "count": 1}
            )

        if method == "GET" and path == f"/api/schemas/{db_id}":
            # Exact :3001 non-uniform key "schemas" (NOT "data"!)
            return httpx.Response(
                200, json={"schemas_count": len(schemas), "schemas": schemas}
            )

        if method == "GET" and path.startswith("/api/tables/"):
            sid = path.rsplit("/", 1)[-1]
            tlist = tables_by_schema.get(sid, [])
            return httpx.Response(200, json={"data": tlist, "count": len(tlist)})

        if method == "GET" and path.startswith("/api/columns/"):
            tid = path.rsplit("/", 1)[-1]
            cdata = columns_by_table_id.get(tid, {"table_name": "unknown", "columns": []})
            return httpx.Response(
                200,
                json={
                    "data": cdata,
                    "count": len(cdata["columns"]),
                    "total": len(cdata["columns"]),
                },
            )

        if path == "/api/zones":
            if method == "GET":
                if params.get("uid") != admin_uid:
                    return httpx.Response(422, json={"detail": "Missing required query param uid"})
                z_list = [
                    {k: v for k, v in z.items() if k != "items"}
                    for z in state["zones"].values()
                ]
                return httpx.Response(200, json={"data": z_list, "count": len(z_list)})
            if method == "POST":
                body = json.loads(request.content.decode())
                if body.get("created_by") != admin_uid:
                    return httpx.Response(403, json={"detail": "created_by must be admin"})
                zid = f"zone-{len(state['zones']) + 1}"
                zobj = {
                    "id": zid,
                    "name": body["name"],
                    "description": body.get("description"),
                    "color": body["color"],
                    "enabled": True,
                    "items": [{"id": i, "name": i, "label": "table"} for i in body["items"]],
                }
                state["zones"][zid] = zobj
                return httpx.Response(201, json={"data": zobj})

        if path.startswith("/api/zones/") and path.endswith("/status") and method == "PATCH":
            if params.get("admin_uid") != admin_uid:
                return httpx.Response(422, json={"detail": "admin_uid query param required"})
            zid = path.split("/")[3]
            body = json.loads(request.content.decode())
            state["zones"][zid]["enabled"] = bool(body["enabled"])
            return httpx.Response(200, json={"data": state["zones"][zid]})

        if path.startswith("/api/zones/"):
            zid = path.rsplit("/", 1)[-1]
            if method == "GET":
                if params.get("uid") != admin_uid:
                    return httpx.Response(422, json={"detail": "uid query param required"})
                return httpx.Response(200, json={"data": state["zones"][zid]})
            if method == "PATCH":
                body = json.loads(request.content.decode())
                zobj = state["zones"][zid]
                for key in ("name", "description", "color"):
                    if key in body:
                        zobj[key] = body[key]
                if "items" in body and body["items"] is not None:
                    zobj["items"] = [
                        {"id": i, "name": i, "label": "table"} for i in body["items"]
                    ]
                return httpx.Response(200, json={"data": zobj})

        if path == "/api/tags":
            if method == "GET":
                tlist = list(state["tags"].values())
                return httpx.Response(
                    200, json={"data": tlist, "count": len(tlist), "total": len(tlist)}
                )
            if method == "POST":
                body = json.loads(request.content.decode())
                tname = body["name"].strip()
                if len(tname) > 25:
                    return httpx.Response(400, json={"detail": "Tag name > 25 chars"})
                if any(t["name"].lower() == tname.lower() for t in state["tags"].values()):
                    return httpx.Response(409, json={"detail": "Duplicate tag"})
                tid = f"tag-{len(state['tags']) + 1}"
                tobj = {"id": tid, "name": tname}
                state["tags"][tid] = tobj
                return httpx.Response(201, json={"data": tobj})

        if path.startswith("/api/tags/") and path.endswith("/targets") and method == "POST":
            tid = path.split("/")[3]
            tag_obj = state["tags"][tid]
            body = json.loads(request.content.decode())
            assert body["type"] in {"term", "table", "column", "column_attribute", "sql_attribute"}
            if body["type"] == "column" and body["id"] in col_lookup:
                col_entry = col_lookup[body["id"]]
                if not any(t["id"] == tid for t in col_entry["tags"]):
                    col_entry["tags"].append(tag_obj)
                if tag_obj["name"].upper() == "PII" and withhold_pii:
                    col_entry["sample_values"] = None
            return httpx.Response(201, json={"data": [tag_obj], "count": 1})

        if path.startswith("/api/tags/") and method in {"PATCH", "DELETE"}:
            tid = path.rsplit("/", 1)[-1]
            if state["tags"].get(tid, {}).get("name", "").upper() == "PII":
                state["pii_deleted_or_patched"] = True
                return httpx.Response(403, json={"detail": "PII tag is protected"})

        if path == "/api/rules":
            if method == "GET":
                rlist = list(state["rules"].values())
                return httpx.Response(
                    200, json={"data": rlist, "count": len(rlist), "total": len(rlist)}
                )
            if method == "POST":
                if request.headers.get("x-auto-ontology-user-id") != admin_uid:
                    return httpx.Response(
                        401, json={"detail": "A rule must be attributed to a user"}
                    )
                body = json.loads(request.content.decode())
                for obj_kind in (body.get("filters") or {}).get("objects") or []:
                    assert obj_kind[0].isupper(), f"Expected PascalCase object, got {obj_kind!r}"
                rid = f"rule-{len(state['rules']) + 1}"
                robj = {
                    "id": rid,
                    "name": body["name"],
                    "search_term": body["search_term"],
                    "text_match_option": body.get("text_match_option", "contains"),
                    "filters": body.get("filters", {}),
                    "tags": body["tags"],
                }
                state["rules"][rid] = robj
                return httpx.Response(201, json={"data": {"id": rid}})

        if path.startswith("/api/rules/") and method == "DELETE":
            rid = path.rsplit("/", 1)[-1]
            state["rules"].pop(rid, None)
            return httpx.Response(200, json={"data": {"id": rid}})

        return httpx.Response(404, json={"detail": f"Unhandled {method} {path}"})

    return handler, state


def test_apply_clinical_governance_mock_transport_and_idempotency() -> None:
    spec = load_governance_spec(GOV_SPEC_PATH)
    handler, state = _build_stateful_governance_mock(withhold_pii=True)

    with httpx.Client(base_url="http://mock.ao", transport=httpx.MockTransport(handler)) as client:
        first = apply_clinical_governance(client, spec)
        assert first["admin_uid"] == state["admin_uid"]
        assert len(first["zones"]) == 3
        assert all(z["action"] == "created" for z in first["zones"])
        assert first["active_zones_count"] == 3
        assert len(first["tags"]) == 4
        assert all(t["action"] == "created" for t in first["tags"])
        assert len(first["rules"]) == 3
        assert all(r["action"] == "created" for r in first["rules"])
        assert len(first["pii_withholding_verified"]) == 3
        assert all(c["sample_values"] is None for c in first["pii_withholding_verified"])
        assert state["pii_deleted_or_patched"] is False

        # Second pass: idempotent no-op updates
        second = apply_clinical_governance(client, spec)
        assert all(z["action"] == "unchanged" for z in second["zones"])
        assert all(t["action"] == "exists" for t in second["tags"])
        assert all(r["action"] == "unchanged" for r in second["rules"])

        # Zone status toggle (--disable-zone & --enable-zone) with admin_uid query param
        disabled = set_zone_status(
            client, "Hospital Administrative & Billing", enabled=False
        )
        assert disabled["enabled"] is False
        reenabled = set_zone_status(
            client, "Hospital Administrative & Billing", enabled=True
        )
        assert reenabled["enabled"] is True


def test_apply_clinical_governance_fails_if_pii_sample_values_remain_exposed() -> None:
    spec = load_governance_spec(GOV_SPEC_PATH)
    handler, _ = _build_stateful_governance_mock(withhold_pii=False)

    with httpx.Client(base_url="http://mock.ao", transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError, match="PII withholding failed"):
            apply_clinical_governance(client, spec)


def test_attestation_receipt_v1_v2_verification_and_tamper_detection(tmp_path: Path) -> None:
    sql_code = (
        "SELECT i.stay_id::text AS stay_id, "
        "(p.dod IS NOT NULL AND p.dod::timestamp <= i.intime + INTERVAL '28 days') AS died_28d, "
        "560.0 AS output_ml "
        "FROM mimiciv_icu.icustays i "
        "JOIN mimiciv_hosp.patients p ON i.subject_id = p.subject_id LIMIT 2;"
    )
    rows = [
        {"stay_id": "39061571", "died_28d": True, "output_ml": 560.0},
        {"stay_id": "34100191", "died_28d": False, "output_ml": 1300.0},
    ]
    ont_sha = "c5f5ba694671bc393a0c4847487eba6d6c4634f3476f599959a58b09ab96e582"

    # 1. V2 receipt built in Python
    receipt_v2 = build_attestation_receipt(
        question="Test Sepsis 28d mortality",
        sql_code=sql_code,
        rows=rows,
        ontology_sha256=ont_sha,
    )
    rep_v2 = verify_attestation_receipt(receipt_v2)
    assert rep_v2["valid"] is True
    assert rep_v2["status"] == "ok"

    # 2. Sorted-key result_sha256 compatibility
    receipt_sorted = copy.deepcopy(receipt_v2)
    receipt_sorted["result_sha256"] = compute_result_sha256(rows, sort_keys=True)
    rep_sorted = verify_attestation_receipt(receipt_sorted)
    assert rep_sorted["valid"] is True
    assert rep_sorted["matched_result_hash_mode"] == "sorted_keys"

    # 3. Browser V1 receipt (ProvenancePane.tsx JSON.stringify formats 560.0 -> 560 and omits rows)
    js_json = (
        '[{"stay_id":"39061571","died_28d":true,"output_ml":560},'
        '{"stay_id":"34100191","died_28d":false,"output_ml":1300}]'
    )
    browser_v1_with_rows = {
        "schema_version": "chartspec-attestation-v1",
        "attested_at": "2026-12-07T00:00:00Z",
        "mode": "verified_demo",
        "question": "Browser export check",
        "ontology_sha256": ont_sha,
        "sql_sha256": compute_sql_sha256(sql_code),
        "sql_code": sql_code,
        "row_count": 2,
        "result_sha256": hashlib.sha256(js_json.encode("utf-8")).hexdigest(),
        "rows": rows,
    }
    rep_v1 = verify_attestation_receipt(browser_v1_with_rows)
    assert rep_v1["valid"] is True
    assert rep_v1["matched_result_hash_mode"] == "js_number_normalized"

    # 4. Tampered sql_code
    bad_sql = copy.deepcopy(receipt_v2)
    bad_sql["sql_code"] = sql_code.replace("LIMIT 2", "LIMIT 5")
    rep_bad_sql = verify_attestation_receipt(bad_sql)
    assert rep_bad_sql["valid"] is False
    assert rep_bad_sql["checks"]["sql_sha256_valid"] is False

    # 5. Tampered rows
    bad_rows = copy.deepcopy(receipt_v2)
    bad_rows["rows"][0]["output_ml"] = 9999.0
    rep_bad_rows = verify_attestation_receipt(bad_rows)
    assert rep_bad_rows["valid"] is False
    assert rep_bad_rows["checks"]["result_sha256_valid"] is False

    # 6. Mismatched row_count
    bad_count = copy.deepcopy(receipt_v2)
    bad_count["row_count"] = 3
    rep_bad_count = verify_attestation_receipt(bad_count)
    assert rep_bad_count["valid"] is False
    assert rep_bad_count["checks"]["row_count_valid"] is False

    # 7. Provenance receipt check + CLI exit codes
    prov_file = tmp_path / "provenance_receipt.json"
    prov_file.write_text(
        json.dumps({"artifacts": {"ontology/exports/native.yaml": ont_sha}}),
        encoding="utf-8",
    )
    valid_path = tmp_path / "valid_receipt.json"
    valid_path.write_text(json.dumps(receipt_v2), encoding="utf-8")
    tampered_path = tmp_path / "tampered_receipt.json"
    tampered_path.write_text(json.dumps(bad_rows), encoding="utf-8")

    assert (
        verify_attestation_cli.main(
            [str(valid_path), "--provenance-receipt", str(prov_file), "--strict-ontology-sha"]
        )
        == 0
    )
    assert verify_attestation_cli.main([str(tampered_path)]) == 1

    drifted_ont = copy.deepcopy(receipt_v2)
    drifted_ont["ontology_sha256"] = "0" * 64
    rep_drift = verify_attestation_receipt(
        drifted_ont, provenance_receipt_path=prov_file, strict_ontology_sha=True
    )
    assert rep_drift["valid"] is False
    assert rep_drift["checks"]["ontology_sha256_valid"] is False


def test_attestation_sqlglot_blocks_unapproved_phi_and_mutating_sql() -> None:
    # Derived clinical mortality predicate using dod is safe
    ok_ro, ok_phi, ok_err = detect_unapproved_phi_columns(
        "SELECT subject_id, (dod IS NOT NULL) AS deceased FROM mimiciv_hosp.patients"
    )
    assert ok_ro is True
    assert ok_phi == []
    assert ok_err is None

    # Direct raw PHI projections must fail
    for bad_query, expected_token in [
        ("SELECT subject_id, dod FROM mimiciv_hosp.patients", "dod"),
        (
            "SELECT fhir_id, CAST(birth_date AS TEXT) AS dob FROM fhir_r4.fhir_patient",
            "birth_date",
        ),
        ("SELECT hadm_id, deathtime FROM mimiciv_hosp.admissions", "deathtime"),
        ("SELECT subject_id, anchor_year FROM mimiciv_hosp.patients", "anchor_year"),
        ("SELECT * FROM fhir_r4.fhir_patient", "* (wildcard on PII-bearing table)"),
        (
            "WITH c AS (SELECT dod AS raw_death_dt FROM mimiciv_hosp.patients) "
            "SELECT raw_death_dt FROM c",
            "raw_death_dt",
        ),
    ]:
        is_ro, flagged, _ = detect_unapproved_phi_columns(bad_query)
        assert is_ro is True
        assert expected_token in flagged, (
            f"Expected {expected_token!r} in {flagged} for {bad_query}"
        )

    # Mutating SQL must fail read-only check
    is_ro_mut, _, mut_err = detect_unapproved_phi_columns(
        "DELETE FROM mimiciv_hosp.patients WHERE subject_id = 1"
    )
    assert is_ro_mut is False
    assert mut_err is not None


@pytest.mark.live_postgres
def test_live_postgres_chartspec_readonly_role_and_reexecute() -> None:
    try:
        role_report = ensure_readonly_postgres_role(default_admin_db_url())
    except psycopg.OperationalError as exc:
        pytest.skip(f"Live PostgreSQL unavailable ({exc})")

    assert role_report["role_name"] == "chartspec_readonly"
    assert role_report["default_transaction_read_only"] is True

    ro_url = build_readonly_db_url()
    with psycopg.connect(ro_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SHOW transaction_read_only;")
        assert cur.fetchone()[0] == "on"

        cur.execute("SELECT COUNT(*) FROM mimiciv_icu.icustays;")
        assert cur.fetchone()[0] == 140

        cur.execute("SELECT COUNT(*) FROM fhir_r4.fhir_patient;")
        assert cur.fetchone()[0] == 100

        for forbidden_sql in [
            "CREATE TABLE mimiciv_icu._readonly_probe (id INT);",
            "DELETE FROM mimiciv_hosp.patients WHERE subject_id = -1;",
            "INSERT INTO mimiciv_hosp.d_labitems (itemid, label, fluid, category) "
            "VALUES (-1, 'probe', 'Blood', 'Chemistry');",
        ]:
            with pytest.raises(
                (psycopg.errors.ReadOnlySqlTransaction, psycopg.errors.InsufficientPrivilege)
            ):
                cur.execute(forbidden_sql)

    # Even if a client tries to turn off transaction_read_only in-session, table ACLs block writes!
    with psycopg.connect(ro_url) as conn, conn.cursor() as cur:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SET LOCAL transaction_read_only = off;")
            cur.execute("DELETE FROM mimiciv_hosp.patients WHERE subject_id = -1;")

    # Verify live --reexecute attestation check against real demoPresets.json SQL
    presets_data = json.loads(DEMO_PRESETS_PATH.read_text(encoding="utf-8"))
    preset = presets_data["presets"][0]
    receipt = build_attestation_receipt(
        question=preset["question"],
        sql_code=preset["sql_code"],
        rows=preset["rows"],
        ontology_sha256=presets_data["ontology_sha256"],
        join_graph=preset["join_graph"],
        definitions_used=preset["definitions_used"],
    )
    report = verify_attestation_receipt(receipt, db_url=ro_url)
    assert report["valid"] is True, f"Live re-execution failed: {report}"
    assert report["reexecuted"] is True
    assert report["checks"]["reexecution_valid"] is True
    assert report["reexecuted_row_count"] == len(preset["rows"])
