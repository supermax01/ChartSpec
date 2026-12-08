"""Standalone Zero-Docker Clinical SQL Linter for ChartSpec (SQLGlot AST-based)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import sqlglot
from sqlglot import exp

Severity = Literal["error", "warning"]

PHI_SENSITIVE_COLUMNS = frozenset(
    {"dod", "deathtime", "birth_date", "edregtime", "edouttime"}
)
PII_BEARING_TABLES = frozenset({"patients", "admissions", "fhir_patient"})
PASSTHROUGH_FUNCTIONS = frozenset(
    {"LOWER", "UPPER", "TRIM", "LTRIM", "RTRIM", "SUBSTRING", "CONCAT", "TO_CHAR", "COALESCE"}
)

VASOPRESSOR_ITEMIDS = frozenset({221906, 221289, 221749, 221662, 222315})

_TRUNCATE_TYPE = getattr(exp, "TruncateTable", None)
MUTATING_AST_TYPES: tuple[type[exp.Expression], ...] = tuple(
    t
    for t in (
        exp.Insert,
        exp.Update,
        exp.Delete,
        exp.Drop,
        exp.Alter,
        exp.Create,
        exp.Merge,
        exp.Command,
        _TRUNCATE_TYPE,
    )
    if t is not None
)

RULE_METADATA: dict[str, dict[str, str]] = {
    "UNIT-001": {
        "name": "CaseSensitiveUomLiteral",
        "shortDescription": "Case-sensitive 'mL'/'ML' comparison on amountuom or valueuom",
    },
    "UNIT-002": {
        "name": "UnfilteredInputeventsAmountSum",
        "shortDescription": "SUM(inputevents.amount) without filtering amountuom",
    },
    "UNIT-003": {
        "name": "IncompleteVasopressorNeeNormalization",
        "shortDescription": "Vasopressor NEE calculation omits or mis-scales vasopressors",
    },
    "CLIN-001": {
        "name": "LabeventsHadmIdJoinDropsBaseline",
        "shortDescription": "labevents joined on hadm_id alongside creatinine 50912",
    },
    "CLIN-002": {
        "name": "IncompleteIcdDictionaryJoin",
        "shortDescription": "d_icd_diagnoses joined without both icd_code and icd_version",
    },
    "CLIN-003": {
        "name": "BedsideLactateWithoutLabLactate",
        "shortDescription": "Bedside lactate (225668) queried without chemistry labevents (50813)",
    },
    "GRAIN-001": {
        "name": "DirectInputOutputCojoin",
        "shortDescription": "Direct co-join of inputevents and outputevents in same SELECT",
    },
    "GRAIN-002": {
        "name": "MicrobiologyCountStarWithoutDistinctIsolate",
        "shortDescription": "COUNT(*) on microbiologyevents without distinct isolate grain",
    },
    "GRAIN-003": {
        "name": "OuterSelectStar",
        "shortDescription": "Outer SELECT * projection",
    },
    "PHI-001": {
        "name": "SensitivePhiColumnProjection",
        "shortDescription": "Sensitive PHI column projected in outer query",
    },
    "SAFETY-001": {
        "name": "NonReadOnlySqlStatement",
        "shortDescription": "Non-read-only DML/DDL or invalid SQL statement",
    },
}


@dataclass(frozen=True)
class LintFinding:
    """Single rule violation or warning produced by the clinical SQL linter."""

    rule_id: str
    severity: Severity
    message: str
    hint: str
    line: int | None = None
    column: int | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "rule_id": self.rule_id,
            "severity": self.severity,
            "message": self.message,
            "hint": self.hint,
        }
        if self.line is not None:
            payload["line"] = self.line
        if self.column is not None:
            payload["column"] = self.column
        return payload


@dataclass
class LintReport:
    """Structured lint result supporting text, JSON-dict, and SARIF 2.1.0 outputs."""

    findings: list[LintFinding] = field(default_factory=list)
    dialect: str = "postgres"
    strict_phi: bool = True
    source: str = "<inline>"

    @property
    def error_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "error")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")

    @property
    def passed(self) -> bool:
        return self.error_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "source": self.source,
            "dialect": self.dialect,
            "strict_phi": self.strict_phi,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "findings": [f.to_dict() for f in self.findings],
        }

    def to_text(self) -> str:
        status = "PASS" if self.passed else "FAIL"
        header = (
            f"[{status}] {self.source}: "
            f"{self.error_count} error(s), {self.warning_count} warning(s)"
        )
        if not self.findings:
            return header
        lines = [header]
        for f in self.findings:
            loc = f" (line {f.line})" if f.line is not None else ""
            lines.append(f"  - [{f.severity.upper()}] {f.rule_id}{loc}: {f.message}")
            if f.hint:
                lines.append(f"      hint: {f.hint}")
        return "\n".join(lines)

    def to_sarif(self) -> dict[str, Any]:
        """Serialize findings into a valid SARIF 2.1.0 JSON structure."""
        used_rule_ids: list[str] = []
        for f in self.findings:
            if f.rule_id not in used_rule_ids:
                used_rule_ids.append(f.rule_id)

        rules = []
        for rid in used_rule_ids:
            meta = RULE_METADATA.get(
                rid, {"name": rid, "shortDescription": f"ChartSpec rule {rid}"}
            )
            rules.append(
                {
                    "id": rid,
                    "name": meta["name"],
                    "shortDescription": {"text": meta["shortDescription"]},
                }
            )

        results = []
        for f in self.findings:
            location: dict[str, Any] = {
                "physicalLocation": {
                    "artifactLocation": {"uri": self.source},
                }
            }
            if f.line is not None:
                region: dict[str, Any] = {"startLine": f.line}
                if f.column is not None:
                    region["startColumn"] = f.column
                location["physicalLocation"]["region"] = region
            results.append(
                {
                    "ruleId": f.rule_id,
                    "level": "error" if f.severity == "error" else "warning",
                    "message": {"text": f"{f.message} Hint: {f.hint}" if f.hint else f.message},
                    "locations": [location],
                }
            )

        return {
            "$schema": (
                "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/"
                "Schemata/sarif-schema-2.1.0.json"
            ),
            "version": "2.1.0",
            "runs": [
                {
                    "tool": {
                        "driver": {
                            "name": "chartspec-sql-linter",
                            "semanticVersion": "1.0.0",
                            "rules": rules,
                        }
                    },
                    "results": results,
                }
            ],
        }


def _collect_direct_select_tables(
    select_node: exp.Select,
    cte_names: set[str],
) -> tuple[set[str], dict[str, str]]:
    """Return (bare_table_names, alias_to_bare_table) for direct FROM/JOIN tables."""
    direct_bare: set[str] = set()
    alias_to_bare: dict[str, str] = {}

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
        direct_bare.add(bare)
        alias = (src.alias or bare).lower()
        alias_to_bare[alias] = bare
        alias_to_bare[bare] = bare
        alias_to_bare[fq] = bare
    return direct_bare, alias_to_bare


def _collect_outer_selects(root: exp.Expression) -> list[exp.Select]:
    if isinstance(root, exp.Select):
        return [root]
    if isinstance(root, exp.Union):
        left = _collect_outer_selects(root.left) if root.left else []
        right = _collect_outer_selects(root.right) if root.right else []
        return left + right
    if isinstance(root, exp.Subquery) and root.this is not None:
        return _collect_outer_selects(root.this)
    return []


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


def _extract_join_columns_in_select(
    select_node: exp.Select,
    target_bare_table: str,
    cte_names: set[str],
) -> set[str]:
    direct_tables, alias_to_bare = _collect_direct_select_tables(select_node, cte_names)
    if target_bare_table not in direct_tables:
        return set()

    target_aliases = {al for al, bare in alias_to_bare.items() if bare == target_bare_table}
    join_cols: set[str] = set()
    predicates: list[exp.Expression] = []

    for j in select_node.args.get("joins") or []:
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


def _numeric_literals(node: exp.Expression) -> list[float]:
    vals: list[float] = []
    for lit in node.find_all(exp.Literal):
        if lit.is_number and lit.this is not None:
            try:
                vals.append(float(lit.this))
            except ValueError:
                pass
    return vals


def _int_literals_in_set(node: exp.Expression, targets: frozenset[int]) -> set[int]:
    found: set[int] = set()
    for val in _numeric_literals(node):
        if val.is_integer() and int(val) in targets:
            found.add(int(val))
    return found


def _has_approx_float(vals: list[float], target: float) -> bool:
    return any(abs(v - target) < 1e-9 for v in vals)


def _check_unit_001(ast: exp.Expression, findings: list[LintFinding]) -> None:
    """UNIT-001: case-sensitive 'mL'/'ML' comparison on amountuom or valueuom."""
    uom_cols = {"amountuom", "valueuom"}

    def _uom_col_name(expr: exp.Expression) -> tuple[str | None, bool]:
        cur = expr
        is_case_folded = False
        while isinstance(cur, (exp.Paren, exp.Cast, exp.TryCast, exp.Lower, exp.Upper)):
            if isinstance(cur, (exp.Lower, exp.Upper)):
                is_case_folded = True
            cur = cur.this
        if isinstance(cur, exp.Column) and cur.name.lower() in uom_cols:
            return cur.name.lower(), is_case_folded
        return None, is_case_folded

    def _bad_ml_literals(exprs: list[exp.Expression], is_case_folded: bool) -> list[str]:
        bad: list[str] = []
        for ex in exprs:
            for lit in ex.find_all(exp.Literal):
                if lit.is_string and lit.this is not None:
                    raw = str(lit.this)
                    if raw.lower() == "ml" and (raw != "ml" or not is_case_folded):
                        if raw != "ml":
                            bad.append(raw)
        return bad

    for node in ast.walk():
        if isinstance(node, (exp.EQ, exp.NEQ, exp.Like)):
            sides = (
                (*_uom_col_name(node.this), node.expression),
                (*_uom_col_name(node.expression), node.this),
            )
            for col_name, is_folded, other in sides:
                if not col_name:
                    continue
                bad = _bad_ml_literals([other], is_folded)
                if bad:
                    findings.append(
                        LintFinding(
                            rule_id="UNIT-001",
                            severity="error",
                            message=(
                                f"Case-sensitive literal {bad[0]!r} compared against {col_name}."
                            ),
                            hint=(
                                f"Use LOWER({col_name}) = 'ml' to match MIMIC-IV lowercase units."
                            ),
                        )
                    )
                    break
        elif isinstance(node, exp.In):
            col_name, is_folded = _uom_col_name(node.this)
            if col_name:
                expr_list = list(node.expressions or [])
                bad = _bad_ml_literals(expr_list, is_folded)
                if bad:
                    findings.append(
                        LintFinding(
                            rule_id="UNIT-001",
                            severity="error",
                            message=(
                                f"Case-sensitive literal {bad[0]!r} in IN (...) on {col_name}."
                            ),
                            hint=f"Use LOWER({col_name}) = 'ml' to match MIMIC-IV lowercase units.",
                        )
                    )


def _check_unit_002(
    ast: exp.Expression,
    cte_names: set[str],
    findings: list[LintFinding],
) -> None:
    """UNIT-002: SUM(inputevents.amount) without filtering amountuom."""
    for sel in ast.find_all(exp.Select):
        direct_tables, alias_to_bare = _collect_direct_select_tables(sel, cte_names)
        if "inputevents" not in direct_tables:
            continue
        ie_aliases = {al for al, bare in alias_to_bare.items() if bare == "inputevents"}

        predicate_nodes: list[exp.Expression] = []
        where_clause = sel.args.get("where")
        if where_clause is not None:
            predicate_nodes.append(where_clause)
        having_clause = sel.args.get("having")
        if having_clause is not None:
            predicate_nodes.append(having_clause)
        for j in sel.args.get("joins") or []:
            if j.args.get("on") is not None:
                predicate_nodes.append(j.args["on"])

        has_clause_uom_filter = any(
            col.name.lower() == "amountuom"
            for pred in predicate_nodes
            for col in pred.find_all(exp.Column)
        )

        for sum_node in sel.find_all(exp.Sum):
            if sum_node.find_ancestor(exp.Select) is not sel:
                continue
            refs_ie_amount = False
            for col in sum_node.find_all(exp.Column):
                if col.name.lower() != "amount":
                    continue
                tbl = (col.table or "").lower()
                if tbl in ie_aliases or (not tbl and len(direct_tables) == 1) or not tbl:
                    refs_ie_amount = True
                    break
            if not refs_ie_amount:
                continue

            has_inline_uom_filter = any(
                col.name.lower() == "amountuom" for col in sum_node.find_all(exp.Column)
            )
            if not has_clause_uom_filter and not has_inline_uom_filter:
                findings.append(
                    LintFinding(
                        rule_id="UNIT-002",
                        severity="error",
                        message=(
                            "SUM(inputevents.amount) without filtering amountuom "
                            "mixes incompatible units (ml, mg, mcg, units, mEq)."
                        ),
                        hint="Add LOWER(amountuom) = 'ml' (or explicit dose unit filter).",
                    )
                )
                break


def _check_unit_003(
    ast: exp.Expression,
    cte_names: set[str],
    findings: list[LintFinding],
) -> None:
    """UNIT-003: Vasopressor NEE calculation completeness & unit scaling checks."""
    for sel in ast.find_all(exp.Select):
        direct_tables, _ = _collect_direct_select_tables(sel, cte_names)
        if "inputevents" not in direct_tables and "fhir_med_admin_icu" not in direct_tables:
            continue

        # Only inspect nodes belonging directly to this SELECT
        vaso_ids_in_sel: set[int] = set()
        for lit in sel.find_all(exp.Literal):
            if lit.find_ancestor(exp.Select) is not sel:
                continue
            if lit.is_number and lit.this is not None:
                try:
                    val = float(lit.this)
                except ValueError:
                    continue
                if val.is_integer() and int(val) in VASOPRESSOR_ITEMIDS:
                    vaso_ids_in_sel.add(int(val))

        if len(vaso_ids_in_sel) < 2:
            continue

        has_rate_or_nee = any(
            col.name.lower() in {"rate", "rate_value"}
            for col in sel.find_all(exp.Column)
            if col.find_ancestor(exp.Select) is sel
        )
        if not has_rate_or_nee:
            continue

        if 222315 not in vaso_ids_in_sel:
            findings.append(
                LintFinding(
                    rule_id="UNIT-003",
                    severity="error",
                    message=(
                        "Vasopressor NEE calculation references catecholamines "
                        f"{sorted(vaso_ids_in_sel)} but omits Vasopressin (222315)."
                    ),
                    hint="Include Vasopressin 222315 converted via (rate / 60.0) * 2.5.",
                )
            )
            continue

        vaso_cases = [
            c
            for c in sel.find_all(exp.Case)
            if c.find_ancestor(exp.Select) is sel
            and len(_int_literals_in_set(c, VASOPRESSOR_ITEMIDS)) >= 2
        ]
        if not vaso_cases:
            findings.append(
                LintFinding(
                    rule_id="UNIT-003",
                    severity="error",
                    message=(
                        "Vasopressor query combines multiple vasopressor itemids "
                        "without NEE unit conversion CASE weights."
                    ),
                    hint=(
                        "Apply NEE scaling: Phenylephrine (221749 * 0.1), "
                        "Dopamine (221662 * 0.01), Vasopressin ((222315 / 60.0) * 2.5)."
                    ),
                )
            )
            continue

        for case_node in vaso_cases:
            for if_node in case_node.args.get("ifs") or []:
                cond_ids = _int_literals_in_set(if_node.this, VASOPRESSOR_ITEMIDS)
                branch_expr = if_node.args.get("true")
                if branch_expr is None:
                    continue
                branch_nums = _numeric_literals(branch_expr)

                if 222315 in cond_ids:
                    has_div_60 = any(
                        _has_approx_float(_numeric_literals(div.expression), 60.0)
                        for div in branch_expr.find_all(exp.Div)
                    )
                    if not (has_div_60 and _has_approx_float(branch_nums, 2.5)):
                        findings.append(
                            LintFinding(
                                rule_id="UNIT-003",
                                severity="error",
                                message=(
                                    "Vasopressin (222315) is charted in units/hour and lacks "
                                    "required (/ 60.0) * 2.5 NEE conversion."
                                ),
                                hint="Convert Vasopressin with (rate / 60.0) * 2.5.",
                            )
                        )
                if 221749 in cond_ids:
                    has_scale = _has_approx_float(branch_nums, 0.1) or any(
                        _has_approx_float(_numeric_literals(div.expression), 10.0)
                        for div in branch_expr.find_all(exp.Div)
                    )
                    if not has_scale:
                        findings.append(
                            LintFinding(
                                rule_id="UNIT-003",
                                severity="error",
                                message=(
                                    "Phenylephrine (221749) in NEE calculation is missing "
                                    "* 0.1 conversion weight."
                                ),
                                hint="Scale Phenylephrine (221749) by rate * 0.1.",
                            )
                        )
                if 221662 in cond_ids:
                    has_scale = _has_approx_float(branch_nums, 0.01) or any(
                        _has_approx_float(_numeric_literals(div.expression), 100.0)
                        for div in branch_expr.find_all(exp.Div)
                    )
                    if not has_scale:
                        findings.append(
                            LintFinding(
                                rule_id="UNIT-003",
                                severity="error",
                                message=(
                                    "Dopamine (221662) in NEE calculation is missing "
                                    "* 0.01 conversion weight."
                                ),
                                hint="Scale Dopamine (221662) by rate * 0.01.",
                            )
                        )


def _check_clin_rules(
    ast: exp.Expression,
    cte_names: set[str],
    findings: list[LintFinding],
) -> None:
    """CLIN-001, CLIN-002, CLIN-003."""
    all_nums = _numeric_literals(ast)
    has_creatinine = _has_approx_float(all_nums, 50912.0)
    has_bedside_lactate = _has_approx_float(all_nums, 225668.0)
    has_lab_lactate = _has_approx_float(all_nums, 50813.0)

    all_bare_tables: set[str] = set()

    for sel in ast.find_all(exp.Select):
        direct_tables, _ = _collect_direct_select_tables(sel, cte_names)
        all_bare_tables.update(direct_tables)

        if has_creatinine and "labevents" in direct_tables:
            jcols = _extract_join_columns_in_select(sel, "labevents", cte_names)
            if "hadm_id" in jcols:
                findings.append(
                    LintFinding(
                        rule_id="CLIN-001",
                        severity="error",
                        message=(
                            "labevents joined on hadm_id alongside serum creatinine (50912), "
                            "dropping outpatient/pre-admission baseline rows."
                        ),
                        hint="Join labevents on subject_id + charttime bounds instead of hadm_id.",
                    )
                )

        if "d_icd_diagnoses" in direct_tables and (
            len(direct_tables) >= 2 or bool(sel.args.get("joins"))
        ):
            jcols = _extract_join_columns_in_select(sel, "d_icd_diagnoses", cte_names)
            if "icd_code" not in jcols or "icd_version" not in jcols:
                findings.append(
                    LintFinding(
                        rule_id="CLIN-002",
                        severity="error",
                        message=(
                            "d_icd_diagnoses joined without both icd_code and icd_version "
                            f"(observed join columns: {sorted(jcols)})."
                        ),
                        hint="Join d_icd_diagnoses on BOTH icd_code AND icd_version.",
                    )
                )

    if "chartevents" in all_bare_tables and has_bedside_lactate and not (
        "labevents" in all_bare_tables and has_lab_lactate
    ):
        findings.append(
            LintFinding(
                rule_id="CLIN-003",
                severity="warning",
                message=(
                    "Querying bedside chartevents lactate (itemid 225668) without hospital "
                    "chemistry labevents lactate (itemid 50813)."
                ),
                hint="Prefer or pair with mimiciv_hosp.labevents itemid = 50813.",
            )
        )


def _check_grain_rules(
    ast: exp.Expression,
    cte_names: set[str],
    findings: list[LintFinding],
) -> None:
    """GRAIN-001, GRAIN-002, GRAIN-003."""
    for sel in ast.find_all(exp.Select):
        direct_tables, _ = _collect_direct_select_tables(sel, cte_names)

        if "inputevents" in direct_tables and "outputevents" in direct_tables:
            findings.append(
                LintFinding(
                    rule_id="GRAIN-001",
                    severity="error",
                    message=(
                        "Direct co-join of inputevents and outputevents in the same SELECT "
                        "causes M:N Cartesian row explosion."
                    ),
                    hint="Pre-aggregate inputevents and outputevents in separate CTEs first.",
                )
            )

        if "microbiologyevents" in direct_tables:
            for cnt in sel.find_all(exp.Count):
                if cnt.find_ancestor(exp.Select) is not sel:
                    continue
                if isinstance(cnt.this, exp.Star):
                    findings.append(
                        LintFinding(
                            rule_id="GRAIN-002",
                            severity="warning",
                            message=(
                                "COUNT(*) on microbiologyevents counts antibiotic susceptibility "
                                "fan-out rows rather than distinct isolates."
                            ),
                            hint="Use COUNT(DISTINCT (micro_specimen_id, isolate_num)).",
                        )
                    )
                    break

    for outer_sel in _collect_outer_selects(ast):
        for proj in outer_sel.expressions:
            if isinstance(proj, exp.Star) or (
                isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
            ):
                findings.append(
                    LintFinding(
                        rule_id="GRAIN-003",
                        severity="warning",
                        message="Outer query uses SELECT * wildcard projection.",
                        hint="Project explicit clinical columns and grain_key in outer SELECT.",
                    )
                )
                break


def _unwrap_direct_phi_columns(
    node: exp.Expression,
    restricted_cols: frozenset[str],
    cte_phi_aliases: dict[str, set[str]],
) -> set[str]:
    target = node.this if isinstance(node, exp.Alias) else node
    while isinstance(target, (exp.Paren, exp.Cast, exp.TryCast)):
        target = target.this

    if isinstance(
        target,
        (exp.Predicate, exp.Binary, exp.Not, exp.AggFunc, exp.Case),
    ) and not isinstance(target, exp.Concat):
        return set()

    if isinstance(target, exp.Column):
        col_name = target.name.lower()
        found: set[str] = set()
        if col_name in restricted_cols:
            found.add(col_name)
        for cte_cols in cte_phi_aliases.values():
            if col_name in cte_cols:
                found.add(col_name)
        return found

    if isinstance(target, (exp.Anonymous, exp.Func)):
        fn_name = target.sql_name().upper()
        if fn_name in PASSTHROUGH_FUNCTIONS or isinstance(
            target, (exp.Lower, exp.Upper, exp.Trim, exp.Substring, exp.Concat, exp.Coalesce)
        ):
            found = set()
            for arg in target.args.values():
                if isinstance(arg, exp.Expression):
                    found |= _unwrap_direct_phi_columns(arg, restricted_cols, cte_phi_aliases)
                elif isinstance(arg, list):
                    for item in arg:
                        if isinstance(item, exp.Expression):
                            found |= _unwrap_direct_phi_columns(
                                item, restricted_cols, cte_phi_aliases
                            )
            return found

    return set()


def _check_phi_001(
    ast: exp.Expression,
    *,
    strict_phi: bool,
    findings: list[LintFinding],
) -> None:
    """PHI-001: projecting sensitive PHI columns in outer query."""
    severity: Severity = "error" if strict_phi else "warning"

    cte_phi_aliases: dict[str, set[str]] = {}
    cte_has_pii_star: set[str] = set()
    for cte in ast.find_all(exp.CTE):
        cte_name = cte.alias_or_name.lower()
        cte_body = cte.this
        if cte_body is None:
            continue
        cte_tables = {t.name.lower() for t in cte_body.find_all(exp.Table)}
        for sel in _collect_outer_selects(cte_body):
            for proj in sel.expressions:
                if isinstance(proj, exp.Star) or (
                    isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star)
                ):
                    if cte_tables & PII_BEARING_TABLES:
                        cte_has_pii_star.add(cte_name)
                else:
                    direct = _unwrap_direct_phi_columns(
                        proj, PHI_SENSITIVE_COLUMNS, cte_phi_aliases
                    )
                    if direct:
                        alias_name = proj.alias_or_name.lower()
                        if alias_name:
                            cte_phi_aliases.setdefault(cte_name, set()).add(alias_name)
                        cte_phi_aliases.setdefault(cte_name, set()).update(direct)

    flagged: set[str] = set()
    for outer_sel in _collect_outer_selects(ast):
        referenced_tables = {t.name.lower() for t in outer_sel.find_all(exp.Table)}
        alias_to_table = {
            (t.alias or t.name).lower(): t.name.lower() for t in outer_sel.find_all(exp.Table)
        }
        for proj in outer_sel.expressions:
            if isinstance(proj, exp.Star):
                if (referenced_tables & PII_BEARING_TABLES) or (
                    referenced_tables & cte_has_pii_star
                ):
                    flagged.add("*")
            elif isinstance(proj, exp.Column) and isinstance(proj.this, exp.Star):
                qualifier = (proj.table or "").lower()
                resolved = alias_to_table.get(qualifier, qualifier)
                if resolved in PII_BEARING_TABLES or resolved in cte_has_pii_star:
                    flagged.add(f"{proj.table}.*")
            else:
                flagged.update(
                    _unwrap_direct_phi_columns(proj, PHI_SENSITIVE_COLUMNS, cte_phi_aliases)
                )

    if flagged:
        cols_str = ", ".join(sorted(flagged))
        findings.append(
            LintFinding(
                rule_id="PHI-001",
                severity=severity,
                message=f"Outer query projects sensitive PHI column(s): {cols_str}.",
                hint=(
                    "Derive de-identified clinical flags/durations (e.g. boolean mortality) "
                    "instead of exposing raw timestamps/dates."
                ),
            )
        )


def lint_clinical_sql(
    sql: str,
    *,
    dialect: str = "postgres",
    strict_phi: bool = True,
    source: str = "<inline>",
) -> LintReport:
    """Lint clinical SQL statically via SQLGlot against all 11 ChartSpec rules."""
    findings: list[LintFinding] = []
    text = (sql or "").strip()
    if not text:
        findings.append(
            LintFinding(
                rule_id="SAFETY-001",
                severity="error",
                message="SQL query is empty.",
                hint="Provide a valid read-only SELECT or WITH query.",
            )
        )
        return LintReport(
            findings=findings, dialect=dialect, strict_phi=strict_phi, source=source
        )

    try:
        statements = [s for s in sqlglot.parse(text, read=dialect) if s is not None]
    except Exception as exc:
        findings.append(
            LintFinding(
                rule_id="SAFETY-001",
                severity="error",
                message=f"Failed to parse SQL ({dialect}): {exc}",
                hint="Ensure valid read-only SELECT/WITH SQL syntax.",
            )
        )
        return LintReport(
            findings=findings, dialect=dialect, strict_phi=strict_phi, source=source
        )

    if not statements:
        findings.append(
            LintFinding(
                rule_id="SAFETY-001",
                severity="error",
                message="No SQL statements found.",
                hint="Provide a read-only SELECT or WITH query.",
            )
        )
        return LintReport(
            findings=findings, dialect=dialect, strict_phi=strict_phi, source=source
        )

    for ast in statements:
        has_mutating = isinstance(ast, MUTATING_AST_TYPES) or any(
            isinstance(sub, MUTATING_AST_TYPES) for sub in ast.walk()
        )
        outer_selects = _collect_outer_selects(ast)
        if has_mutating or not outer_selects:
            findings.append(
                LintFinding(
                    rule_id="SAFETY-001",
                    severity="error",
                    message=(
                        f"Non-read-only or unsupported SQL statement ({type(ast).__name__})."
                    ),
                    hint="Only read-only SELECT / WITH queries are permitted.",
                )
            )
            continue

        cte_names = {
            cte.alias_or_name.lower()
            for cte in ast.find_all(exp.CTE)
            if cte.alias_or_name
        }

        _check_unit_001(ast, findings)
        _check_unit_002(ast, cte_names, findings)
        _check_unit_003(ast, cte_names, findings)
        _check_clin_rules(ast, cte_names, findings)
        _check_grain_rules(ast, cte_names, findings)
        _check_phi_001(ast, strict_phi=strict_phi, findings=findings)

    return LintReport(findings=findings, dialect=dialect, strict_phi=strict_phi, source=source)


def lint_sql_file(
    path: Path,
    *,
    dialect: str = "postgres",
    strict_phi: bool = True,
) -> LintReport:
    """Read a SQL file and run `lint_clinical_sql` on its contents."""
    file_path = Path(path)
    sql_text = file_path.read_text(encoding="utf-8")
    return lint_clinical_sql(
        sql_text,
        dialect=dialect,
        strict_phi=strict_phi,
        source=str(file_path),
    )
