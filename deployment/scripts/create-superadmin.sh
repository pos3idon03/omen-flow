#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# create-superadmin.sh — Create a SuperAdmin user in production via Supabase
# =============================================================================
# Usage:
#   ./scripts/create-superadmin.sh
#   ./scripts/create-superadmin.sh --email admin@example.com
#   SUPABASE_DB_URL='postgresql://...' SUPABASE_SERVICE_ROLE_KEY='...' \
#       ./scripts/create-superadmin.sh --email admin@example.com
#
# Reads SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, and SUPABASE_DB_URL from
# environment or from .env.production in the deployment directory.
# Requires: curl, psql, jq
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

EMAIL=""
for arg in "$@"; do
  case "$arg" in
    --email=*) EMAIL="${arg#*=}" ;;
    --email)   shift_next=true ;;
    *)
      if [[ "${shift_next:-}" == "true" ]]; then
        EMAIL="$arg"
        shift_next=false
      fi
      ;;
  esac
done

# ---------------------------------------------------------------------------
# Load variables from .env.production if not already set
# ---------------------------------------------------------------------------
load_env_var() {
  local var_name="$1"
  if [[ -z "${!var_name:-}" ]]; then
    local env_file="$DEPLOY_DIR/.env.production"
    if [[ -f "$env_file" ]]; then
      local val
      val=$(grep "^${var_name}=" "$env_file" | head -1 | cut -d= -f2-)
      if [[ -n "$val" ]]; then
        export "$var_name=$val"
        info "Loaded $var_name from $env_file"
      fi
    fi
  fi
}

load_env_var SUPABASE_URL
load_env_var SUPABASE_SERVICE_ROLE_KEY
load_env_var SUPABASE_DB_URL

if [[ -z "${SUPABASE_URL:-}" ]]; then
  err "SUPABASE_URL is not set. Export it or add it to .env.production."
  exit 1
fi
if [[ -z "${SUPABASE_SERVICE_ROLE_KEY:-}" ]]; then
  err "SUPABASE_SERVICE_ROLE_KEY is not set. Export it or add it to .env.production."
  exit 1
fi
if [[ -z "${SUPABASE_DB_URL:-}" ]]; then
  err "SUPABASE_DB_URL is not set. Export it or add it to .env.production."
  exit 1
fi

for cmd in curl psql jq; do
  if ! command -v "$cmd" &>/dev/null; then
    err "$cmd not found. Install it before running this script."
    exit 1
  fi
done

# ---------------------------------------------------------------------------
# Prompt for credentials interactively if not provided
# ---------------------------------------------------------------------------
if [[ -z "$EMAIL" ]]; then
  read -rp "$(echo -e "${CYAN}Email:${NC} ")" EMAIL
fi
if [[ -z "$EMAIL" ]]; then
  err "Email is required."
  exit 1
fi

read -rsp "$(echo -e "${CYAN}Password:${NC} ")" PASSWORD
echo ""
if [[ -z "$PASSWORD" ]]; then
  err "Password is required."
  exit 1
fi

read -rp "$(echo -e "${CYAN}Username (leave blank to derive from email):${NC} ")" USERNAME
if [[ -z "$USERNAME" ]]; then
  USERNAME="${EMAIL%%@*}"
fi

# ---------------------------------------------------------------------------
# Step 1: Create user via Supabase Admin API
# ---------------------------------------------------------------------------
info "Creating user $EMAIL via Supabase Admin API..."

RESPONSE=$(curl -sS -w "\n%{http_code}" \
  "${SUPABASE_URL}/auth/v1/admin/users" \
  -H "Authorization: Bearer ${SUPABASE_SERVICE_ROLE_KEY}" \
  -H "apikey: ${SUPABASE_SERVICE_ROLE_KEY}" \
  -H "Content-Type: application/json" \
  -d "$(jq -n \
    --arg email "$EMAIL" \
    --arg password "$PASSWORD" \
    --arg username "$USERNAME" \
    '{
      email: $email,
      password: $password,
      email_confirm: true,
      user_metadata: { username: $username }
    }')")

HTTP_CODE=$(echo "$RESPONSE" | tail -1)
BODY=$(echo "$RESPONSE" | sed '$d')

if [[ "$HTTP_CODE" -ge 200 && "$HTTP_CODE" -lt 300 ]]; then
  USER_ID=$(echo "$BODY" | jq -r '.id')
  ok "User created: $EMAIL (id: $USER_ID)"
elif echo "$BODY" | jq -e '.msg // .message // .error_description' 2>/dev/null | grep -qi "already.*registered\|already.*exists\|duplicate"; then
  warn "User $EMAIL already exists in Supabase Auth. Looking up existing user..."
  USER_ID=$(psql "$SUPABASE_DB_URL" -tAc "SELECT id FROM auth.users WHERE email = '$(echo "$EMAIL" | sed "s/'/''/g")';")
  if [[ -z "$USER_ID" ]]; then
    err "Could not find existing user $EMAIL in the database."
    exit 1
  fi
  ok "Found existing user: $EMAIL (id: $USER_ID)"
else
  err "Supabase API returned HTTP $HTTP_CODE:"
  echo "$BODY" | jq . 2>/dev/null || echo "$BODY"
  exit 1
fi

# ---------------------------------------------------------------------------
# Step 2: Assign SuperAdmin platform role
# ---------------------------------------------------------------------------
info "Assigning SuperAdmin platform role..."

ROLE_RESULT=$(psql "$SUPABASE_DB_URL" --set ON_ERROR_STOP=1 -tAc "
  INSERT INTO auth_gateway.platform_role_assignments (user_id, role)
  VALUES ('${USER_ID}', 'SuperAdmin'::auth_gateway.platform_role_type)
  ON CONFLICT (user_id) DO UPDATE SET role = 'SuperAdmin'::auth_gateway.platform_role_type
  RETURNING id;
")

if [[ -n "$ROLE_RESULT" ]]; then
  ok "SuperAdmin role assigned (assignment id: $ROLE_RESULT)"
else
  err "Failed to assign platform role. Check database connectivity and schema."
  exit 1
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
echo ""
echo "============================================"
ok "SuperAdmin user ready"
echo -e "  Email:    ${GREEN}$EMAIL${NC}"
echo -e "  Username: ${GREEN}$USERNAME${NC}"
echo -e "  User ID:  ${GREEN}$USER_ID${NC}"
echo -e "  Role:     ${GREEN}SuperAdmin${NC}"
echo "============================================"
