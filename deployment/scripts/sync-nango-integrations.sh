#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# sync-nango-integrations.sh — Sync Nango integrations from local to production
# =============================================================================
# Reads all configured integrations (OAuth credentials, scopes, etc.) from a
# local Nango instance and replicates them on a remote/production instance.
#
# Usage:
#   ./scripts/sync-nango-integrations.sh
#   ./scripts/sync-nango-integrations.sh --dry-run
#   ./scripts/sync-nango-integrations.sh --target-url https://my-nango.example.com
#
# Prerequisites:
#   - Local Nango running (docker compose up nango-db nango-server)
#   - jq installed
#   - Production NANGO_SECRET_KEY set (in env or .env.production)
#
# Options:
#   --dry-run              Show what would be synced without creating anything
#   --source-url URL       Local Nango API URL (default: http://localhost:3003)
#   --target-url URL       Production Nango API URL
#   --target-key KEY       Production Nango secret key (overrides env/file)
#   --skip-existing        Skip integrations that already exist on target
#   --force                Overwrite integrations that already exist on target
#   --env-name NAME        Nango environment name to sync (default: dev)
#   --env-file FILE        Path to .env.production for reading target config
# =============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(dirname "$SCRIPT_DIR")"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }
bold()  { echo -e "${BOLD}$*${NC}"; }

# ── Defaults ─────────────────────────────────────────────────────────────────

SOURCE_URL="http://localhost:3003"
TARGET_URL="https://omen-flow-nango-omenlabs-d7b231c1.koyeb.app"
TARGET_KEY=""
DRY_RUN=false
SKIP_EXISTING=false
FORCE=false
ENV_FILE="${DEPLOY_DIR}/.env.production"

NANGO_ENV_NAME="dev"
NANGO_DB_CONTAINER="nango-db"
NANGO_DB_USER="${NANGO_DB_USER:-nango}"
NANGO_DB_NAME="${NANGO_DB_NAME:-nango}"

# ── Parse arguments ──────────────────────────────────────────────────────────

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)        DRY_RUN=true;        shift ;;
    --source-url)     SOURCE_URL="$2";     shift 2 ;;
    --target-url)     TARGET_URL="$2";     shift 2 ;;
    --target-key)     TARGET_KEY="$2";     shift 2 ;;
    --skip-existing)  SKIP_EXISTING=true;  shift ;;
    --force)          FORCE=true;          shift ;;
    --env-name)       NANGO_ENV_NAME="$2"; shift 2 ;;
    --env-file)       ENV_FILE="$2";       shift 2 ;;
    -h|--help)
      head -n 27 "$0" | tail -n +3 | sed 's/^# \?//'
      exit 0
      ;;
    *)
      err "Unknown option: $1"
      exit 1
      ;;
  esac
done

# ── Dependency checks ────────────────────────────────────────────────────────

for cmd in jq curl docker; do
  if ! command -v "$cmd" &>/dev/null; then
    err "$cmd is required but not installed."
    exit 1
  fi
done

# ── Resolve source secret key from the local nango-db ────────────────────────

get_local_secret_key() {
  info "Fetching '${NANGO_ENV_NAME}' environment secret key from local nango-db..." >&2
  local key
  key=$(docker exec "$NANGO_DB_CONTAINER" \
    psql -U "$NANGO_DB_USER" -d "$NANGO_DB_NAME" -t -A \
    -c "SELECT secret_key FROM _nango_environments WHERE name = '${NANGO_ENV_NAME}' LIMIT 1" 2>/dev/null) || true

  if [[ -z "$key" ]]; then
    err "Could not retrieve secret key for environment '${NANGO_ENV_NAME}' from nango-db."
    err "Available environments:"
    docker exec "$NANGO_DB_CONTAINER" \
      psql -U "$NANGO_DB_USER" -d "$NANGO_DB_NAME" -t -A \
      -c "SELECT name FROM _nango_environments ORDER BY id" 2>/dev/null | while read -r name; do
      err "  - ${name}"
    done
    exit 1
  fi
  echo "$key"
}

# ── Resolve target secret key ────────────────────────────────────────────────

resolve_target_key() {
  if [[ -n "$TARGET_KEY" ]]; then
    return
  fi

  if [[ -n "${NANGO_SECRET_KEY:-}" ]]; then
    TARGET_KEY="$NANGO_SECRET_KEY"
    return
  fi

  if [[ -f "$ENV_FILE" ]]; then
    local from_file
    from_file=$(grep -E '^NANGO_SECRET_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2-) || true
    if [[ -n "$from_file" ]]; then
      TARGET_KEY="$from_file"
      return
    fi
  fi

  err "No production NANGO_SECRET_KEY found."
  err "Provide it via --target-key, NANGO_SECRET_KEY env var, or in $ENV_FILE"
  exit 1
}

# ── API helpers ──────────────────────────────────────────────────────────────

api_get() {
  local base_url="$1" secret_key="$2" path="$3"
  curl -sf -X GET \
    -H "Authorization: Bearer ${secret_key}" \
    -H "Content-Type: application/json" \
    "${base_url}${path}"
}

api_mutate() {
  local method="$1" base_url="$2" secret_key="$3" path="$4" body="$5"
  local tmp_file http_code response
  tmp_file=$(mktemp)
  http_code=$(curl -s -o "$tmp_file" -w "%{http_code}" \
    -X "$method" \
    -H "Authorization: Bearer ${secret_key}" \
    -H "Content-Type: application/json" \
    -d "$body" \
    "${base_url}${path}")
  response=$(<"$tmp_file")
  rm -f "$tmp_file"

  if [[ "$http_code" -ge 200 && "$http_code" -lt 300 ]]; then
    echo "$response"
    return 0
  else
    echo "$response" >&2
    return 1
  fi
}

# ── Fetch unmasked credentials directly from the local nango-db ──────────────

fetch_credentials_from_db() {
  local unique_key="$1"
  docker exec "$NANGO_DB_CONTAINER" \
    psql -U "$NANGO_DB_USER" -d "$NANGO_DB_NAME" -t -A \
    -c "SELECT json_build_object(
          'client_id',     c.oauth_client_id,
          'client_secret', c.oauth_client_secret,
          'scopes',        c.oauth_scopes
        )
        FROM _nango_configs c
        JOIN _nango_environments e ON e.id = c.environment_id
        WHERE c.unique_key = '${unique_key}'
          AND e.name = '${NANGO_ENV_NAME}'
          AND c.deleted = false
        LIMIT 1" 2>/dev/null || echo "{}"
}

# ── Check if integration exists on target ────────────────────────────────────

integration_exists_on_target() {
  local unique_key="$1"
  local http_code
  http_code=$(curl -s -o /dev/null -w "%{http_code}" \
    -H "Authorization: Bearer ${TARGET_KEY}" \
    "${TARGET_URL}/integrations/${unique_key}")
  [[ "$http_code" == "200" ]]
}

# ── Main logic ───────────────────────────────────────────────────────────────

main() {
  bold "╔══════════════════════════════════════════════════════════╗"
  bold "║        Nango Integration Sync: Local → Production       ║"
  bold "╚══════════════════════════════════════════════════════════╝"
  echo ""

  SOURCE_KEY=$(get_local_secret_key)
  ok "Local secret key retrieved"

  resolve_target_key
  ok "Production secret key resolved"

  info "Source: ${SOURCE_URL}"
  info "Target: ${TARGET_URL}"
  info "Environment: ${NANGO_ENV_NAME}"
  if $DRY_RUN; then
    warn "DRY RUN MODE — no changes will be made on production"
  fi
  echo ""

  # ── List integrations from source ──────────────────────────────────────────
  info "Fetching integrations from source..."
  local integrations_response
  integrations_response=$(api_get "$SOURCE_URL" "$SOURCE_KEY" "/integrations") || {
    err "Failed to list integrations from ${SOURCE_URL}"
    err "Make sure the local Nango server is running and accessible."
    exit 1
  }

  local integration_keys
  integration_keys=$(echo "$integrations_response" | jq -r '.data[]?.unique_key // empty' 2>/dev/null)

  if [[ -z "$integration_keys" ]]; then
    # Try legacy response shape (.configs[])
    integration_keys=$(echo "$integrations_response" | jq -r '.configs[]?.unique_key // empty' 2>/dev/null)
  fi

  if [[ -z "$integration_keys" ]]; then
    warn "No integrations found on source instance."
    exit 0
  fi

  local total
  total=$(echo "$integration_keys" | wc -l | tr -d ' ')
  ok "Found ${total} integration(s) on source"
  echo ""

  # ── List existing integrations on target ───────────────────────────────────
  local target_keys=""
  if $SKIP_EXISTING || ! $FORCE; then
    info "Fetching existing integrations from target..."
    local target_response
    target_response=$(api_get "$TARGET_URL" "$TARGET_KEY" "/integrations" 2>/dev/null) || true
    if [[ -n "$target_response" ]]; then
      target_keys=$(echo "$target_response" | jq -r '.data[]?.unique_key // empty' 2>/dev/null)
      if [[ -z "$target_keys" ]]; then
        target_keys=$(echo "$target_response" | jq -r '.configs[]?.unique_key // empty' 2>/dev/null)
      fi
    fi
  fi

  # ── Process each integration ───────────────────────────────────────────────
  local synced=0 skipped=0 failed=0

  while IFS= read -r unique_key; do
    [[ -z "$unique_key" ]] && continue

    echo -e "${CYAN}─────────────────────────────────────────────────${NC}"
    info "Processing: ${BOLD}${unique_key}${NC}"

    # Check if already exists on target
    if echo "$target_keys" | grep -qx "$unique_key" 2>/dev/null; then
      if $SKIP_EXISTING; then
        warn "Skipping ${unique_key} — already exists on target (--skip-existing)"
        skipped=$((skipped + 1))
        continue
      elif ! $FORCE; then
        warn "Skipping ${unique_key} — already exists on target (use --force to overwrite)"
        skipped=$((skipped + 1))
        continue
      fi
    fi

    # Fetch integration details from source API
    local detail_response
    detail_response=$(api_get "$SOURCE_URL" "$SOURCE_KEY" \
      "/integrations/${unique_key}?include[]=credentials&include[]=webhook") || {
      warn "Failed to fetch details for ${unique_key} — skipping"
      failed=$((failed + 1))
      continue
    }

    local provider display_name webhook_active
    provider=$(echo "$detail_response" | jq -r '.data.provider // .provider // empty')
    display_name=$(echo "$detail_response" | jq -r '.data.display_name // .display_name // empty')
    webhook_active=$(echo "$detail_response" | jq -r '.data.webhook_url_active // false')

    if [[ -z "$provider" ]]; then
      warn "Could not determine provider for ${unique_key} — skipping"
      failed=$((failed + 1))
      continue
    fi

    # Extract credentials from API response
    local cred_type client_id client_secret scopes
    cred_type=$(echo "$detail_response" | jq -r '.data.credentials.type // .credentials.type // "OAUTH2"')
    client_id=$(echo "$detail_response" | jq -r '.data.credentials.client_id // .credentials.client_id // empty')
    client_secret=$(echo "$detail_response" | jq -r '.data.credentials.client_secret // .credentials.client_secret // empty')
    scopes=$(echo "$detail_response" | jq -r '.data.credentials.scopes // .credentials.scopes // empty')

    # If client_secret is masked (contains ***), fetch from DB directly
    if [[ "$client_secret" == *"***"* ]] || [[ -z "$client_secret" && -n "$client_id" ]]; then
      info "Credentials masked in API — reading from local nango-db..."
      local db_creds
      db_creds=$(fetch_credentials_from_db "$unique_key")
      if [[ -n "$db_creds" && "$db_creds" != "{}" ]]; then
        client_id=$(echo "$db_creds" | jq -r '.client_id // empty')
        client_secret=$(echo "$db_creds" | jq -r '.client_secret // empty')
        scopes=$(echo "$db_creds" | jq -r '.scopes // empty')
        cred_type=$(echo "$db_creds" | jq -r '.auth_mode // "OAUTH2"')
        ok "Unmasked credentials retrieved from DB"
      else
        warn "Could not retrieve unmasked credentials for ${unique_key}"
      fi
    fi

    info "  Provider:      ${provider}"
    info "  Display name:  ${display_name:-$provider}"
    info "  Auth type:     ${cred_type}"
    info "  Client ID:     ${client_id:-(none)}"
    info "  Client secret: ${client_secret:+(set)}"
    info "  Scopes:        ${scopes:-(none)}"

    # Build the request body
    local body
    body=$(jq -n \
      --arg provider "$provider" \
      --arg unique_key "$unique_key" \
      --arg display_name "${display_name:-$provider}" \
      '{
        provider: $provider,
        unique_key: $unique_key,
        display_name: $display_name
      }')

    # Add credentials if present
    if [[ -n "$client_id" || -n "$client_secret" ]]; then
      body=$(echo "$body" | jq \
        --arg type "$cred_type" \
        --arg client_id "$client_id" \
        --arg client_secret "$client_secret" \
        --arg scopes "$scopes" \
        '. + {
          credentials: {
            type: $type,
            client_id: $client_id,
            client_secret: $client_secret,
            scopes: $scopes
          }
        }')
    fi

    if $DRY_RUN; then
      info "Would create/update integration:"
      echo "$body" | jq '
        if .credentials.client_secret then
          .credentials.client_secret = (.credentials.client_secret | if length > 8 then .[0:4] + "****" + .[-4:] else "****" end)
        else . end
      '
      synced=$((synced + 1))
      continue
    fi

    # Check if we need to update (PATCH) or create (POST)
    local api_err
    if echo "$target_keys" | grep -qx "$unique_key" 2>/dev/null && $FORCE; then
      info "Updating existing integration on target..."
      local update_body
      update_body=$(echo "$body" | jq 'del(.provider, .unique_key)')
      if api_err=$(api_mutate PATCH "$TARGET_URL" "$TARGET_KEY" \
        "/integrations/${unique_key}" "$update_body" 2>&1 >/dev/null); then
        ok "Updated: ${unique_key}"
      else
        warn "PATCH failed for ${unique_key}, trying PUT..."
        if api_err=$(api_mutate PUT "$TARGET_URL" "$TARGET_KEY" \
          "/integrations/${unique_key}" "$body" 2>&1 >/dev/null); then
          ok "Updated: ${unique_key}"
        else
          err "Failed to update ${unique_key}: $(echo "$api_err" | jq -r '.error.message // .error.code // .' 2>/dev/null)"
          failed=$((failed + 1))
          continue
        fi
      fi
    else
      info "Creating integration on target..."
      if api_err=$(api_mutate POST "$TARGET_URL" "$TARGET_KEY" \
        "/integrations" "$body" 2>&1 >/dev/null); then
        ok "Created: ${unique_key}"
      else
        err "Failed to create ${unique_key}: $(echo "$api_err" | jq -r '.error.message // .error.code // .' 2>/dev/null)"
        failed=$((failed + 1))
        continue
      fi
    fi

    synced=$((synced + 1))

  done <<< "$integration_keys"

  # ── Summary ────────────────────────────────────────────────────────────────
  echo ""
  echo -e "${CYAN}═══════════════════════════════════════════════════${NC}"
  bold "Sync complete!"
  echo -e "  ${GREEN}Synced:${NC}   ${synced}"
  echo -e "  ${YELLOW}Skipped:${NC}  ${skipped}"
  echo -e "  ${RED}Failed:${NC}   ${failed}"
  echo -e "  Total:    ${total}"
  echo ""

  if [[ $failed -gt 0 ]]; then
    exit 1
  fi
}

main "$@"
