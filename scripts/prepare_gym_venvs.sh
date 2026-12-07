#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EVAL_DIR="${ROOT_DIR}/vendor/auto-ontology-eval"
PARENT_PYTHON="${EVAL_DIR}/.venv/bin/python"
MARKER_NAME=".nemo-gym-setup-complete"

if [ ! -x "${PARENT_PYTHON}" ]; then
  echo "ERROR: ${PARENT_PYTHON} not found. Run '(cd vendor/auto-ontology-eval && uv sync)' first." >&2
  exit 1
fi

NEMO_GYM_SPEC="$(
  "${PARENT_PYTHON}" - "${EVAL_DIR}/pyproject.toml" <<'PY'
import sys, tomllib
data = tomllib.load(open(sys.argv[1], "rb"))
for dep in data.get("project", {}).get("dependencies", []):
    if dep.startswith("nemo-gym"):
        print(dep)
        break
PY
)"

if [ -z "${NEMO_GYM_SPEC}" ]; then
  echo "ERROR: Could not find nemo-gym dependency spec in ${EVAL_DIR}/pyproject.toml" >&2
  exit 1
fi

read -r WANT_NEMO_GYM WANT_RAY WANT_OPENAI < <(
  "${PARENT_PYTHON}" - <<'PY'
from importlib.metadata import PackageNotFoundError, version
vals = []
for pkg in ("nemo-gym", "ray", "openai"):
    try:
        vals.append(version(pkg))
    except PackageNotFoundError:
        vals.append("NONE")
print(" ".join(vals))
PY
)

echo "Parent eval env: python=$("${PARENT_PYTHON}" -c 'import sys; print(sys.version.split()[0])') nemo-gym=${WANT_NEMO_GYM} ray=${WANT_RAY} openai=${WANT_OPENAI}"

venv_matches_parent() {
  local venv_dir="$1"
  local py="${venv_dir}/bin/python"
  [ -x "${py}" ] || return 1
  [ -f "${venv_dir}/bin/activate" ] || return 1
  [ -f "${venv_dir}/${MARKER_NAME}" ] || return 1

  local got
  got="$(
    "${py}" - <<'PY' 2>/dev/null || true
from importlib.metadata import PackageNotFoundError, version
vals = []
for pkg in ("nemo-gym", "ray", "openai"):
    try:
        vals.append(version(pkg))
    except PackageNotFoundError:
        vals.append("NONE")
print(" ".join(vals))
PY
  )"
  [ "${got}" = "${WANT_NEMO_GYM} ${WANT_RAY} ${WANT_OPENAI}" ]
}

build_server_venv() {
  local rel_dir="$1"
  local import_check="$2"
  shift 2
  local extra_pkgs=("$@")

  local server_dir="${EVAL_DIR}/${rel_dir}"
  local venv_dir="${server_dir}/.venv"

  if [ ! -d "${server_dir}" ]; then
    echo "ERROR: Server directory not found: ${server_dir}" >&2
    exit 1
  fi

  if venv_matches_parent "${venv_dir}"; then
    echo "OK (cached): ${rel_dir}/.venv"
    return 0
  fi

  echo "Building ${rel_dir}/.venv..."
  rm -rf "${venv_dir}"
  uv venv --seed --python "${PARENT_PYTHON}" "${venv_dir}"

  local install_args=(
    "--python" "${venv_dir}/bin/python"
    "${NEMO_GYM_SPEC}"
    "openai==${WANT_OPENAI}"
  )
  if [ "${WANT_RAY}" != "NONE" ]; then
    install_args+=("ray==${WANT_RAY}")
  fi
  if [ "${#extra_pkgs[@]}" -gt 0 ]; then
    install_args+=("${extra_pkgs[@]}")
  fi

  uv pip install "${install_args[@]}"

  "${venv_dir}/bin/python" -c "${import_check}"

  local got
  got="$(
    "${venv_dir}/bin/python" - <<'PY'
from importlib.metadata import PackageNotFoundError, version
vals = []
for pkg in ("nemo-gym", "ray", "openai"):
    try:
        vals.append(version(pkg))
    except PackageNotFoundError:
        vals.append("NONE")
print(" ".join(vals))
PY
  )"
  if [ "${got}" != "${WANT_NEMO_GYM} ${WANT_RAY} ${WANT_OPENAI}" ]; then
    echo "ERROR: Version mismatch in ${rel_dir}/.venv: got (${got}), expected (${WANT_NEMO_GYM} ${WANT_RAY} ${WANT_OPENAI})" >&2
    exit 1
  fi

  touch "${venv_dir}/${MARKER_NAME}"
  echo "OK (built): ${rel_dir}/.venv"
}

build_server_venv \
  "resources_servers/schema_only_sql" \
  "import nemo_gym, openai, psycopg; print('schema_only_sql imports OK')" \
  "psycopg[binary]" "mysql-connector-python>=26.7.0"

build_server_venv \
  "resources_servers/auto_ontology_sql" \
  "import nemo_gym, openai, auto_ontology; print('auto_ontology_sql imports OK')" \
  "-e" "${EVAL_DIR}"

build_server_venv \
  "responses_api_agents/simple_agent" \
  "import nemo_gym, openai; print('simple_agent imports OK')"

build_server_venv \
  "responses_api_models/inference_provider" \
  "import nemo_gym, openai; print('inference_provider imports OK')"

build_server_venv \
  "environment_servers/legacy_agent" \
  "import nemo_gym, openai; print('legacy_agent imports OK')"

echo "All 5 NeMo Gym server venvs are ready and aligned with parent .venv."
