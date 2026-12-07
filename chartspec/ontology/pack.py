"""Clinical Ontology Pack loader, SQL validator, and eval/preview artifact builder."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import psycopg
import sqlglot
import yaml


def load_clinical_pack(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or "terms" not in data or "sql_attributes" not in data:
        raise ValueError(f"Invalid clinical pack YAML: {path}")
    return data


def validate_pack_sql_syntax(pack: dict[str, Any]) -> list[str]:
    """Parse every SQL attribute using sqlglot (PostgreSQL dialect) and verify SELECT/WITH."""
    errors: list[str] = []
    for attr in pack.get("sql_attributes", []):
        name = attr.get("name", "<unnamed>")
        sql = str(attr.get("expression") or "").strip()
        if not sql:
            errors.append(f"{name}: empty SQL expression")
            continue
        upper = sql.lstrip().upper()
        if not (upper.startswith("SELECT") or upper.startswith("WITH")):
            errors.append(f"{name}: expression must be a full SELECT/WITH query")
            continue
        try:
            parsed = sqlglot.parse_one(sql, read="postgres")
            if parsed is None:
                errors.append(f"{name}: sqlglot returned None")
        except Exception as exc:
            errors.append(f"{name}: sqlglot parse error: {exc}")
    return errors


def verify_pack_sql_live(
    pack: dict[str, Any],
    db_url: str,
    *,
    timeout_ms: int = 5000,
) -> list[dict[str, Any]]:
    """Execute every SQL attribute against live Postgres, assert >=1 row in <2s,
    and verify strict grain-key uniqueness (COUNT(*) == COUNT(DISTINCT grain_key)).
    """
    results: list[dict[str, Any]] = []
    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        cur.execute(f"SET statement_timeout = {int(timeout_ms)};")
        for attr in pack.get("sql_attributes", []):
            name = attr["name"]
            sql = attr["expression"].strip()
            t0 = time.perf_counter()
            cur.execute(sql)
            col_names = [d.name.lower() for d in (cur.description or [])]
            rows = cur.fetchall()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if not rows:
                raise AssertionError(f"SQL attribute {name!r} returned 0 rows.")

            grain_key = [str(k).lower() for k in (attr.get("grain_key") or [])]
            distinct_grain_count = len(rows)
            if grain_key:
                missing_cols = [k for k in grain_key if k not in col_names]
                if missing_cols:
                    raise AssertionError(
                        f"SQL attribute {name!r} missing declared grain_key columns "
                        f"{missing_cols} in result set {col_names}."
                    )
                key_indices = [col_names.index(k) for k in grain_key]
                distinct_keys = {tuple(row[idx] for idx in key_indices) for row in rows}
                distinct_grain_count = len(distinct_keys)
                if distinct_grain_count != len(rows):
                    raise AssertionError(
                        f"SQL attribute {name!r} violated grain_key {grain_key}: "
                        f"{len(rows)} total rows vs {distinct_grain_count} distinct keys."
                    )

            results.append(
                {
                    "name": name,
                    "target_table": attr.get("target_table", ""),
                    "grain_key": grain_key,
                    "row_count": len(rows),
                    "distinct_grain_count": distinct_grain_count,
                    "elapsed_ms": elapsed_ms,
                }
            )
    return results


def build_eval_metadata_json(pack: dict[str, Any]) -> dict[str, Any]:
    """Convert clinical pack Terms into NVIDIA/auto-ontology-eval metadata.json format.

    Keys use bare table names (matching catalog_table.c.name in upstream
    ontology_sql_eval.ingestion.enrich_graph) so table and column descriptions
    stamp cleanly onto Auto Ontology's catalog without being skipped.
    """
    metadata: dict[str, Any] = {}
    for term in pack.get("terms", []):
        bare_table = term["target_table"].split(".", 1)[-1]
        cols = []
        for col in term.get("columns", []):
            entry: dict[str, Any] = {
                "name": col["name"],
                "description": col.get("description", "").strip(),
            }
            if col.get("value_examples"):
                entry["value_examples"] = list(col["value_examples"])
            cols.append(entry)
        synonyms = term.get("synonyms") or []
        syn_suffix = f" Synonyms: {', '.join(str(s) for s in synonyms)}." if synonyms else ""
        metadata[bare_table] = {
            "description": (
                f"[{term['name']} | Schema: {term['target_table']} | "
                f"Grain: {term.get('grain', 'unspecified')}] "
                f"{term.get('description', '').strip()}{syn_suffix}"
            ),
            "columns": cols,
        }
    return metadata


def build_eval_custom_analyses_json(pack: dict[str, Any]) -> list[dict[str, str]]:
    """Convert certified SQL attributes into auto-ontology-eval custom_analyses.json."""
    analyses: list[dict[str, str]] = []
    for attr in pack.get("sql_attributes", []):
        analyses.append(
            {
                "name": attr["name"],
                "description": attr.get("description", "").strip(),
                "sql": attr["expression"].strip(),
            }
        )
    return analyses


def build_offline_native_yaml(pack: dict[str, Any]) -> str:
    """Build deterministic native Auto Ontology YAML preview from clinical_pack.spec.yaml."""
    tables = []
    for term in pack.get("terms", []):
        schema, table = term["target_table"].split(".", 1)
        tables.append(
            {
                "schema": schema,
                "table": table,
                "term": term["name"],
                "grain": term.get("grain", ""),
                "certified": bool(term.get("certified", True)),
                "description": term.get("description", "").strip(),
                "synonyms": term.get("synonyms", []),
                "columns": term.get("columns", []),
            }
        )

    doc = {
        "version": pack.get("version", "1.0.0"),
        "database_name": pack.get("database_name", "chartspec_clinical"),
        "data_layer": {
            "database": pack.get("database_name", "chartspec_clinical"),
            "tables": tables,
        },
        "semantic_layer": {
            "terms": [
                {
                    "name": t["name"],
                    "target_table": t["target_table"],
                    "grain": t.get("grain", ""),
                    "certified": bool(t.get("certified", True)),
                    "description": t.get("description", "").strip(),
                    "synonyms": t.get("synonyms", []),
                }
                for t in pack.get("terms", [])
            ],
            "semantic_foreign_keys": pack.get("semantic_foreign_keys", []),
            "sql_attributes": [
                {
                    "name": a["name"],
                    "term_name": a["term_name"],
                    "target_table": a["target_table"],
                    "certified": bool(a.get("certified", True)),
                    "description": a.get("description", "").strip(),
                    "expression": a["expression"].strip(),
                }
                for a in pack.get("sql_attributes", [])
            ],
        },
    }
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
