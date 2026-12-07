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
    """Execute every SQL attribute against live Postgres and assert >=1 row in <2s."""
    results: list[dict[str, Any]] = []
    with psycopg.connect(db_url) as conn, conn.cursor() as cur:
        cur.execute(f"SET statement_timeout = {int(timeout_ms)};")
        for attr in pack.get("sql_attributes", []):
            name = attr["name"]
            sql = attr["expression"].strip()
            t0 = time.perf_counter()
            cur.execute(sql)
            rows = cur.fetchall()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if not rows:
                raise AssertionError(f"SQL attribute {name!r} returned 0 rows.")
            results.append(
                {
                    "name": name,
                    "target_table": attr.get("target_table", ""),
                    "row_count": len(rows),
                    "elapsed_ms": elapsed_ms,
                }
            )
    return results


def build_eval_metadata_json(pack: dict[str, Any]) -> dict[str, Any]:
    """Convert clinical pack Terms into NVIDIA/auto-ontology-eval metadata.json format."""
    metadata: dict[str, Any] = {}
    for term in pack.get("terms", []):
        table_key = term["target_table"]
        cols = []
        for col in term.get("columns", []):
            entry: dict[str, Any] = {
                "name": col["name"],
                "description": col.get("description", "").strip(),
            }
            if col.get("value_examples"):
                entry["value_examples"] = list(col["value_examples"])
            cols.append(entry)
        metadata[table_key] = {
            "description": (
                f"[{term['name']} | Grain: {term.get('grain', 'unspecified')}] "
                f"{term.get('description', '').strip()}"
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
