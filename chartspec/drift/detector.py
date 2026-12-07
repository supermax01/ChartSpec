"""SQLGlot-based DDL schema-drift detector for the ChartSpec clinical ontology."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

from chartspec.ontology.pack import load_clinical_pack


def parse_ddl_catalog(ddl_paths: list[Path]) -> dict[str, dict[str, str]]:
    """Parse PostgreSQL DDL files into {'schema.table': {'column': 'TYPE'}}."""
    catalog: dict[str, dict[str, str]] = {}
    for path in ddl_paths:
        sql_text = path.read_text(encoding="utf-8")
        for stmt in sqlglot.parse(sql_text, read="postgres"):
            if not isinstance(stmt, exp.Create) or str(stmt.kind).upper() != "TABLE":
                continue
            schema_node = stmt.this
            if not isinstance(schema_node, exp.Schema) or not isinstance(
                schema_node.this, exp.Table
            ):
                continue
            tbl = schema_node.this
            schema_name = (tbl.db or "public").lower()
            table_name = tbl.name.lower()
            fq_name = f"{schema_name}.{table_name}"
            cols: dict[str, str] = {}
            for col_def in schema_node.expressions:
                if isinstance(col_def, exp.ColumnDef):
                    col_name = col_def.name.lower()
                    col_type = str(col_def.kind or "").upper()
                    cols[col_name] = col_type
            catalog[fq_name] = cols
    return catalog


def _fq_table_name(tbl: exp.Table) -> str:
    if tbl.db:
        return f"{tbl.db.lower()}.{tbl.name.lower()}"
    return tbl.name.lower()


def extract_sql_table_columns(sql: str) -> tuple[set[str], set[tuple[str, str]]]:
    """Return (physical_tables, qualified (table, column) pairs) from a SQL query."""
    ast = sqlglot.parse_one(sql, read="postgres")
    cte_names: set[str] = {
        cte.alias_or_name.lower()
        for cte in ast.find_all(exp.CTE)
        if cte.alias_or_name
    }

    physical_tables: set[str] = set()
    qualified_cols: set[tuple[str, str]] = set()

    def _collect_local_aliases(select_node: exp.Select) -> dict[str, str]:
        aliases: dict[str, str] = {}
        from_clause = select_node.args.get("from_")
        joins = select_node.args.get("joins") or []
        sources: list[exp.Expression] = []
        if from_clause is not None and from_clause.this is not None:
            sources.append(from_clause.this)
        for j in joins:
            if j.this is not None:
                sources.append(j.this)

        for src in sources:
            if isinstance(src, exp.Table):
                bare = src.name.lower()
                if not src.db and bare in cte_names:
                    continue
                fq = _fq_table_name(src)
                physical_tables.add(fq)
                alias = (src.alias or bare).lower()
                aliases[alias] = fq
                aliases[fq] = fq
                aliases[bare] = fq
        return aliases

    def _walk(node: exp.Expression, inherited_aliases: dict[str, str]) -> None:
        if isinstance(node, exp.Select):
            with_clause = node.args.get("with_")
            if with_clause is not None:
                for cte in with_clause.expressions:
                    if cte.this is not None:
                        _walk(cte.this, inherited_aliases)

            scoped_aliases = dict(inherited_aliases)
            local = _collect_local_aliases(node)
            scoped_aliases.update(local)

            for key, val in node.args.items():
                if key == "with_" or val is None:
                    continue
                items = val if isinstance(val, list) else [val]
                for item in items:
                    if isinstance(item, exp.Expression):
                        _walk_non_select(item, scoped_aliases)
            return

        for child in node.iter_expressions():
            _walk(child, inherited_aliases)

    def _walk_non_select(node: exp.Expression, aliases: dict[str, str]) -> None:
        if isinstance(node, exp.Select):
            _walk(node, aliases)
            return
        if isinstance(node, exp.Column) and node.table:
            tbl_ref = node.table.lower()
            if tbl_ref in aliases:
                qualified_cols.add((aliases[tbl_ref], node.name.lower()))
        for child in node.iter_expressions():
            _walk_non_select(child, aliases)

    _walk(ast, {})
    return physical_tables, qualified_cols


def check_drift(ddl_paths: list[Path], spec_path: Path) -> dict[str, Any]:
    """Validate clinical_pack.spec.yaml against parsed DDL catalog."""
    catalog = parse_ddl_catalog(ddl_paths)
    pack = load_clinical_pack(spec_path)
    findings: list[dict[str, Any]] = []
    impacted_sql_attributes: set[str] = set()

    # 1. Check Terms & documented columns
    for term in pack.get("terms", []):
        tname = term["name"]
        fq = term["target_table"].lower()
        if fq not in catalog:
            findings.append(
                {
                    "severity": "error",
                    "code": "MISSING_TABLE",
                    "entity_type": "term",
                    "entity_name": tname,
                    "missing_ref": fq,
                    "detail": f"Term {tname!r} targets missing table {fq!r}.",
                }
            )
            continue
        cols = catalog[fq]
        for col in term.get("columns", []):
            cname = col["name"].lower()
            if cname not in cols:
                findings.append(
                    {
                        "severity": "error",
                        "code": "MISSING_COLUMN",
                        "entity_type": "term_column",
                        "entity_name": f"{tname}.{cname}",
                        "missing_ref": f"{fq}.{cname}",
                        "detail": f"Column {cname!r} missing from table {fq!r}.",
                    }
                )

    # 2. Check Semantic Foreign Keys
    for fk in pack.get("semantic_foreign_keys", []):
        for end_key in ("from", "to"):
            ref = fk[end_key].lower()
            schema, table, col = ref.split(".", 2)
            fq = f"{schema}.{table}"
            if fq not in catalog or col not in catalog[fq]:
                findings.append(
                    {
                        "severity": "error",
                        "code": "BROKEN_SEMANTIC_FK",
                        "entity_type": "semantic_fk",
                        "entity_name": f"{fk['from']} -> {fk['to']}",
                        "missing_ref": ref,
                        "detail": f"Semantic FK endpoint {ref!r} not found in DDL.",
                    }
                )

    # 3. Check Certified SQL Attributes
    for attr in pack.get("sql_attributes", []):
        aname = attr["name"]
        target_fq = attr["target_table"].lower()
        if target_fq not in catalog:
            impacted_sql_attributes.add(aname)
            findings.append(
                {
                    "severity": "error",
                    "code": "MISSING_TABLE",
                    "entity_type": "sql_attribute",
                    "entity_name": aname,
                    "missing_ref": target_fq,
                    "detail": f"SQL attribute {aname!r} targets missing table {target_fq!r}.",
                }
            )
            continue

        try:
            tables, cols = extract_sql_table_columns(attr["expression"])
        except Exception as exc:
            impacted_sql_attributes.add(aname)
            findings.append(
                {
                    "severity": "error",
                    "code": "SQL_PARSE_ERROR",
                    "entity_type": "sql_attribute",
                    "entity_name": aname,
                    "missing_ref": aname,
                    "detail": f"Failed to parse SQL for {aname!r}: {exc}",
                }
            )
            continue

        for tbl in sorted(tables):
            if tbl not in catalog:
                impacted_sql_attributes.add(aname)
                findings.append(
                    {
                        "severity": "error",
                        "code": "MISSING_TABLE",
                        "entity_type": "sql_attribute",
                        "entity_name": aname,
                        "missing_ref": tbl,
                        "detail": f"SQL attribute {aname!r} references missing table {tbl!r}.",
                    }
                )

        for tbl, col in sorted(cols):
            if tbl in catalog and col not in catalog[tbl]:
                impacted_sql_attributes.add(aname)
                findings.append(
                    {
                        "severity": "error",
                        "code": "MISSING_COLUMN",
                        "entity_type": "sql_attribute",
                        "entity_name": aname,
                        "missing_ref": f"{tbl}.{col}",
                        "detail": (
                            f"SQL attribute {aname!r} references missing column {tbl}.{col}."
                        ),
                    }
                )

    status = "ok" if not findings else "drift_detected"
    draft_patch_hint = (
        "No schema drift detected."
        if status == "ok"
        else (
            "Update impacted references in ontology/clinical_pack.spec.yaml, re-run "
            "scripts/apply_clinical_ontology.py + scripts/export_ontology_artifacts.py, "
            "and re-verify gold SQL with `uv run python -m chartspec.eval.verify_gold_sql`."
        )
    )
    return {
        "status": status,
        "checked_tables": len(catalog),
        "checked_terms": len(pack.get("terms", [])),
        "checked_fks": len(pack.get("semantic_foreign_keys", [])),
        "checked_sql_attributes": len(pack.get("sql_attributes", [])),
        "findings": findings,
        "impacted_sql_attributes": sorted(impacted_sql_attributes),
        "draft_patch_hint": draft_patch_hint,
    }


def render_drift_markdown(report: dict[str, Any]) -> str:
    lines = [
        "## ChartSpec Ontology Schema-Drift Guardrail",
        "",
        f"- **Status:** `{report['status']}`",
        f"- **Checked DDL Tables:** {report['checked_tables']}",
        f"- **Checked Terms:** {report['checked_terms']}",
        f"- **Checked Semantic FKs:** {report['checked_fks']}",
        f"- **Checked Certified SQL Attributes:** {report['checked_sql_attributes']}",
        f"- **Findings:** {len(report['findings'])}",
        "",
    ]
    if report["findings"]:
        lines.extend(
            [
                "### Breaking Drift Findings",
                "",
                "| Code | Entity Type | Entity | Missing Reference | Detail |",
                "|---|---|---|---|---|",
            ]
        )
        for f in report["findings"]:
            lines.append(
                f"| `{f['code']}` | `{f['entity_type']}` | `{f['entity_name']}` "
                f"| `{f['missing_ref']}` | {f['detail']} |"
            )
        lines.extend(["", f"**Recommended Action:** {report['draft_patch_hint']}"])
    else:
        lines.append("All certified Terms, Semantic FKs, and SQL Attributes match the DDL cleanly.")
    return "\n".join(lines) + "\n"
