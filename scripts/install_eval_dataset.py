"""Install the ChartSpec mimic_icu_clinical dataset into vendor/auto-ontology-eval."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DATASET_DIR = ROOT_DIR / "eval" / "datasets" / "mimic_icu_clinical"
FROZEN_DDL = ROOT_DIR / "data" / "ddl" / "frozen_control_schema.sql"
EVAL_REPO = ROOT_DIR / "vendor" / "auto-ontology-eval"
TARGET_DATASET_DIR = EVAL_REPO / "datasets" / "mimic_icu_clinical"
TASKS_PY = EVAL_REPO / "ontology_sql_eval" / "gym" / "tasks.py"


def install_dataset(*, stock_only: bool = False) -> None:
    if not EVAL_REPO.exists():
        raise FileNotFoundError(
            f"Missing {EVAL_REPO}. Run ./scripts/bootstrap_upstream.sh first."
        )
    if not FROZEN_DDL.exists():
        raise FileNotFoundError(f"Missing frozen DDL at {FROZEN_DDL}")

    TARGET_DATASET_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC_DATASET_DIR / "evaluation.json", TARGET_DATASET_DIR / "evaluation.json")

    for fname in ("metadata.json", "custom_analyses.json"):
        dst = TARGET_DATASET_DIR / fname
        if stock_only:
            if dst.exists():
                dst.unlink()
        else:
            src = SRC_DATASET_DIR / fname
            if src.exists():
                shutil.copy2(src, dst)

    ddl_dir = TARGET_DATASET_DIR / "ddl"
    ddl_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(FROZEN_DDL, ddl_dir / "frozen_control_schema.sql")

    tasks_text = TASKS_PY.read_text(encoding="utf-8")
    entry = (
        '    "mimic_icu_clinical": '
        'DatasetSpec("mimic_icu_clinical", "postgres", "mimic_icu_clinical"),'
    )
    if '"mimic_icu_clinical":' not in tasks_text:
        anchor = '    "beaverbench": DatasetSpec("beaverbench", "mysql", "beaverbench"),'
        if anchor not in tasks_text:
            raise RuntimeError(f"Could not find DATASETS insertion anchor in {TASKS_PY}")
        updated = tasks_text.replace(anchor, f"{anchor}\n{entry}", 1)
        TASKS_PY.write_text(updated, encoding="utf-8")
        print(f"Registered mimic_icu_clinical in {TASKS_PY}")
    else:
        print(f"mimic_icu_clinical already registered in {TASKS_PY}")

    print(f"Installed dataset & frozen DDL into {TARGET_DATASET_DIR}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stock-only",
        action="store_true",
        help="Install evaluation.json + frozen DDL without curated metadata/custom_analyses.",
    )
    cli_args = parser.parse_args()
    install_dataset(stock_only=cli_args.stock_only)
