#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
if [[ -s "$NVM_DIR/nvm.sh" ]]; then
  # shellcheck disable=SC1091
  source "$NVM_DIR/nvm.sh"
  nvm use 24 >/dev/null 2>&1 || true
fi
command -v npx >/dev/null 2>&1 || { echo "npx not found: install Node.js 24" >&2; exit 1; }

if [[ -n "${MAS_FILESYSTEM_ROOT:-}" ]]; then
  cd "$MAS_FILESYSTEM_ROOT"
  exec npx -y @modelcontextprotocol/server-filesystem@2.3.0 \
    --confine-roots "$MAS_FILESYSTEM_ROOT"
fi

cd "$ROOT"
exec npx -y \
  @modelcontextprotocol/server-filesystem@2.3.0 \
  --confine-roots \
  "$ROOT/mcp_workspace" \
  "$ROOT/src" \
  "$ROOT/tests"
