#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# setup-secrets.sh — Populate Koyeb secrets from a .env file
# =============================================================================
# Usage:
#   ./scripts/setup-secrets.sh                       # uses .env.production
#   ./scripts/setup-secrets.sh path/to/.env.custom   # custom env file
#   ./scripts/setup-secrets.sh --dry-run             # show what would be set
#
# Each KEY=VALUE pair in the file becomes a Koyeb secret that can be
# referenced in deploy.sh as @KEY.
# =============================================================================

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(dirname "$SCRIPT_DIR")"

DRY_RUN=false
ENV_FILE=""

for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
    *)         ENV_FILE="$arg" ;;
  esac
done

if [[ -z "$ENV_FILE" ]]; then
  ENV_FILE="$DEPLOY_DIR/.env.production"
fi

if [[ ! -f "$ENV_FILE" ]]; then
  err "Environment file not found: $ENV_FILE"
  err "Copy .env.template to .env.production and fill in values first."
  exit 1
fi

if ! command -v koyeb &>/dev/null; then
  err "koyeb CLI not found. Install: curl -fsSL https://raw.githubusercontent.com/koyeb/koyeb-cli/master/install.sh | bash"
  exit 1
fi

info "Reading secrets from: $ENV_FILE"
echo ""

created=0
skipped=0
errors=0

while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%%#*}"
  line="$(echo "$line" | xargs 2>/dev/null || true)"

  [[ -z "$line" ]] && continue
  [[ "$line" != *=* ]] && continue

  key="${line%%=*}"
  value="${line#*=}"

  key="$(echo "$key" | xargs)"
  value="$(echo "$value" | sed 's/^["'"'"']//;s/["'"'"']$//')"

  if [[ -z "$key" ]]; then
    continue
  fi

  if [[ -z "$value" ]]; then
    warn "Skipping $key (empty value)"
    skipped=$((skipped + 1))
    continue
  fi

  if $DRY_RUN; then
    if [[ ${#value} -gt 8 ]]; then
      echo "  [DRY-RUN] $key = ${value:0:4}****${value: -4}"
    else
      echo "  [DRY-RUN] $key = ****"
    fi
    created=$((created + 1))
  else
    if koyeb secrets create "$key" --value "$value" 2>/dev/null; then
      ok "Created secret: $key"
      created=$((created + 1))
    elif koyeb secrets update "$key" --value "$value" 2>/dev/null; then
      ok "Updated secret: $key"
      created=$((created + 1))
    else
      err "Failed to set secret: $key"
      errors=$((errors + 1))
    fi
  fi
done < "$ENV_FILE"

echo ""
echo "============================================"
echo "  Secrets processed: $((created + skipped + errors))"
echo "  Created/Updated:   $created"
echo "  Skipped (empty):   $skipped"
echo "  Errors:            $errors"
echo "============================================"

if [[ $errors -gt 0 ]]; then
  exit 1
fi
