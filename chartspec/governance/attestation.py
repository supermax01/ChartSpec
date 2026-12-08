"""Cryptographic SHA-256 Clinical Attestation Receipt Builder & Verifier.

Supports both browser-exported `chartspec-attestation-v1` (`ProvenancePane.tsx`) and CLI/API
`chartspec-attestation-v2` receipts:
1. Validates schema_version and cryptographic sql_sha256 == SHA-256(sql_code).
2. Validates row_count and result_sha256 against both JavaScript JSON.stringify key/number
   formatting and Python compact sorted-key JSON formatting.
3. Parses sql_code with SQLGlot (PostgreSQL dialect) to enforce read-only SELECT execution and
   block unapproved raw PHI/PII column projections (birth_date, dod, deathtime, anchor_year, etc.).
4. Optionally cross-checks ontology_sha256 against ontology/provenance_receipt.json.
5. Optionally re-executes sql_code in a strictly read-only PostgreSQL transaction (--reexecute)
   to prove live reproducibility of row_count and result_sha256.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import sqlglot
from sqlglot import exp

from chartspec.governance.signing import verify_attestation_signature

ATTESTATION_SCHEMA_VERSIONS = frozenset(
    {"chartspec-attestation-v1", "chartspec-attestation-v2"}
)

DEFAULT_RESTRICTED_PHI_COLUMNS = frozenset(
    {
        "dod",
        "birth_date",
        "deathtime",
        "anchor_year",
        "anchor_year_group",
        "ssn",
        "mrn",
        "patient_name",
        "first_name",
        "last_name",
        "phone",
        "email",
        "address",
    }
)

PII_BEARING_TABLES = frozenset({"patients", "admissions", "fhir_patient"})

MUTATING_AST_TYPES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Merge,
)

PASSTHROUGH_FUNCTIONS = frozenset(
    {"LOWER", "UPPER", "TRIM", "LTRIM", "RTRIM", "SUBSTRING", "CONCAT", "TO_CHAR", "COALESCE"}
)


def compute_sql_sha256(sql_code: str) -> str:
    """Compute SHA-256 hex digest of SQL query text (matching ProvenancePane.tsx)."""
    return hashlib.sha256((sql_code or "").encode("utf-8")).hexdigest()


def _json_safe_value(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    if val is None or isinstance(val, (str, int, float, bool)):
        return val
    if isinstance(val, list):
        return [_json_safe_value(item) for item in val]
    if isinstance(val, dict):
        return {str(k): _json_safe_value(v) for k, v in val.items()}
    return str(val)


def _js_number_normalize(val: Any) -> Any:
    """Match V8 JSON.stringify number formatting where integer floats (560.0) serialize as 560."""
    if isinstance(val, bool) or val is None:
        return val
    if isinstance(val, float):
        if math.isfinite(val) and val.is_integer():
            return int(val)
        return val
    if isinstance(val, Decimal):
        fval = float(val)
        return int(fval) if math.isfinite(fval) and fval.is_integer() else fval
    if isinstance(val, list):
        return [_js_number_normalize(v) for v in val]
    if isinstance(val, dict):
        return {str(k): _js_number_normalize(v) for k, v in val.items()}
    return val


def _candidate_result_hashes(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Return all deterministic SHA-256 encodings accepted across Browser JS and Python CLI."""
    safe_rows = [_json_safe_value(r) for r in rows]
    js_rows = _js_number_normalize(safe_rows)

    candidates: dict[str, str] = {}
    encodings = [
        (
            "js_key_order",
            json.dumps(safe_rows, separators=(",", ":"), ensure_ascii=False),
        ),
        (
            "sorted_keys",
            json.dumps(safe_rows, separators=(",", ":"), sort_keys=True, ensure_ascii=False),
        ),
        (
            "js_number_normalized",
            json.dumps(js_rows, separators=(",", ":"), ensure_ascii=False),
        ),
        (
            "js_number_normalized_sorted",
            json.dumps(js_rows, separators=(",", ":"), sort_keys=True, ensure_ascii=False),
        ),
    ]
    for label, serialized in encodings:
        candidates[label] = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return candidates


def compute_result_sha256(rows: list[dict[str, Any]], *, sort_keys: bool = False) -> str:
    """Compute canonical compact JSON SHA-256 of query result rows."""
    safe_rows = [_json_safe_value(r) for r in rows]
    payload = json.dumps(
        safe_rows,
        separators=(",", ":"),
        sort_keys=sort_keys,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _unwrap_direct_phi_columns(
    node: exp.Expression,
    restricted_lower: set[str],
    cte_phi_aliases: dict[str, set[str]],
) -> set[str]:
    """Detect direct/cast/formatted PHI column projections while allowing derived endpoints."""
    target = node.this if isinstance(node, exp.Alias) else node

    while isinstance(target, (exp.Paren, exp.Cast, exp.TryCast)):
        target = target.this

    # Derived boolean predicates (e.g. `p.dod <= i.intime + INTERVAL '28 days'`) and numeric
    # aggregates (`COUNT(dod)`) de-identify raw timestamps into clinical endpoints -> allowed.
    if isinstance(
        target,
        (
            exp.Predicate,
            exp.Binary,
            exp.Not,
            exp.AggFunc,
            exp.Case,
        ),
    ) and not isinstance(target, exp.Concat):
        return set()

    if isinstance(target, exp.Column):
        col_name = target.name.lower()
        found: set[str] = set()
        if col_name in restricted_lower:
            found.add(col_name)
        for cte_cols in cte_phi_aliases.values():
            if col_name in cte_cols:
                found.add(col_name)
        return found

    if isinstance(target, exp.Anonymous) or isinstance(target, exp.Func):
        fn_name = target.sql_name().upper()
        if fn_name in PASSTHROUGH_FUNCTIONS or isinstance(
            target, (exp.Lower, exp.Upper, exp.Trim, exp.Substring, exp.Concat, exp.Coalesce)
        ):
            found = set()
            for arg in target.args.values():
                if isinstance(arg, exp.Expression):
                    found |= _unwrap_direct_phi_columns(arg, restricted_lower, cte_phi_aliases)
                elif isinstance(arg, list):
                    for item in arg:
                        if isinstance(item, exp.Expression):
                            found |= _unwrap_direct_phi_columns(
                                item, restricted_lower, cte_phi_aliases
                            )
            return found

    return set()


def _collect_select_nodes(root: exp.Expression) -> list[exp.Select]:
    if isinstance(root, exp.Select):
        return [root]
    if isinstance(root, exp.Union):
        left = _collect_select_nodes(root.left) if root.left else []
        right = _collect_select_nodes(root.right) if root.right else []
        return left + right
    if isinstance(root, exp.Subquery) and root.this is not None:
        return _collect_select_nodes(root.this)
    return []


def detect_unapproved_phi_columns(
    sql_code: str,
    *,
    approved_phi_columns: set[str] | list[str] | None = None,
    restricted_phi_columns: set[str] | list[str] | None = None,
) -> tuple[bool, list[str], str | None]:
    """Inspect SQL AST via SQLGlot for read-only safety and unapproved raw PHI projections.

    Returns `(is_readonly_select, unapproved_phi_columns, sql_error_message)`.
    """
    if not (sql_code or "").strip():
        return False, [], "sql_code is empty"

    try:
        statements = [s for s in sqlglot.parse(sql_code, read="postgres") if s is not None]
    except Exception as exc:
        return False, [], f"SQLGlot parse failure: {exc}"

    if len(statements) != 1:
        return False, [], f"Expected exactly 1 SQL statement, found {len(statements)}"

    ast = statements[0]
    if isinstance(ast, MUTATING_AST_TYPES) or any(
        isinstance(sub, MUTATING_AST_TYPES) for sub in ast.walk()
    ):
        return False, [], "SQL statement contains non-read-only DDL/DML operations"

    outer_selects = _collect_select_nodes(ast)
    if not outer_selects:
        return False, [], f"Top-level SQL must be a SELECT query, got {type(ast).__name__}"

    approved_lower = {str(c).strip().lower().split(".")[-1] for c in (approved_phi_columns or [])}
    base_restricted = (
        {str(c).strip().lower() for c in restricted_phi_columns}
        if restricted_phi_columns is not None
        else set(DEFAULT_RESTRICTED_PHI_COLUMNS)
    )
    restricted_lower = base_restricted - approved_lower

    # Track CTE output aliases that directly forward a raw PHI column or SELECT * on a PII table.
    cte_phi_aliases: dict[str, set[str]] = {}
    cte_has_pii_star: set[str] = set()
    for cte in ast.find_all(exp.CTE):
        cte_name = cte.alias_or_name.lower()
        cte_body = cte.this
        cte_tables = {t.name.lower() for t in cte_body.find_all(exp.Table)}
        for sel in _collect_select_nodes(cte_body):
            for proj in sel.expressions:
                if isinstance(proj, exp.Star) or (
                    isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
                ):
                    if cte_tables & PII_BEARING_TABLES:
                        cte_has_pii_star.add(cte_name)
                else:
                    direct = _unwrap_direct_phi_columns(proj, restricted_lower, cte_phi_aliases)
                    if direct:
                        alias_name = proj.alias_or_name.lower()
                        if alias_name:
                            cte_phi_aliases.setdefault(cte_name, set()).add(alias_name)
                        cte_phi_aliases.setdefault(cte_name, set()).update(direct)

    flagged: set[str] = set()
    for sel in outer_selects:
        referenced_tables = {t.name.lower() for t in sel.find_all(exp.Table)}
        alias_to_table = {
            (t.alias or t.name).lower(): t.name.lower() for t in sel.find_all(exp.Table)
        }
        for proj in sel.expressions:
            if isinstance(proj, exp.Star):
                if (referenced_tables & PII_BEARING_TABLES) or (
                    referenced_tables & cte_has_pii_star
                ):
                    flagged.add("* (wildcard on PII-bearing table)")
            elif isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star):
                qualifier = (proj.table or "").lower()
                resolved_tbl = alias_to_table.get(qualifier, qualifier)
                if resolved_tbl in PII_BEARING_TABLES or resolved_tbl in cte_has_pii_star:
                    flagged.add(f"{proj.table}.* (wildcard on PII-bearing table)")
            else:
                direct_hits = _unwrap_direct_phi_columns(proj, restricted_lower, cte_phi_aliases)
                flagged.update(direct_hits)

    return True, sorted(flagged), None


def build_attestation_receipt(
    *,
    question: str,
    sql_code: str,
    rows: list[dict[str, Any]],
    ontology_sha256: str,
    mode: str = "verified_demo",
    join_graph: dict[str, Any] | None = None,
    definitions_used: list[dict[str, Any]] | None = None,
    governance: dict[str, Any] | None = None,
    schema_version: str = "chartspec-attestation-v2",
) -> dict[str, Any]:
    """Build a tamper-evident SHA-256 clinical attestation receipt."""
    if schema_version not in ATTESTATION_SCHEMA_VERSIONS:
        raise ValueError(
            f"Unsupported schema_version {schema_version!r}; "
            f"expected one of {sorted(ATTESTATION_SCHEMA_VERSIONS)}"
        )

    safe_rows = [_json_safe_value(r) for r in rows]
    js_normalized_rows = _js_number_normalize(safe_rows)
    result_hash = hashlib.sha256(
        json.dumps(js_normalized_rows, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()

    receipt: dict[str, Any] = {
        "schema_version": schema_version,
        "attested_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "mode": mode,
        "question": question,
        "ontology_sha256": ontology_sha256,
        "sql_sha256": compute_sql_sha256(sql_code),
        "sql_code": sql_code,
        "row_count": len(safe_rows),
        "result_sha256": result_hash,
        "rows": safe_rows,
        "join_graph": join_graph or {"nodes": [], "edges": []},
        "definitions_used": definitions_used or [],
        "governance": governance
        or {
            "pii_sample_values_withheld": True,
            "execution_role": "chartspec_readonly",
            "approved_phi_columns": [],
        },
    }
    return receipt


def _execute_readonly_query(
    db_url: str, sql_code: str, *, timeout_ms: int = 10000
) -> list[dict[str, Any]]:
    """Execute SQL inside a strictly read-only transaction with statement_timeout."""
    with psycopg.connect(db_url) as conn:
        conn.read_only = True
        with conn.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY;")
            cur.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)};")
            cur.execute(sql_code)
            if cur.description is None:
                return []
            cols = [d.name for d in cur.description]
            return [
                {col: _json_safe_value(v) for col, v in zip(cols, row)}
                for row in cur.fetchall()
            ]


def verify_attestation_receipt(
    receipt_or_path: dict[str, Any] | Path,
    *,
    db_url: str | None = None,
    provenance_receipt_path: Path | None = None,
    strict_ontology_sha: bool = False,
    public_key_pem: str | None = None,
    require_signature: bool = False,
) -> dict[str, Any]:
    """Verify cryptographic hashes, PHI projection policy, ontology provenance, Ed25519 signature,
    and optional live SQL re-execution.
    """
    if isinstance(receipt_or_path, Path):
        receipt = json.loads(receipt_or_path.read_text(encoding="utf-8"))
    elif isinstance(receipt_or_path, str):
        receipt = json.loads(Path(receipt_or_path).read_text(encoding="utf-8"))
    elif isinstance(receipt_or_path, dict):
        receipt = receipt_or_path
    else:
        raise TypeError(f"Expected dict or Path, got {type(receipt_or_path).__name__}")

    errors: list[str] = []
    warnings: list[str] = []

    schema_version = str(receipt.get("schema_version") or "")
    schema_version_valid = schema_version in ATTESTATION_SCHEMA_VERSIONS
    if not schema_version_valid:
        errors.append(
            f"Unsupported schema_version {schema_version!r}; "
            f"expected one of {sorted(ATTESTATION_SCHEMA_VERSIONS)}"
        )

    sql_code = str(receipt.get("sql_code") or "")
    claimed_sql_sha = str(receipt.get("sql_sha256") or "")
    computed_sql_sha = compute_sql_sha256(sql_code)
    sql_sha_valid = bool(claimed_sql_sha) and claimed_sql_sha == computed_sql_sha
    if not sql_sha_valid:
        errors.append(
            f"sql_sha256 mismatch: receipt claims {claimed_sql_sha!r}, "
            f"computed {computed_sql_sha!r}"
        )

    raw_gov = receipt.get("governance")
    governance_meta = raw_gov if isinstance(raw_gov, dict) else {}
    approved_phi = governance_meta.get("approved_phi_columns") or []
    sql_readonly_valid, unapproved_phi_columns, sql_ast_err = detect_unapproved_phi_columns(
        sql_code, approved_phi_columns=approved_phi
    )
    if not sql_readonly_valid and sql_ast_err:
        errors.append(sql_ast_err)
    phi_projection_valid = len(unapproved_phi_columns) == 0
    if not phi_projection_valid:
        errors.append(
            f"SQL projects unapproved restricted PHI/PII columns: {unapproved_phi_columns}"
        )

    raw_row_count = receipt.get("row_count")
    row_count_valid = (
        isinstance(raw_row_count, int)
        and not isinstance(raw_row_count, bool)
        and raw_row_count >= 0
    )
    if not row_count_valid:
        errors.append(f"Invalid row_count {raw_row_count!r}")

    claimed_result_sha = str(receipt.get("result_sha256") or "")
    has_embedded_rows = "rows" in receipt and receipt.get("rows") is not None
    matched_hash_mode: str | None = None
    result_sha_valid = True

    if has_embedded_rows:
        embedded_rows = receipt["rows"]
        if not isinstance(embedded_rows, list):
            row_count_valid = False
            result_sha_valid = False
            errors.append("Embedded 'rows' field must be a list of row mappings")
        else:
            if row_count_valid and len(embedded_rows) != raw_row_count:
                row_count_valid = False
                errors.append(
                    f"row_count mismatch: receipt claims {raw_row_count}, "
                    f"embedded rows has {len(embedded_rows)}"
                )
            candidates = _candidate_result_hashes(embedded_rows)
            matched_hash_mode = next(
                (mode for mode, digest in candidates.items() if digest == claimed_result_sha),
                None,
            )
            result_sha_valid = matched_hash_mode is not None
            if not result_sha_valid:
                errors.append(
                    f"result_sha256 mismatch against embedded rows: receipt claims "
                    f"{claimed_result_sha!r}, computed {candidates.get('js_key_order')!r}"
                )
    else:
        if len(claimed_result_sha) != 64 or any(
            ch not in "0123456789abcdef" for ch in claimed_result_sha.lower()
        ):
            result_sha_valid = False
            errors.append(f"Invalid result_sha256 hex digest: {claimed_result_sha!r}")
        elif db_url is None:
            warnings.append(
                "Receipt omits inline rows (browser v1 compact format); pass --reexecute / db_url "
                "to verify result_sha256 against live read-only PostgreSQL."
            )

    # Optional ontology provenance receipt SHA-256 verification
    ontology_sha_valid: bool | None = None
    claimed_ont_sha = str(receipt.get("ontology_sha256") or "").strip()
    if provenance_receipt_path is not None:
        if not provenance_receipt_path.exists():
            ontology_sha_valid = False
            msg = f"Provenance receipt file not found: {provenance_receipt_path}"
            if strict_ontology_sha:
                errors.append(msg)
            else:
                warnings.append(msg)
        else:
            prov = json.loads(provenance_receipt_path.read_text(encoding="utf-8"))
            known_hashes: set[str] = set()
            if isinstance(prov, dict):
                for val in (prov.get("artifacts") or {}).values():
                    if isinstance(val, str) and val:
                        known_hashes.add(val)
                for key in ("ontology_sha256", "spec_sha256"):
                    if isinstance(prov.get(key), str) and prov[key]:
                        known_hashes.add(prov[key])
            ontology_sha_valid = bool(claimed_ont_sha) and claimed_ont_sha in known_hashes
            if not ontology_sha_valid:
                msg = (
                    f"ontology_sha256 {claimed_ont_sha!r} does not match current "
                    f"provenance_receipt.json artifacts {sorted(known_hashes)}"
                )
                if strict_ontology_sha:
                    errors.append(msg)
                else:
                    warnings.append(msg)
    elif strict_ontology_sha and (not claimed_ont_sha or claimed_ont_sha == "offline-preview"):
        ontology_sha_valid = False
        errors.append(f"Strict ontology SHA check failed: ontology_sha256={claimed_ont_sha!r}")

    # Optional live read-only PostgreSQL re-execution (--reexecute)
    reexecuted = False
    reexecution_valid: bool | None = None
    reexecuted_row_count: int | None = None
    if db_url is not None and sql_readonly_valid and sql_sha_valid:
        try:
            live_rows = _execute_readonly_query(db_url, sql_code)
            reexecuted = True
            reexecuted_row_count = len(live_rows)
            live_candidates = _candidate_result_hashes(live_rows)
            live_mode = next(
                (mode for mode, digest in live_candidates.items() if digest == claimed_result_sha),
                None,
            )
            count_ok = isinstance(raw_row_count, int) and reexecuted_row_count == raw_row_count
            hash_ok = live_mode is not None
            reexecution_valid = count_ok and hash_ok
            if matched_hash_mode is None and live_mode is not None:
                matched_hash_mode = live_mode
            if not count_ok:
                errors.append(
                    f"Live re-execution row_count mismatch: receipt claims {raw_row_count}, "
                    f"Postgres returned {reexecuted_row_count}"
                )
            if not hash_ok:
                result_sha_valid = False
                errors.append(
                    f"Live re-execution result_sha256 mismatch: receipt claims "
                    f"{claimed_result_sha!r}, live Postgres computed "
                    f"{live_candidates.get('js_number_normalized')!r}"
                )
        except Exception as exc:
            reexecuted = True
            reexecution_valid = False
            errors.append(f"Live read-only Postgres re-execution failed: {exc}")

    # Optional (or required) Ed25519 signature verification
    signature_valid: bool | None = None
    has_signature = "signature" in receipt and receipt.get("signature") is not None
    if has_signature:
        sig_ok, sig_msg = verify_attestation_signature(receipt, public_key_pem=public_key_pem)
        signature_valid = sig_ok
        if not sig_ok:
            errors.append(sig_msg)
    elif require_signature:
        signature_valid = False
        errors.append("Missing required Ed25519 signature on attestation receipt")

    valid = len(errors) == 0
    return {
        "valid": valid,
        "status": "ok" if valid else "failed",
        "schema_version": schema_version,
        "question": receipt.get("question"),
        "ontology_sha256": claimed_ont_sha,
        "sql_sha256": computed_sql_sha,
        "row_count": raw_row_count,
        "matched_result_hash_mode": matched_hash_mode,
        "unapproved_phi_columns": unapproved_phi_columns,
        "reexecuted": reexecuted,
        "reexecuted_row_count": reexecuted_row_count,
        "checks": {
            "schema_version_valid": schema_version_valid,
            "sql_sha256_valid": sql_sha_valid,
            "sql_readonly_valid": sql_readonly_valid,
            "phi_projection_valid": phi_projection_valid,
            "row_count_valid": row_count_valid,
            "result_sha256_valid": result_sha_valid,
            "ontology_sha256_valid": ontology_sha_valid,
            "reexecution_valid": reexecution_valid,
            "signature_valid": signature_valid,
        },
        "errors": errors,
        "warnings": warnings,
    }
