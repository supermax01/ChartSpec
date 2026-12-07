"""SQLGlot-based DDL schema-drift detector for the ChartSpec clinical ontology."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify as sqlglot_qualify

from chartspec.ontology.pack import load_clinical_pack

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_EVALUATION_PATH = (
    ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical" / "evaluation.json"
)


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


def _build_sqlglot_schema(
    catalog: dict[str, dict[str, str]],
) -> dict[str, dict[str, dict[str, str]]]:
    nested: dict[str, dict[str, dict[str, str]]] = {}
    for fq_table, cols in catalog.items():
        if "." in fq_table:
            schema_name, table_name = fq_table.split(".", 1)
        else:
            schema_name, table_name = "public", fq_table
        nested.setdefault(schema_name, {})[table_name] = dict(cols)
    return nested


def extract_sql_table_columns(
    sql: str,
    catalog: dict[str, dict[str, str]] | None = None,
) -> tuple[set[str], set[tuple[str, str]]]:
    """Return (physical_tables, (table, column) pairs) from a SQL query.

    Uses sqlglot AST qualification (when catalog is provided) combined with
    single-source scope resolution so unqualified columns in single-table
    queries and CTEs are tracked even after a column is dropped from DDL.
    """
    raw_ast = sqlglot.parse_one(sql, read="postgres")

    asts_to_inspect = [raw_ast]
    if catalog:
        try:
            qualified_ast = sqlglot_qualify(
                raw_ast.copy(),
                schema=_build_sqlglot_schema(catalog),
                dialect="postgres",
                validate_qualify_columns=False,
                quote_identifiers=False,
            )
            asts_to_inspect.append(qualified_ast)
        except Exception:
            pass

    physical_tables: set[str] = set()
    qualified_cols: set[tuple[str, str]] = set()

    for ast in asts_to_inspect:
        cte_names: set[str] = {
            cte.alias_or_name.lower()
            for cte in ast.find_all(exp.CTE)
            if cte.alias_or_name
        }

        def _collect_local_scope(
            select_node: exp.Select,
        ) -> tuple[dict[str, str], list[str], bool, set[str]]:
            aliases: dict[str, str] = {}
            local_phys: list[str] = []
            has_non_physical_source = False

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
                        has_non_physical_source = True
                        continue
                    fq = _fq_table_name(src)
                    physical_tables.add(fq)
                    if fq not in local_phys:
                        local_phys.append(fq)
                    alias = (src.alias or bare).lower()
                    aliases[alias] = fq
                    aliases[fq] = fq
                    aliases[bare] = fq
                else:
                    has_non_physical_source = True

            output_aliases: set[str] = set()
            for proj in select_node.expressions:
                if isinstance(proj, exp.Alias) and proj.alias:
                    output_aliases.add(proj.alias.lower())

            return aliases, local_phys, has_non_physical_source, output_aliases

        def _walk(
            node: exp.Expression,
            inherited_aliases: dict[str, str],
            cte_set: set[str] = cte_names,
        ) -> None:
            if isinstance(node, exp.Select):
                with_clause = node.args.get("with_")
                if with_clause is not None:
                    for cte in with_clause.expressions:
                        if cte.this is not None:
                            _walk(cte.this, inherited_aliases, cte_set)

                scoped_aliases = dict(inherited_aliases)
                local_aliases, local_phys, has_non_phys, out_aliases = _collect_local_scope(
                    node
                )
                scoped_aliases.update(local_aliases)
                sole_phys_table = (
                    local_phys[0]
                    if len(local_phys) == 1 and not has_non_phys
                    else None
                )

                for key, val in node.args.items():
                    if key == "with_" or val is None:
                        continue
                    allow_out_alias = key in {"group", "order"}
                    items = val if isinstance(val, list) else [val]
                    for item in items:
                        if isinstance(item, exp.Expression):
                            _walk_non_select(
                                item,
                                scoped_aliases,
                                sole_phys_table,
                                out_aliases if allow_out_alias else set(),
                                cte_set,
                            )
                return

            for child in node.iter_expressions():
                _walk(child, inherited_aliases, cte_set)

        def _walk_non_select(
            node: exp.Expression,
            aliases: dict[str, str],
            sole_phys_table: str | None,
            out_aliases: set[str],
            cte_set: set[str],
        ) -> None:
            if isinstance(node, exp.Select):
                _walk(node, aliases, cte_set)
                return
            if isinstance(node, exp.Column):
                col_name = node.name.lower()
                if node.table:
                    tbl_ref = node.table.lower()
                    if tbl_ref in aliases:
                        qualified_cols.add((aliases[tbl_ref], col_name))
                elif sole_phys_table and col_name and col_name not in out_aliases:
                    qualified_cols.add((sole_phys_table, col_name))
            for child in node.iter_expressions():
                _walk_non_select(child, aliases, sole_phys_table, out_aliases, cte_set)

        _walk(ast, {})

    return physical_tables, qualified_cols


def check_drift(
    ddl_paths: list[Path],
    spec_path: Path,
    evaluation_path: Path | None = DEFAULT_EVALUATION_PATH,
) -> dict[str, Any]:
    """Validate clinical_pack.spec.yaml (and benchmark SQLs) against parsed DDL catalog."""
    catalog = parse_ddl_catalog(ddl_paths)
    pack = load_clinical_pack(spec_path)
    findings: list[dict[str, Any]] = []
    impacted_sql_attributes: set[str] = set()
    impacted_benchmark_questions: set[int] = set()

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
            tables, cols = extract_sql_table_columns(attr["expression"], catalog=catalog)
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

    # 4. Check 75 Benchmark Gold SQL Queries (when evaluation.json is present)
    checked_benchmark_queries = 0
    if evaluation_path is not None and evaluation_path.exists():
        eval_items = json.loads(evaluation_path.read_text(encoding="utf-8"))
        for item in eval_items:
            qid = int(item["question_id"])
            qlabel = f"Q{qid}"
            checked_benchmark_queries += 1
            try:
                tables, cols = extract_sql_table_columns(item["SQL"], catalog=catalog)
            except Exception as exc:
                impacted_benchmark_questions.add(qid)
                findings.append(
                    {
                        "severity": "error",
                        "code": "SQL_PARSE_ERROR",
                        "entity_type": "benchmark_sql",
                        "entity_name": qlabel,
                        "missing_ref": qlabel,
                        "detail": f"Failed to parse benchmark SQL for {qlabel}: {exc}",
                    }
                )
                continue

            for tbl in sorted(tables):
                if tbl not in catalog:
                    impacted_benchmark_questions.add(qid)
                    findings.append(
                        {
                            "severity": "error",
                            "code": "MISSING_TABLE",
                            "entity_type": "benchmark_sql",
                            "entity_name": qlabel,
                            "missing_ref": tbl,
                            "detail": f"Benchmark query {qlabel} references missing table {tbl!r}.",
                        }
                    )

            for tbl, col in sorted(cols):
                if tbl in catalog and col not in catalog[tbl]:
                    impacted_benchmark_questions.add(qid)
                    findings.append(
                        {
                            "severity": "error",
                            "code": "MISSING_COLUMN",
                            "entity_type": "benchmark_sql",
                            "entity_name": qlabel,
                            "missing_ref": f"{tbl}.{col}",
                            "detail": (
                                f"Benchmark query {qlabel} references missing column {tbl}.{col}."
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
        "checked_benchmark_queries": checked_benchmark_queries,
        "findings": findings,
        "impacted_sql_attributes": sorted(impacted_sql_attributes),
        "impacted_benchmark_questions": sorted(impacted_benchmark_questions),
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
        f"- **Checked Benchmark Gold Queries:** {report.get('checked_benchmark_queries', 0)}",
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
