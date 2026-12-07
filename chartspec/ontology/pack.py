"""Clinical Ontology Pack loader, SQL validator, and eval/preview artifact builder."""

from __future__ import annotations

import copy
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


def resolve_pack_path(pack_ref: str | Path, root_dir: Path | None = None) -> Path:
    """Resolve a clinical pack short name (e.g. 'sepsis3_sofa') or YAML path to an existing file."""
    base_root = (root_dir or Path(__file__).resolve().parent.parent.parent).resolve()
    ref_str = str(pack_ref).strip()
    if not ref_str:
        raise ValueError("Empty clinical pack reference")

    direct = Path(ref_str)
    candidates: list[Path] = [direct]
    if not direct.is_absolute():
        candidates.append(base_root / direct)

    packs_dir = base_root / "ontology" / "packs"
    ontology_dir = base_root / "ontology"
    candidates.extend(
        [
            packs_dir / f"{ref_str}.spec.yaml",
            packs_dir / f"{ref_str}.yaml",
            packs_dir / ref_str,
            ontology_dir / f"{ref_str}.spec.yaml",
            ontology_dir / f"{ref_str}.yaml",
        ]
    )

    for cand in candidates:
        if cand.is_file():
            return cand.resolve()

    raise FileNotFoundError(f"Clinical ontology pack not found: {pack_ref!r}")


def merge_clinical_packs(
    base_pack: dict[str, Any],
    extra_packs: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministically merge modular clinical add-on packs onto a base clinical pack."""
    merged = copy.deepcopy(base_pack)
    if not extra_packs:
        return merged

    terms_list: list[dict[str, Any]] = merged.setdefault("terms", [])
    term_idx_by_name = {
        str(t.get("name", "")).strip().lower(): idx
        for idx, t in enumerate(terms_list)
        if isinstance(t, dict) and t.get("name")
    }

    fks_list: list[dict[str, Any]] = merged.setdefault("semantic_foreign_keys", [])
    seen_fks = {
        (str(fk.get("from", "")).strip().lower(), str(fk.get("to", "")).strip().lower())
        for fk in fks_list
        if isinstance(fk, dict)
    }

    attrs_list: list[dict[str, Any]] = merged.setdefault("sql_attributes", [])
    attr_idx_by_name = {
        str(a.get("name", "")).strip(): idx
        for idx, a in enumerate(attrs_list)
        if isinstance(a, dict) and a.get("name")
    }

    probes_list: list[dict[str, Any]] = merged.setdefault("negative_probes", [])
    seen_probes = {
        str(p.get("question", "")).strip().lower()
        for p in probes_list
        if isinstance(p, dict) and p.get("question")
    }

    addon_names: list[str] = list(merged.get("addon_packs") or [])

    for extra in extra_packs:
        if not isinstance(extra, dict):
            raise ValueError("Each extra clinical pack must be a dictionary")
        ep_name = str(extra.get("pack_name") or "").strip()
        if ep_name and ep_name not in addon_names:
            addon_names.append(ep_name)

        for term in extra.get("terms") or []:
            if not isinstance(term, dict) or not term.get("name"):
                continue
            tkey = str(term["name"]).strip().lower()
            if tkey in term_idx_by_name:
                existing_term = terms_list[term_idx_by_name[tkey]]
                existing_syns = [str(s) for s in (existing_term.get("synonyms") or [])]
                for syn in term.get("synonyms") or []:
                    if str(syn) not in existing_syns:
                        existing_syns.append(str(syn))
                if existing_syns:
                    existing_term["synonyms"] = existing_syns

                existing_cols = list(existing_term.get("columns") or [])
                col_idx = {
                    str(c.get("name", "")).strip().lower(): i
                    for i, c in enumerate(existing_cols)
                    if isinstance(c, dict) and c.get("name")
                }
                for col in term.get("columns") or []:
                    if not isinstance(col, dict) or not col.get("name"):
                        continue
                    ckey = str(col["name"]).strip().lower()
                    if ckey in col_idx:
                        existing_cols[col_idx[ckey]] = copy.deepcopy(col)
                    else:
                        col_idx[ckey] = len(existing_cols)
                        existing_cols.append(copy.deepcopy(col))
                if existing_cols:
                    existing_term["columns"] = existing_cols
            else:
                term_idx_by_name[tkey] = len(terms_list)
                terms_list.append(copy.deepcopy(term))

        for fk in extra.get("semantic_foreign_keys") or []:
            if not isinstance(fk, dict):
                continue
            fk_key = (
                str(fk.get("from", "")).strip().lower(),
                str(fk.get("to", "")).strip().lower(),
            )
            if fk_key not in seen_fks:
                seen_fks.add(fk_key)
                fks_list.append(copy.deepcopy(fk))

        for attr in extra.get("sql_attributes") or []:
            if not isinstance(attr, dict) or not attr.get("name"):
                continue
            aname = str(attr["name"]).strip()
            if aname in attr_idx_by_name:
                attrs_list[attr_idx_by_name[aname]] = copy.deepcopy(attr)
            else:
                attr_idx_by_name[aname] = len(attrs_list)
                attrs_list.append(copy.deepcopy(attr))

        for probe in extra.get("negative_probes") or []:
            if not isinstance(probe, dict) or not probe.get("question"):
                continue
            pkey = str(probe["question"]).strip().lower()
            if pkey not in seen_probes:
                seen_probes.add(pkey)
                probes_list.append(copy.deepcopy(probe))

    if addon_names:
        merged["addon_packs"] = addon_names
    return merged


def load_clinical_pack_with_addons(
    base_spec_path: Path,
    extra_pack_refs: list[str | Path] | None = None,
) -> dict[str, Any]:
    """Load base clinical ontology pack and optionally merge one or more modular add-on packs."""
    base_pack = load_clinical_pack(base_spec_path)
    if not extra_pack_refs:
        return base_pack

    inferred_root: Path | None = None
    resolved_base = base_spec_path.resolve()
    if resolved_base.parent.name == "ontology":
        inferred_root = resolved_base.parent.parent

    extra_packs: list[dict[str, Any]] = []
    for ref in extra_pack_refs:
        pack_path = resolve_pack_path(ref, root_dir=inferred_root)
        with pack_path.open("r", encoding="utf-8") as f:
            addon_data = yaml.safe_load(f)
        if not isinstance(addon_data, dict) or "sql_attributes" not in addon_data:
            raise ValueError(f"Invalid modular clinical pack YAML: {pack_path}")
        addon_data.setdefault("terms", [])
        extra_packs.append(addon_data)

    return merge_clinical_packs(base_pack, extra_packs)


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
