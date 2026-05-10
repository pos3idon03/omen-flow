#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# run-migrations.sh — Apply consolidated schema to Supabase PostgreSQL
# =============================================================================
# Usage:
#   ./scripts/run-migrations.sh                         # apply schema
#   ./scripts/run-migrations.sh --dry-run               # show what would run
#   SUPABASE_DB_URL='postgresql://...' ./scripts/run-migrations.sh
#
# Reads SUPABASE_DB_URL from environment or from .env.production in the
# deployment directory. Requires psql to be installed.
# =============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(dirname "$SCRIPT_DIR")"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

DRY_RUN=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
  esac
done

# ---------------------------------------------------------------------------
# Resolve SUPABASE_DB_URL
# ---------------------------------------------------------------------------
if [[ -z "${SUPABASE_DB_URL:-}" ]]; then
  ENV_FILE="$DEPLOY_DIR/.env.production"
  if [[ -f "$ENV_FILE" ]]; then
    val=$(grep '^SUPABASE_DB_URL=' "$ENV_FILE" | head -1 | cut -d= -f2-)
    if [[ -n "$val" ]]; then
      export SUPABASE_DB_URL="$val"
      info "Loaded SUPABASE_DB_URL from $ENV_FILE"
    fi
  fi
fi

if [[ -z "${SUPABASE_DB_URL:-}" ]]; then
  err "SUPABASE_DB_URL is not set. Export it or add it to .env.production."
  exit 1
fi

if ! command -v psql &>/dev/null; then
  err "psql not found. Install: sudo apt install postgresql-client -y"
  exit 1
fi

# ---------------------------------------------------------------------------
# Schema files (order matters: auth_gateway first, then backend)
# ---------------------------------------------------------------------------
SCHEMA_FILES=(
  "$SCRIPT_DIR/schema_auth_gateway.sql"
  "$SCRIPT_DIR/schema_backend.sql"
)

# ---------------------------------------------------------------------------
# Apply a schema file
# ---------------------------------------------------------------------------
apply_schema() {
  local sql_file="$1"
  local label
  label=$(basename "$sql_file")

  if [[ ! -f "$sql_file" ]]; then
    err "Schema file not found: $sql_file"
    return 1
  fi

  if $DRY_RUN; then
    echo "  [DRY-RUN] Would apply: $label"
    return 0
  fi

  info "Applying $label ..."
  local output
  if output=$(psql "$SUPABASE_DB_URL" --set ON_ERROR_STOP=1 -q -f "$sql_file" 2>&1); then
    ok "Applied: $label"
  else
    err "Failed: $label"
    echo "$output" | head -20 >&2
    return 1
  fi
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
total_errors=0

for schema_file in "${SCHEMA_FILES[@]}"; do
  apply_schema "$schema_file" || total_errors=$((total_errors + 1))
done

echo ""
echo "============================================"
if [[ $total_errors -gt 0 ]]; then
  err "Schema application failed. Check output above."
  exit 1
else
  if ! $DRY_RUN; then
    info "Notifying PostgREST to reload schema cache..."
    psql "$SUPABASE_DB_URL" -q -c "NOTIFY pgrst, 'reload schema';" 2>/dev/null || true
  fi
  ok "All schema files applied successfully."
fi
echo "============================================"
