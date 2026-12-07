"""Official HL7 SQL-on-FHIR v2.0 ViewDefinition validator, evaluator, and PG17 JSONB compiler."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_CONSTANT_VALUE_FIELDS: tuple[str, ...] = (
    "valueBase64Binary",
    "valueBoolean",
    "valueCanonical",
    "valueCode",
    "valueDate",
    "valueDateTime",
    "valueDecimal",
    "valueId",
    "valueInstant",
    "valueInteger",
    "valueInteger64",
    "valueOid",
    "valuePositiveInt",
    "valueString",
    "valueTime",
    "valueUnsignedInt",
    "valueUri",
    "valueUrl",
    "valueUuid",
)

_FHIR_TYPE_TO_PG: dict[str, str] = {
    "id": "TEXT",
    "string": "TEXT",
    "code": "TEXT",
    "uri": "TEXT",
    "url": "TEXT",
    "canonical": "TEXT",
    "markdown": "TEXT",
    "oid": "TEXT",
    "uuid": "TEXT",
    "base64binary": "TEXT",
    "integer": "INTEGER",
    "positiveint": "INTEGER",
    "unsignedint": "INTEGER",
    "integer64": "BIGINT",
    "decimal": "DOUBLE PRECISION",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "datetime": "TIMESTAMPTZ",
    "instant": "TIMESTAMPTZ",
}


class SofV2Constant(BaseModel):
    """HL7 SQL-on-FHIR v2.0 ViewDefinition.constant entry."""

    model_config = ConfigDict(extra="forbid")

    name: str
    valueBase64Binary: str | None = None
    valueBoolean: bool | None = None
    valueCanonical: str | None = None
    valueCode: str | None = None
    valueDate: str | None = None
    valueDateTime: str | None = None
    valueDecimal: float | None = None
    valueId: str | None = None
    valueInstant: str | None = None
    valueInteger: int | None = None
    valueInteger64: int | None = None
    valueOid: str | None = None
    valuePositiveInt: int | None = None
    valueString: str | None = None
    valueTime: str | None = None
    valueUnsignedInt: int | None = None
    valueUri: str | None = None
    valueUrl: str | None = None
    valueUuid: str | None = None

    @model_validator(mode="after")
    def _validate_single_value(self) -> SofV2Constant:
        if not _SQL_IDENT_RE.match(self.name):
            raise ValueError(f"Invalid constant name: {self.name!r}")
        populated = [f for f in _CONSTANT_VALUE_FIELDS if getattr(self, f) is not None]
        if len(populated) != 1:
            raise ValueError(
                f"Constant {self.name!r} must set exactly one value[x] field; got {populated}"
            )
        return self

    @property
    def resolved_value(self) -> str | int | float | bool:
        for field_name in _CONSTANT_VALUE_FIELDS:
            val = getattr(self, field_name)
            if val is not None:
                return val
        raise ValueError(f"Constant {self.name!r} has no value")


class SofV2ColumnTag(BaseModel):
    """HL7 SQL-on-FHIR v2.0 ViewDefinition.select.column.tag entry."""

    model_config = ConfigDict(extra="forbid")

    name: str
    value: str


class SofV2Column(BaseModel):
    """HL7 SQL-on-FHIR v2.0 ViewDefinition.select.column entry."""

    model_config = ConfigDict(extra="forbid")

    name: str
    path: str
    description: str | None = None
    collection: bool | None = None
    type: str | None = None
    tag: list[SofV2ColumnTag] | None = None

    @model_validator(mode="after")
    def _validate_column(self) -> SofV2Column:
        if not _SQL_IDENT_RE.match(self.name):
            raise ValueError(f"Invalid SQL column identifier: {self.name!r}")
        if not self.path or not self.path.strip():
            raise ValueError(f"Column {self.name!r} has empty FHIRPath expression")
        return self

    def postgres_type(self) -> str:
        if self.tag:
            for t in self.tag:
                if t.name == "ansi/type" and t.value.strip():
                    return t.value.strip().upper()
        if not self.type:
            return "TEXT"
        raw = self.type.strip()
        if "/" in raw:
            raw = raw.rsplit("/", 1)[-1]
        return _FHIR_TYPE_TO_PG.get(raw.lower(), "TEXT")


class SofV2Where(BaseModel):
    """HL7 SQL-on-FHIR v2.0 ViewDefinition.where entry."""

    model_config = ConfigDict(extra="forbid")

    path: str
    description: str | None = None

    @model_validator(mode="after")
    def _validate_where(self) -> SofV2Where:
        if not self.path or not self.path.strip():
            raise ValueError("ViewDefinition.where.path must be non-empty")
        return self


class SofV2Select(BaseModel):
    """HL7 SQL-on-FHIR v2.0 ViewDefinition.select entry."""

    model_config = ConfigDict(extra="forbid")

    column: list[SofV2Column] | None = None
    select: list[SofV2Select] | None = None
    forEach: str | None = None
    forEachOrNull: str | None = None
    unionAll: list[SofV2Select] | None = None

    @model_validator(mode="after")
    def _validate_select(self) -> SofV2Select:
        if self.forEach is not None and self.forEachOrNull is not None:
            raise ValueError("select cannot specify both 'forEach' and 'forEachOrNull'")
        if not (self.column or self.select or self.unionAll):
            raise ValueError(
                "select must contain at least one of 'column', 'select', or 'unionAll'"
            )
        return self


class SofV2ViewDefinition(BaseModel):
    """Official HL7 SQL-on-FHIR v2.0 ViewDefinition resource model."""

    model_config = ConfigDict(extra="forbid")

    resourceType: Literal["ViewDefinition"] = "ViewDefinition"
    url: str | None = None
    name: str
    title: str | None = None
    status: Literal["draft", "active", "retired", "unknown"] = "active"
    description: str | None = None
    fhirVersion: list[str] | None = None
    resource: str
    constant: list[SofV2Constant] | None = None
    select: list[SofV2Select] = Field(..., min_length=1)
    where: list[SofV2Where] | None = None

    @model_validator(mode="after")
    def _validate_viewdef(self) -> SofV2ViewDefinition:
        if not _SQL_IDENT_RE.match(self.name):
            raise ValueError(f"ViewDefinition.name must be a SQL-safe identifier: {self.name!r}")
        if not self.resource or not _SQL_IDENT_RE.match(self.resource):
            raise ValueError(
                f"ViewDefinition.resource must be a valid FHIR resource type: {self.resource!r}"
            )
        seen_cols: set[str] = set()
        for col_name in _collect_select_column_names(self.select):
            if col_name in seen_cols:
                raise ValueError(
                    f"Duplicate column name {col_name!r} in ViewDefinition {self.name!r}"
                )
            seen_cols.add(col_name)
        return self


def _collect_select_column_names(selects: list[SofV2Select]) -> list[str]:
    names: list[str] = []
    for sel in selects:
        for col in sel.column or []:
            names.append(col.name)
        if sel.select:
            names.extend(_collect_select_column_names(sel.select))
        if sel.unionAll:
            branch_sets = [tuple(_collect_select_column_names([b])) for b in sel.unionAll]
            if len(set(branch_sets)) > 1:
                raise ValueError(
                    f"unionAll branches must project identical columns; got {branch_sets}"
                )
            if branch_sets:
                names.extend(branch_sets[0])
    return names


def _ensure_viewdef(view_def: SofV2ViewDefinition | dict[str, Any]) -> SofV2ViewDefinition:
    if isinstance(view_def, SofV2ViewDefinition):
        return view_def
    return SofV2ViewDefinition.model_validate(view_def)


def load_sof_v2_viewdef(path: Path) -> SofV2ViewDefinition:
    """Load and validate an HL7 SQL-on-FHIR v2.0 ViewDefinition JSON file."""
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    return SofV2ViewDefinition.model_validate(raw)


def load_sof_v2_viewdefs(directory: Path) -> list[SofV2ViewDefinition]:
    """Load and validate all ViewDefinition JSON files in sorted order from a directory."""
    return [load_sof_v2_viewdef(p) for p in sorted(directory.glob("*.json"))]


# ---------------------------------------------------------------------------
# FHIRPath v2 Subset Lexing / Parsing Helpers
# ---------------------------------------------------------------------------


def _strip_outer_parens(expr: str) -> str:
    s = expr.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        enclosed = True
        in_quote = False
        idx = 0
        while idx < len(s):
            ch = s[idx]
            if ch == "'" and not in_quote:
                in_quote = True
            elif ch == "'" and in_quote:
                if idx + 1 < len(s) and s[idx + 1] == "'":
                    idx += 1
                else:
                    in_quote = False
            elif not in_quote:
                if ch == "(":
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0 and idx < len(s) - 1:
                        enclosed = False
                        break
            idx += 1
        if enclosed and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _split_top_level(expr: str, sep: str) -> list[str]:
    """Split FHIRPath expression by `sep` outside quotes, parens, and brackets."""
    parts: list[str] = []
    buf: list[str] = []
    paren_depth = 0
    bracket_depth = 0
    in_quote = False
    i = 0
    n = len(expr)
    sep_len = len(sep)

    while i < n:
        ch = expr[i]
        if ch == "'" and not in_quote:
            in_quote = True
            buf.append(ch)
            i += 1
            continue
        if ch == "'" and in_quote:
            buf.append(ch)
            if i + 1 < n and expr[i + 1] == "'":
                buf.append(expr[i + 1])
                i += 2
            else:
                in_quote = False
                i += 1
            continue
        if not in_quote:
            if ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth = max(0, paren_depth - 1)
            elif ch == "[":
                bracket_depth += 1
            elif ch == "]":
                bracket_depth = max(0, bracket_depth - 1)
            elif (
                paren_depth == 0
                and bracket_depth == 0
                and expr[i : i + sep_len] == sep
            ):
                parts.append("".join(buf).strip())
                buf = []
                i += sep_len
                continue
        buf.append(ch)
        i += 1

    if buf or parts:
        parts.append("".join(buf).strip())
    return parts


def _split_word_operator(expr: str, word_op: str) -> list[str]:
    """Split top-level boolean keyword operator (`and` / `or`) outside parens/quotes."""
    token = f" {word_op} "
    parts = _split_top_level(expr, token)
    return parts if len(parts) > 1 else [expr]


@dataclass(frozen=True)
class _Step:
    kind: Literal[
        "field",
        "index",
        "first",
        "where_eq",
        "extension",
        "oftype",
        "ref_key",
        "res_key",
        "to_string",
        "exists",
        "empty",
    ]
    arg1: str | None = None
    arg2: Any = None


_INDEX_SUFFIX_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\[(\d+)\]$")
_ONLY_INDEX_RE = re.compile(r"^\[(\d+)\]$")
_FUNC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$", re.DOTALL)
_WHERE_EQ_RE = re.compile(r"^([A-Za-z0-9_$.]+)\s*=\s*(.+)$", re.DOTALL)


def _unquote_fhirpath_literal(raw: str, constants: dict[str, Any]) -> Any:
    s = raw.strip()
    if s.startswith("'") and s.endswith("'") and len(s) >= 2:
        return s[1:-1].replace("''", "'").replace("\\'", "'")
    if s.startswith("%"):
        cname = s[1:]
        if cname not in constants:
            raise ValueError(f"Unknown ViewDefinition constant %{cname}")
        return constants[cname]
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def _parse_chain(
    expr: str,
    constants: dict[str, Any],
) -> tuple[str, Any, list[_Step]]:
    """Parse a dot-separated navigation chain into (anchor_kind, anchor_val, steps).

    anchor_kind is one of: 'this', 'resource', 'index', 'const', 'literal'.
    """
    tokens = _split_top_level(expr.strip(), ".")
    if not tokens:
        raise ValueError(f"Empty FHIRPath expression: {expr!r}")

    first_tok = tokens[0]
    remaining = tokens[1:]
    anchor_kind = "this"
    anchor_val: Any = None

    if first_tok == "%resource":
        anchor_kind = "resource"
    elif first_tok == "$this":
        anchor_kind = "this"
    elif first_tok == "$index":
        anchor_kind = "index"
    elif first_tok.startswith("%"):
        cname = first_tok[1:]
        if cname not in constants:
            raise ValueError(f"Unknown ViewDefinition constant %{cname}")
        anchor_kind = "const"
        anchor_val = cname
    elif (
        (first_tok.startswith("'") and first_tok.endswith("'"))
        or first_tok.lower() in {"true", "false"}
        or re.fullmatch(r"-?\d+(?:\.\d+)?", first_tok)
    ):
        anchor_kind = "literal"
        anchor_val = _unquote_fhirpath_literal(first_tok, constants)
    else:
        remaining = tokens

    raw_steps: list[_Step] = []
    for tok in remaining:
        tok = tok.strip()
        if not tok:
            continue
        m_only_idx = _ONLY_INDEX_RE.match(tok)
        if m_only_idx:
            raw_steps.append(_Step("index", m_only_idx.group(1)))
            continue
        m_idx = _INDEX_SUFFIX_RE.match(tok)
        if m_idx:
            raw_steps.append(_Step("field", m_idx.group(1)))
            raw_steps.append(_Step("index", m_idx.group(2)))
            continue
        m_fn = _FUNC_RE.match(tok)
        if m_fn:
            fn_name, fn_arg = m_fn.group(1), m_fn.group(2).strip()
            if fn_name == "first" and not fn_arg:
                raw_steps.append(_Step("first"))
            elif fn_name == "exists" and not fn_arg:
                raw_steps.append(_Step("exists"))
            elif fn_name == "empty" and not fn_arg:
                raw_steps.append(_Step("empty"))
            elif fn_name == "toString" and not fn_arg:
                raw_steps.append(_Step("to_string"))
            elif fn_name == "getResourceKey" and not fn_arg:
                raw_steps.append(_Step("res_key"))
            elif fn_name == "getReferenceKey":
                target_type = fn_arg.strip() or None
                if target_type and target_type.startswith("'") and target_type.endswith("'"):
                    target_type = target_type[1:-1]
                raw_steps.append(_Step("ref_key", target_type))
            elif fn_name == "ofType":
                if not fn_arg:
                    raise ValueError(f"ofType() requires a FHIR type argument in {expr!r}")
                raw_steps.append(_Step("oftype", fn_arg))
            elif fn_name == "extension":
                url_val = _unquote_fhirpath_literal(fn_arg, constants)
                raw_steps.append(_Step("extension", str(url_val)))
            elif fn_name == "where":
                m_weq = _WHERE_EQ_RE.match(fn_arg)
                if not m_weq:
                    raise ValueError(f"Unsupported where() predicate {fn_arg!r} in {expr!r}")
                w_key = m_weq.group(1).strip()
                w_val = _unquote_fhirpath_literal(m_weq.group(2), constants)
                raw_steps.append(_Step("where_eq", w_key, w_val))
            else:
                raise ValueError(f"Unsupported FHIRPath function {tok!r} in {expr!r}")
            continue
        if not _SQL_IDENT_RE.match(tok):
            raise ValueError(f"Unsupported FHIRPath token {tok!r} in {expr!r}")
        raw_steps.append(_Step("field", tok))

    # Fold polymorphic choice steps: `<field>.ofType(<Type>)` -> `<field><TypeCamel>`
    folded: list[_Step] = []
    for step in raw_steps:
        if step.kind == "oftype" and folded and folded[-1].kind == "field":
            base_field = folded.pop().arg1 or ""
            tname = step.arg1 or ""
            choice_field = f"{base_field}{tname[0].upper()}{tname[1:]}"
            folded.append(_Step("field", choice_field))
        else:
            folded.append(step)

    return anchor_kind, anchor_val, folded


# ---------------------------------------------------------------------------
# Python Evaluator for HL7 SQL-on-FHIR v2.0 ViewDefinitions
# ---------------------------------------------------------------------------


def _extract_reference_key(raw_ref: Any, expected_type: str | None) -> str | None:
    if isinstance(raw_ref, dict):
        ref_str = raw_ref.get("reference")
    else:
        ref_str = raw_ref
    if not isinstance(ref_str, str) or not ref_str.strip():
        return None
    s = ref_str.strip().rstrip("/")
    if expected_type:
        m = re.search(rf"(?:^|/){re.escape(expected_type)}/([^/]+)$", s)
        return m.group(1) if m else None
    if s.startswith("urn:uuid:"):
        return s.removeprefix("urn:uuid:") or None
    return s.rsplit("/", 1)[-1] or None


def _eval_fhirpath(
    expr: str,
    *,
    root: dict[str, Any],
    this_item: Any,
    row_index: int,
    constants: dict[str, Any],
) -> list[Any]:
    s = _strip_outer_parens(expr)

    # Handle trailing `.first()` / `.exists()` / `.empty()` on parenthesized union expressions
    if s.endswith(").first()"):
        prefix = s[: -len(".first()")].strip()
        if _strip_outer_parens(prefix) != prefix:
            vals = _eval_fhirpath(
                prefix,
                root=root,
                this_item=this_item,
                row_index=row_index,
                constants=constants,
            )
            return vals[:1]
    if s.endswith(").exists()"):
        prefix = s[: -len(".exists()")].strip()
        if _strip_outer_parens(prefix) != prefix:
            vals = _eval_fhirpath(
                prefix,
                root=root,
                this_item=this_item,
                row_index=row_index,
                constants=constants,
            )
            return [len(vals) > 0]
    if s.endswith(").empty()"):
        prefix = s[: -len(".empty()")].strip()
        if _strip_outer_parens(prefix) != prefix:
            vals = _eval_fhirpath(
                prefix,
                root=root,
                this_item=this_item,
                row_index=row_index,
                constants=constants,
            )
            return [len(vals) == 0]

    # Boolean OR / AND
    or_parts = _split_word_operator(s, "or")
    if len(or_parts) > 1:
        return [
            any(
                bool(
                    _eval_fhirpath(
                        p,
                        root=root,
                        this_item=this_item,
                        row_index=row_index,
                        constants=constants,
                    )
                    == [True]
                )
                for p in or_parts
            )
        ]

    and_parts = _split_word_operator(s, "and")
    if len(and_parts) > 1:
        return [
            all(
                bool(
                    _eval_fhirpath(
                        p,
                        root=root,
                        this_item=this_item,
                        row_index=row_index,
                        constants=constants,
                    )
                    == [True]
                )
                for p in and_parts
            )
        ]

    # Equality / Inequality
    neq_parts = _split_top_level(s, "!=")
    if len(neq_parts) == 2:
        lhs = _eval_fhirpath(
            neq_parts[0], root=root, this_item=this_item, row_index=row_index, constants=constants
        )
        rhs = _eval_fhirpath(
            neq_parts[1], root=root, this_item=this_item, row_index=row_index, constants=constants
        )
        if not lhs or not rhs:
            return []
        return [any(str(a) != str(b) for a in lhs for b in rhs)]

    eq_parts = _split_top_level(s, "=")
    if len(eq_parts) == 2:
        lhs = _eval_fhirpath(
            eq_parts[0], root=root, this_item=this_item, row_index=row_index, constants=constants
        )
        rhs = _eval_fhirpath(
            eq_parts[1], root=root, this_item=this_item, row_index=row_index, constants=constants
        )
        if not lhs or not rhs:
            return [False]
        return [any(str(a) == str(b) for a in lhs for b in rhs)]

    # Union `|`
    union_parts = _split_top_level(s, "|")
    if len(union_parts) > 1:
        out: list[Any] = []
        for branch in union_parts:
            for val in _eval_fhirpath(
                branch,
                root=root,
                this_item=this_item,
                row_index=row_index,
                constants=constants,
            ):
                if val not in out:
                    out.append(val)
        return out

    # String / scalar concatenation `+`
    plus_parts = _split_top_level(s, "+")
    if len(plus_parts) > 1:
        pieces: list[str] = []
        for part in plus_parts:
            evaluated = _eval_fhirpath(
                part,
                root=root,
                this_item=this_item,
                row_index=row_index,
                constants=constants,
            )
            if not evaluated or evaluated[0] is None:
                return []
            pieces.append(str(evaluated[0]))
        return ["".join(pieces)]

    anchor_kind, anchor_val, steps = _parse_chain(s, constants)
    if anchor_kind == "resource":
        items: list[Any] = [root]
    elif anchor_kind == "this":
        items = [] if this_item is None else [this_item]
    elif anchor_kind == "index":
        items = [row_index]
    elif anchor_kind == "const":
        items = [constants[anchor_val]]
    else:
        items = [anchor_val]

    for step in steps:
        if step.kind == "exists":
            items = [len(items) > 0]
            continue
        if step.kind == "empty":
            items = [len(items) == 0]
            continue
        if not items:
            break
        if step.kind == "field":
            next_items: list[Any] = []
            fname = step.arg1 or ""
            for it in items:
                if isinstance(it, dict) and fname in it and it[fname] is not None:
                    v = it[fname]
                    if isinstance(v, list):
                        next_items.extend(x for x in v if x is not None)
                    else:
                        next_items.append(v)
            items = next_items
        elif step.kind == "index":
            idx = int(step.arg1 or "0")
            items = [items[idx]] if 0 <= idx < len(items) else []
        elif step.kind == "first":
            items = items[:1]
        elif step.kind == "extension":
            ext_items: list[Any] = []
            for it in items:
                exts = it.get("extension") if isinstance(it, dict) else None
                if isinstance(exts, list):
                    for ext in exts:
                        if isinstance(ext, dict) and str(ext.get("url", "")) == step.arg1:
                            ext_items.append(ext)
            items = ext_items
        elif step.kind == "where_eq":
            w_key = step.arg1 or ""
            w_val = step.arg2
            filtered: list[Any] = []
            for it in items:
                if w_key == "$this":
                    if str(it) == str(w_val):
                        filtered.append(it)
                elif isinstance(it, dict):
                    cand = _eval_fhirpath(
                        w_key,
                        root=root,
                        this_item=it,
                        row_index=row_index,
                        constants=constants,
                    )
                    if any(str(c) == str(w_val) for c in cand):
                        filtered.append(it)
            items = filtered
        elif step.kind == "ref_key":
            ref_out: list[str] = []
            for it in items:
                rk = _extract_reference_key(it, step.arg1)
                if rk is not None:
                    ref_out.append(rk)
            items = ref_out
        elif step.kind == "res_key":
            res_out: list[str] = []
            for it in items:
                if isinstance(it, dict) and it.get("id") is not None:
                    res_out.append(str(it["id"]))
            items = res_out
        elif step.kind == "to_string":
            items = [str(it) for it in items if it is not None]

    return [x for x in items if x is not None and x != ""]


def _coerce_python_scalar(val: Any, pg_type: str) -> Any:
    if val is None:
        return None
    if pg_type in {"INTEGER", "BIGINT"}:
        if isinstance(val, bool):
            return int(val)
        s = str(val).strip()
        return int(float(s)) if s else None
    if pg_type == "DOUBLE PRECISION":
        s = str(val).strip()
        return float(s) if s else None
    if pg_type == "BOOLEAN":
        if isinstance(val, bool):
            return val
        s = str(val).strip().lower()
        if s in {"true", "1"}:
            return True
        if s in {"false", "0"}:
            return False
        return None
    s = str(val).strip()
    return s if s != "" else None


def _eval_select_node(
    sel: SofV2Select,
    *,
    root: dict[str, Any],
    parent_item: Any,
    parent_idx: int,
    constants: dict[str, Any],
) -> list[dict[str, Any]]:
    focus_pairs: list[tuple[Any, int]]
    if sel.forEach is not None:
        targets = _eval_fhirpath(
            sel.forEach,
            root=root,
            this_item=parent_item,
            row_index=parent_idx,
            constants=constants,
        )
        if not targets:
            return []
        focus_pairs = [(item, idx) for idx, item in enumerate(targets)]
    elif sel.forEachOrNull is not None:
        targets = _eval_fhirpath(
            sel.forEachOrNull,
            root=root,
            this_item=parent_item,
            row_index=parent_idx,
            constants=constants,
        )
        if targets:
            focus_pairs = [(item, idx) for idx, item in enumerate(targets)]
        else:
            focus_pairs = [(None, 0)]
    else:
        focus_pairs = [(parent_item, parent_idx)]

    out_rows: list[dict[str, Any]] = []
    for focus_item, focus_idx in focus_pairs:
        base_row: dict[str, Any] = {}
        for col in sel.column or []:
            vals = _eval_fhirpath(
                col.path,
                root=root,
                this_item=focus_item,
                row_index=focus_idx,
                constants=constants,
            )
            pg_type = col.postgres_type()
            if col.collection:
                base_row[col.name] = [_coerce_python_scalar(v, pg_type) for v in vals]
            else:
                if len(vals) > 1:
                    raise ValueError(
                        f"Column {col.name!r} resolved {len(vals)} values with collection=False"
                    )
                base_row[col.name] = _coerce_python_scalar(vals[0], pg_type) if vals else None

        partials: list[dict[str, Any]] = [base_row]
        if sel.select:
            partials = _cartesian_merge(
                partials,
                _eval_select_list(
                    sel.select,
                    root=root,
                    parent_item=focus_item,
                    parent_idx=focus_idx,
                    constants=constants,
                ),
            )
        if sel.unionAll:
            union_rows: list[dict[str, Any]] = []
            for branch in sel.unionAll:
                union_rows.extend(
                    _eval_select_node(
                        branch,
                        root=root,
                        parent_item=focus_item,
                        parent_idx=focus_idx,
                        constants=constants,
                    )
                )
            partials = _cartesian_merge(partials, union_rows)
        out_rows.extend(partials)

    return out_rows


def _cartesian_merge(
    left: list[dict[str, Any]],
    right: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not left or not right:
        return []
    return [{**a, **b} for a in left for b in right]


def _eval_select_list(
    selects: list[SofV2Select],
    *,
    root: dict[str, Any],
    parent_item: Any,
    parent_idx: int,
    constants: dict[str, Any],
) -> list[dict[str, Any]]:
    acc: list[dict[str, Any]] = [{}]
    for sel in selects:
        child_rows = _eval_select_node(
            sel,
            root=root,
            parent_item=parent_item,
            parent_idx=parent_idx,
            constants=constants,
        )
        acc = _cartesian_merge(acc, child_rows)
        if not acc:
            break
    return acc


def evaluate_sof_v2_viewdef(
    view_def: SofV2ViewDefinition | dict[str, Any],
    resource: dict[str, Any],
    *,
    source_tag: str = "",
) -> list[dict[str, Any]]:
    """Evaluate an HL7 SQL-on-FHIR v2.0 ViewDefinition against a single FHIR JSON resource."""
    vd = _ensure_viewdef(view_def)
    if resource.get("resourceType") != vd.resource:
        return []

    constants: dict[str, Any] = {c.name: c.resolved_value for c in (vd.constant or [])}
    if source_tag and "source_profile" in constants:
        constants["source_profile"] = source_tag

    for w in vd.where or []:
        res = _eval_fhirpath(
            w.path,
            root=resource,
            this_item=resource,
            row_index=0,
            constants=constants,
        )
        if res != [True]:
            return []

    return _eval_select_list(
        vd.select,
        root=resource,
        parent_item=resource,
        parent_idx=0,
        constants=constants,
    )


# ---------------------------------------------------------------------------
# PostgreSQL 17 Native JSONB SQL Transpiler
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _SqlCtx:
    root_expr: str
    this_expr: str
    ord_expr: str | None
    constants: dict[str, Any]


def _pg_quote_str(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _jsonpath_escape_str(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("'", "''")
    return f'"{escaped}"'


def _sql_literal_for_val(val: Any) -> str:
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    return _pg_quote_str(str(val))


def _steps_to_jsonpath(steps: list[_Step]) -> str:
    """Render navigation/filter steps into a PostgreSQL 17 SQL/JSON jsonpath string."""
    parts: list[str] = ["$"]
    for st in steps:
        if st.kind == "field":
            fname = st.arg1 or ""
            if _SQL_IDENT_RE.match(fname):
                parts.append(f".{fname}")
            else:
                parts.append(f"[{_jsonpath_escape_str(fname)}]")
        elif st.kind == "res_key":
            parts.append(".id")
        elif st.kind == "index":
            parts.append(f"[{int(st.arg1 or '0')}]")
        elif st.kind == "first":
            parts.append("[0]")
        elif st.kind == "extension":
            parts.append(f".extension[*] ? (@.url == {_jsonpath_escape_str(str(st.arg1))})")
        elif st.kind == "where_eq":
            w_key = st.arg1 or ""
            w_val = st.arg2
            if isinstance(w_val, bool):
                lit = "true" if w_val else "false"
            elif isinstance(w_val, (int, float)):
                lit = str(w_val)
            else:
                lit = _jsonpath_escape_str(str(w_val))
            if w_key == "$this":
                parts.append(f"[*] ? (@ == {lit})")
            else:
                parts.append(f"[*] ? (@.{w_key} == {lit})")
        else:
            raise ValueError(f"Step {st} cannot be embedded directly inside jsonpath")
    return "".join(parts)


def _compile_jsonb_array_target(
    expr: str,
    ctx: _SqlCtx,
) -> str:
    """Compile a `forEach` / `forEachOrNull` FHIRPath expression to a JSONB array SQL expression."""
    anchor_kind, _, steps = _parse_chain(_strip_outer_parens(expr), ctx.constants)
    base_jsonb = ctx.root_expr if anchor_kind == "resource" else ctx.this_expr
    if not steps:
        return base_jsonb
    if all(st.kind == "field" for st in steps):
        if len(steps) == 1:
            return f"({base_jsonb} -> {_pg_quote_str(steps[0].arg1 or '')})"
        path_arr = "{" + ",".join(st.arg1 or "" for st in steps) + "}"
        return f"({base_jsonb} #> {_pg_quote_str(path_arr)})"
    jpath = _steps_to_jsonpath(steps)
    return f"jsonb_path_query_array({base_jsonb}, '{jpath}')"


def _compile_scalar_text_expr(
    expr: str,
    ctx: _SqlCtx,
) -> str:
    """Compile a FHIRPath scalar expression to an uncast PG TEXT expression (NULL on empty)."""
    s = _strip_outer_parens(expr)

    if s.endswith(").first()"):
        prefix = s[: -len(".first()")].strip()
        if _strip_outer_parens(prefix) != prefix:
            return _compile_scalar_text_expr(prefix, ctx)

    union_parts = _split_top_level(s, "|")
    if len(union_parts) > 1:
        compiled_branches = [_compile_scalar_text_expr(b, ctx) for b in union_parts]
        return f"COALESCE({', '.join(compiled_branches)})"

    plus_parts = _split_top_level(s, "+")
    if len(plus_parts) > 1:
        compiled_pieces = [_compile_scalar_text_expr(p, ctx) for p in plus_parts]
        return "(" + " || ".join(compiled_pieces) + ")"

    anchor_kind, anchor_val, steps = _parse_chain(s, ctx.constants)

    # Pure index / constant / literal anchors
    if anchor_kind == "index":
        idx_sql = f"COALESCE(({ctx.ord_expr} - 1), 0)" if ctx.ord_expr else "0"
        return f"({idx_sql})::TEXT"
    if anchor_kind == "const":
        val = ctx.constants[anchor_val]
        return f"{_sql_literal_for_val(val)}::TEXT"
    if anchor_kind == "literal":
        return f"{_sql_literal_for_val(anchor_val)}::TEXT"

    base_jsonb = ctx.root_expr if anchor_kind == "resource" else ctx.this_expr

    # Strip trailing `.toString()` when already compiling to TEXT
    work_steps = list(steps)
    while work_steps and work_steps[-1].kind == "to_string":
        work_steps.pop()

    # Check trailing `.getReferenceKey([Type])`
    ref_step: _Step | None = None
    if work_steps and work_steps[-1].kind == "ref_key":
        ref_step = work_steps.pop()
        if not work_steps or not (
            work_steps[-1].kind == "field" and work_steps[-1].arg1 == "reference"
        ):
            work_steps.append(_Step("field", "reference"))

    # Emit idiomatic `->>` / `#>>` for pure single-object paths, else `jsonb_path_query_first`
    if not work_steps:
        raw_text_sql = f"NULLIF(({base_jsonb} #>> '{{}}'), '')"
    elif len(work_steps) == 1 and work_steps[0].kind in {"field", "res_key"}:
        key = "id" if work_steps[0].kind == "res_key" else (work_steps[0].arg1 or "")
        raw_text_sql = f"NULLIF(({base_jsonb} ->> {_pg_quote_str(key)}), '')"
    elif (
        len(work_steps) == 2
        and all(st.kind == "field" for st in work_steps)
        and ref_step is not None
    ):
        p0, p1 = work_steps[0].arg1 or "", work_steps[1].arg1 or ""
        raw_text_sql = f"NULLIF(({base_jsonb} #>> {_pg_quote_str('{' + p0 + ',' + p1 + '}')}), '')"
    else:
        jpath = _steps_to_jsonpath(work_steps)
        raw_text_sql = f"NULLIF((jsonb_path_query_first({base_jsonb}, '{jpath}') #>> '{{}}'), '')"

    if ref_step is not None:
        expected_type = ref_step.arg1
        if expected_type:
            pattern = _pg_quote_str(f"(^|/){expected_type}/[^/]+$")
            return (
                f"CASE WHEN {raw_text_sql} ~ {pattern} "
                f"THEN REGEXP_REPLACE({raw_text_sql}, '^.*/', '') ELSE NULL END"
            )
        return f"REGEXP_REPLACE({raw_text_sql}, '^(?:.*/|urn:uuid:)', '')"

    return raw_text_sql


def _compile_boolean_expr(
    expr: str,
    ctx: _SqlCtx,
) -> str:
    """Compile a FHIRPath boolean predicate (`where.path` or boolean column) to PostgreSQL SQL."""
    s = _strip_outer_parens(expr)

    or_parts = _split_word_operator(s, "or")
    if len(or_parts) > 1:
        return "(" + " OR ".join(_compile_boolean_expr(p, ctx) for p in or_parts) + ")"

    and_parts = _split_word_operator(s, "and")
    if len(and_parts) > 1:
        return "(" + " AND ".join(_compile_boolean_expr(p, ctx) for p in and_parts) + ")"

    neq_parts = _split_top_level(s, "!=")
    if len(neq_parts) == 2:
        lhs = _compile_scalar_text_expr(neq_parts[0], ctx)
        rhs_val = _unquote_fhirpath_literal(neq_parts[1], ctx.constants)
        return f"({lhs} <> {_pg_quote_str(str(rhs_val))})"

    eq_parts = _split_top_level(s, "=")
    if len(eq_parts) == 2:
        lhs = _compile_scalar_text_expr(eq_parts[0], ctx)
        rhs_val = _unquote_fhirpath_literal(eq_parts[1], ctx.constants)
        return f"({lhs} = {_pg_quote_str(str(rhs_val))})"

    anchor_kind, _, steps = _parse_chain(s, ctx.constants)
    base_jsonb = ctx.root_expr if anchor_kind == "resource" else ctx.this_expr
    if steps and steps[-1].kind == "exists":
        jpath = _steps_to_jsonpath(steps[:-1])
        return f"jsonb_path_exists({base_jsonb}, '{jpath}')"
    if steps and steps[-1].kind == "empty":
        jpath = _steps_to_jsonpath(steps[:-1])
        return f"(NOT jsonb_path_exists({base_jsonb}, '{jpath}'))"

    scalar_sql = _compile_scalar_text_expr(s, ctx)
    return f"({scalar_sql})::BOOLEAN"


def _compile_typed_column_expr(col: SofV2Column, ctx: _SqlCtx) -> str:
    pg_type = col.postgres_type()
    if pg_type == "BOOLEAN":
        return f"{_compile_boolean_expr(col.path, ctx)} AS {col.name}"
    text_sql = _compile_scalar_text_expr(col.path, ctx)
    if pg_type == "TEXT":
        return f"{text_sql} AS {col.name}"
    return f"({text_sql})::{pg_type} AS {col.name}"


@dataclass
class _CompiledQueryPlan:
    select_exprs: list[str]
    lateral_joins: list[str]


def _compile_select_list_to_plans(
    selects: list[SofV2Select],
    ctx: _SqlCtx,
    alias_counter: list[int],
) -> list[_CompiledQueryPlan]:
    plans = [_CompiledQueryPlan(select_exprs=[], lateral_joins=[])]
    for sel in selects:
        child_plans = _compile_select_node_to_plans(sel, ctx, alias_counter)
        merged: list[_CompiledQueryPlan] = []
        for p_left in plans:
            for p_right in child_plans:
                merged.append(
                    _CompiledQueryPlan(
                        select_exprs=[*p_left.select_exprs, *p_right.select_exprs],
                        lateral_joins=[*p_left.lateral_joins, *p_right.lateral_joins],
                    )
                )
        plans = merged
    return plans


def _compile_select_node_to_plans(
    sel: SofV2Select,
    parent_ctx: _SqlCtx,
    alias_counter: list[int],
) -> list[_CompiledQueryPlan]:
    joins: list[str] = []
    node_ctx = parent_ctx

    if sel.forEach is not None or sel.forEachOrNull is not None:
        alias_idx = alias_counter[0]
        alias_counter[0] += 1
        alias = f"_fe_{alias_idx}"
        fe_path = sel.forEach if sel.forEach is not None else (sel.forEachOrNull or "")
        arr_expr = _compile_jsonb_array_target(fe_path, parent_ctx)
        safe_arr = (
            f"CASE WHEN jsonb_typeof({arr_expr}) = 'array' "
            f"THEN {arr_expr} ELSE '[]'::jsonb END"
        )
        if sel.forEach is not None:
            joins.append(
                f"CROSS JOIN LATERAL jsonb_array_elements({safe_arr}) "
                f"WITH ORDINALITY AS {alias}(elem, ord)"
            )
        else:
            joins.append(
                f"LEFT JOIN LATERAL jsonb_array_elements({safe_arr}) "
                f"WITH ORDINALITY AS {alias}(elem, ord) ON TRUE"
            )
        node_ctx = _SqlCtx(
            root_expr=parent_ctx.root_expr,
            this_expr=f"{alias}.elem",
            ord_expr=f"{alias}.ord",
            constants=parent_ctx.constants,
        )

    own_cols = [_compile_typed_column_expr(col, node_ctx) for col in (sel.column or [])]
    plans = [_CompiledQueryPlan(select_exprs=own_cols, lateral_joins=joins)]

    if sel.select:
        nested_plans = _compile_select_list_to_plans(sel.select, node_ctx, alias_counter)
        plans = [
            _CompiledQueryPlan(
                select_exprs=[*p.select_exprs, *np.select_exprs],
                lateral_joins=[*p.lateral_joins, *np.lateral_joins],
            )
            for p in plans
            for np in nested_plans
        ]

    if sel.unionAll:
        union_plans: list[_CompiledQueryPlan] = []
        for branch in sel.unionAll:
            union_plans.extend(_compile_select_node_to_plans(branch, node_ctx, alias_counter))
        plans = [
            _CompiledQueryPlan(
                select_exprs=[*p.select_exprs, *up.select_exprs],
                lateral_joins=[*p.lateral_joins, *up.lateral_joins],
            )
            for p in plans
            for up in union_plans
        ]

    return plans


def compile_viewdef_to_postgres_sql(
    view_def: SofV2ViewDefinition | dict[str, Any],
    *,
    raw_table: str = "fhir_r4.raw_fhir_resources",
    target_schema: str = "fhir_r4",
    view_kind: str = "VIEW",
) -> str:
    """Compile an HL7 SQL-on-FHIR v2.0 ViewDefinition to native PostgreSQL 17 JSONB SQL."""
    vd = _ensure_viewdef(view_def)
    constants = {c.name: c.resolved_value for c in (vd.constant or [])}
    root_ctx = _SqlCtx(
        root_expr="r.resource",
        this_expr="r.resource",
        ord_expr=None,
        constants=constants,
    )

    where_clauses = [f"(r.resource ->> 'resourceType') = {_pg_quote_str(vd.resource)}"]
    for w in vd.where or []:
        where_clauses.append(_compile_boolean_expr(w.path, root_ctx))
    where_sql = "\n  AND ".join(where_clauses)

    plans = _compile_select_list_to_plans(vd.select, root_ctx, [0])
    select_queries: list[str] = []
    for plan in plans:
        cols_sql = ",\n    ".join(plan.select_exprs)
        joins_sql = ("\n" + "\n".join(plan.lateral_joins)) if plan.lateral_joins else ""
        select_queries.append(
            f"SELECT\n    {cols_sql}\nFROM {raw_table} AS r{joins_sql}\nWHERE {where_sql}"
        )

    body_sql = "\nUNION ALL\n".join(select_queries)
    fq_target = f"{target_schema}.{vd.name}" if target_schema else vd.name
    kind_norm = view_kind.strip().upper().replace("_", " ")

    if kind_norm in {"SELECT", "QUERY"}:
        return f"{body_sql};"
    if kind_norm in {"TEMP VIEW", "TEMPORARY VIEW"}:
        return f"CREATE OR REPLACE TEMP VIEW {vd.name} AS\n{body_sql};"
    if kind_norm in {"MATERIALIZED VIEW", "MATERIALIZED", "MATVIEW"}:
        return f"CREATE MATERIALIZED VIEW IF NOT EXISTS {fq_target} AS\n{body_sql};"
    if kind_norm == "TABLE":
        return f"CREATE TABLE IF NOT EXISTS {fq_target} AS\n{body_sql};"
    if kind_norm == "VIEW":
        return f"CREATE OR REPLACE VIEW {fq_target} AS\n{body_sql};"
    raise ValueError(f"Unsupported view_kind: {view_kind!r}")


def compile_all_sof_v2_views(
    directory: Path,
    *,
    raw_table: str = "fhir_r4.raw_fhir_resources",
    target_schema: str = "fhir_r4",
    view_kind: str = "VIEW",
) -> str:
    """Compile all HL7 SQL-on-FHIR v2.0 ViewDefinitions in `directory` into PostgreSQL 17 SQL."""
    view_defs = load_sof_v2_viewdefs(directory)
    parts: list[str] = [
        "-- Auto-generated PG 17 SQL-on-FHIR v2.0 JSONB views via chartspec.fhir_bridge.sof_v2",
    ]
    kind_norm = view_kind.strip().upper().replace("_", " ")
    if target_schema and kind_norm not in {"SELECT", "QUERY", "TEMP VIEW", "TEMPORARY VIEW"}:
        parts.append(f"CREATE SCHEMA IF NOT EXISTS {target_schema};")
    parts.append("")
    for vd in view_defs:
        if vd.description:
            parts.append(f"-- {vd.name}: {vd.description}")
        parts.append(
            compile_viewdef_to_postgres_sql(
                vd,
                raw_table=raw_table,
                target_schema=target_schema,
                view_kind=view_kind,
            )
        )
        parts.append("")
    return "\n".join(parts).rstrip() + "\n"
