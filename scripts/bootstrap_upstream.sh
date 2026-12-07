#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR_DIR="${ROOT_DIR}/vendor"
UPDATE_FLAG="${1:-}"

# Pinned tested upstream commits (override via env or pass --latest for upstream HEAD)
AUTO_ONTOLOGY_SHA="${AUTO_ONTOLOGY_SHA:-672513177d4b1f77e0ab6c8da2f2a34f6ff07835}"
AUTO_ONTOLOGY_EVAL_SHA="${AUTO_ONTOLOGY_EVAL_SHA:-871bb9244ae8efc57a950721e4496dbb4c3adbb5}"

mkdir -p "${VENDOR_DIR}"

sync_repo() {
  local name="$1"
  local url="$2"
  local pinned_sha="$3"
  local target="${VENDOR_DIR}/${name}"

  if [ -d "${target}/.git" ]; then
    if [ "${UPDATE_FLAG}" = "--update" ] || [ "${UPDATE_FLAG}" = "--latest" ]; then
      echo "Updating ${name} to upstream HEAD..."
      git -C "${target}" fetch --tags origin
      git -C "${target}" pull --ff-only
    else
      local cur_sha
      cur_sha="$(git -C "${target}" rev-parse HEAD)"
      if [[ "${cur_sha}" != "${pinned_sha}"* ]]; then
        echo "Checking out pinned ${name} revision ${pinned_sha:0:8}..."
        git -C "${target}" fetch --tags origin
        git -C "${target}" checkout "${pinned_sha}"
      else
        echo "${name} already at pinned revision (${cur_sha:0:8})"
      fi
    fi
  else
    echo "Cloning ${url} -> ${target}..."
    git clone "${url}" "${target}"
    if [ "${UPDATE_FLAG}" != "--latest" ]; then
      echo "Pinning ${name} to tested revision ${pinned_sha:0:8}..."
      git -C "${target}" checkout "${pinned_sha}"
    fi
  fi

  local sha
  sha="$(git -C "${target}" rev-parse --short HEAD)"
  echo "  ${name} HEAD: ${sha}"
}

sync_repo "auto-ontology" "https://github.com/NVIDIA/auto-ontology.git" "${AUTO_ONTOLOGY_SHA}"
sync_repo "auto-ontology-eval" "https://github.com/NVIDIA/auto-ontology-eval.git" "${AUTO_ONTOLOGY_EVAL_SHA}"

if [ ! -f "${ROOT_DIR}/.env" ]; then
  echo ""
  echo "Next step: create .env from .env.example and add your API key(s):"
  echo "  cp .env.example .env"
fi
