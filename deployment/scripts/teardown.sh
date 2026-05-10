#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# teardown.sh — Delete Koyeb services and applications for Omen Flow
# =============================================================================
# Usage:
#   ./scripts/teardown.sh              # tear down ALL apps (interactive)
#   ./scripts/teardown.sh --force      # skip confirmation
#   ./scripts/teardown.sh --backend    # tear down backend app only
#   ./scripts/teardown.sh --frontend   # tear down all frontend apps
#   ./scripts/teardown.sh --builder    # tear down builder frontend app
#   ./scripts/teardown.sh --chat       # tear down chat frontend app
#   ./scripts/teardown.sh --phoenix    # tear down phoenix app
#   ./scripts/teardown.sh --nango      # tear down nango app
#   ./scripts/teardown.sh --list       # list services per app
#   ./scripts/teardown.sh --delete-secrets  # also delete Koyeb secrets
#
# Required env vars (or defaults):
#   KOYEB_APP            — Backend app name        (default: omen-flow)
#   KOYEB_BUILDER_APP    — Builder frontend app    (default: omen-flow-builder)
#   KOYEB_CHAT_APP       — Chat frontend app       (default: omen-flow-chat)
#   KOYEB_PHOENIX_APP    — Phoenix observability   (default: omen-flow-phoenix)
#   KOYEB_NANGO_APP      — Nango integrations      (default: omen-flow-nango)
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

KOYEB_APP="${KOYEB_APP:-omen-flow}"
KOYEB_BUILDER_APP="${KOYEB_BUILDER_APP:-omen-flow-builder}"
KOYEB_CHAT_APP="${KOYEB_CHAT_APP:-omen-flow-chat}"
KOYEB_PHOENIX_APP="${KOYEB_PHOENIX_APP:-omen-flow-phoenix}"
KOYEB_NANGO_APP="${KOYEB_NANGO_APP:-omen-flow-nango}"

FORCE=false
DELETE_SECRETS=false
TARGET=""

BACKEND_SERVICES=(
  auth-gateway
  workflow-builder-backend
  workflow-worker
  documents-reader
  redis
  mcp-drawio
  mcp-firecrawl
  mcp-playwright
  mcp-mydata
  mcp-excel
  mcp-markitdown
  sandbox-service
)

BUILDER_SERVICES=(workflow-builder-frontend)
CHAT_SERVICES=(chat-frontend)
PHOENIX_SERVICES=(phoenix)
NANGO_SERVICES=(nango-server)

# ---------------------------------------------------------------------------
# Parse arguments
# ---------------------------------------------------------------------------
for arg in "$@"; do
  case "$arg" in
    --force)          FORCE=true ;;
    --delete-secrets) DELETE_SECRETS=true ;;
    --list)           TARGET="list" ;;
    --backend)        TARGET="backend" ;;
    --frontend)       TARGET="frontend" ;;
    --builder)        TARGET="builder" ;;
    --chat)           TARGET="chat" ;;
    --phoenix)        TARGET="phoenix" ;;
    --nango)          TARGET="nango" ;;
    *)                err "Unknown argument: $arg"; exit 1 ;;
  esac
done

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------
if ! command -v koyeb &>/dev/null; then
  err "koyeb CLI not found. Install: curl -fsSL https://raw.githubusercontent.com/koyeb/koyeb-cli/master/install.sh | bash"
  exit 1
fi

# ---------------------------------------------------------------------------
# List mode
# ---------------------------------------------------------------------------
if [[ "$TARGET" == "list" ]]; then
  echo "Backend services (app: $KOYEB_APP):"
  for svc in "${BACKEND_SERVICES[@]}"; do echo "  - $svc"; done
  echo ""
  echo "Builder frontend (app: $KOYEB_BUILDER_APP):"
  for svc in "${BUILDER_SERVICES[@]}"; do echo "  - $svc"; done
  echo ""
  echo "Chat frontend (app: $KOYEB_CHAT_APP):"
  for svc in "${CHAT_SERVICES[@]}"; do echo "  - $svc"; done
  echo ""
  echo "Phoenix observability (app: $KOYEB_PHOENIX_APP):"
  for svc in "${PHOENIX_SERVICES[@]}"; do echo "  - $svc"; done
  echo ""
  echo "Nango integrations (app: $KOYEB_NANGO_APP):"
  for svc in "${NANGO_SERVICES[@]}"; do echo "  - $svc"; done
  exit 0
fi

# ---------------------------------------------------------------------------
# Resolve which apps/services to tear down
# ---------------------------------------------------------------------------
declare -A APP_SERVICES

case "$TARGET" in
  backend)
    APP_SERVICES["$KOYEB_APP"]="${BACKEND_SERVICES[*]}"
    ;;
  frontend)
    APP_SERVICES["$KOYEB_BUILDER_APP"]="${BUILDER_SERVICES[*]}"
    APP_SERVICES["$KOYEB_CHAT_APP"]="${CHAT_SERVICES[*]}"
    APP_SERVICES["$KOYEB_PHOENIX_APP"]="${PHOENIX_SERVICES[*]}"
    APP_SERVICES["$KOYEB_NANGO_APP"]="${NANGO_SERVICES[*]}"
    ;;
  builder)
    APP_SERVICES["$KOYEB_BUILDER_APP"]="${BUILDER_SERVICES[*]}"
    ;;
  chat)
    APP_SERVICES["$KOYEB_CHAT_APP"]="${CHAT_SERVICES[*]}"
    ;;
  phoenix)
    APP_SERVICES["$KOYEB_PHOENIX_APP"]="${PHOENIX_SERVICES[*]}"
    ;;
  nango)
    APP_SERVICES["$KOYEB_NANGO_APP"]="${NANGO_SERVICES[*]}"
    ;;
  *)
    APP_SERVICES["$KOYEB_APP"]="${BACKEND_SERVICES[*]}"
    APP_SERVICES["$KOYEB_BUILDER_APP"]="${BUILDER_SERVICES[*]}"
    APP_SERVICES["$KOYEB_CHAT_APP"]="${CHAT_SERVICES[*]}"
    APP_SERVICES["$KOYEB_PHOENIX_APP"]="${PHOENIX_SERVICES[*]}"
    APP_SERVICES["$KOYEB_NANGO_APP"]="${NANGO_SERVICES[*]}"
    ;;
esac

# ---------------------------------------------------------------------------
# Confirmation
# ---------------------------------------------------------------------------
echo ""
echo -e "${RED}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${RED}║  WARNING: This will destroy services and Koyeb applications ║${NC}"
echo -e "${RED}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""

for app in "${!APP_SERVICES[@]}"; do
  echo -e "  ${CYAN}App: ${app}${NC}"
  read -ra svcs <<< "${APP_SERVICES[$app]}"
  for svc in "${svcs[@]}"; do
    echo "    - $svc"
  done
done
echo ""

if ! $FORCE; then
  read -rp "Type YES to confirm deletion: " confirm
  if [[ "$confirm" != "YES" ]]; then
    info "Aborted."
    exit 0
  fi
fi

# ---------------------------------------------------------------------------
# Delete services per app, then delete the app itself
# ---------------------------------------------------------------------------
total_deleted=0
total_skipped=0
apps_deleted=0

for app in "${!APP_SERVICES[@]}"; do
  echo ""
  info "Processing app: $app"

  if ! koyeb apps get "$app" &>/dev/null; then
    warn "App '$app' not found — skipping."
    continue
  fi

  read -ra svcs <<< "${APP_SERVICES[$app]}"
  for svc in "${svcs[@]}"; do
    if koyeb services get "$svc" --app "$app" &>/dev/null; then
      info "Deleting service: $svc (app=$app)"
      if koyeb services delete "$svc" --app "$app" --yes; then
        ok "Deleted: $svc"
        ((total_deleted++))
      else
        warn "Failed to delete: $svc"
      fi
    else
      ((total_skipped++))
    fi
  done

  info "Waiting for services to drain in $app..."
  sleep 5

  info "Deleting app: $app"
  if koyeb apps delete "$app" --yes 2>/dev/null; then
    ok "App '$app' deleted"
    ((apps_deleted++))
  else
    warn "Could not delete app '$app' (may still have resources). Try: koyeb apps delete $app"
  fi
done

# ---------------------------------------------------------------------------
# Optionally delete secrets
# ---------------------------------------------------------------------------
if $DELETE_SECRETS; then
  echo ""
  info "Deleting Koyeb secrets..."
  secrets=$(koyeb secrets list -o json 2>/dev/null | python3 -c "
import sys, json
data = json.load(sys.stdin)
for s in data:
    print(s.get('name', ''))
" 2>/dev/null || true)

  if [[ -n "$secrets" ]]; then
    while IFS= read -r secret_name; do
      [[ -z "$secret_name" ]] && continue
      if koyeb secrets delete "$secret_name" 2>/dev/null; then
        ok "Secret deleted: $secret_name"
      else
        warn "Failed to delete secret: $secret_name"
      fi
    done <<< "$secrets"
  else
    info "No secrets found."
  fi
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo "============================================"
echo "  Services deleted : $total_deleted"
echo "  Services skipped : $total_skipped (not found)"
echo "  Apps deleted     : $apps_deleted"
echo "============================================"
echo ""

if ! $DELETE_SECRETS; then
  warn "Koyeb secrets were NOT deleted."
  warn "To also remove secrets, re-run with --delete-secrets"
fi
