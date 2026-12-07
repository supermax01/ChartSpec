"""Semantic Zones, PII/PHI Tagging, Auto-Tagging Rules, and Read-Only Postgres Role Provisioner.

Integrates directly with NVIDIA Auto Ontology's REST governance endpoints (:3000 Next.js proxy
or :3001 FastAPI backend):
- /api/zones & /api/zones/{zone_id}/status (Semantic Zones & catalog boundary chips)
- /api/tags & /api/tags/{tag_id}/targets (Tags <= 25 chars + system PII sample withholding)
- /api/rules (Saved global-search auto-tagging rules with PascalCase filters.objects)
- PostgreSQL least-privilege chartspec_readonly role enforcement
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse, urlunparse

import httpx
import psycopg
import yaml
from dotenv import dotenv_values
from psycopg import sql as pg_sql

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_GOVERNANCE_SPEC_PATH = ROOT_DIR / "ontology" / "governance.spec.yaml"

MAX_TAG_NAME_LENGTH = 25
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SEARCH_TOKEN_RE = re.compile(r"[A-Za-z0-9]")

VALID_TAG_TARGET_TYPES = frozenset(
    {"term", "table", "column", "column_attribute", "sql_attribute"}
)
VALID_RULE_OBJECT_TYPES = frozenset(
    {"Term", "Table", "View", "Column", "ColumnAttribute", "SqlAttribute"}
)
READONLY_SCHEMAS = ("mimiciv_hosp", "mimiciv_icu", "fhir_r4")


def _load_env_defaults() -> dict[str, str]:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    return {
        "api_url": os.environ.get("APP_URL") or str(cfg.get("APP_URL") or "http://localhost:3000"),
        "email": (
            os.environ.get("AUTO_ONTOLOGY_ADMIN_EMAIL")
            or str(cfg.get("AUTO_ONTOLOGY_ADMIN_EMAIL") or "admin@chartspec.local")
        ),
        "password": (
            os.environ.get("AUTO_ONTOLOGY_ADMIN_PASSWORD")
            or str(cfg.get("AUTO_ONTOLOGY_ADMIN_PASSWORD") or "")
        ),
        "pg_host": os.environ.get("POSTGRES_HOST") or str(cfg.get("POSTGRES_HOST") or "localhost"),
        "pg_port": os.environ.get("POSTGRES_PORT") or str(cfg.get("POSTGRES_PORT") or "5432"),
        "pg_user": os.environ.get("POSTGRES_USER") or str(cfg.get("POSTGRES_USER") or "postgres"),
        "pg_password": (
            os.environ.get("POSTGRES_PASSWORD")
            or str(cfg.get("POSTGRES_PASSWORD") or "chartspec-dev-password")
        ),
        "clinical_db": (
            os.environ.get("CLINICAL_DB_NAME")
            or str(cfg.get("CLINICAL_DB_NAME") or "chartspec_clinical")
        ),
    }


def default_admin_db_url() -> str:
    """Return admin PostgreSQL connection URL for chartspec_clinical."""
    if os.environ.get("CLINICAL_DB_URL"):
        return os.environ["CLINICAL_DB_URL"]
    cfg = _load_env_defaults()
    user = quote(cfg["pg_user"], safe="")
    pwd = quote(cfg["pg_password"], safe="")
    return f"postgresql://{user}:{pwd}@{cfg['pg_host']}:{cfg['pg_port']}/{cfg['clinical_db']}"


def build_readonly_db_url(
    admin_db_url: str | None = None,
    *,
    role_name: str = "chartspec_readonly",
    role_password: str = "chartspec-readonly-dev",
) -> str:
    """Derive a chartspec_readonly PostgreSQL DSN from an existing DB URL or env defaults."""
    if os.environ.get("CLINICAL_READONLY_DB_URL") and admin_db_url is None:
        return os.environ["CLINICAL_READONLY_DB_URL"]
    base = admin_db_url or default_admin_db_url()
    parsed = urlparse(base)
    host = parsed.hostname or "localhost"
    port = f":{parsed.port}" if parsed.port else ""
    netloc = f"{quote(role_name, safe='')}:{quote(role_password, safe='')}@{host}{port}"
    return urlunparse((parsed.scheme or "postgresql", netloc, parsed.path, "", "", ""))


def ensure_readonly_postgres_role(
    db_url: str | None = None,
    *,
    role_name: str = "chartspec_readonly",
    role_password: str = "chartspec-readonly-dev",
    schemas: tuple[str, ...] = READONLY_SCHEMAS,
) -> dict[str, Any]:
    """Idempotently provision the SELECT-only chartspec_readonly role on PostgreSQL."""
    target_url = db_url or default_admin_db_url()
    parsed = urlparse(target_url)
    db_name = (parsed.path or "/chartspec_clinical").lstrip("/") or "chartspec_clinical"

    with psycopg.connect(target_url, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role_name,))
        existed = cur.fetchone() is not None
        role_ident = pg_sql.Identifier(role_name)
        pwd_literal = pg_sql.Literal(role_password)

        if not existed:
            cur.execute(
                pg_sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(role_ident, pwd_literal)
            )
        else:
            cur.execute(
                pg_sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(role_ident, pwd_literal)
            )

        cur.execute(
            pg_sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                pg_sql.Identifier(db_name), role_ident
            )
        )
        cur.execute(
            pg_sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(role_ident)
        )

        granted_schemas: list[str] = []
        for schema_name in schemas:
            schema_ident = pg_sql.Identifier(schema_name)
            cur.execute(
                pg_sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema_ident, role_ident)
            )
            cur.execute(
                pg_sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                    schema_ident, role_ident
                )
            )
            cur.execute(
                pg_sql.SQL(
                    "ALTER DEFAULT PRIVILEGES IN SCHEMA {} GRANT SELECT ON TABLES TO {}"
                ).format(schema_ident, role_ident)
            )
            granted_schemas.append(schema_name)

        cur.execute(
            pg_sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role_ident)
        )

    return {
        "role_name": role_name,
        "database": db_name,
        "action": "updated" if existed else "created",
        "default_transaction_read_only": True,
        "schemas": granted_schemas,
    }


def load_governance_spec(path: Path) -> dict[str, Any]:
    """Load governance YAML specification from disk."""
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or "zones" not in data or "tags" not in data:
        raise ValueError(f"Invalid clinical governance spec YAML: {path}")
    return data


def validate_governance_spec(spec: dict[str, Any]) -> list[str]:
    """Validate governance spec against Auto Ontology OpenAPI constraints."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["Governance spec root must be a mapping"]

    if not str(spec.get("database_name") or "").strip():
        errors.append("database_name is required")

    zones = spec.get("zones")
    if not isinstance(zones, list) or not zones:
        errors.append("zones must be a non-empty list")
    else:
        seen_zone_names: set[str] = set()
        for idx, z in enumerate(zones):
            if not isinstance(z, dict):
                errors.append(f"zones[{idx}] must be a mapping")
                continue
            zname = str(z.get("name") or "").strip()
            if not zname:
                errors.append(f"zones[{idx}].name is required")
            elif zname.lower() in seen_zone_names:
                errors.append(f"Duplicate zone name {zname!r}")
            else:
                seen_zone_names.add(zname.lower())

            color = str(z.get("color") or "").strip()
            if not HEX_COLOR_RE.match(color):
                errors.append(f"Zone {zname or idx!r}: color {color!r} must be #RRGGBB hex")

            z_schemas = z.get("schemas") or []
            z_tables = z.get("tables") or []
            if not z_schemas and not z_tables:
                errors.append(f"Zone {zname or idx!r} must include at least one schema or table")

    tags = spec.get("tags")
    declared_tags: dict[str, str] = {}
    if not isinstance(tags, list) or not tags:
        errors.append("tags must be a non-empty list")
    else:
        for idx, t in enumerate(tags):
            if not isinstance(t, dict):
                errors.append(f"tags[{idx}] must be a mapping")
                continue
            tname = str(t.get("name") or "").strip()
            if not tname:
                errors.append(f"tags[{idx}].name is required")
                continue
            if len(tname) > MAX_TAG_NAME_LENGTH:
                errors.append(
                    f"Tag {tname!r} exceeds Auto Ontology MAX_TAG_NAME_LENGTH "
                    f"({len(tname)} > {MAX_TAG_NAME_LENGTH})"
                )
            if tname.lower() in declared_tags:
                errors.append(f"Duplicate tag name {tname!r}")
            declared_tags[tname.lower()] = tname

    for idx, att in enumerate(spec.get("tag_attachments") or []):
        if not isinstance(att, dict):
            errors.append(f"tag_attachments[{idx}] must be a mapping")
            continue
        tag_ref = str(att.get("tag") or "").strip()
        if tag_ref.lower() not in declared_tags:
            errors.append(f"tag_attachments[{idx}] references undeclared tag {tag_ref!r}")
        target_type = str(att.get("target_type") or "").strip()
        if target_type not in VALID_TAG_TARGET_TYPES:
            errors.append(
                f"tag_attachments[{idx}].target_type {target_type!r} must be one of "
                f"{sorted(VALID_TAG_TARGET_TYPES)}"
            )
        targets = att.get("targets") or []
        if not isinstance(targets, list) or not targets:
            errors.append(f"tag_attachments[{idx}].targets must be a non-empty list")

    for idx, rule in enumerate(spec.get("rules") or []):
        if not isinstance(rule, dict):
            errors.append(f"rules[{idx}] must be a mapping")
            continue
        rname = str(rule.get("name") or "").strip()
        if not rname:
            errors.append(f"rules[{idx}].name is required")

        search_term = str(rule.get("search_term") or "").strip()
        if len(search_term) < 2:
            errors.append(f"Rule {rname or idx!r}: search_term must be >= 2 characters")
        elif not SEARCH_TOKEN_RE.search(search_term):
            errors.append(
                f"Rule {rname or idx!r}: search_term {search_term!r} must contain >= 1 token"
            )

        match_opt = str(rule.get("text_match_option") or "contains")
        if match_opt != "contains":
            errors.append(
                f"Rule {rname or idx!r}: text_match_option must be 'contains', got {match_opt!r}"
            )

        filters = rule.get("filters") or {}
        if not isinstance(filters, dict):
            errors.append(f"Rule {rname or idx!r}: filters must be a mapping")
        else:
            filter_tags = filters.get("tags") or []
            if "__untagged__" in filter_tags:
                errors.append(
                    f"Rule {rname or idx!r}: filters.tags cannot contain '__untagged__'"
                )
            objs = filters.get("objects")
            if objs is not None:
                if not isinstance(objs, list) or not objs:
                    errors.append(
                        f"Rule {rname or idx!r}: filters.objects must be a non-empty list"
                    )
                else:
                    for obj_kind in objs:
                        if obj_kind not in VALID_RULE_OBJECT_TYPES:
                            errors.append(
                                f"Rule {rname or idx!r}: filters.objects entry {obj_kind!r} "
                                f"must use PascalCase in {sorted(VALID_RULE_OBJECT_TYPES)}"
                            )

        rule_tags = rule.get("tags") or []
        if not isinstance(rule_tags, list) or not rule_tags:
            errors.append(f"Rule {rname or idx!r}: tags must be a non-empty list")
        else:
            for rt in rule_tags:
                if str(rt).strip().lower() not in declared_tags:
                    errors.append(f"Rule {rname or idx!r} references undeclared tag {rt!r}")

    return errors


def _is_local_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in {"localhost", "127.0.0.1", "::1"}


def _sign_in_if_supported(client: httpx.Client, email: str, password: str) -> str | None:
    """Authenticate via Next.js Better Auth (:3000), or skip cleanly on direct :3001."""
    if not email or not password:
        return None
    origin = str(client.base_url).rstrip("/")
    resp = client.post(
        "/api/auth/sign-in/email",
        json={"email": email, "password": password},
        headers={"Origin": origin} if origin else None,
    )
    if resp.status_code == 404:
        # Direct FastAPI :3001 backend has no /api/auth route; identity is passed via header.
        return None
    if resp.status_code >= 400:
        raise RuntimeError(f"Auto Ontology sign-in failed ({resp.status_code}): {resp.text}")
    try:
        payload = resp.json()
        if isinstance(payload, dict) and isinstance(payload.get("user"), dict):
            uid = payload["user"].get("id")
            if uid:
                return str(uid)
    except Exception:
        pass
    return None


def resolve_admin_uid(client: httpx.Client) -> str:
    """Dynamically resolve an admin user UUID with zone:manage permission via GET /api/owners."""
    resp = client.get("/api/owners")
    resp.raise_for_status()
    payload = resp.json()
    owners = payload.get("data", []) if isinstance(payload, dict) else payload
    if not isinstance(owners, list):
        raise RuntimeError("Unexpected /api/owners response payload")

    admin_candidates: list[dict[str, Any]] = []
    fallback_users: list[dict[str, Any]] = []
    for owner in owners:
        if not isinstance(owner, dict) or owner.get("kind") != "user" or not owner.get("id"):
            continue
        fallback_users.append(owner)
        perms = set(owner.get("permissions") or [])
        if "zone:manage" in perms or "tag:manage" in perms:
            admin_candidates.append(owner)

    pool = admin_candidates or fallback_users
    if not pool:
        raise RuntimeError("No user account found in GET /api/owners")

    for candidate in pool:
        if "admin" in str(candidate.get("name") or "").lower():
            return str(candidate["id"])
    return str(pool[0]["id"])


def _discover_catalog(
    client: httpx.Client,
    database_name: str,
    needed_column_tables: set[str],
) -> dict[str, Any]:
    """Discover DB, schema, table, and column UUIDs using exact :3001 non-uniform envelopes."""
    dbs_resp = client.get("/api/datasources/dbs")
    dbs_resp.raise_for_status()
    dbs_raw = dbs_resp.json()
    dbs = dbs_raw.get("data", []) if isinstance(dbs_raw, dict) else dbs_raw
    if not dbs:
        raise RuntimeError("No catalog databases discovered from GET /api/datasources/dbs")

    selected_db = next(
        (
            d
            for d in dbs
            if isinstance(d, dict)
            and str(d.get("name") or "").strip().lower() == database_name.strip().lower()
        ),
        dbs[0],
    )
    db_id = str(selected_db["id"])

    schemas_resp = client.get(f"/api/schemas/{db_id}")
    schemas_resp.raise_for_status()
    schemas_raw = schemas_resp.json()
    # Critical live API shape: GET /api/schemas/{db_id} uses key "schemas" (NOT "data"!).
    schemas_list = (
        schemas_raw.get("schemas")
        if isinstance(schemas_raw, dict) and "schemas" in schemas_raw
        else (schemas_raw.get("data", []) if isinstance(schemas_raw, dict) else schemas_raw)
    ) or []

    schema_ids: dict[str, str] = {}
    table_ids: dict[str, str] = {}
    for sch in schemas_list:
        if not isinstance(sch, dict) or not sch.get("id"):
            continue
        sname = str(sch.get("schema_name") or sch.get("name") or "").strip().lower()
        sid = str(sch["id"])
        if sname:
            schema_ids[sname] = sid

        tbls_resp = client.get(f"/api/tables/{sid}")
        tbls_resp.raise_for_status()
        tbls_raw = tbls_resp.json()
        tbls_list = tbls_raw.get("data", []) if isinstance(tbls_raw, dict) else tbls_raw
        for tbl in tbls_list or []:
            if not isinstance(tbl, dict) or not tbl.get("id"):
                continue
            tname = str(tbl.get("name") or tbl.get("table_name") or "").strip().lower()
            t_schema = str(tbl.get("schema_name") or sname).strip().lower()
            tid = str(tbl["id"])
            if tname and t_schema:
                table_ids[f"{t_schema}.{tname}"] = tid

    column_ids: dict[str, str] = {}
    for fq_table in sorted(needed_column_tables):
        tbl_id = table_ids.get(fq_table.lower())
        if not tbl_id:
            continue
        cols_list = _fetch_table_columns(client, tbl_id)
        for col in cols_list:
            cname = str(col.get("column_name") or col.get("name") or "").strip().lower()
            cid = str(col.get("id") or "").strip()
            if cname and cid:
                column_ids[f"{fq_table.lower()}.{cname}"] = cid

    return {
        "database_id": db_id,
        "database_name": selected_db.get("name", database_name),
        "schema_ids": schema_ids,
        "table_ids": table_ids,
        "column_ids": column_ids,
    }


def _fetch_table_columns(client: httpx.Client, table_id: str) -> list[dict[str, Any]]:
    """Fetch columns for table_id handling {'data': {'table_name': ..., 'columns': [...]}}."""
    resp = client.get(f"/api/columns/{table_id}")
    resp.raise_for_status()
    raw = resp.json()
    if isinstance(raw, dict):
        data = raw.get("data")
        if isinstance(data, dict) and isinstance(data.get("columns"), list):
            return data["columns"]
        if isinstance(data, list):
            return data
    if isinstance(raw, list):
        return raw
    return []


def set_zone_status(
    client: httpx.Client,
    zone_name_or_id: str,
    *,
    enabled: bool,
    admin_uid: str | None = None,
) -> dict[str, Any]:
    """Enable or disable a Semantic Zone by name or UUID via PATCH /api/zones/{id}/status."""
    resolved_uid = admin_uid or resolve_admin_uid(client)
    zones_resp = client.get("/api/zones", params={"uid": resolved_uid})
    zones_resp.raise_for_status()
    zones_raw = zones_resp.json()
    zones_list = zones_raw.get("data", []) if isinstance(zones_raw, dict) else zones_raw

    needle = zone_name_or_id.strip().lower()
    matched = next(
        (
            z
            for z in (zones_list or [])
            if isinstance(z, dict)
            and (
                str(z.get("id") or "").strip().lower() == needle
                or str(z.get("name") or "").strip().lower() == needle
            )
        ),
        None,
    )
    if not matched:
        raise RuntimeError(f"Semantic Zone {zone_name_or_id!r} not found")

    zone_id = str(matched["id"])
    patch_resp = client.patch(
        f"/api/zones/{zone_id}/status",
        params={"admin_uid": resolved_uid},
        json={"enabled": bool(enabled)},
        headers={"x-auto-ontology-user-id": resolved_uid},
    )
    patch_resp.raise_for_status()
    payload = patch_resp.json()
    zone_data = payload.get("data", payload) if isinstance(payload, dict) else payload
    return {
        "zone_id": zone_id,
        "name": matched.get("name"),
        "enabled": bool(
            zone_data.get("enabled", enabled) if isinstance(zone_data, dict) else enabled
        ),
    }


def apply_clinical_governance(
    client: httpx.Client,
    spec: dict[str, Any],
    *,
    admin_uid: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Idempotently apply Semantic Zones, PII/PHI Tags, Targets, and Auto-Tagging Rules."""
    validation_errors = validate_governance_spec(spec)
    if validation_errors:
        raise ValueError(
            "Governance specification validation failed:\n" + "\n".join(validation_errors)
        )

    resolved_uid = admin_uid or resolve_admin_uid(client)
    user_headers = {"x-auto-ontology-user-id": resolved_uid}

    needed_column_tables: set[str] = set()
    pii_columns_by_table: dict[str, set[str]] = {}
    for att in spec.get("tag_attachments") or []:
        if att.get("target_type") == "column":
            is_pii = str(att.get("tag") or "").strip().upper() == "PII"
            for fq_col in att.get("targets") or []:
                parts = str(fq_col).strip().lower().split(".")
                if len(parts) != 3:
                    raise ValueError(
                        f"Column target {fq_col!r} must be formatted as 'schema.table.column'"
                    )
                fq_tbl = f"{parts[0]}.{parts[1]}"
                needed_column_tables.add(fq_tbl)
                if is_pii:
                    pii_columns_by_table.setdefault(fq_tbl, set()).add(parts[2])

    catalog = _discover_catalog(
        client,
        str(spec.get("database_name") or "chartspec_clinical"),
        needed_column_tables,
    )
    schema_ids: dict[str, str] = catalog["schema_ids"]
    table_ids: dict[str, str] = catalog["table_ids"]
    column_ids: dict[str, str] = catalog["column_ids"]

    # Optional term lookup only if any attachment targets a Term
    term_ids: dict[str, str] = {}
    if any(a.get("target_type") == "term" for a in (spec.get("tag_attachments") or [])):
        terms_resp = client.get("/api/terms")
        terms_resp.raise_for_status()
        raw_terms = terms_resp.json()
        t_list = (
            raw_terms
            if isinstance(raw_terms, list)
            else (raw_terms.get("data") or raw_terms.get("items") or raw_terms.get("terms") or [])
        )
        for t in t_list:
            if isinstance(t, dict) and t.get("id") and t.get("name"):
                term_ids[str(t["name"]).strip().lower()] = str(t["id"])

    # 1. Reconcile Semantic Zones (/api/zones)
    zones_resp = client.get("/api/zones", params={"uid": resolved_uid})
    zones_resp.raise_for_status()
    zones_raw = zones_resp.json()
    existing_zones_list = zones_raw.get("data", []) if isinstance(zones_raw, dict) else zones_raw
    existing_zones = {
        str(z.get("name") or "").strip().lower(): z
        for z in (existing_zones_list or [])
        if isinstance(z, dict) and z.get("id")
    }

    zones_receipt: list[dict[str, Any]] = []
    for zspec in spec.get("zones") or []:
        zname = str(zspec["name"]).strip()
        zdesc = str(zspec.get("description") or "").strip() or None
        zcolor = str(zspec["color"]).strip()
        desired_enabled = bool(zspec.get("enabled", True))

        item_ids: list[str] = []
        for sname in zspec.get("schemas") or []:
            sid = schema_ids.get(str(sname).strip().lower())
            if not sid:
                raise RuntimeError(f"Zone {zname!r} references missing schema {sname!r}")
            item_ids.append(sid)
        for fq_tbl in zspec.get("tables") or []:
            tid = table_ids.get(str(fq_tbl).strip().lower())
            if not tid:
                raise RuntimeError(f"Zone {zname!r} references missing table {fq_tbl!r}")
            item_ids.append(tid)

        existing_zone = existing_zones.get(zname.lower())
        if dry_run:
            zones_receipt.append(
                {
                    "name": zname,
                    "color": zcolor,
                    "items_count": len(item_ids),
                    "enabled": desired_enabled,
                    "action": "would_update" if existing_zone else "would_create",
                }
            )
            continue

        if existing_zone is None:
            cr_resp = client.post(
                "/api/zones",
                json={
                    "name": zname,
                    "description": zdesc,
                    "color": zcolor,
                    "items": item_ids,
                    "created_by": resolved_uid,
                },
                headers=user_headers,
            )
            cr_resp.raise_for_status()
            cr_data = cr_resp.json()
            zone_obj = cr_data.get("data", cr_data) if isinstance(cr_data, dict) else {}
            zone_id = str(zone_obj["id"])
            action = "created"
            if not desired_enabled:
                st_resp = client.patch(
                    f"/api/zones/{zone_id}/status",
                    params={"admin_uid": resolved_uid},
                    json={"enabled": False},
                    headers=user_headers,
                )
                st_resp.raise_for_status()
        else:
            zone_id = str(existing_zone["id"])
            det_resp = client.get(f"/api/zones/{zone_id}", params={"uid": resolved_uid})
            det_resp.raise_for_status()
            det_raw = det_resp.json()
            det = det_raw.get("data", det_raw) if isinstance(det_raw, dict) else {}
            cur_items = {
                str(it.get("id"))
                for it in (det.get("items") or [])
                if isinstance(it, dict) and it.get("id")
            }
            needs_patch = (
                str(det.get("description") or "").strip() != (zdesc or "")
                or str(det.get("color") or "").strip().lower() != zcolor.lower()
                or cur_items != set(item_ids)
            )
            action = "unchanged"
            if needs_patch:
                up_resp = client.patch(
                    f"/api/zones/{zone_id}",
                    json={
                        "name": zname,
                        "description": zdesc,
                        "color": zcolor,
                        "items": item_ids,
                    },
                    headers=user_headers,
                )
                up_resp.raise_for_status()
                action = "updated"

            if bool(det.get("enabled", True)) != desired_enabled:
                st_resp = client.patch(
                    f"/api/zones/{zone_id}/status",
                    params={"admin_uid": resolved_uid},
                    json={"enabled": desired_enabled},
                    headers=user_headers,
                )
                st_resp.raise_for_status()
                action = "updated"

        zones_receipt.append(
            {
                "id": zone_id,
                "name": zname,
                "color": zcolor,
                "items_count": len(item_ids),
                "enabled": desired_enabled,
                "action": action,
            }
        )

    # 2. Reconcile Governance Tags (/api/tags; never PATCH/DELETE system-protected PII!)
    tags_resp = client.get("/api/tags")
    tags_resp.raise_for_status()
    tags_raw = tags_resp.json()
    existing_tags_list = tags_raw.get("data", []) if isinstance(tags_raw, dict) else tags_raw
    tag_id_by_lower: dict[str, str] = {}
    for t in existing_tags_list or []:
        if isinstance(t, dict) and t.get("id") and t.get("name"):
            tag_id_by_lower[str(t["name"]).strip().lower()] = str(t["id"])

    tags_receipt: list[dict[str, Any]] = []
    for tspec in spec.get("tags") or []:
        tname = str(tspec["name"]).strip()
        existing_tid = tag_id_by_lower.get(tname.lower())
        if dry_run:
            tags_receipt.append(
                {
                    "name": tname,
                    "action": "exists" if existing_tid else "would_create",
                }
            )
            continue

        if existing_tid:
            tags_receipt.append({"id": existing_tid, "name": tname, "action": "exists"})
        else:
            cr_tag = client.post(
                "/api/tags",
                json={"name": tname},
                headers=user_headers,
            )
            if cr_tag.status_code == 409:
                # Race-safe fallback: re-read /api/tags
                refreshed = client.get("/api/tags").json().get("data", [])
                for rt in refreshed:
                    if str(rt.get("name", "")).strip().lower() == tname.lower():
                        existing_tid = str(rt["id"])
                        break
                if not existing_tid:
                    cr_tag.raise_for_status()
                tags_receipt.append({"id": existing_tid, "name": tname, "action": "exists"})
            else:
                cr_tag.raise_for_status()
                t_payload = cr_tag.json()
                t_obj = t_payload.get("data", t_payload) if isinstance(t_payload, dict) else {}
                new_tid = str(t_obj["id"])
                tag_id_by_lower[tname.lower()] = new_tid
                tags_receipt.append({"id": new_tid, "name": tname, "action": "created"})

    # 3. Attach Explicit Tag Targets (POST /api/tags/{tag_id}/targets — idempotent 201)
    attachments_receipt: list[dict[str, Any]] = []
    for att in spec.get("tag_attachments") or []:
        tag_name = str(att["tag"]).strip()
        target_type = str(att["target_type"]).strip()
        tag_id = tag_id_by_lower.get(tag_name.lower(), f"dry-run-{tag_name.lower()}")

        for target_ref in att.get("targets") or []:
            key = str(target_ref).strip().lower()
            if target_type == "column":
                target_uuid = column_ids.get(key)
            elif target_type == "table":
                target_uuid = table_ids.get(key)
            elif target_type == "term":
                target_uuid = term_ids.get(key)
            else:
                target_uuid = key

            if not target_uuid:
                raise RuntimeError(
                    f"Cannot attach tag {tag_name!r}: {target_type} {target_ref!r} not found"
                )

            if not dry_run:
                att_resp = client.post(
                    f"/api/tags/{tag_id}/targets",
                    json={"type": target_type, "id": target_uuid},
                    headers=user_headers,
                )
                att_resp.raise_for_status()

            attachments_receipt.append(
                {
                    "tag": tag_name,
                    "target_type": target_type,
                    "target": target_ref,
                    "target_id": target_uuid,
                    "action": "would_attach" if dry_run else "attached",
                }
            )

    # 4. Reconcile Rule-Based Auto-Tagging (/api/rules; requires x-auto-ontology-user-id!)
    rules_resp = client.get("/api/rules")
    rules_resp.raise_for_status()
    rules_raw = rules_resp.json()
    existing_rules_list = rules_raw.get("data", []) if isinstance(rules_raw, dict) else rules_raw
    existing_rules = {
        str(r.get("name") or "").strip().lower(): r
        for r in (existing_rules_list or [])
        if isinstance(r, dict) and r.get("id")
    }

    rules_receipt: list[dict[str, Any]] = []
    for rspec in spec.get("rules") or []:
        rname = str(rspec["name"]).strip()
        search_term = str(rspec["search_term"]).strip()
        match_opt = str(rspec.get("text_match_option") or "contains")
        raw_filters = rspec.get("filters") or {}
        norm_filters: dict[str, Any] = {
            "description": bool(raw_filters.get("description", False)),
            "synonyms": bool(raw_filters.get("synonyms", True)),
        }
        if raw_filters.get("objects") is not None:
            norm_filters["objects"] = list(raw_filters["objects"])

        desired_tag_ids: list[str] = []
        for rt_name in rspec.get("tags") or []:
            tid = tag_id_by_lower.get(str(rt_name).strip().lower())
            if not tid and not dry_run:
                raise RuntimeError(f"Rule {rname!r} references missing tag {rt_name!r}")
            desired_tag_ids.append(tid or f"dry-run-{rt_name}")

        existing_rule = existing_rules.get(rname.lower())
        if dry_run:
            rules_receipt.append(
                {
                    "name": rname,
                    "search_term": search_term,
                    "action": "would_reconcile" if existing_rule else "would_create",
                }
            )
            continue

        rule_unchanged = False
        if existing_rule is not None:
            ex_filters = existing_rule.get("filters") or {}
            ex_tags = {
                str(t.get("id"))
                for t in (existing_rule.get("tags") or [])
                if isinstance(t, dict) and t.get("id")
            }
            rule_unchanged = (
                str(existing_rule.get("search_term") or "").strip() == search_term
                and str(existing_rule.get("text_match_option") or "contains") == match_opt
                and bool(ex_filters.get("description", False)) == norm_filters["description"]
                and bool(ex_filters.get("synonyms", True)) == norm_filters["synonyms"]
                and list(ex_filters.get("objects") or []) == list(norm_filters.get("objects") or [])
                and ex_tags == set(desired_tag_ids)
            )

        if rule_unchanged and existing_rule is not None:
            rules_receipt.append(
                {
                    "id": str(existing_rule["id"]),
                    "name": rname,
                    "search_term": search_term,
                    "action": "unchanged",
                }
            )
            continue

        if existing_rule is not None:
            del_resp = client.delete(
                f"/api/rules/{existing_rule['id']}",
                params={"keep_tags": "false"},
                headers=user_headers,
            )
            del_resp.raise_for_status()

        rule_body = {
            "name": rname,
            "search_term": search_term,
            "text_match_option": match_opt,
            "filters": norm_filters,
            "tags": [{"id": tid} for tid in desired_tag_ids],
        }
        cr_rule = client.post("/api/rules", json=rule_body, headers=user_headers)
        cr_rule.raise_for_status()
        cr_rule_json = cr_rule.json()
        rule_obj = (
            cr_rule_json.get("data", cr_rule_json) if isinstance(cr_rule_json, dict) else {}
        )
        rules_receipt.append(
            {
                "id": str(rule_obj.get("id", "")),
                "name": rname,
                "search_term": search_term,
                "action": "recreated" if existing_rule else "created",
            }
        )

    # 5. Readback Verification: PII columns MUST carry "PII" tag and have sample_values == None
    pii_verified_columns: list[dict[str, Any]] = []
    active_zones_count = len(zones_receipt)
    if not dry_run:
        for fq_tbl, col_names in sorted(pii_columns_by_table.items()):
            tbl_id = table_ids[fq_tbl]
            cols = _fetch_table_columns(client, tbl_id)
            by_name = {
                str(c.get("column_name") or c.get("name") or "").strip().lower(): c for c in cols
            }
            for cname in sorted(col_names):
                col_obj = by_name.get(cname)
                if not col_obj:
                    raise RuntimeError(f"PII verification failed: column {fq_tbl}.{cname} missing")
                tag_names = [
                    str(t.get("name") or "").strip()
                    for t in (col_obj.get("tags") or [])
                    if isinstance(t, dict)
                ]
                has_pii_tag = any(tn.upper() == "PII" for tn in tag_names)
                sample_vals = col_obj.get("sample_values")
                is_withheld = sample_vals is None or sample_vals == []
                if not has_pii_tag:
                    raise RuntimeError(
                        f"PII readback failed: {fq_tbl}.{cname} missing 'PII' tag "
                        f"(found {tag_names})"
                    )
                if not is_withheld:
                    raise RuntimeError(
                        f"PII withholding failed: {fq_tbl}.{cname} still exposes sample_values="
                        f"{sample_vals!r}"
                    )
                pii_verified_columns.append(
                    {
                        "column": f"{fq_tbl}.{cname}",
                        "column_id": str(col_obj.get("id") or ""),
                        "sample_values": sample_vals,
                        "tags": tag_names,
                        "withheld": True,
                    }
                )

        rb_zones = client.get("/api/zones", params={"uid": resolved_uid})
        rb_zones.raise_for_status()
        rb_list = rb_zones.json().get("data", [])
        active_zones_count = sum(
            1 for z in rb_list if isinstance(z, dict) and bool(z.get("enabled", True))
        )

    spec_bytes = json.dumps(spec, sort_keys=True).encode("utf-8")
    return {
        "spec_name": spec.get("spec_name"),
        "spec_sha256": hashlib.sha256(spec_bytes).hexdigest(),
        "dry_run": dry_run,
        "admin_uid": resolved_uid,
        "database_id": catalog["database_id"],
        "zones": zones_receipt,
        "active_zones_count": active_zones_count,
        "tags": tags_receipt,
        "tag_attachments_count": len(attachments_receipt),
        "rules": rules_receipt,
        "pii_withholding_verified": pii_verified_columns,
    }


def run_apply_governance(
    *,
    spec_path: Path | None = None,
    api_url: str | None = None,
    api_token: str = "",
    email: str | None = None,
    password: str | None = None,
    dry_run: bool = False,
    disable_zone: str | None = None,
    enable_zone: str | None = None,
    ensure_readonly_role: bool = False,
    db_url: str | None = None,
) -> dict[str, Any]:
    """High-level entrypoint used by apply_clinical_governance.py and `chartspec governance`."""
    defaults = _load_env_defaults()
    resolved_spec_path = spec_path or DEFAULT_GOVERNANCE_SPEC_PATH
    resolved_api_url = api_url or defaults["api_url"]
    resolved_email = defaults["email"] if email is None else email
    resolved_password = defaults["password"] if password is None else password
    resolved_token = api_token or os.environ.get("AUTO_ONTOLOGY_API_TOKEN", "")

    readonly_role_report: dict[str, Any] | None = None
    if ensure_readonly_role and not dry_run:
        readonly_role_report = ensure_readonly_postgres_role(db_url)

    spec = load_governance_spec(resolved_spec_path)
    headers: dict[str, str] = {}
    if resolved_token:
        headers["x-api-key"] = resolved_token

    with httpx.Client(
        base_url=resolved_api_url,
        headers=headers,
        timeout=120.0,
        trust_env=not _is_local_url(resolved_api_url),
    ) as client:
        signed_in_uid: str | None = None
        if not resolved_token:
            signed_in_uid = _sign_in_if_supported(client, resolved_email, resolved_password)

        admin_uid = signed_in_uid or resolve_admin_uid(client)

        if disable_zone or enable_zone:
            toggles: list[dict[str, Any]] = []
            if disable_zone:
                toggles.append(
                    set_zone_status(client, disable_zone, enabled=False, admin_uid=admin_uid)
                )
            if enable_zone:
                toggles.append(
                    set_zone_status(client, enable_zone, enabled=True, admin_uid=admin_uid)
                )
            result: dict[str, Any] = {
                "mode": "zone_status_update",
                "admin_uid": admin_uid,
                "zone_updates": toggles,
            }
            if readonly_role_report is not None:
                result["readonly_postgres_role"] = readonly_role_report
            return result

        receipt = apply_clinical_governance(
            client,
            spec,
            admin_uid=admin_uid,
            dry_run=dry_run,
        )
        if readonly_role_report is not None:
            receipt["readonly_postgres_role"] = readonly_role_report
        return receipt
