"""Declarative Clinical AST & Live PostgreSQL Data Contracts evaluator for ChartSpec."""

from __future__ import annotations

import copy
import math
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import sqlglot
import yaml
from sqlglot import exp

from chartspec.drift.detector import extract_sql_table_columns, parse_ddl_catalog
from chartspec.ontology.pack import load_clinical_pack

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DEFAULT_DDL_DIR = ROOT_DIR / "data" / "ddl"


def load_clinical_contracts(path: Path) -> dict[str, Any]:
    """Load and validate clinical_contracts.yaml."""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict) or "ast_contracts" not in data:
        raise ValueError(f"Invalid clinical contracts YAML: {path}")
    return data


def _resolve_addon_pack_path(pack_ref: str | Path, base_spec_path: Path) -> Path:
    candidate = Path(pack_ref)
    if candidate.exists():
        return candidate
    packs_dir = base_spec_path.parent / "packs"
    for p in (
        packs_dir / f"{pack_ref}.spec.yaml",
        packs_dir / f"{pack_ref}.yaml",
        packs_dir / str(pack_ref),
        ROOT_DIR / "ontology" / "packs" / f"{pack_ref}.spec.yaml",
    ):
        if p.exists():
            return p
    raise FileNotFoundError(f"Clinical addon pack not found: {pack_ref!r}")


def _merge_pack_dicts(
    base_pack: dict[str, Any],
    extra_packs: list[dict[str, Any]],
) -> dict[str, Any]:
    merged = copy.deepcopy(base_pack)
    terms_by_name = {t["name"]: i for i, t in enumerate(merged.get("terms", []))}
    attrs_by_name = {a["name"]: i for i, a in enumerate(merged.get("sql_attributes", []))}
    existing_fks = {
        (fk.get("from", "").lower(), fk.get("to", "").lower())
        for fk in merged.get("semantic_foreign_keys", [])
    }

    for extra in extra_packs:
        for term in extra.get("terms", []) or []:
            tname = term["name"]
            if tname in terms_by_name:
                merged["terms"][terms_by_name[tname]] = copy.deepcopy(term)
            else:
                terms_by_name[tname] = len(merged.setdefault("terms", []))
                merged["terms"].append(copy.deepcopy(term))
        for fk in extra.get("semantic_foreign_keys", []) or []:
            key = (fk.get("from", "").lower(), fk.get("to", "").lower())
            if key not in existing_fks:
                existing_fks.add(key)
                merged.setdefault("semantic_foreign_keys", []).append(copy.deepcopy(fk))
        for attr in extra.get("sql_attributes", []) or []:
            aname = attr["name"]
            if aname in attrs_by_name:
                merged["sql_attributes"][attrs_by_name[aname]] = copy.deepcopy(attr)
            else:
                attrs_by_name[aname] = len(merged.setdefault("sql_attributes", []))
                merged["sql_attributes"].append(copy.deepcopy(attr))
    return merged


def load_pack_with_optional_addons(
    spec_path: Path,
    extra_packs: list[str | Path] | None = None,
) -> dict[str, Any]:
    """Load base clinical pack plus `--pack` addons (or default `sepsis3_sofa` if present)."""
    import chartspec.ontology.pack as pack_mod

    if extra_packs:
        if hasattr(pack_mod, "load_clinical_pack_with_addons"):
            return pack_mod.load_clinical_pack_with_addons(spec_path, list(extra_packs))
        base = load_clinical_pack(spec_path)
        addons: list[dict[str, Any]] = []
        for ref in extra_packs:
            p = _resolve_addon_pack_path(ref, spec_path)
            with p.open("r", encoding="utf-8") as f:
                raw = yaml.safe_load(f)
            if isinstance(raw, dict):
                addons.append(raw)
        return _merge_pack_dicts(base, addons)

    base = load_clinical_pack(spec_path)
    default_sepsis_pack = spec_path.parent / "packs" / "sepsis3_sofa.spec.yaml"
    if default_sepsis_pack.exists():
        try:
            with default_sepsis_pack.open("r", encoding="utf-8") as f:
                raw_addon = yaml.safe_load(f)
            if isinstance(raw_addon, dict) and raw_addon.get("sql_attributes"):
                return _merge_pack_dicts(base, [raw_addon])
        except Exception:
            pass
    return base


def _default_ddl_catalog() -> dict[str, dict[str, str]]:
    ddl_paths = [
        DEFAULT_DDL_DIR / "mimiciv_hosp.sql",
        DEFAULT_DDL_DIR / "mimiciv_icu.sql",
        DEFAULT_DDL_DIR / "fhir_r4.sql",
    ]
    existing = [p for p in ddl_paths if p.exists()]
    return parse_ddl_catalog(existing) if existing else {}


def _find_outer_select(ast: exp.Expression) -> exp.Select | None:
    node: exp.Expression | None = ast
    while node is not None:
        if isinstance(node, exp.Select):
            return node
        if isinstance(node, exp.Subquery):
            node = node.this
        elif isinstance(node, exp.Union):
            node = node.left
        else:
            return None
    return None


def _collect_direct_select_tables(
    select_node: exp.Select,
    cte_names: set[str],
) -> tuple[set[str], dict[str, str]]:
    direct_tables: set[str] = set()
    alias_to_fq: dict[str, str] = {}

    sources: list[exp.Expression] = []
    from_clause = select_node.args.get("from_")
    if from_clause is not None and from_clause.this is not None:
        sources.append(from_clause.this)
    for j in select_node.args.get("joins") or []:
        if j.this is not None:
            sources.append(j.this)

    for src in sources:
        if not isinstance(src, exp.Table):
            continue
        bare = src.name.lower()
        if not src.db and bare in cte_names:
            continue
        fq = f"{src.db.lower()}.{bare}" if src.db else bare
        direct_tables.add(fq)
        alias = (src.alias or bare).lower()
        alias_to_fq[alias] = fq
        alias_to_fq[bare] = fq
        alias_to_fq[fq] = fq
    return direct_tables, alias_to_fq


def _iter_eq_without_subqueries(node: exp.Expression) -> list[exp.EQ]:
    found: list[exp.EQ] = []

    def _walk(cur: exp.Expression) -> None:
        if isinstance(cur, exp.Select):
            return
        if isinstance(cur, exp.EQ):
            found.append(cur)
        for child in cur.iter_expressions():
            _walk(child)

    _walk(node)
    return found


def _extract_join_columns_for_table(
    ast: exp.Expression,
    target_fq_table: str,
    cte_names: set[str],
) -> set[str]:
    join_cols: set[str] = set()
    for select_node in ast.find_all(exp.Select):
        direct_tables, alias_to_fq = _collect_direct_select_tables(select_node, cte_names)
        if target_fq_table not in direct_tables:
            continue
        target_aliases = {al for al, fq in alias_to_fq.items() if fq == target_fq_table}

        joins = select_node.args.get("joins") or []
        predicates: list[exp.Expression] = []
        for j in joins:
            if j.args.get("on") is not None:
                predicates.append(j.args["on"])
            using_list = j.args.get("using") or []
            if using_list and isinstance(j.this, exp.Table):
                j_alias = (j.this.alias or j.this.name).lower()
                if j_alias in target_aliases or len(direct_tables) >= 2:
                    for u in using_list:
                        uname = getattr(u, "name", "") or str(u)
                        if uname:
                            join_cols.add(uname.lower())

        where_clause = select_node.args.get("where")
        if where_clause is not None:
            predicates.append(where_clause)

        for pred in predicates:
            for eq in _iter_eq_without_subqueries(pred):
                if not (isinstance(eq.this, exp.Column) and isinstance(eq.expression, exp.Column)):
                    continue
                c1, c2 = eq.this, eq.expression
                t1 = (c1.table or "").lower()
                t2 = (c2.table or "").lower()
                if t1 in target_aliases:
                    join_cols.add(c1.name.lower())
                if t2 in target_aliases:
                    join_cols.add(c2.name.lower())
                if not t1 and t2 and t2 not in target_aliases and len(direct_tables) >= 2:
                    join_cols.add(c1.name.lower())
                if not t2 and t1 and t1 not in target_aliases and len(direct_tables) >= 2:
                    join_cols.add(c2.name.lower())
    return join_cols


def _is_nan_or_inf(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    if isinstance(val, Decimal):
        return val.is_nan() or val.is_infinite()
    if isinstance(val, (int, float)):
        return math.isnan(float(val)) or math.isinf(float(val))
    return False


def check_clinical_contracts(
    contracts_path: Path,
    pack: dict[str, Any],
    *,
    db_url: str | None = None,
) -> dict[str, Any]:
    """Validate declarative static AST invariants and optional live PostgreSQL data contracts."""
    contracts = load_clinical_contracts(contracts_path)
    global_inv = contracts.get("global_invariants") or {}
    catalog = _default_ddl_catalog()

    findings: list[dict[str, Any]] = []
    attrs = pack.get("sql_attributes") or []
    attr_by_name: dict[str, dict[str, Any]] = {str(a["name"]): a for a in attrs if a.get("name")}
    parsed_asts: dict[str, exp.Expression] = {}

    # 1. Global static invariants across every SQL attribute in pack
    for attr in attrs:
        aname = str(attr.get("name") or "<unnamed>")
        grain_key = [
            str(k).strip().lower() for k in (attr.get("grain_key") or []) if str(k).strip()
        ]
        if global_inv.get("require_non_empty_grain_key", True) and not grain_key:
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "MISSING_GRAIN_KEY",
                    "attribute": aname,
                    "detail": f"SQL attribute {aname!r} must declare a non-empty grain_key.",
                }
            )
        is_certified = bool(attr.get("certified", False))
        if global_inv.get("require_certified_flag", True) and not is_certified:
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "UNCERTIFIED_SQL_ATTRIBUTE",
                    "attribute": aname,
                    "detail": f"SQL attribute {aname!r} is missing certified: true.",
                }
            )

        raw_sql = str(attr.get("expression") or "").strip()
        try:
            ast = sqlglot.parse_one(raw_sql, read="postgres")
        except Exception as exc:
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "SQL_PARSE_ERROR",
                    "attribute": aname,
                    "detail": f"Failed to parse SQL for {aname!r}: {exc}",
                }
            )
            continue

        parsed_asts[aname] = ast
        outer_sel = _find_outer_select(ast)
        if global_inv.get("require_readonly_select_ast", True) and outer_sel is None:
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "NON_READONLY_SQL",
                    "attribute": aname,
                    "detail": f"SQL attribute {aname!r} must be a read-only SELECT/WITH query.",
                }
            )
            continue

        if outer_sel is not None:
            has_star = any(isinstance(proj, exp.Star) for proj in outer_sel.expressions)
            if global_inv.get("forbid_outer_select_star", True) and has_star:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "FORBIDDEN_OUTER_STAR",
                        "attribute": aname,
                        "detail": f"SQL attribute {aname!r} uses SELECT * in outer projection.",
                    }
                )
            elif global_inv.get("require_grain_key_in_outer_projection", True) and grain_key:
                projected = {
                    proj.alias_or_name.lower()
                    for proj in outer_sel.expressions
                    if proj.alias_or_name
                }
                missing_proj = [k for k in grain_key if k not in projected]
                if missing_proj:
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "static_ast",
                            "code": "MISSING_GRAIN_PROJECTION",
                            "attribute": aname,
                            "detail": (
                                f"SQL attribute {aname!r} outer SELECT does not project "
                                f"declared grain_key columns {missing_proj}."
                            ),
                        }
                    )

    # 2. Per-attribute declarative AST contracts
    checked_ast_contracts = 0
    skipped_optional_contracts = 0

    for rule in contracts.get("ast_contracts", []):
        aname = str(rule["attribute"])
        is_optional = bool(rule.get("optional", False))
        if aname not in attr_by_name:
            if is_optional:
                skipped_optional_contracts += 1
                continue
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "MISSING_CONTRACT_ATTRIBUTE",
                    "attribute": aname,
                    "detail": f"Required contracted SQL attribute {aname!r} is missing from pack.",
                }
            )
            continue

        checked_ast_contracts += 1
        attr = attr_by_name[aname]
        expected_grain = [str(k).lower() for k in (rule.get("grain_key") or [])]
        actual_grain = [str(k).lower() for k in (attr.get("grain_key") or [])]
        if expected_grain and actual_grain != expected_grain:
            findings.append(
                {
                    "severity": "error",
                    "phase": "static_ast",
                    "code": "GRAIN_KEY_MISMATCH",
                    "attribute": aname,
                    "detail": (
                        f"{aname!r} grain_key {actual_grain} does not match "
                        f"contracted grain_key {expected_grain}."
                    ),
                }
            )

        ast = parsed_asts.get(aname)
        if ast is None:
            continue

        tables, cols = extract_sql_table_columns(attr["expression"], catalog=catalog or None)
        bare_cols = {c.name.lower() for c in ast.find_all(exp.Column) if c.name}
        func_names = (
            {fn.sql_name().lower() for fn in ast.find_all(exp.Func)}
            | {fn.key.lower() for fn in ast.find_all(exp.Func)}
            | {(fn.name or "").lower() for fn in ast.find_all(exp.Anonymous)}
        )
        if "logical_or" in func_names:
            func_names.add("bool_or")

        string_lits = {
            str(lit.this).lower()
            for lit in ast.find_all(exp.Literal)
            if lit.is_string and lit.this is not None
        }
        numeric_lits: list[float] = []
        for lit in ast.find_all(exp.Literal):
            if lit.is_number and lit.this is not None:
                try:
                    numeric_lits.append(float(lit.this))
                except ValueError:
                    pass

        distinct_on_cols = {
            c.name.lower()
            for d in ast.find_all(exp.Distinct)
            for c in d.find_all(exp.Column)
            if c.name
        }
        cte_names = {
            cte.alias_or_name.lower()
            for cte in ast.find_all(exp.CTE)
            if cte.alias_or_name
        }

        for req_tbl in rule.get("must_reference_tables") or []:
            if req_tbl.lower() not in tables:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_REQUIRED_TABLE",
                        "attribute": aname,
                        "detail": f"{aname!r} must reference table {req_tbl!r}.",
                    }
                )

        for req_col in rule.get("must_reference_columns") or []:
            rc = req_col.lower()
            if "." in rc:
                tbl_part, col_part = rc.rsplit(".", 1)
                matched = (tbl_part, col_part) in cols or (
                    tbl_part in tables and col_part in bare_cols
                )
            else:
                matched = rc in bare_cols
            if not matched:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_REQUIRED_COLUMN",
                        "attribute": aname,
                        "detail": f"{aname!r} must reference column {req_col!r}.",
                    }
                )

        for req_fn in rule.get("must_call_functions") or []:
            if req_fn.lower() not in func_names:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_REQUIRED_FUNCTION",
                        "attribute": aname,
                        "detail": f"{aname!r} must call SQL function {req_fn.upper()}().",
                    }
                )

        for req_str in rule.get("must_contain_string_literals") or []:
            if str(req_str).lower() not in string_lits:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_REQUIRED_LITERAL",
                        "attribute": aname,
                        "detail": f"{aname!r} must include string literal {req_str!r}.",
                    }
                )

        for req_num in rule.get("must_contain_numeric_literals") or []:
            target_val = float(req_num)
            if not any(
                math.isclose(target_val, v, rel_tol=0.0, abs_tol=1e-9) for v in numeric_lits
            ):
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_REQUIRED_NUMERIC_LITERAL",
                        "attribute": aname,
                        "detail": f"{aname!r} must include numeric constant {req_num!r}.",
                    }
                )

        for req_dist_col in rule.get("must_use_distinct_on") or []:
            if req_dist_col.lower() not in distinct_on_cols:
                findings.append(
                    {
                        "severity": "error",
                        "phase": "static_ast",
                        "code": "MISSING_DISTINCT_ON_GUARD",
                        "attribute": aname,
                        "detail": (
                            f"{aname!r} must deduplicate via DISTINCT ON ({req_dist_col})."
                        ),
                    }
                )

        for cojoin_group in rule.get("forbid_cojoined_tables_in_same_select") or []:
            wanted = [str(t).lower() for t in cojoin_group]
            for sel_node in ast.find_all(exp.Select):
                direct_tbls, _ = _collect_direct_select_tables(sel_node, cte_names)
                if all(t in direct_tbls for t in wanted):
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "static_ast",
                            "code": "CARTESIAN_COJOIN_FORBIDDEN",
                            "attribute": aname,
                            "detail": (
                                f"{aname!r} co-joins {wanted} in a single SELECT without "
                                "pre-aggregating in separate CTEs."
                            ),
                        }
                    )
                    break

        for jrule in rule.get("table_join_rules") or []:
            jt = str(jrule["table"]).lower()
            jcols = _extract_join_columns_for_table(ast, jt, cte_names)
            for req_jcol in jrule.get("required_columns") or []:
                if req_jcol.lower() not in jcols:
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "static_ast",
                            "code": "MISSING_REQUIRED_JOIN_COLUMN",
                            "attribute": aname,
                            "detail": (
                                f"{aname!r} must join {jt} on {req_jcol!r} "
                                f"(observed join columns: {sorted(jcols)})."
                            ),
                        }
                    )
            for forb_jcol in jrule.get("forbidden_columns") or []:
                if forb_jcol.lower() in jcols:
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "static_ast",
                            "code": "FORBIDDEN_JOIN_COLUMN",
                            "attribute": aname,
                            "detail": (
                                f"{aname!r} joins {jt} on forbidden column {forb_jcol!r} "
                                f"(observed join columns: {sorted(jcols)})."
                            ),
                        }
                    )

    # 3. Live PostgreSQL Data Contracts (when db_url is supplied)
    checked_live_attributes = 0
    checked_live_invariants = 0
    live_attr_rules: dict[str, dict[str, Any]] = contracts.get("live_attribute_contracts") or {}

    if db_url is not None:
        for contracted_name, lspec in live_attr_rules.items():
            if not isinstance(lspec, dict):
                continue
            if contracted_name not in attr_by_name and not bool(lspec.get("optional", False)):
                findings.append(
                    {
                        "severity": "error",
                        "phase": "live_postgres",
                        "code": "MISSING_CONTRACT_ATTRIBUTE",
                        "attribute": contracted_name,
                        "detail": (
                            f"Live-contracted SQL attribute {contracted_name!r} missing from pack."
                        ),
                    }
                )

        with psycopg.connect(db_url) as conn, conn.cursor() as cur:
            cur.execute("SET default_transaction_read_only = on;")
            cur.execute("SET statement_timeout = 5000;")

            for attr in attrs:
                aname = str(attr["name"])
                checked_live_attributes += 1
                cur.execute(attr["expression"].strip())
                col_names = [d.name.lower() for d in (cur.description or [])]
                rows = cur.fetchall()
                row_count = len(rows)

                if row_count == 0:
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "live_postgres",
                            "code": "EMPTY_RESULT_SET",
                            "attribute": aname,
                            "detail": f"{aname!r} returned 0 rows on live database.",
                        }
                    )
                    continue

                # Grain uniqueness & non-null check
                grain_key = [str(k).lower() for k in (attr.get("grain_key") or [])]
                if grain_key:
                    missing_gcols = [k for k in grain_key if k not in col_names]
                    if missing_gcols:
                        findings.append(
                            {
                                "severity": "error",
                                "phase": "live_postgres",
                                "code": "MISSING_GRAIN_PROJECTION",
                                "attribute": aname,
                                "detail": (
                                    f"{aname!r} result missing grain_key columns {missing_gcols}."
                                ),
                            }
                        )
                    else:
                        g_idx = [col_names.index(k) for k in grain_key]
                        seen_keys: set[tuple[Any, ...]] = set()
                        null_key_rows = 0
                        for row in rows:
                            key_tuple = tuple(row[i] for i in g_idx)
                            if any(v is None for v in key_tuple):
                                null_key_rows += 1
                            seen_keys.add(key_tuple)
                        if null_key_rows > 0:
                            findings.append(
                                {
                                    "severity": "error",
                                    "phase": "live_postgres",
                                    "code": "GRAIN_NULL_KEY",
                                    "attribute": aname,
                                    "detail": (
                                        f"{aname!r} contains {null_key_rows} rows with NULL "
                                        f"in grain_key {grain_key}."
                                    ),
                                }
                            )
                        if len(seen_keys) != row_count:
                            findings.append(
                                {
                                    "severity": "error",
                                    "phase": "live_postgres",
                                    "code": "GRAIN_DUPLICATE_KEY",
                                    "attribute": aname,
                                    "detail": (
                                        f"{aname!r} violated grain_key {grain_key}: "
                                        f"{row_count} rows vs {len(seen_keys)} distinct keys."
                                    ),
                                }
                            )

                # NaN / Infinity check across all numeric cells
                if global_inv.get("forbid_nan_or_infinity_live", True):
                    bad_cells = 0
                    for row in rows:
                        for cell in row:
                            if _is_nan_or_inf(cell):
                                bad_cells += 1
                    if bad_cells > 0:
                        findings.append(
                            {
                                "severity": "error",
                                "phase": "live_postgres",
                                "code": "NAN_OR_INF_DETECTED",
                                "attribute": aname,
                                "detail": f"{aname!r} produced {bad_cells} NaN/Infinity values.",
                            }
                        )

                # Row count & clinical range bounds
                lspec = live_attr_rules.get(aname)
                if isinstance(lspec, dict):
                    min_rows = lspec.get("min_rows")
                    max_rows = lspec.get("max_rows")
                    if min_rows is not None and row_count < int(min_rows):
                        findings.append(
                            {
                                "severity": "error",
                                "phase": "live_postgres",
                                "code": "ROW_COUNT_OUT_OF_BOUNDS",
                                "attribute": aname,
                                "detail": (
                                    f"{aname!r} returned {row_count} rows (< min_rows={min_rows})."
                                ),
                            }
                        )
                    if max_rows is not None and row_count > int(max_rows):
                        findings.append(
                            {
                                "severity": "error",
                                "phase": "live_postgres",
                                "code": "ROW_COUNT_OUT_OF_BOUNDS",
                                "attribute": aname,
                                "detail": (
                                    f"{aname!r} returned {row_count} rows (> max_rows={max_rows})."
                                ),
                            }
                        )

                    for bcol, bspec in (lspec.get("column_bounds") or {}).items():
                        bcol_l = str(bcol).lower()
                        if bcol_l not in col_names:
                            findings.append(
                                {
                                    "severity": "error",
                                    "phase": "live_postgres",
                                    "code": "MISSING_BOUND_COLUMN",
                                    "attribute": aname,
                                    "detail": f"{aname!r} result missing bounded column {bcol!r}.",
                                }
                            )
                            continue
                        cidx = col_names.index(bcol_l)
                        allow_null = bool(bspec.get("allow_null", False))
                        violations = 0
                        sample_bad: Any = None
                        for row in rows:
                            raw_val = row[cidx]
                            if raw_val is None:
                                if not allow_null:
                                    violations += 1
                                    sample_bad = None
                                continue
                            fval = float(raw_val)
                            if (
                                ("min" in bspec and fval < float(bspec["min"]))
                                or ("gt" in bspec and fval <= float(bspec["gt"]))
                                or ("max" in bspec and fval > float(bspec["max"]))
                                or ("lt" in bspec and fval >= float(bspec["lt"]))
                            ):
                                violations += 1
                                if sample_bad is None:
                                    sample_bad = fval
                        if violations > 0:
                            findings.append(
                                {
                                    "severity": "error",
                                    "phase": "live_postgres",
                                    "code": "CLINICAL_RANGE_VIOLATION",
                                    "attribute": aname,
                                    "detail": (
                                        f"{aname!r}.{bcol} had {violations} out-of-range values "
                                        f"against bounds {bspec} (sample={sample_bad!r})."
                                    ),
                                }
                            )

            # Cross-table relational SQL invariants
            for inv in contracts.get("live_sql_invariants") or []:
                iname = str(inv["name"])
                checked_live_invariants += 1
                cur.execute(str(inv["sql"]).strip())
                icols = [d.name.lower() for d in (cur.description or [])]
                irow = cur.fetchone()
                if irow is None or "passed" not in icols:
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "live_postgres",
                            "code": "RELATIONAL_INVARIANT_VIOLATION",
                            "attribute": iname,
                            "detail": f"Invariant {iname!r} did not return a 'passed' row.",
                        }
                    )
                    continue
                row_map = dict(zip(icols, irow))
                if not bool(row_map.get("passed")):
                    findings.append(
                        {
                            "severity": "error",
                            "phase": "live_postgres",
                            "code": "RELATIONAL_INVARIANT_VIOLATION",
                            "attribute": iname,
                            "detail": f"Invariant {iname!r} failed: {row_map}",
                        }
                    )

    status = "ok" if not findings else "contracts_failed"
    return {
        "status": status,
        "contracts_version": str(contracts.get("version", "1.0.0")),
        "checked_pack_attributes": len(attrs),
        "checked_ast_contracts": checked_ast_contracts,
        "skipped_optional_contracts": skipped_optional_contracts,
        "live_db_checked": db_url is not None,
        "checked_live_attributes": checked_live_attributes,
        "checked_live_invariants": checked_live_invariants,
        "findings": findings,
    }


def render_contracts_markdown(report: dict[str, Any]) -> str:
    """Render human-readable Markdown report for clinical contract verification."""
    lines = [
        "## ChartSpec Clinical Data Contracts",
        "",
        f"- **Status:** `{report['status']}`",
        f"- **Checked Pack SQL Attributes:** {report['checked_pack_attributes']}",
        f"- **Checked Static AST Contracts:** {report['checked_ast_contracts']}",
        f"- **Live Postgres Contracts Executed:** `{report['live_db_checked']}`",
    ]
    if report["live_db_checked"]:
        lines.extend(
            [
                f"- **Checked Live Attribute Bounds:** {report['checked_live_attributes']}",
                f"- **Checked Live Relational Invariants:** {report['checked_live_invariants']}",
            ]
        )
    lines.extend([f"- **Findings:** {len(report['findings'])}", ""])

    if report["findings"]:
        lines.extend(
            [
                "### Contract Violations",
                "",
                "| Phase | Code | Attribute / Invariant | Detail |",
                "|---|---|---|---|",
            ]
        )
        for f in report["findings"]:
            lines.append(
                f"| `{f['phase']}` | `{f['code']}` | `{f['attribute']}` | {f['detail']} |"
            )
    else:
        lines.append("All declarative clinical AST and data contracts passed cleanly.")
    return "\n".join(lines) + "\n"
