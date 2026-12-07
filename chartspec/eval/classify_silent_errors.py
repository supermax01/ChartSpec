"""Silent Clinical Error classifier and 3-Arm benchmark comparator.

Reads NeMo Gym rollout JSONLs from Arm 0 (control), Arm 1 (auto-compiled),
and Arm 2 (clinician-certified) alongside question_taxonomy.json, classifies
why control SQL silently failed using sqlglot AST analysis, and emits both
eval/results/silent_error_report.json and silent_error_report.md.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import sqlglot
from sqlglot import exp

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
TAXONOMY_PATH = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical" / "question_taxonomy.json"

_SQL_FENCE_RE = re.compile(r"```sql\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_sql_from_rollout(record: dict[str, Any]) -> str:
    for key in ("extracted_sql", "predicted_sql", "sql_code", "pred_sql", "sql"):
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()

    resp = record.get("response") or {}
    if isinstance(resp, dict):
        output = resp.get("output") or []
        for item in output:
            if isinstance(item, dict):
                for content in item.get("content") or []:
                    if isinstance(content, dict) and content.get("text"):
                        m = _SQL_FENCE_RE.search(content["text"])
                        if m:
                            return m.group(1).strip()
                if isinstance(item.get("text"), str):
                    m = _SQL_FENCE_RE.search(item["text"])
                    if m:
                        return m.group(1).strip()
    return ""


def is_correct_rollout(record: dict[str, Any]) -> bool:
    if "reward" in record:
        return float(record["reward"]) >= 1.0
    if "correct" in record:
        return bool(record["correct"])
    if "ex_acc" in record:
        return float(record["ex_acc"]) >= 1.0
    return False


def failure_code_of(record: dict[str, Any]) -> str:
    for key in ("failure_reason", "failure_kind", "failure_code", "error_code"):
        val = record.get(key)
        if val is not None:
            s = str(val).strip()
            if s and s.lower() != "none":
                return s
    return ""


def load_rollouts_by_qid(path: Path) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            qid = rec.get("question_id")
            if qid is None and isinstance(rec.get("metadata"), dict):
                qid = rec["metadata"].get("question_id")
            if qid is None:
                qid = rec.get("id")
            if qid is not None:
                out[int(qid)] = rec
    return out


def diagnose_silent_error(control_sql: str, gold_sql: str, category: str) -> str:
    """Classify the silent clinical error mode via sqlglot AST inspection."""
    if not control_sql.strip():
        return "no_sql_generated"

    try:
        pred_ast = sqlglot.parse_one(control_sql, read="postgres")
        gold_ast = sqlglot.parse_one(gold_sql, read="postgres")
    except Exception:
        return "sql_syntax_or_dialect_error"

    pred_tables = {t.name.lower() for t in pred_ast.find_all(exp.Table)}
    gold_tables = {t.name.lower() for t in gold_ast.find_all(exp.Table)}
    pred_lower = control_sql.lower()

    if category == "unit_normalization":
        if (
            "inputevents" in gold_tables
            and "amountuom" not in pred_lower
            and "rateuom" not in pred_lower
        ):
            return "missing_unit_filter_mixing_ml_and_mg"
        if "222315" in gold_sql.lower() and "/ 60" not in pred_lower and "/60" not in pred_lower:
            return "missing_vasopressin_unit_conversion"
        return "unit_normalization_mismatch"

    if category == "grain_fanout":
        gold_ctes = len(list(gold_ast.find_all(exp.CTE)))
        pred_ctes = len(list(pred_ast.find_all(exp.CTE)))
        if pred_ctes < gold_ctes or (
            "distinct" in gold_sql.lower() and "distinct" not in pred_lower
        ):
            return "unaggregated_fanout_join_multiplying_rows"
        return "grain_boundary_mismatch"

    if category == "cross_schema_fhir":
        missing_fhir = [t for t in gold_tables if t.startswith("fhir_") and t not in pred_tables]
        if missing_fhir:
            return f"missing_fhir_reconciliation_tables ({', '.join(sorted(missing_fhir))})"
        return "cross_schema_encounter_bridge_error"

    if category == "cryptic_lookup":
        if ("d_items" in gold_tables or "d_labitems" in gold_tables) and not (
            "d_items" in pred_tables or "d_labitems" in pred_tables
        ):
            return "guessed_or_wrong_itemid_without_dictionary_join"
        if "fluid" in gold_sql.lower() and "fluid" not in pred_lower:
            return "missing_specimen_fluid_filter"
        return "cryptic_code_or_dictionary_mismatch"

    # clinical_logic
    if "distinct on" in gold_sql.lower() and "distinct on" not in pred_lower:
        return "wrong_index_stay_mortality_anchor"
    if "range between" in gold_sql.lower() and "range between" not in pred_lower:
        return "incomplete_kdigo_rolling_window_logic"
    return "clinical_definition_window_mismatch"


def analyze_three_arms(
    *,
    control_path: Path,
    arm1_path: Path | None,
    arm2_path: Path,
    taxonomy_path: Path = TAXONOMY_PATH,
    evaluation_path: Path | None = None,
) -> dict[str, Any]:
    tax_rows = json.loads(taxonomy_path.read_text(encoding="utf-8"))
    tax_by_qid = {int(r["question_id"]): r for r in tax_rows}

    eval_by_qid: dict[int, dict[str, Any]] = {}
    if evaluation_path and evaluation_path.exists():
        for r in json.loads(evaluation_path.read_text(encoding="utf-8")):
            eval_by_qid[int(r["question_id"])] = r

    arm0 = load_rollouts_by_qid(control_path)
    arm1 = load_rollouts_by_qid(arm1_path) if arm1_path and arm1_path.exists() else {}
    arm2 = load_rollouts_by_qid(arm2_path)

    qids = sorted(tax_by_qid.keys() & arm0.keys() & arm2.keys())
    if not qids:
        raise ValueError("No overlapping question_ids across control, arm2, and taxonomy.")

    def _arm_stats(rollouts: dict[int, dict[str, Any]]) -> dict[str, Any]:
        total = len(qids)
        correct = sum(1 for q in qids if is_correct_rollout(rollouts[q]))
        no_model = sum(
            1 for q in qids if failure_code_of(rollouts[q]) in {"no_model_output", "unknown_error"}
        )
        return {
            "total": total,
            "correct": correct,
            "accuracy_pct": round(100.0 * correct / total, 2),
            "broken_run_pct": round(100.0 * no_model / total, 2),
        }

    by_category: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"total": 0, "arm0_correct": 0, "arm1_correct": 0, "arm2_correct": 0}
    )
    by_difficulty: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"total": 0, "arm0_correct": 0, "arm1_correct": 0, "arm2_correct": 0}
    )

    fixed_cases: list[dict[str, Any]] = []
    broken_cases: list[dict[str, Any]] = []
    error_mode_counts: dict[str, int] = defaultdict(int)

    for qid in qids:
        meta = tax_by_qid[qid]
        cat = meta["category"]
        diff = meta["difficulty"]
        c0 = is_correct_rollout(arm0[qid])
        c1 = is_correct_rollout(arm1[qid]) if qid in arm1 else False
        c2 = is_correct_rollout(arm2[qid])

        by_category[cat]["total"] += 1
        by_category[cat]["arm0_correct"] += int(c0)
        by_category[cat]["arm1_correct"] += int(c1)
        by_category[cat]["arm2_correct"] += int(c2)

        by_difficulty[diff]["total"] += 1
        by_difficulty[diff]["arm0_correct"] += int(c0)
        by_difficulty[diff]["arm1_correct"] += int(c1)
        by_difficulty[diff]["arm2_correct"] += int(c2)

        q_info = eval_by_qid.get(qid, {})
        gold_sql = q_info.get("SQL") or arm2[qid].get("gt_sql") or ""
        ctrl_sql = extract_sql_from_rollout(arm0[qid])
        treat_sql = extract_sql_from_rollout(arm2[qid])

        if not c0 and c2:
            mode = diagnose_silent_error(ctrl_sql, gold_sql, cat)
            error_mode_counts[mode] += 1
            fixed_cases.append(
                {
                    "question_id": qid,
                    "category": cat,
                    "difficulty": diff,
                    "trap_summary": meta["trap_summary"],
                    "question": q_info.get("question", ""),
                    "silent_error_mode": mode,
                    "control_sql": ctrl_sql,
                    "treatment_sql": treat_sql,
                    "gold_sql": gold_sql,
                }
            )
        elif c0 and not c2:
            broken_cases.append(
                {
                    "question_id": qid,
                    "category": cat,
                    "difficulty": diff,
                    "trap_summary": meta["trap_summary"],
                    "control_sql": ctrl_sql,
                    "treatment_sql": treat_sql,
                }
            )

    summary = {
        "evaluated_questions": len(qids),
        "arms": {
            "arm0_schema_only": _arm_stats(arm0),
            "arm1_auto_compiled": _arm_stats(arm1) if arm1 else None,
            "arm2_certified_ontology": _arm_stats(arm2),
        },
        "delta_arm2_vs_arm0_pts": round(
            _arm_stats(arm2)["accuracy_pct"] - _arm_stats(arm0)["accuracy_pct"], 2
        ),
        "by_category": dict(by_category),
        "by_difficulty": dict(by_difficulty),
        "silent_errors_prevented_counts": dict(error_mode_counts),
        "fixed_count": len(fixed_cases),
        "broken_count": len(broken_cases),
        "top_bug_traces": fixed_cases[:3],
        "broken_cases": broken_cases,
    }
    return summary


def render_markdown_report(summary: dict[str, Any]) -> str:
    a0 = summary["arms"]["arm0_schema_only"]
    a1 = summary["arms"]["arm1_auto_compiled"]
    a2 = summary["arms"]["arm2_certified_ontology"]

    lines = [
        "# ChartSpec 3-Arm Deterministic Evaluation Report",
        "",
        f"Evaluated questions: **{summary['evaluated_questions']}**",
        "",
        "| Arm | Correct | Accuracy | Broken-Run % |",
        "|---|---:|---:|---:|",
        (
            f"| Arm 0: Schema-Only Control | {a0['correct']}/{a0['total']} "
            f"| {a0['accuracy_pct']}% | {a0['broken_run_pct']}% |"
        ),
    ]
    if a1:
        lines.append(
            f"| Arm 1: Stock Auto-Compiled | {a1['correct']}/{a1['total']} "
            f"| {a1['accuracy_pct']}% | {a1['broken_run_pct']}% |"
        )
    lines.extend(
        [
            (
                f"| **Arm 2: Certified Clinical Ontology** "
                f"| **{a2['correct']}/{a2['total']}** "
                f"| **{a2['accuracy_pct']}%** | {a2['broken_run_pct']}% |"
            ),
            "",
            f"**Net Lift (Arm 2 vs Arm 0):** `{summary['delta_arm2_vs_arm0_pts']:+.2f} pts` "
            f"({summary['fixed_count']} fixed, {summary['broken_count']} broken)",
            "",
            "## Breakdown by Silent Clinical Error Category",
            "",
            "| Category | Total | Arm 0 | Arm 1 | Arm 2 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for cat, stats in sorted(summary["by_category"].items()):
        a1_col = str(stats["arm1_correct"]) if a1 else "—"
        lines.append(
            f"| `{cat}` | {stats['total']} | {stats['arm0_correct']} "
            f"| {a1_col} | {stats['arm2_correct']} |"
        )

    lines.extend(["", "## Top Caught Silent Clinical Bugs", ""])
    for idx, trace in enumerate(summary["top_bug_traces"], 1):
        lines.extend(
            [
                (
                    f"### {idx}. Q{trace['question_id']} "
                    f"({trace['category']} — {trace['silent_error_mode']})"
                ),
                f"- **Trap:** {trace['trap_summary']}",
                f"- **Question:** {trace['question']}",
                "```sql",
                f"-- Control SQL (Silent Failure)\n{trace['control_sql']}",
                "```",
                "```sql",
                f"-- Certified Ontology SQL (Passed)\n{trace['treatment_sql']}",
                "```",
                "",
            ]
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control", type=Path, required=True)
    parser.add_argument("--arm1", type=Path, default=None)
    parser.add_argument("--arm2", type=Path, required=True)
    parser.add_argument("--taxonomy", type=Path, default=TAXONOMY_PATH)
    parser.add_argument(
        "--evaluation",
        type=Path,
        default=ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical" / "evaluation.json",
    )
    parser.add_argument("--out-dir", type=Path, default=ROOT_DIR / "eval" / "results")
    args = parser.parse_args()

    summary = analyze_three_arms(
        control_path=args.control,
        arm1_path=args.arm1,
        arm2_path=args.arm2,
        taxonomy_path=args.taxonomy,
        evaluation_path=args.evaluation,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "silent_error_report.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    (args.out_dir / "silent_error_report.md").write_text(
        render_markdown_report(summary), encoding="utf-8"
    )
    print(f"Wrote eval reports to {args.out_dir}")


if __name__ == "__main__":
    main()
