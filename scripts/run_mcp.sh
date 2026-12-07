#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ -f "${ROOT_DIR}/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "${ROOT_DIR}/.env"
  set +a
fi

export AUTO_ONTOLOGY_API_URL="${APP_URL:-http://localhost:3000}"
export AUTO_ONTOLOGY_MCP_PUBLIC_URL="${AUTO_ONTOLOGY_MCP_PUBLIC_URL:-http://localhost:3003}"

MCP_SOURCE="${ROOT_DIR}/vendor/auto-ontology/mcp"
if [ ! -d "${MCP_SOURCE}" ]; then
  MCP_SOURCE="git+https://github.com/NVIDIA/auto-ontology.git#subdirectory=mcp"
fi

echo "Starting auto-ontology-mcp -> API=${AUTO_ONTOLOGY_API_URL} PUBLIC=${AUTO_ONTOLOGY_MCP_PUBLIC_URL}/mcp"
exec uvx --from "${MCP_SOURCE}" auto-ontology-mcp
