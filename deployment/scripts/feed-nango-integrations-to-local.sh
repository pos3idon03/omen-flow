#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# feed-nango-integrations-to-local.sh — Copy Nango integrations into local dev
# =============================================================================
# Fetches integration definitions from a remote Nango (e.g. production) and
# creates them on the localhost Nango server (docker: nango-server on :3003).
#
# Usage:
#   ./deployment/scripts/feed-nango-integrations-to-local.sh
#   ./deployment/scripts/feed-nango-integrations-to-local.sh --dry-run
#   ./deployment/scripts/feed-nango-integrations-to-local.sh --source-url https://nango.example.com
#
# Prerequisites:
#   - Local stack: docker compose up nango-db nango-server (API on localhost:3003)
#   - Remote NANGO_SECRET_KEY (env, or deployment/.env.production)
#   - jq, curl, docker
#
# Options:
#   --dry-run                 Show actions without writing to local Nango
#   --source-url URL          Remote Nango API base URL
#   --source-key KEY          Remote secret key (overrides env / env file)
#   --target-url URL          Local Nango API (default: http://localhost:3003)
#   --target-key KEY          Local secret key (overrides read from nango-db)
#   --skip-existing           Skip integrations that already exist locally
#   --force                   Overwrite integrations that already exist locally
#   --env-name NAME           Nango environment name on both sides (default: dev)
#   --env-file FILE           File with NANGO_SECRET_KEY / NANGO_SERVER_URL (default: deployment/.env.production)
#   --source-db-container C   Optional: Postgres container with remote Nango DB;
#                             used when the remote API returns masked client_secret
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

DEFAULT_REMOTE_URL="https://omen-flow-nango-omenlabs-d7b231c1.koyeb.app"

SOURCE_URL=""
SOURCE_KEY=""
SOURCE_DB_CONTAINER=""

TARGET_URL="http://localhost:3003"
TARGET_KEY=""

DRY_RUN=false
SKIP_EXISTING=false
FORCE=false
ENV_FILE="${DEPLOY_DIR}/.env.production"

NANGO_ENV_NAME="dev"
NANGO_DB_CONTAINER="nango-db"
NANGO_DB_USER="${NANGO_DB_USER:-nango}"
NANGO_DB_NAME="${NANGO_DB_NAME:-nango}"

SOURCE_DB_USER="${SOURCE_DB_USER:-$NANGO_DB_USER}"
SOURCE_DB_NAME="${SOURCE_DB_NAME:-$NANGO_DB_NAME}"

# ── Parse arguments ─────────────────────────────────────────────────────────

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)           DRY_RUN=true;              shift ;;
    --source-url)        SOURCE_URL="$2";         shift 2 ;;
    --source-key)        SOURCE_KEY="$2";         shift 2 ;;
    --source-db-container) SOURCE_DB_CONTAINER="$2"; shift 2 ;;
    --target-url)        TARGET_URL="$2";         shift 2 ;;
    --target-key)        TARGET_KEY="$2";         shift 2 ;;
    --skip-existing)     SKIP_EXISTING=true;      shift ;;
    --force)             FORCE=true;              shift ;;
    --env-name)          NANGO_ENV_NAME="$2";     shift 2 ;;
    --env-file)          ENV_FILE="$2";           shift 2 ;;
    -h|--help)
      head -n 28 "$0" | tail -n +3 | sed 's/^# \?//'
      exit 0
      ;;
    *)
      err "Unknown option: $1"
      exit 1
      ;;
  esac
done

# ── Dependency checks ───────────────────────────────────────────────────────

for cmd in jq curl docker; do
  if ! command -v "$cmd" &>/dev/null; then
    err "$cmd is required but not installed."
    exit 1
  fi
done

# ── Resolve source URL ─────────────────────────────────────────────────────

resolve_source_url() {
  if [[ -n "$SOURCE_URL" ]]; then
    return
  fi
  if [[ -n "${NANGO_SERVER_URL:-}" ]]; then
    SOURCE_URL="$NANGO_SERVER_URL"
    return
  fi
  if [[ -f "$ENV_FILE" ]]; then
    local from_file
    from_file=$(grep -E '^NANGO_SERVER_URL=' "$ENV_FILE" | head -1 | cut -d= -f2-) || true
    if [[ -n "$from_file" ]]; then
      SOURCE_URL="$from_file"
      return
    fi
  fi
  SOURCE_URL="$DEFAULT_REMOTE_URL"
}

# ── Resolve source secret key ───────────────────────────────────────────────

resolve_source_key() {
  if [[ -n "$SOURCE_KEY" ]]; then
    return
  fi
  if [[ -n "${NANGO_SECRET_KEY:-}" ]]; then
    SOURCE_KEY="$NANGO_SECRET_KEY"
    return
  fi
  if [[ -f "$ENV_FILE" ]]; then
    local from_file
    from_file=$(grep -E '^NANGO_SECRET_KEY=' "$ENV_FILE" | head -1 | cut -d= -f2-) || true
    if [[ -n "$from_file" ]]; then
      SOURCE_KEY="$from_file"
      return
    fi
  fi
  err "No remote NANGO_SECRET_KEY found."
  err "Export NANGO_SECRET_KEY, pass --source-key, or add it to $ENV_FILE"
  exit 1
}

# ── Local target secret from nango-db ───────────────────────────────────────

get_local_target_secret_key() {
  info "Fetching '${NANGO_ENV_NAME}' environment secret key from ${NANGO_DB_CONTAINER}..." >&2
  local key
  key=$(docker exec "$NANGO_DB_CONTAINER" \
    psql -U "$NANGO_DB_USER" -d "$NANGO_DB_NAME" -t -A \
    -c "SELECT secret_key FROM _nango_environments WHERE name = '${NANGO_ENV_NAME}' LIMIT 1" 2>/dev/null) || true

  if [[ -z "$key" ]]; then
    err "Could not read secret_key for '${NANGO_ENV_NAME}' from ${NANGO_DB_CONTAINER}."
    err "Start local Nango: docker compose up -d nango-db nango-server"
    exit 1
  fi
  echo "$key"
}

resolve_target_key() {
  if [[ -n "$TARGET_KEY" ]]; then
    return
  fi
  TARGET_KEY=$(get_local_target_secret_key)
}

# ── API helpers ─────────────────────────────────────────────────────────────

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

# Optional: unmasked OAuth fields from a Postgres container (e.g. prod DB tools container)
fetch_credentials_from_db_container() {
  local container="$1" db_user="$2" db_name="$3" env_name="$4" unique_key="$5"
  docker exec "$container" \
    psql -U "$db_user" -d "$db_name" -t -A \
    -c "SELECT json_build_object(
          'client_id',     c.oauth_client_id,
          'client_secret', c.oauth_client_secret,
          'scopes',        c.oauth_scopes
        )
        FROM _nango_configs c
        JOIN _nango_environments e ON e.id = c.environment_id
        WHERE c.unique_key = '${unique_key}'
          AND e.name = '${env_name}'
          AND c.deleted = false
        LIMIT 1" 2>/dev/null || echo "{}"
}

# ── Main ────────────────────────────────────────────────────────────────────

main() {
  bold "╔══════════════════════════════════════════════════════════╗"
  bold "║     Nango integrations: remote → localhost (dev)       ║"
  bold "╚══════════════════════════════════════════════════════════╝"
  echo ""

  resolve_source_url
  resolve_source_key
  resolve_target_key

  ok "Remote secret key resolved"
  ok "Local secret key retrieved"

  info "Source (remote): ${SOURCE_URL}"
  info "Target (local):  ${TARGET_URL}"
  info "Environment:     ${NANGO_ENV_NAME}"
  if [[ -n "$SOURCE_DB_CONTAINER" ]]; then
    info "Source DB container: ${SOURCE_DB_CONTAINER} (for unmasked OAuth secrets)"
  fi
  if $DRY_RUN; then
    warn "DRY RUN — no changes will be made on local Nango"
  fi
  echo ""

  info "Fetching integrations from remote..."
  local integrations_response
  integrations_response=$(api_get "$SOURCE_URL" "$SOURCE_KEY" "/integrations") || {
    err "Failed to list integrations from ${SOURCE_URL}"
    exit 1
  }

  local integration_keys
  integration_keys=$(echo "$integrations_response" | jq -r '.data[]?.unique_key // empty' 2>/dev/null)
  if [[ -z "$integration_keys" ]]; then
    integration_keys=$(echo "$integrations_response" | jq -r '.configs[]?.unique_key // empty' 2>/dev/null)
  fi

  if [[ -z "$integration_keys" ]]; then
    warn "No integrations found on remote."
    exit 0
  fi

  local total
  total=$(echo "$integration_keys" | wc -l | tr -d ' ')
  ok "Found ${total} integration(s) on remote"
  echo ""

  local target_keys=""
  if $SKIP_EXISTING || ! $FORCE; then
    info "Fetching existing integrations from local Nango..."
    local target_response
    target_response=$(api_get "$TARGET_URL" "$TARGET_KEY" "/integrations" 2>/dev/null) || true
    if [[ -n "$target_response" ]]; then
      target_keys=$(echo "$target_response" | jq -r '.data[]?.unique_key // empty' 2>/dev/null)
      if [[ -z "$target_keys" ]]; then
        target_keys=$(echo "$target_response" | jq -r '.configs[]?.unique_key // empty' 2>/dev/null)
      fi
    fi
  fi

  local synced=0 skipped=0 failed=0

  while IFS= read -r unique_key; do
    [[ -z "$unique_key" ]] && continue

    echo -e "${CYAN}─────────────────────────────────────────────────${NC}"
    info "Processing: ${BOLD}${unique_key}${NC}"

    if echo "$target_keys" | grep -qx "$unique_key" 2>/dev/null; then
      if $SKIP_EXISTING; then
        warn "Skipping ${unique_key} — already exists locally (--skip-existing)"
        skipped=$((skipped + 1))
        continue
      elif ! $FORCE; then
        warn "Skipping ${unique_key} — already exists locally (use --force to overwrite)"
        skipped=$((skipped + 1))
        continue
      fi
    fi

    local detail_response
    detail_response=$(api_get "$SOURCE_URL" "$SOURCE_KEY" \
      "/integrations/${unique_key}?include[]=credentials&include[]=webhook") || {
      warn "Failed to fetch details for ${unique_key} — skipping"
      failed=$((failed + 1))
      continue
    }

    local provider display_name
    provider=$(echo "$detail_response" | jq -r '.data.provider // .provider // empty')
    display_name=$(echo "$detail_response" | jq -r '.data.display_name // .display_name // empty')

    if [[ -z "$provider" ]]; then
      warn "Could not determine provider for ${unique_key} — skipping"
      failed=$((failed + 1))
      continue
    fi

    local cred_type client_id client_secret scopes
    cred_type=$(echo "$detail_response" | jq -r '.data.credentials.type // .credentials.type // "OAUTH2"')
    client_id=$(echo "$detail_response" | jq -r '.data.credentials.client_id // .credentials.client_id // empty')
    client_secret=$(echo "$detail_response" | jq -r '.data.credentials.client_secret // .credentials.client_secret // empty')
    scopes=$(echo "$detail_response" | jq -r '.data.credentials.scopes // .credentials.scopes // empty')

    if [[ "$client_secret" == *"***"* ]] || [[ -z "$client_secret" && -n "$client_id" ]]; then
      if [[ -n "$SOURCE_DB_CONTAINER" ]]; then
        info "Credentials masked on API — reading from --source-db-container..."
        local db_creds
        db_creds=$(fetch_credentials_from_db_container \
          "$SOURCE_DB_CONTAINER" "$SOURCE_DB_USER" "$SOURCE_DB_NAME" "$NANGO_ENV_NAME" "$unique_key")
        if [[ -n "$db_creds" && "$db_creds" != "{}" ]]; then
          client_id=$(echo "$db_creds" | jq -r '.client_id // empty')
          client_secret=$(echo "$db_creds" | jq -r '.client_secret // empty')
          scopes=$(echo "$db_creds" | jq -r '.scopes // empty')
          ok "Unmasked credentials retrieved from source DB container"
        else
          warn "Could not read credentials for ${unique_key} from source DB"
        fi
      else
        warn "Masked or missing client_secret for ${unique_key}. Use --source-db-container <pg_container> with the remote Nango database, or set OAuth credentials in the local Nango UI."
      fi
    fi

    info "  Provider:      ${provider}"
    info "  Display name:  ${display_name:-$provider}"
    info "  Auth type:     ${cred_type}"
    info "  Client ID:     ${client_id:-(none)}"
    info "  Client secret: ${client_secret:+(set)}"
    info "  Scopes:        ${scopes:-(none)}"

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
      info "Would create/update on local:"
      echo "$body" | jq '
        if .credentials.client_secret then
          .credentials.client_secret = (.credentials.client_secret | if length > 8 then .[0:4] + "****" + .[-4:] else "****" end)
        else . end
      '
      synced=$((synced + 1))
      continue
    fi

    local api_err
    if echo "$target_keys" | grep -qx "$unique_key" 2>/dev/null && $FORCE; then
      info "Updating existing integration on local Nango..."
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
      info "Creating integration on local Nango..."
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

  echo ""
  echo -e "${CYAN}═══════════════════════════════════════════════════${NC}"
  bold "Feed to local complete"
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
