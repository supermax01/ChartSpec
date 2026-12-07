"""Live Postgres verifier for all 75 gold SQL queries in mimic_icu_clinical."""

from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

import psycopg
import sqlglot
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATASET_DIR = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical"


def _default_db_url() -> str:
    env_path = ROOT_DIR / ".env"
    fallback_path = ROOT_DIR / ".env.example"
    cfg = {
        **(dotenv_values(fallback_path) if fallback_path.exists() else {}),
        **(dotenv_values(env_path) if env_path.exists() else {}),
    }
    user = os.environ.get("POSTGRES_USER") or cfg.get("POSTGRES_USER") or "postgres"
    password = (
        os.environ.get("POSTGRES_PASSWORD")
        or cfg.get("POSTGRES_PASSWORD")
        or "chartspec-dev-password"
    )
    port = os.environ.get("POSTGRES_PORT") or cfg.get("POSTGRES_PORT") or "5432"
    db_name = (
        os.environ.get("CLINICAL_DB_NAME")
        or cfg.get("CLINICAL_DB_NAME")
        or "chartspec_clinical"
    )
    return f"postgresql://{user}:{password}@localhost:{port}/{db_name}"


def verify_all_gold_sql(
    dataset_dir: Path = DATASET_DIR,
    db_url: str | None = None,
    *,
    max_ms: float = 2000.0,
    write_output: bool = True,
) -> dict[str, Any]:
    eval_items = json.loads((dataset_dir / "evaluation.json").read_text(encoding="utf-8"))
    tax_items = json.loads((dataset_dir / "question_taxonomy.json").read_text(encoding="utf-8"))

    assert len(eval_items) == 75, f"Expected 75 questions, got {len(eval_items)}"
    assert len(tax_items) == 75, f"Expected 75 taxonomy rows, got {len(tax_items)}"
    diff_counts = Counter(x["difficulty"] for x in eval_items)
    cat_counts = Counter(x["category"] for x in tax_items)
    assert diff_counts == {"simple": 20, "moderate": 30, "hard": 25}, diff_counts
    assert len(cat_counts) == 5 and all(v == 15 for v in cat_counts.values()), cat_counts

    url = db_url or _default_db_url()
    records: list[dict[str, Any]] = []
    max_observed_ms = 0.0

    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute("SET statement_timeout = 5000;")
        for item in eval_items:
            qid = item["question_id"]
            sql = item["SQL"]
            parsed = sqlglot.parse_one(sql, read="postgres")
            assert parsed is not None, f"Q{qid} failed sqlglot parse"

            t0 = time.perf_counter()
            cur.execute(sql)
            rows = cur.fetchall()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            max_observed_ms = max(max_observed_ms, elapsed_ms)

            if not rows:
                raise AssertionError(f"Q{qid} returned 0 rows: {item['question']}")
            if elapsed_ms > max_ms:
                raise AssertionError(f"Q{qid} took {elapsed_ms}ms > {max_ms}ms limit")

            records.append(
                {
                    "question_id": qid,
                    "row_count": len(rows),
                    "elapsed_ms": elapsed_ms,
                    "sample_row": [str(v) for v in rows[0]],
                }
            )

    summary = {
        "total_verified": len(records),
        "difficulty_counts": dict(diff_counts),
        "category_counts": dict(cat_counts),
        "max_elapsed_ms": max_observed_ms,
        "results": records,
    }
    if write_output:
        out_path = dataset_dir / "gold_verification.json"
        out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, default=DATASET_DIR)
    parser.add_argument("--db-url", default=_default_db_url())
    parser.add_argument(
        "--no-write",
        action="store_true",
        help="Verify live SQL execution without modifying gold_verification.json.",
    )
    args = parser.parse_args()

    summary = verify_all_gold_sql(
        args.dataset_dir,
        args.db_url,
        write_output=not args.no_write,
    )
    print(
        f"Verified {summary['total_verified']}/75 gold SQL queries "
        f"(max runtime: {summary['max_elapsed_ms']} ms)."
    )


if __name__ == "__main__":
    main()
