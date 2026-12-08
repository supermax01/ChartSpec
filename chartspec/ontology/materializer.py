"""Materialized certified clinical view compiler, applier, and latency benchmarker."""

from __future__ import annotations

import hashlib
import re
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import psycopg

from chartspec.ontology.pack import (
    load_clinical_pack,
    merge_clinical_packs,
    resolve_pack_path,
    validate_pack_sql_syntax,
)

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_PACK_PATHS: tuple[Path, ...] = (
    ROOT_DIR / "ontology" / "clinical_pack.spec.yaml",
    ROOT_DIR / "ontology" / "packs" / "sepsis3_sofa.spec.yaml",
)

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_PG_MAX_IDENT_LEN = 63


def _validate_identifier(ident: str, *, kind: str = "identifier") -> str:
    cleaned = str(ident or "").strip()
    if not _IDENT_RE.match(cleaned):
        raise ValueError(f"Unsafe or invalid SQL {kind}: {ident!r}")
    return cleaned


def _unique_index_name(attr_name: str) -> str:
    candidate = f"uq_{attr_name}"
    if len(candidate) <= _PG_MAX_IDENT_LEN:
        return candidate
    digest = hashlib.sha256(attr_name.encode("utf-8")).hexdigest()[:8]
    prefix_len = _PG_MAX_IDENT_LEN - len("uq_") - len(digest) - 1
    return f"uq_{attr_name[:prefix_len]}_{digest}"


def _resolve_pack_paths(
    pack_paths: Sequence[str | Path] | str | Path | None,
) -> list[Path]:
    if pack_paths is None:
        raw_refs: list[str | Path] = list(DEFAULT_PACK_PATHS)
    elif isinstance(pack_paths, (str, Path)):
        raw_refs = [pack_paths]
    else:
        raw_refs = list(pack_paths)

    if not raw_refs:
        raise ValueError("At least one clinical ontology pack path is required.")

    resolved: list[Path] = []
    for ref in raw_refs:
        cand = Path(ref)
        if cand.is_file():
            resolved.append(cand.resolve())
        else:
            resolved.append(resolve_pack_path(ref, root_dir=ROOT_DIR))
    return resolved


def _load_certified_attributes(
    pack_paths: Sequence[str | Path] | str | Path | None,
) -> list[dict[str, Any]]:
    paths = _resolve_pack_paths(pack_paths)
    packs = [load_clinical_pack(p) for p in paths]
    merged = packs[0] if len(packs) == 1 else merge_clinical_packs(packs[0], packs[1:])

    syntax_errors = validate_pack_sql_syntax(merged)
    if syntax_errors:
        raise ValueError("Pack SQL syntax validation failed:\n" + "\n".join(syntax_errors))

    certified_attrs: list[dict[str, Any]] = []
    for attr in merged.get("sql_attributes") or []:
        if not isinstance(attr, dict) or not attr.get("certified", True):
            continue
        name = _validate_identifier(str(attr.get("name") or ""), kind="view name")
        grain_key = [
            _validate_identifier(str(col), kind="grain_key column")
            for col in (attr.get("grain_key") or [])
        ]
        expression = str(attr.get("expression") or "").strip().rstrip(";")
        if not expression:
            raise ValueError(f"Certified SQL attribute {name!r} has an empty expression.")
        certified_attrs.append(
            {
                "name": name,
                "grain_key": grain_key,
                "expression": expression,
                "target_table": str(attr.get("target_table") or ""),
            }
        )

    if not certified_attrs:
        raise ValueError("No certified SQL attributes found in the supplied packs.")
    return certified_attrs


def compile_certified_views_sql(
    pack_paths: Sequence[str | Path] | str | Path | None = None,
    schema: str = "chartspec_views",
    materialized: bool = True,
) -> str:
    """Compile all certified SQL attributes into idempotent PostgreSQL view DDL."""
    safe_schema = _validate_identifier(schema, kind="schema")
    attrs = _load_certified_attributes(pack_paths)

    statements: list[str] = [f"CREATE SCHEMA IF NOT EXISTS {safe_schema};"]
    for attr in attrs:
        name = attr["name"]
        expr = attr["expression"]
        grain_key = attr["grain_key"]
        if materialized:
            statements.append(
                f"CREATE MATERIALIZED VIEW IF NOT EXISTS {safe_schema}.{name} AS\n"
                f"{expr}\n"
                "WITH DATA;"
            )
            if grain_key:
                idx_name = _unique_index_name(name)
                grain_cols = ", ".join(grain_key)
                statements.append(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} "
                    f"ON {safe_schema}.{name} ({grain_cols});"
                )
        else:
            statements.append(
                f"CREATE OR REPLACE VIEW {safe_schema}.{name} AS\n"
                f"{expr};"
            )

    statements.append(
        "DO $$\n"
        "BEGIN\n"
        "    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'chartspec_readonly') THEN\n"
        f"        GRANT USAGE ON SCHEMA {safe_schema} TO chartspec_readonly;\n"
        f"        GRANT SELECT ON ALL TABLES IN SCHEMA {safe_schema} TO chartspec_readonly;\n"
        "    END IF;\n"
        "END\n"
        "$$;"
    )
    return "\n\n".join(statements) + "\n"


def apply_certified_views(
    db_url: str,
    pack_paths: Sequence[str | Path] | str | Path | None = None,
    schema: str = "chartspec_views",
    refresh: bool = True,
) -> dict[str, Any]:
    """Materialize certified clinical views, index grain keys, grant readonly, and verify parity."""
    safe_schema = _validate_identifier(schema, kind="schema")
    attrs = _load_certified_attributes(pack_paths)
    views_report: list[dict[str, Any]] = []

    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {safe_schema};")
        cur.execute(
            "SELECT matviewname FROM pg_matviews WHERE schemaname = %s",
            (safe_schema,),
        )
        existing_matviews = {str(row[0]) for row in cur.fetchall()}

        for attr in attrs:
            name = attr["name"]
            expr = attr["expression"]
            grain_key = attr["grain_key"]
            idx_name = _unique_index_name(name) if grain_key else None
            existed = name in existing_matviews

            if not existed:
                cur.execute(
                    f"CREATE MATERIALIZED VIEW {safe_schema}.{name} AS\n"
                    f"{expr}\n"
                    "WITH DATA;"
                )
            elif refresh:
                cur.execute(f"REFRESH MATERIALIZED VIEW {safe_schema}.{name};")

            if grain_key and idx_name is not None:
                grain_cols = ", ".join(grain_key)
                cur.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS {idx_name} "
                    f"ON {safe_schema}.{name} ({grain_cols});"
                )

            cur.execute(f"SELECT COUNT(*) FROM {safe_schema}.{name};")
            view_row_count = int(cur.fetchone()[0])
            cur.execute(f"SELECT COUNT(*) FROM ({expr}) AS _raw_parity_check;")
            raw_row_count = int(cur.fetchone()[0])

            if view_row_count <= 0:
                raise AssertionError(
                    f"Materialized view {safe_schema}.{name} is empty (0 rows)."
                )
            if view_row_count != raw_row_count:
                raise AssertionError(
                    f"Row count parity mismatch for {safe_schema}.{name}: "
                    f"view={view_row_count} vs raw_cte={raw_row_count}."
                )

            if grain_key:
                grain_cols = ", ".join(grain_key)
                cur.execute(
                    f"SELECT COUNT(*) FROM ("
                    f"SELECT 1 FROM {safe_schema}.{name} "
                    f"GROUP BY {grain_cols} HAVING COUNT(*) > 1"
                    f") AS _grain_dups;"
                )
                dup_count = int(cur.fetchone()[0])
                if dup_count != 0:
                    raise AssertionError(
                        f"Grain uniqueness violation on {safe_schema}.{name} "
                        f"for key {grain_key}: {dup_count} duplicate keys."
                    )

            views_report.append(
                {
                    "name": name,
                    "qualified_name": f"{safe_schema}.{name}",
                    "grain_key": grain_key,
                    "index_name": idx_name,
                    "row_count": view_row_count,
                    "raw_row_count": raw_row_count,
                    "refreshed": bool(refresh or not existed),
                }
            )

        cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'chartspec_readonly';")
        readonly_exists = cur.fetchone() is not None
        if readonly_exists:
            cur.execute(f"GRANT USAGE ON SCHEMA {safe_schema} TO chartspec_readonly;")
            cur.execute(
                f"GRANT SELECT ON ALL TABLES IN SCHEMA {safe_schema} TO chartspec_readonly;"
            )

    return {
        "schema": safe_schema,
        "view_count": len(views_report),
        "readonly_granted": readonly_exists,
        "parity_verified": True,
        "views": views_report,
    }


def benchmark_view_speedup(
    db_url: str,
    pack_paths: Sequence[str | Path] | str | Path | None = None,
    schema: str = "chartspec_views",
    iterations: int = 5,
) -> dict[str, Any]:
    """Measure median execution latency of raw SQL CTEs vs. materialized views."""
    safe_schema = _validate_identifier(schema, kind="schema")
    attrs = _load_certified_attributes(pack_paths)
    runs = max(1, int(iterations))
    per_view: list[dict[str, Any]] = []

    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        for attr in attrs:
            name = attr["name"]
            expr = attr["expression"]
            view_sql = f"SELECT * FROM {safe_schema}.{name};"

            # Warmup once per query so shared buffers are comparable across views
            cur.execute(expr)
            raw_rows = cur.fetchall()
            cur.execute(view_sql)
            view_rows = cur.fetchall()

            if len(raw_rows) != len(view_rows):
                raise AssertionError(
                    f"Parity mismatch during benchmark for {safe_schema}.{name}: "
                    f"view={len(view_rows)} vs raw={len(raw_rows)}"
                )

            raw_timings_ms: list[float] = []
            view_timings_ms: list[float] = []
            for _ in range(runs):
                t0 = time.perf_counter()
                cur.execute(expr)
                cur.fetchall()
                raw_timings_ms.append((time.perf_counter() - t0) * 1000.0)

                t1 = time.perf_counter()
                cur.execute(view_sql)
                cur.fetchall()
                view_timings_ms.append((time.perf_counter() - t1) * 1000.0)

            raw_median_ms = round(statistics.median(raw_timings_ms), 3)
            view_median_ms = round(statistics.median(view_timings_ms), 3)
            speedup = round(raw_median_ms / max(view_median_ms, 1e-6), 2)

            per_view.append(
                {
                    "name": name,
                    "row_count": len(view_rows),
                    "raw_median_ms": raw_median_ms,
                    "view_median_ms": view_median_ms,
                    "speedup_factor": speedup,
                }
            )

    total_raw_ms = round(sum(v["raw_median_ms"] for v in per_view), 3)
    total_view_ms = round(sum(v["view_median_ms"] for v in per_view), 3)
    median_raw_ms = round(statistics.median(v["raw_median_ms"] for v in per_view), 3)
    median_view_ms = round(statistics.median(v["view_median_ms"] for v in per_view), 3)
    overall_speedup = round(total_raw_ms / max(total_view_ms, 1e-6), 2)
    median_speedup = round(statistics.median(v["speedup_factor"] for v in per_view), 2)

    return {
        "schema": safe_schema,
        "view_count": len(per_view),
        "iterations": runs,
        "total_raw_ms": total_raw_ms,
        "total_view_ms": total_view_ms,
        "median_raw_ms": median_raw_ms,
        "median_view_ms": median_view_ms,
        "speedup_factor": overall_speedup,
        "median_view_speedup_factor": median_speedup,
        "views": per_view,
    }
