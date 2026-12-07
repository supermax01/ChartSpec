#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVAL_DIR="${ROOT_DIR}/vendor/auto-ontology-eval"
OUT_DIR="${ROOT_DIR}/eval/results"
LIMIT_ARGS=()
STOCK_SKIP_ARGS=()

for arg in "$@"; do
  case "${arg}" in
    --smoke)
      LIMIT_ARGS=(--limit 10)
      OUT_DIR="${ROOT_DIR}/eval/results/smoke"
      ;;
    --skip-stock-compile)
      STOCK_SKIP_ARGS=(--skip-ingest --skip-semantic)
      ;;
    *)
      echo "Unknown argument: ${arg}" >&2
      echo "Usage: $0 [--smoke] [--skip-stock-compile]" >&2
      exit 1
      ;;
  esac
done

if [ ! -f "${ROOT_DIR}/.env" ]; then
  echo "ERROR: ${ROOT_DIR}/.env not found. Copy .env.example to .env and add your API key(s)."
  exit 1
fi

mkdir -p "${OUT_DIR}"

echo "1) Installing mimic_icu_clinical (stock-only mode for fair Arm 1 baseline)..."
uv run python "${ROOT_DIR}/scripts/install_eval_dataset.py" --stock-only

echo "2) Generating host-compatible ${EVAL_DIR}/.env and syncing environment..."
uv run python -c "
import re
from pathlib import Path
src = Path('${ROOT_DIR}/.env').read_text(encoding='utf-8')
pg_port = '5432'
for raw in src.splitlines():
    if raw.startswith('POSTGRES_PORT='):
        val = raw.split('=', 1)[1].strip()
        if val:
            pg_port = val
lines = []
has_gym_model = False
has_gym_url = False
for line in src.splitlines():
    if line.startswith('POSTGRES_HOST='):
        line = 'POSTGRES_HOST=localhost'
    elif line.startswith('CONNECTION_STRINGS='):
        line = re.sub(r'@(?:postgres|localhost):\d+/', f'@localhost:{pg_port}/', line)
    elif '_ENDPOINT=' in line:
        line = line.replace('http://model-gateway:4000', 'http://localhost:4000')
    elif line.startswith('GYM_MODEL='):
        has_gym_model = True
    elif line.startswith('GYM_MODEL_URL='):
        line = line.replace('http://model-gateway:4000', 'http://localhost:4000')
        has_gym_url = True
    lines.append(line)
if not has_gym_model:
    lines.append('GYM_MODEL=aws/anthropic/claude-sonnet-5-5')
if not has_gym_url:
    lines.append('GYM_MODEL_URL=http://localhost:4000/v1')
Path('${EVAL_DIR}/.env').write_text('\n'.join(lines) + '\n', encoding='utf-8')
"
(cd "${EVAL_DIR}" && uv sync)

echo "2b) Pre-building NeMo Gym server virtualenvs..."
bash "${ROOT_DIR}/scripts/prepare_gym_venvs.sh"

echo "3) Running Arm 0 (Control) + Arm 1 (Stock Auto-Compiled)..."
(cd "${EVAL_DIR}" && uv run python main.py \
  --database-name mimic_icu_clinical \
  --skip-migrate \
  "${STOCK_SKIP_ARGS[@]}" \
  --eval-workers 3 \
  --run-dir "${OUT_DIR}/arm1_auto_compiled" \
  "${LIMIT_ARGS[@]}")

echo "4) Applying Clinician-Certified Clinical Ontology Pack & exporting Ossie YAML..."
uv run python "${ROOT_DIR}/scripts/install_eval_dataset.py"
uv run python "${ROOT_DIR}/scripts/apply_clinical_ontology.py" --run-probes
uv run python "${ROOT_DIR}/scripts/export_ontology_artifacts.py"

echo "5) Running Arm 2 (Certified Clinical Ontology, reusing Control Arm 0)..."
mkdir -p "${OUT_DIR}/arm2_certified"
rm -rf "${OUT_DIR}/arm2_certified/control"
cp -R "${OUT_DIR}/arm1_auto_compiled/control" "${OUT_DIR}/arm2_certified/control"
(cd "${EVAL_DIR}" && uv run python main.py \
  --database-name mimic_icu_clinical \
  --skip-migrate \
  --skip-ingest \
  --skip-semantic \
  --reuse-control \
  --eval-workers 3 \
  --run-dir "${OUT_DIR}/arm2_certified" \
  "${LIMIT_ARGS[@]}")

echo "6) Running upstream compare + Silent Clinical Error Taxonomy..."
CONTROL_ROLLOUT="${OUT_DIR}/arm1_auto_compiled/control/mimic_icu_clinical.jsonl"
ARM1_ROLLOUT="${OUT_DIR}/arm1_auto_compiled/treatment/mimic_icu_clinical.jsonl"
ARM2_ROLLOUT="${OUT_DIR}/arm2_certified/treatment/mimic_icu_clinical.jsonl"

(cd "${EVAL_DIR}" && uv run python -m ontology_sql_eval.gym.compare \
  --control "${CONTROL_ROLLOUT}" \
  --treatment "${ARM1_ROLLOUT}") | tee "${OUT_DIR}/compare_arm0_vs_arm1.txt"

(cd "${EVAL_DIR}" && uv run python -m ontology_sql_eval.gym.compare \
  --control "${CONTROL_ROLLOUT}" \
  --treatment "${ARM2_ROLLOUT}") | tee "${OUT_DIR}/compare_arm0_vs_arm2.txt"

uv run python -m chartspec.eval.classify_silent_errors \
  --control "${CONTROL_ROLLOUT}" \
  --arm1 "${ARM1_ROLLOUT}" \
  --arm2 "${ARM2_ROLLOUT}" \
  --out-dir "${OUT_DIR}"

echo "Done! Results written to ${OUT_DIR}"
