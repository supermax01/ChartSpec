"""Declarative SQL-on-FHIR ViewDefinition runner and Apache Ossie starter emitter."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml


def load_view_definition(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def load_view_definitions(directory: Path) -> list[dict[str, Any]]:
    return [load_view_definition(p) for p in sorted(directory.glob("*.json"))]


def _split_path_tokens(path: str) -> list[str]:
    tokens: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in path:
        if ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == "." and depth == 0:
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens


_BRACKET_RE = re.compile(r"^([^\[]+)\[(.+)\]$")


def _resolve_path(obj: Any, path: str) -> Any:
    if obj is None or not path:
        return None
    cur: Any = obj
    for token in _split_path_tokens(path):
        if cur is None:
            return None
        match = _BRACKET_RE.match(token)
        if match:
            field_name, selector = match.group(1), match.group(2)
            if not isinstance(cur, dict):
                return None
            arr = cur.get(field_name)
            if not isinstance(arr, list):
                return None
            if selector.isdigit():
                idx = int(selector)
                cur = arr[idx] if 0 <= idx < len(arr) else None
            elif "=" in selector:
                k, v = selector.split("=", 1)
                cur = next(
                    (
                        item
                        for item in arr
                        if isinstance(item, dict) and str(item.get(k, "")) == v
                    ),
                    None,
                )
            else:
                return None
        else:
            if isinstance(cur, dict):
                cur = cur.get(token)
            else:
                return None
    return cur


def _coerce_value(val: Any, sql_type: str) -> Any:
    if val is None:
        return None
    upper = sql_type.upper()
    if upper in {"INTEGER", "INT", "BIGINT", "SMALLINT"}:
        if isinstance(val, bool):
            return int(val)
        s = str(val).strip()
        if not s:
            return None
        return int(float(s))
    if upper in {"DOUBLE PRECISION", "FLOAT", "REAL", "NUMERIC"}:
        s = str(val).strip()
        if not s:
            return None
        return float(s)
    s = str(val).strip()
    return s if s != "" else None


def _eval_column(
    col: dict[str, Any],
    *,
    root: dict[str, Any],
    item: dict[str, Any],
    row_idx: int,
    source_tag: str,
) -> Any:
    if "const" in col:
        const_val = col["const"]
        raw = source_tag if const_val == "$source_tag" else const_val
        return _coerce_value(raw, col["sql_type"])

    transform = col.get("transform")
    if transform == "row_index":
        root_id = str(root.get("id") or "")
        return f"{root_id}:{row_idx}"

    paths: list[str] = []
    if col.get("path"):
        paths.append(col["path"])
    fb = col.get("fallback_path")
    if isinstance(fb, str) and fb:
        paths.append(fb)
    elif isinstance(fb, list):
        paths.extend(p for p in fb if p)

    raw = None
    for path in paths:
        if path.startswith("root."):
            raw = _resolve_path(root, path[len("root.") :])
        else:
            raw = _resolve_path(item, path)
        if raw is not None and raw != "":
            break

    if raw is None:
        return None

    if transform == "ref_id":
        raw = str(raw).rstrip("/").split("/")[-1]

    if col.get("regex"):
        m = re.search(col["regex"], str(raw))
        raw = m.group(1) if m and m.groups() else (m.group(0) if m else None)
        if raw is None:
            return None

    return _coerce_value(raw, col["sql_type"])


def extract_rows(
    view_def: dict[str, Any],
    resource: dict[str, Any],
    source_tag: str = "",
) -> list[dict[str, Any]]:
    explode_path = view_def.get("explode_path")
    columns = view_def.get("columns", [])

    items: list[dict[str, Any]]
    if explode_path:
        exploded = _resolve_path(resource, explode_path)
        if isinstance(exploded, list) and exploded:
            items = [x for x in exploded if isinstance(x, dict)]
        elif view_def.get("explode_fallback_root", True):
            items = [resource]
        else:
            items = []
    else:
        items = [resource]

    rows: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        row = {
            col["name"]: _eval_column(
                col,
                root=resource,
                item=item,
                row_idx=idx,
                source_tag=source_tag,
            )
            for col in columns
        }
        rows.append(row)
    return rows


def _sql_literal(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def generate_postgres_ddl(view_defs: list[dict[str, Any]]) -> str:
    parts: list[str] = [
        "-- Auto-generated from data/view_definitions/*.json via chartspec.fhir_bridge",
        "CREATE SCHEMA IF NOT EXISTS fhir_r4;",
        "",
    ]
    for vd in view_defs:
        schema = vd.get("schema", "fhir_r4")
        table = vd["name"]
        fq = f"{schema}.{table}"
        parts.append(f"DROP TABLE IF EXISTS {fq} CASCADE;")
        col_lines = []
        for col in vd["columns"]:
            null_clause = " NOT NULL" if col.get("nullable") is False else ""
            col_lines.append(f"    {col['name']} {col['sql_type']}{null_clause}")
        if vd.get("primary_key"):
            pk_cols = ", ".join(vd["primary_key"])
            col_lines.append(f"    CONSTRAINT {table}_pk PRIMARY KEY ({pk_cols})")
        for uc in vd.get("unique_constraints", []):
            uc_cols = ", ".join(uc["columns"])
            col_lines.append(f"    CONSTRAINT {uc['name']} UNIQUE ({uc_cols})")
        for fk in vd.get("foreign_keys", []):
            fk_cols = ", ".join(fk["columns"])
            col_lines.append(
                f"    CONSTRAINT {fk['name']} FOREIGN KEY ({fk_cols}) REFERENCES {fk['references']}"
            )
        parts.append(f"CREATE TABLE {fq} (\n" + ",\n".join(col_lines) + "\n);")

        if vd.get("description"):
            parts.append(f"COMMENT ON TABLE {fq} IS {_sql_literal(vd['description'])};")
        for col in vd["columns"]:
            if col.get("description"):
                parts.append(
                    f"COMMENT ON COLUMN {fq}.{col['name']} IS {_sql_literal(col['description'])};"
                )
        for idx_def in vd.get("indexes", []):
            idx_cols = ", ".join(idx_def["columns"])
            parts.append(f"CREATE INDEX {idx_def['name']} ON {fq} ({idx_cols});")
        parts.append("")
    return "\n".join(parts)


def generate_starter_ossie_yaml(
    view_defs: list[dict[str, Any]],
    database_name: str = "chartspec_clinical",
) -> str:
    datasets: list[dict[str, Any]] = []
    relationships: list[dict[str, Any]] = []

    for vd in view_defs:
        schema = vd.get("schema", "fhir_r4")
        table = vd["name"]
        fields = []
        for col in vd["columns"]:
            fields.append(
                {
                    "name": col["name"],
                    "expression": {
                        "dialects": [{"dialect": "ANSI_SQL", "expression": col["name"]}]
                    },
                    "description": col.get("description", ""),
                }
            )
        ds: dict[str, Any] = {
            "name": f"{schema}.{table}",
            "source": f"{database_name}.{schema}.{table}",
            "description": vd.get("description", ""),
            "fields": fields,
        }
        if vd.get("primary_key"):
            ds["primary_key"] = vd["primary_key"]
        datasets.append(ds)

        for fk in vd.get("foreign_keys", []):
            ref = fk["references"]
            ref_table, ref_cols_raw = ref.split("(", 1)
            ref_cols = [c.strip() for c in ref_cols_raw.rstrip(")").split(",")]
            relationships.append(
                {
                    "name": fk["name"],
                    "from": f"{schema}.{table}",
                    "to": ref_table.strip(),
                    "from_columns": fk["columns"],
                    "to_columns": ref_cols,
                }
            )

    doc = {
        "version": "0.2.0",
        "name": f"{database_name}_fhir_r4_starter",
        "description": (
            "Starter Apache Ossie semantic definitions auto-generated from "
            "SQL-on-FHIR ViewDefinitions."
        ),
        "datasets": datasets,
        "relationships": relationships,
    }
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
