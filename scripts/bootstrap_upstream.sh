#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR_DIR="${ROOT_DIR}/vendor"
UPDATE_FLAG="${1:-}"

mkdir -p "${VENDOR_DIR}"

sync_repo() {
  local name="$1"
  local url="$2"
  local target="${VENDOR_DIR}/${name}"

  if [ -d "${target}/.git" ]; then
    if [ "${UPDATE_FLAG}" = "--update" ]; then
      echo "Updating ${name}..."
      git -C "${target}" pull --ff-only
    else
      echo "${name} already cloned at ${target}"
    fi
  else
    echo "Cloning ${url} -> ${target}..."
    git clone "${url}" "${target}"
  fi

  local sha
  sha="$(git -C "${target}" rev-parse --short HEAD)"
  echo "  ${name} HEAD: ${sha}"
}

sync_repo "auto-ontology" "https://github.com/NVIDIA/auto-ontology.git"
sync_repo "auto-ontology-eval" "https://github.com/NVIDIA/auto-ontology-eval.git"

if [ ! -f "${ROOT_DIR}/.env" ]; then
  echo ""
  echo "Next step: create .env from .env.example and add your API key(s):"
  echo "  cp .env.example .env"
fi
