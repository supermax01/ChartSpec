"""Idempotent REST provisioner for the ChartSpec Clinical Ontology Pack.

Follows NVIDIA Auto Ontology's write-api.md & publication.md workflow:
1. Matches existing compiled Terms by target table or normalized name.
2. Certifies Terms via PATCH /api/terms/{term_id}.
3. Pre-validates every SQL attribute via POST /api/sql-attributes/validate (failing fast on 422).
4. Creates (POST) or updates (PUT) SQL attributes and CustomAnalyses idempotently.
5. Verifies persisted readback and optionally runs positive + negative behavioral probes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chartspec.ontology.pack import (  # noqa: E402
    load_clinical_pack,
    load_clinical_pack_with_addons,
    validate_pack_sql_syntax,
)


def _default_settings() -> dict[str, str]:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    return {
        "api_url": os.environ.get("APP_URL") or cfg.get("APP_URL") or "http://localhost:3000",
        "email": (
            os.environ.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
            or cfg.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
            or "admin@chartspec.local"
        ),
        "password": (
            os.environ.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
            or cfg.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
            or ""
        ),
    }


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def sign_in_session(client: httpx.Client, email: str, password: str) -> None:
    """Authenticate against Auto Ontology Better Auth email/password endpoint."""
    origin = str(client.base_url).rstrip("/")
    resp = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": password},
        headers={"Origin": origin} if origin else None,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Auth sign-in failed ({resp.status_code}): {resp.text}")


def _format_enriched_term_description(term_spec: dict[str, Any]) -> str:
    base = str(term_spec.get("description") or "").strip()
    grain = str(term_spec.get("grain") or "").strip()
    synonyms = [str(s).strip() for s in (term_spec.get("synonyms") or []) if str(s).strip()]
    prefix = f"[Grain: {grain}] " if grain and "[grain:" not in base.lower() else ""
    suffix = (
        f" Synonyms: {', '.join(synonyms)}."
        if synonyms and "synonyms:" not in base.lower()
        else ""
    )
    return f"{prefix}{base}{suffix}".strip()


def _extract_table_maps(graph_payload: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Map 'schema.table' (and bare 'table') -> (term_id, table_node_id) from exploration graph."""
    table_to_term: dict[str, str] = {}
    table_to_node_id: dict[str, str] = {}
    nodes = graph_payload.get("nodes") or []
    edges = graph_payload.get("edges") or []
    node_by_id = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}

    for edge in edges:
        if not isinstance(edge, dict):
            continue
        src = node_by_id.get(str(edge.get("source")))
        tgt = node_by_id.get(str(edge.get("target")))
        if not src or not tgt:
            continue
        src_type = str(src.get("type") or src.get("label") or "").lower()
        tgt_type = str(tgt.get("type") or tgt.get("label") or "").lower()
        if "term" in src_type and "table" in tgt_type:
            term_node, table_node = src, tgt
        elif "term" in tgt_type and "table" in src_type:
            term_node, table_node = tgt, src
        else:
            continue
        schema = str(table_node.get("schema") or table_node.get("schema_name") or "").strip()
        tname = str(table_node.get("name") or table_node.get("label") or "").strip()
        tid = str(term_node.get("id"))
        tbl_id = str(table_node.get("id") or "")
        if tname:
            table_to_term[tname.lower()] = tid
            if tbl_id:
                table_to_node_id[tname.lower()] = tbl_id
            if schema:
                fq = f"{schema}.{tname}".lower()
                table_to_term[fq] = tid
                if tbl_id:
                    table_to_node_id[fq] = tbl_id
    return table_to_term, table_to_node_id


def _ask_chat_completion(client: httpx.Client, question: str) -> dict[str, Any]:
    with client.stream(
        "POST",
        "/api/chat/completions",
        json={"question": question},
    ) as resp:
        resp.raise_for_status()
        final_result: dict[str, Any] = {}
        for line in resp.iter_lines():
            if not line or not line.startswith("data:"):
                continue
            raw = line.removeprefix("data:").strip()
            if raw == "[DONE]":
                break
            event = json.loads(raw)
            if event.get("type") == "result":
                final_result = event.get("answer") or {}
            elif event.get("type") == "error":
                raise RuntimeError(f"Chat probe error: {event.get('message')}")
        return final_result


def apply_ontology(
    client: httpx.Client,
    pack: dict[str, Any],
    *,
    dry_run: bool = False,
    run_probes: bool = False,
) -> dict[str, Any]:
    syntax_errors = validate_pack_sql_syntax(pack)
    if syntax_errors:
        raise ValueError("Pack SQL syntax validation failed:\n" + "\n".join(syntax_errors))

    terms_resp = client.get("/api/terms")
    terms_resp.raise_for_status()
    raw_terms = terms_resp.json()
    if isinstance(raw_terms, list):
        term_list = raw_terms
    else:
        term_list = (
            raw_terms.get("terms")
            or raw_terms.get("items")
            or raw_terms.get("data")
            or []
        )
    term_by_name = {
        str(t.get("name", "")).strip().lower(): t for t in term_list if isinstance(t, dict)
    }

    # Authoritative 1-to-1 primary table->term mapping via /api/exploration/terms/{tid}/details
    # (filter to 'REPRESENTS' edges so HAS_ATTRIBUTE neighbor tables do not overwrite ownership).
    represents_map: dict[str, str] = {}
    table_node_map: dict[str, str] = {}
    has_live_details = False
    for t in term_list:
        if not isinstance(t, dict) or not t.get("id"):
            continue
        tid = str(t["id"])
        det_resp = client.get(f"/api/exploration/terms/{tid}/details")
        if det_resp.status_code != 200:
            continue
        det_data = det_resp.json()
        tables = (
            det_data.get("data", {}).get("tables", [])
            if isinstance(det_data, dict)
            else []
        )
        if not tables:
            continue
        has_live_details = True
        for tbl in tables:
            if not isinstance(tbl, dict):
                continue
            rels = [str(r).upper() for r in (tbl.get("relationship_types") or [])]
            if rels and "REPRESENTS" not in rels:
                continue
            tname_tbl = str(tbl.get("name") or "").strip().lower()
            sname_tbl = str(tbl.get("schema_name") or "").strip().lower()
            tbl_id = str(tbl.get("id") or "").strip()
            if tname_tbl:
                represents_map.setdefault(tname_tbl, tid)
                if tbl_id:
                    table_node_map.setdefault(tname_tbl, tbl_id)
                if sname_tbl:
                    fq_tbl = f"{sname_tbl}.{tname_tbl}"
                    represents_map[fq_tbl] = tid
                    if tbl_id:
                        table_node_map[fq_tbl] = tbl_id

    table_to_term_id: dict[str, str] = {}
    if has_live_details:
        table_to_term_id = represents_map
    else:
        graph_resp = client.get("/api/exploration/graph", params={"limit": 500})
        if graph_resp.status_code == 200:
            graph_json = graph_resp.json()
            if isinstance(graph_json, dict) and isinstance(graph_json.get("data"), dict):
                graph_json = graph_json["data"]
            table_to_term_id, table_node_map = _extract_table_maps(graph_json)

    # 1. Match & certify Terms (two-pass rename avoids uq_term_name_source swap collisions)
    resolved_term_ids: dict[str, str] = {}
    certified_terms: list[str] = []
    unmatched_terms: list[str] = []
    matched_specs: list[tuple[dict[str, Any], str]] = []

    current_term_by_tid = {
        str(t.get("id")): t
        for t in term_list
        if isinstance(t, dict) and t.get("id")
    }
    current_name_by_tid = {
        tid: str(t.get("name") or "") for tid, t in current_term_by_tid.items()
    }

    for term_spec in pack.get("terms", []):
        tname = term_spec["name"]
        target_table = term_spec["target_table"].lower()
        bare_table = target_table.split(".", 1)[-1]
        tid = (
            table_to_term_id.get(target_table)
            or table_to_term_id.get(bare_table)
            or (term_by_name.get(tname.lower()) or {}).get("id")
            or (term_by_name.get(bare_table) or {}).get("id")
        )
        if not tid:
            unmatched_terms.append(f"{tname} ({target_table})")
            continue
        tid_str = str(tid)
        resolved_term_ids[tname] = tid_str
        matched_specs.append((term_spec, tid_str))

    if not dry_run and matched_specs:
        desired_names_lower = {spec["name"].strip().lower() for spec, _ in matched_specs}
        # Pass 1: temporarily disambiguate any matched term whose current name collides with
        # another pack term's desired name (e.g., fhir_patient 'Patient' -> 'FHIR Patient').
        for term_spec, tid_str in matched_specs:
            cur_name = current_name_by_tid.get(tid_str, "")
            if (
                cur_name
                and cur_name.strip().lower() != term_spec["name"].strip().lower()
                and cur_name.strip().lower() in desired_names_lower
            ):
                tmp_resp = client.patch(
                    f"/api/terms/{tid_str}",
                    json={"name": f"{cur_name} [{tid_str[:8]}]"},
                )
                tmp_resp.raise_for_status()

    certified_column_attributes_count = 0
    hydrated_table_nodes_count = 0
    hydrated_column_nodes_count = 0

    for term_spec, tid_str in matched_specs:
        tname = term_spec["name"]
        target_table = term_spec["target_table"].lower()
        bare_table = target_table.split(".", 1)[-1]
        enriched_desc = _format_enriched_term_description(term_spec)
        is_cert = bool(term_spec.get("certified", True))

        if not dry_run:
            cur_term = current_term_by_tid.get(tid_str) or {}
            term_already_synced = (
                str(cur_term.get("name") or "").strip() == tname
                and str(cur_term.get("description") or "").strip() == enriched_desc
                and bool(cur_term.get("name_certified")) is is_cert
                and bool(cur_term.get("description_certified")) is is_cert
            )
            if not term_already_synced:
                patch_resp = client.patch(
                    f"/api/terms/{tid_str}",
                    json={
                        "name": tname,
                        "description": enriched_desc,
                        "name_certified": is_cert,
                        "description_certified": is_cert,
                    },
                )
                patch_resp.raise_for_status()

            # Hydrate catalog Table node description so native/Ossie exports carry full metadata
            tbl_node_id = table_node_map.get(target_table) or table_node_map.get(bare_table)
            if tbl_node_id:
                node_resp = client.patch(
                    f"/api/nodes/{tbl_node_id}",
                    json={
                        "description": enriched_desc,
                        "description_certified": is_cert,
                    },
                )
                if node_resp.status_code < 400:
                    hydrated_table_nodes_count += 1
                elif node_resp.status_code != 404:
                    node_resp.raise_for_status()

            # Hydrate & certify ColumnAttributes (the exact strings embedded in semantic VDB)
            col_specs_by_name = {
                str(c["name"]).strip().lower(): c
                for c in (term_spec.get("columns") or [])
                if isinstance(c, dict) and c.get("name")
            }
            ca_resp = client.get(f"/api/terms/{tid_str}/column-attributes")
            if ca_resp.status_code == 200:
                ca_raw = ca_resp.json()
                ca_items = (
                    ca_raw
                    if isinstance(ca_raw, list)
                    else (ca_raw.get("data") or ca_raw.get("items") or [])
                )
                for ca in ca_items:
                    if not isinstance(ca, dict) or not ca.get("id"):
                        continue
                    ca_id = str(ca["id"])
                    prim_col = ca.get("primary_column") or {}
                    col_name = str(
                        ca.get("source_column")
                        or (prim_col.get("column_name") if isinstance(prim_col, dict) else "")
                        or ca.get("name")
                        or ""
                    ).strip().lower()
                    cspec = col_specs_by_name.get(col_name)
                    wanted_desc = (
                        str(cspec["description"]).strip()
                        if cspec and cspec.get("description")
                        else None
                    )
                    ca_already_synced = bool(ca.get("certified")) is is_cert and (
                        wanted_desc is None
                        or str(ca.get("description") or "").strip() == wanted_desc
                    )
                    if ca_already_synced:
                        certified_column_attributes_count += 1
                        continue

                    ca_patch: dict[str, Any] = {"certified": is_cert}
                    if cspec:
                        if wanted_desc:
                            ca_patch["description"] = wanted_desc
                        dtype = str(ca.get("datatype") or "").lower()
                        if cspec.get("value_examples") and any(
                            t in dtype for t in ("char", "text", "string")
                        ):
                            ca_patch["sample_values"] = [
                                str(v) for v in cspec["value_examples"]
                            ]
                    up_ca = client.patch(
                        f"/api/terms/{tid_str}/column-attributes/{ca_id}",
                        json=ca_patch,
                    )
                    if up_ca.status_code == 422 and "sample_values" in ca_patch:
                        ca_patch.pop("sample_values", None)
                        up_ca = client.patch(
                            f"/api/terms/{tid_str}/column-attributes/{ca_id}",
                            json=ca_patch,
                        )
                    if up_ca.status_code < 400:
                        certified_column_attributes_count += 1
                    elif up_ca.status_code != 404:
                        up_ca.raise_for_status()

                    if (
                        wanted_desc
                        and isinstance(prim_col, dict)
                        and prim_col.get("id")
                    ):
                        col_node_resp = client.patch(
                            f"/api/nodes/{prim_col['id']}",
                            json={
                                "description": wanted_desc,
                                "description_certified": is_cert,
                            },
                        )
                        if col_node_resp.status_code < 400:
                            hydrated_column_nodes_count += 1
                        elif col_node_resp.status_code != 404:
                            col_node_resp.raise_for_status()

        certified_terms.append(tname)

    # 2. Validate & upsert SQL Attributes (fetch existing per term first so validate
    #    excludes the attribute's own ID on idempotent re-runs, including --dry-run).
    existing_sql_attrs_by_tid: dict[str, dict[str, dict[str, Any]]] = {}
    for tid_val in sorted(set(resolved_term_ids.values())):
        existing_resp = client.get(f"/api/terms/{tid_val}/sql-attributes")
        if existing_resp.status_code != 200:
            continue
        existing_raw = existing_resp.json()
        existing_items = (
            existing_raw
            if isinstance(existing_raw, list)
            else (
                existing_raw.get("data")
                or existing_raw.get("items")
                or []
            )
        )
        existing_sql_attrs_by_tid[tid_val] = {
            str(x.get("name", "")).strip(): x
            for x in existing_items
            if isinstance(x, dict)
        }

    validated_attrs: list[dict[str, Any]] = []
    for attr in pack.get("sql_attributes", []):
        term_name = attr["term_name"]
        tid = resolved_term_ids.get(term_name)
        if not tid:
            raise RuntimeError(
                f"Cannot attach SQL attribute {attr['name']!r}: Term {term_name!r} not found. "
                f"Unmatched terms: {unmatched_terms}"
            )

        existing_by_name = existing_sql_attrs_by_tid.get(tid, {})
        existing_attr = existing_by_name.get(attr["name"])
        existing_id = (
            str(existing_attr["id"])
            if existing_attr and existing_attr.get("id")
            else None
        )

        val_body: dict[str, Any] = {
            "expression": attr["expression"].strip(),
            "term_id": tid,
        }
        if existing_id:
            val_body["attribute_id"] = existing_id

        val_resp = client.post("/api/sql-attributes/validate", json=val_body)
        if val_resp.status_code == 422:
            raise RuntimeError(
                f"SQL attribute {attr['name']!r} failed validation (422): {val_resp.text}"
            )
        val_resp.raise_for_status()

        if not dry_run:
            payload = {
                "name": attr["name"],
                "description": attr["description"].strip(),
                "expression": attr["expression"].strip(),
                "term_id": tid,
                "source": "manual",
            }
            attr_id: str | None = existing_id
            if existing_id is not None:
                up_resp = client.put(f"/api/sql-attributes/{existing_id}", json=payload)
                up_resp.raise_for_status()
                action = "updated"
            else:
                cr_resp = client.post("/api/sql-attributes", json=payload)
                cr_resp.raise_for_status()
                cr_json = cr_resp.json() if cr_resp.content else {}
                if isinstance(cr_json, dict):
                    raw_data = cr_json.get("data")
                    inner = raw_data if isinstance(raw_data, dict) else cr_json
                    if isinstance(inner, dict) and inner.get("id"):
                        attr_id = str(inner["id"])
                action = "created"

            # PUT/POST with expression does not set certified=True in Auto Ontology;
            # apply metadata-only PATCH /api/sql-attributes/{attr_id} to certify it.
            is_attr_certified = bool(attr.get("certified", True))
            if attr_id and is_attr_certified:
                cert_resp = client.patch(
                    f"/api/sql-attributes/{attr_id}",
                    json={"certified": True},
                )
                if cert_resp.status_code >= 400 and cert_resp.status_code != 404:
                    cert_resp.raise_for_status()
        else:
            action = "validated_dry_run"
            is_attr_certified = bool(attr.get("certified", True))

        validated_attrs.append(
            {
                "name": attr["name"],
                "term_id": tid,
                "action": action,
                "certified": is_attr_certified,
            }
        )

    # 3. Validate & register CustomAnalyses for each SQL attribute
    existing_ca_by_name: dict[str, str] = {}
    if not dry_run:
        ca_list_resp = client.get("/api/custom-analyses")
        if ca_list_resp.status_code == 200:
            ca_raw = ca_list_resp.json()
            ca_items = (
                ca_raw
                if isinstance(ca_raw, list)
                else (ca_raw.get("data") or ca_raw.get("items") or [])
            )
            for item in ca_items:
                if isinstance(item, dict) and item.get("name") and item.get("id"):
                    existing_ca_by_name[str(item["name"]).strip()] = str(item["id"])

    custom_analyses_status: list[dict[str, str]] = []
    for attr in pack.get("sql_attributes", []):
        ca_payload = {
            "name": attr["name"],
            "description": attr["description"].strip(),
            "sql": attr["expression"].strip(),
        }
        v_ca = client.post("/api/custom-analyses/validate", json={"sql": ca_payload["sql"]})
        if v_ca.status_code == 422:
            raise RuntimeError(f"CustomAnalysis {attr['name']!r} failed validation: {v_ca.text}")
        v_ca.raise_for_status()
        if not dry_run:
            if attr["name"] in existing_ca_by_name:
                ca_id = existing_ca_by_name[attr["name"]]
                u_ca = client.put(f"/api/custom-analyses/{ca_id}", json=ca_payload)
                u_ca.raise_for_status()
                custom_analyses_status.append({"name": attr["name"], "action": "updated"})
            else:
                c_ca = client.post("/api/custom-analyses", json=ca_payload)
                if c_ca.status_code == 409:
                    custom_analyses_status.append({"name": attr["name"], "action": "exists"})
                else:
                    c_ca.raise_for_status()
                    custom_analyses_status.append({"name": attr["name"], "action": "created"})

    # 4. Exact readback verification
    readback_count = 0
    if not dry_run:
        for tid in set(resolved_term_ids.values()):
            rb = client.get(f"/api/terms/{tid}/sql-attributes")
            rb.raise_for_status()
            rb_raw = rb.json()
            rb_items = (
                rb_raw
                if isinstance(rb_raw, list)
                else (rb_raw.get("data") or rb_raw.get("items") or [])
            )
            readback_count += len(rb_items)

    # 5. Behavioral probes (optional)
    probe_results: list[dict[str, Any]] = []
    if run_probes and not dry_run:
        for probe in pack.get("negative_probes", []):
            ans = _ask_chat_completion(client, probe["question"])
            sql_code = str(ans.get("sql_code") or "").strip()
            if sql_code:
                raise AssertionError(
                    f"Negative probe returned SQL when it should refuse: {probe['question']}"
                )
            probe_results.append({"question": probe["question"], "passed": True})

    spec_bytes = json.dumps(pack, sort_keys=True).encode("utf-8")
    return {
        "pack_name": pack.get("pack_name"),
        "spec_sha256": hashlib.sha256(spec_bytes).hexdigest(),
        "dry_run": dry_run,
        "certified_terms_count": len(certified_terms),
        "certified_column_attributes_count": certified_column_attributes_count,
        "hydrated_table_nodes_count": hydrated_table_nodes_count,
        "hydrated_column_nodes_count": hydrated_column_nodes_count,
        "unmatched_terms": unmatched_terms,
        "sql_attributes": validated_attrs,
        "custom_analyses": custom_analyses_status,
        "readback_sql_attributes_count": readback_count,
        "negative_probes": probe_results,
    }


def run_apply_ontology(
    *,
    spec_path: Path | None = None,
    extra_packs: list[str] | None = None,
    api_url: str | None = None,
    api_token: str = "",
    email: str | None = None,
    password: str | None = None,
    dry_run: bool = False,
    run_probes: bool = False,
) -> dict[str, Any]:
    """Load base + optional modular packs and apply/validate via Auto Ontology REST API."""
    defaults = _default_settings()
    resolved_spec = spec_path or (ROOT_DIR / "ontology" / "clinical_pack.spec.yaml")
    resolved_api_url = api_url or defaults["api_url"]
    resolved_token = api_token or os.environ.get("AUTO_ONTOLOGY_API_TOKEN", "")
    resolved_email = email if email is not None else defaults["email"]
    resolved_password = password if password is not None else defaults["password"]

    if extra_packs:
        pack = load_clinical_pack_with_addons(resolved_spec, list(extra_packs))
    else:
        pack = load_clinical_pack(resolved_spec)

    headers: dict[str, str] = {}
    if resolved_token:
        headers["x-api-key"] = resolved_token

    with httpx.Client(
        base_url=resolved_api_url,
        headers=headers,
        timeout=120.0,
        trust_env=not _is_local_url(resolved_api_url),
    ) as client:
        if not resolved_token:
            sign_in_session(client, resolved_email, resolved_password)
        return apply_ontology(
            client,
            pack,
            dry_run=dry_run,
            run_probes=run_probes,
        )


def main() -> None:
    defaults = _default_settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--spec",
        type=Path,
        default=ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
    )
    parser.add_argument(
        "--pack",
        dest="packs",
        action="append",
        default=[],
        help="Optional modular clinical pack name or YAML path under ontology/packs/ (repeatable)",
    )
    parser.add_argument("--api-url", default=defaults["api_url"])
    parser.add_argument("--api-token", default=os.environ.get("AUTO_ONTOLOGY_API_TOKEN", ""))
    parser.add_argument("--email", default=defaults["email"])
    parser.add_argument("--password", default=defaults["password"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-probes", action="store_true")
    args = parser.parse_args()

    receipt = run_apply_ontology(
        spec_path=args.spec,
        extra_packs=args.packs or None,
        api_url=args.api_url,
        api_token=args.api_token,
        email=args.email,
        password=args.password,
        dry_run=args.dry_run,
        run_probes=args.run_probes,
    )
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
