#!/usr/bin/env bash
set -euo pipefail

# =============================================================================
# deploy.sh — Create / update Koyeb services for the Omen Flow platform
# =============================================================================
# Usage:
#   ./scripts/deploy.sh                   # deploy ALL services (all apps)
#   ./scripts/deploy.sh auth-gateway      # deploy a single service
#   ./scripts/deploy.sh --list            # list available services
#   ./scripts/deploy.sh --backend         # deploy only backend app services
#   ./scripts/deploy.sh --frontend        # deploy all frontend apps
#   ./scripts/deploy.sh --builder         # deploy workflow-builder-frontend only
#   ./scripts/deploy.sh --chat            # deploy chat-frontend only
#   ./scripts/deploy.sh --phoenix         # deploy phoenix only
#   ./scripts/deploy.sh --nango           # deploy nango only
#   ./scripts/deploy.sh --skip-migrations # deploy without running DB migrations
#
# Required env vars (or set in shell before running):
#   GITHUB_REPO          — GitHub org/repo (e.g. your-org/omen-flow)
#   KOYEB_APP            — Backend app name (default: omen-flow)
#   KOYEB_BUILDER_APP    — Workflow builder frontend app (default: omen-flow-builder)
#   KOYEB_CHAT_APP       — Chat frontend app (default: omen-flow-chat)
#   KOYEB_PHOENIX_APP    — Phoenix observability app (default: omen-flow-phoenix)
#   KOYEB_NANGO_APP      — Nango integrations app (default: omen-flow-nango)
#   KOYEB_REGION         — Koyeb region slug (default: fra)
# =============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(dirname "$SCRIPT_DIR")"

GITHUB_REPO="${GITHUB_REPO:?Set GITHUB_REPO (org/repo) before running}"
KOYEB_APP="${KOYEB_APP:-omen-flow}"
KOYEB_BUILDER_APP="${KOYEB_BUILDER_APP:-omen-flow-builder}"
KOYEB_CHAT_APP="${KOYEB_CHAT_APP:-omen-flow-chat}"
KOYEB_PHOENIX_APP="${KOYEB_PHOENIX_APP:-omen-flow-phoenix}"
KOYEB_NANGO_APP="${KOYEB_NANGO_APP:-omen-flow-nango}"
KOYEB_REGION="${KOYEB_REGION:-fra}"
GIT_BRANCH="${GIT_BRANCH:-main}"
SKIP_MIGRATIONS=false

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

info()  { echo -e "${CYAN}[INFO]${NC}  $*"; }
ok()    { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
err()   { echo -e "${RED}[ERROR]${NC} $*" >&2; }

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

FRONTEND_SERVICES=( "${BUILDER_SERVICES[@]}" "${CHAT_SERVICES[@]}" "${PHOENIX_SERVICES[@]}" "${NANGO_SERVICES[@]}" )
ALL_SERVICES=( "${BACKEND_SERVICES[@]}" "${FRONTEND_SERVICES[@]}" )

# Track which app each service belongs to
_CURRENT_APP="$KOYEB_APP"

# ---------------------------------------------------------------------------
# Helper: create or update a service
# ---------------------------------------------------------------------------
deploy_service() {
  local name="$1"
  shift
  local args=("$@")

  # Only unpin git SHA for git-based services (not Docker image services)
  local update_extra=()
  for a in "${args[@]}"; do
    if [[ "$a" == --git ]]; then update_extra+=(--git-sha ''); break; fi
  done

  if koyeb services get "$name" --app "$_CURRENT_APP" &>/dev/null; then
    info "Updating existing service: $name (app=$_CURRENT_APP)"
    koyeb services update "$name" --app "$_CURRENT_APP" "${update_extra[@]}" "${args[@]}" || {
      err "Failed to update $name"; return 1
    }
  else
    info "Creating service: $name (app=$_CURRENT_APP)"
    koyeb services create "$name" --app "$_CURRENT_APP" "${args[@]}" || {
      err "Failed to create $name"; return 1
    }
  fi
  ok "$name deployed to $_CURRENT_APP"
}

# ---------------------------------------------------------------------------
# Ensure a Koyeb app exists
# ---------------------------------------------------------------------------
ensure_app() {
  local app_name="$1"
  if ! koyeb apps get "$app_name" &>/dev/null; then
    info "Creating Koyeb app: $app_name"
    koyeb apps create "$app_name"
    ok "App $app_name created"
  else
    ok "App $app_name already exists"
  fi
}

# ---------------------------------------------------------------------------
# Backend service definitions (app: omen-flow)
# ---------------------------------------------------------------------------

deploy_auth_gateway() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service auth-gateway \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir auth-gateway \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type small \
    --regions "$KOYEB_REGION" \
    --ports "8100:http" \
    --routes "/:8100" \
    --checks "8100:http:/health" \
    --env "APP_ENV=@APP_ENV" \
    --env "SUPABASE_URL=@SUPABASE_URL" \
    --env "SUPABASE_KEY=@SUPABASE_KEY" \
    --env "SUPABASE_SERVICE_ROLE_KEY=@SUPABASE_SERVICE_ROLE_KEY" \
    --env "SUPABASE_DB_URL=@SUPABASE_DB_URL" \
    --env "JWT_SECRET=@JWT_SECRET" \
    --env "JWT_EXPIRE_DAYS=@JWT_EXPIRE_DAYS" \
    --env "AUTH_PROVIDER=@AUTH_PROVIDER" \
    --env "CORS_ORIGINS=@CORS_ORIGINS" \
    --env "SMTP_HOST=@SMTP_HOST" \
    --env "SMTP_PORT=@SMTP_PORT" \
    --env "SMTP_USER=@SMTP_USER" \
    --env "SMTP_PASSWORD=@SMTP_PASSWORD" \
    --env "SMTP_FROM_EMAIL=@SMTP_FROM_EMAIL" \
    --env "SMTP_USE_TLS=@SMTP_USE_TLS" \
    --env "TOTP_ENCRYPTION_KEY=@TOTP_ENCRYPTION_KEY" \
    --env "TOTP_ISSUER_NAME=@TOTP_ISSUER_NAME" \
    --env "FRONTEND_URL=@FRONTEND_URL" \
    --scale 1
}

deploy_workflow_builder_backend() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service workflow-builder-backend \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir workflow-builder-backend \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type medium \
    --regions "$KOYEB_REGION" \
    --ports "8000:http" \
    --routes "/:8000" \
    --checks "8000:http:/health" \
    --env "APP_ENV=@APP_ENV" \
    --env "JWT_SECRET=@JWT_SECRET" \
    --env "ENFORCE_AUTH=@ENFORCE_AUTH" \
    --env "SUPABASE_URL=@SUPABASE_URL" \
    --env "SUPABASE_KEY=@SUPABASE_KEY" \
    --env "LLM_MODEL=@LLM_MODEL" \
    --env "LLM_TEMPERATURE=@LLM_TEMPERATURE" \
    --env "LLM_TOP_P=@LLM_TOP_P" \
    --env "LLM_MAX_TOKENS=@LLM_MAX_TOKENS" \
    --env "LLM_CALL_TIMEOUT=@LLM_CALL_TIMEOUT" \
    --env "VERTEXAI_PROJECT=@VERTEXAI_PROJECT" \
    --env "VERTEXAI_LOCATION=@VERTEXAI_LOCATION" \
    --env "ENCRYPTION_KEY=@ENCRYPTION_KEY" \
    --env "PII_GUARD_ENABLED=@PII_GUARD_ENABLED" \
    --env "PII_GUARD_STRATEGY=@PII_GUARD_STRATEGY" \
    --env "PII_GUARD_TYPES=@PII_GUARD_TYPES" \
    --env "PII_GUARD_INPUT=@PII_GUARD_INPUT" \
    --env "PII_GUARD_OUTPUT=@PII_GUARD_OUTPUT" \
    --env "GOVERNANCE_ENABLED=@GOVERNANCE_ENABLED" \
    --env "GOVERNANCE_POLICY_PATH=@GOVERNANCE_POLICY_PATH" \
    --env "GOVERNANCE_MIN_PROMPT_GRADE=@GOVERNANCE_MIN_PROMPT_GRADE" \
    --env "GOVERNANCE_AUDIT_ENABLED=@GOVERNANCE_AUDIT_ENABLED" \
    --env "GOVERNANCE_AUDIT_LOG_PATH=@GOVERNANCE_AUDIT_LOG_PATH" \
    --env "GOVERNANCE_MAX_TOOL_ROUNDS=@GOVERNANCE_MAX_TOOL_ROUNDS" \
    --env "GOVERNANCE_MAX_EXECUTION_SECONDS=@GOVERNANCE_MAX_EXECUTION_SECONDS" \
    --env "DRAWIO_MCP_URL=http://mcp-drawio.${KOYEB_APP}.internal:8018" \
    --env "FIRECRAWL_MCP_URL=http://mcp-firecrawl.${KOYEB_APP}.internal:3000" \
    --env "PLAYWRIGHT_MCP_URL=http://mcp-playwright.${KOYEB_APP}.internal:8021" \
    --env "MYDATA_MCP_URL=http://mcp-mydata.${KOYEB_APP}.internal:8022" \
    --env "EXCEL_MCP_URL=http://mcp-excel.${KOYEB_APP}.internal:8023" \
    --env "MARKITDOWN_MCP_URL=http://mcp-markitdown.${KOYEB_APP}.internal:8024" \
    --env "SANDBOX_SERVICE_URL=http://sandbox-service.${KOYEB_APP}.internal:8005" \
    --env "DOCUMENTS_READER_URL=http://documents-reader.${KOYEB_APP}.internal:8030" \
    --env "REDIS_URL=redis://redis.${KOYEB_APP}.internal:6379/0" \
    --env "QUEUE_MAX_CONCURRENT=@QUEUE_MAX_CONCURRENT" \
    --env "QUEUE_RATE_LIMIT_PER_CHANNEL=@QUEUE_RATE_LIMIT_PER_CHANNEL" \
    --env "QUEUE_RATE_LIMIT_WINDOW_SECONDS=@QUEUE_RATE_LIMIT_WINDOW_SECONDS" \
    --env "QUEUE_BACKPRESSURE_THRESHOLD=@QUEUE_BACKPRESSURE_THRESHOLD" \
    --env "NEO4J_URI=@NEO4J_URI" \
    --env "NEO4J_USER=@NEO4J_USER" \
    --env "NEO4J_PASSWORD=@NEO4J_PASSWORD" \
    --env "PHOENIX_ENABLED=@PHOENIX_ENABLED" \
    --env "PHOENIX_COLLECTOR_ENDPOINT=@PHOENIX_COLLECTOR_ENDPOINT" \
    --env "CHECKPOINT_DB_URI=@CHECKPOINT_DB_URI" \
    --env "CODE_EXEC_LANGUAGE=@CODE_EXEC_LANGUAGE" \
    --env "CODE_EXEC_DEFAULT_TIMEOUT=@CODE_EXEC_DEFAULT_TIMEOUT" \
    --env "CODE_EXEC_MAX_EXECUTIONS=@CODE_EXEC_MAX_EXECUTIONS" \
    --env "CODE_EXEC_ALLOWED_PACKAGES=@CODE_EXEC_ALLOWED_PACKAGES" \
    --env "NANGO_SERVER_URL=@NANGO_SERVER_URL" \
    --env "NANGO_SECRET_KEY=@NANGO_SECRET_KEY" \
    --env "MCP_INTERNAL_API_KEY=@MCP_INTERNAL_API_KEY" \
    --scale 1
}

deploy_workflow_worker() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service workflow-worker \
    --type worker \
    --ports '!8000' \
    --routes '!/' \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir workflow-builder-backend \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type medium \
    --regions "$KOYEB_REGION" \
    --env "APP_ENV=@APP_ENV" \
    --env "JWT_SECRET=@JWT_SECRET" \
    --env "ENFORCE_AUTH=@ENFORCE_AUTH" \
    --env "SUPABASE_URL=@SUPABASE_URL" \
    --env "SUPABASE_KEY=@SUPABASE_KEY" \
    --env "LLM_MODEL=@LLM_MODEL" \
    --env "LLM_TEMPERATURE=@LLM_TEMPERATURE" \
    --env "LLM_TOP_P=@LLM_TOP_P" \
    --env "LLM_MAX_TOKENS=@LLM_MAX_TOKENS" \
    --env "LLM_CALL_TIMEOUT=@LLM_CALL_TIMEOUT" \
    --env "VERTEXAI_PROJECT=@VERTEXAI_PROJECT" \
    --env "VERTEXAI_LOCATION=@VERTEXAI_LOCATION" \
    --env "ENCRYPTION_KEY=@ENCRYPTION_KEY" \
    --env "REDIS_URL=redis://redis.${KOYEB_APP}.internal:6379/0" \
    --env "NEO4J_URI=@NEO4J_URI" \
    --env "NEO4J_USER=@NEO4J_USER" \
    --env "NEO4J_PASSWORD=@NEO4J_PASSWORD" \
    --env "CHECKPOINT_DB_URI=@CHECKPOINT_DB_URI" \
    --env "PHOENIX_ENABLED=@PHOENIX_ENABLED" \
    --env "PHOENIX_COLLECTOR_ENDPOINT=@PHOENIX_COLLECTOR_ENDPOINT" \
    --env "DRAWIO_MCP_URL=http://mcp-drawio.${KOYEB_APP}.internal:8018" \
    --env "FIRECRAWL_MCP_URL=http://mcp-firecrawl.${KOYEB_APP}.internal:3000" \
    --env "PLAYWRIGHT_MCP_URL=http://mcp-playwright.${KOYEB_APP}.internal:8021" \
    --env "MYDATA_MCP_URL=http://mcp-mydata.${KOYEB_APP}.internal:8022" \
    --env "EXCEL_MCP_URL=http://mcp-excel.${KOYEB_APP}.internal:8023" \
    --env "MARKITDOWN_MCP_URL=http://mcp-markitdown.${KOYEB_APP}.internal:8024" \
    --env "SANDBOX_SERVICE_URL=http://sandbox-service.${KOYEB_APP}.internal:8005" \
    --env "DOCUMENTS_READER_URL=http://documents-reader.${KOYEB_APP}.internal:8030" \
    --env "NANGO_SERVER_URL=@NANGO_SERVER_URL" \
    --env "NANGO_SECRET_KEY=@NANGO_SECRET_KEY" \
    --env "MCP_INTERNAL_API_KEY=@MCP_INTERNAL_API_KEY" \
    --env "GRAPH_LLM_CALL_TIMEOUT=@GRAPH_LLM_CALL_TIMEOUT" \
    --env "GRAPH_LLM_NUM_RETRIES=@GRAPH_LLM_NUM_RETRIES" \
    --env "GRAPH_BATCH_TIMEOUT=@GRAPH_BATCH_TIMEOUT" \
    --env "GRAPH_BATCH_MAX_RETRIES=@GRAPH_BATCH_MAX_RETRIES" \
    --env "GRAPH_HEALTH_CHECK_TIMEOUT=@GRAPH_HEALTH_CHECK_TIMEOUT" \
    --git-docker-command "python" \
    --git-docker-args "-m" \
    --git-docker-args "arq" \
    --git-docker-args "app.features.queue.worker.WorkerSettings" \
    --scale 1
}

deploy_documents_reader() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service documents-reader \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir documents-reader \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type large \
    --regions "$KOYEB_REGION" \
    --ports "8030:http" \
    --routes "/:8030" \
    --checks "8030:http:/health" \
    --env "OCR_ENABLED=true" \
    --env "OCR_LANG=el" \
    --env "MAX_OCR_CHARS=50000" \
    --env "MAX_PDF_CHARS=100000" \
    --env "FLAGS_allocator_strategy=naive_best_fit" \
    --env "FLAGS_eager_delete_tensor_gb=0.0" \
    --env "FLAGS_fraction_of_gpu_memory_to_use=0" \
    --env "OMP_NUM_THREADS=1" \
    --env "MKL_NUM_THREADS=1" \
    --env "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True" \
    --scale 1
}

deploy_redis() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service redis \
    --docker "redis:7-alpine" \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "6379:tcp" \
    --docker-command "redis-server" \
    --docker-args "--appendonly" \
    --docker-args "yes" \
    --scale 1
}

deploy_nango_server() {
  _CURRENT_APP="$KOYEB_NANGO_APP"
  deploy_service nango-server \
    --docker "nangohq/nango-server:hosted" \
    --instance-type small \
    --regions "$KOYEB_REGION" \
    --ports "3003:http" \
    --routes "/:3003" \
    --env "NANGO_DB_HOST=@NANGO_DB_HOST" \
    --env "NANGO_DB_PORT=@NANGO_DB_PORT" \
    --env "NANGO_DB_USER=@NANGO_DB_USER" \
    --env "NANGO_DB_PASSWORD=@NANGO_DB_PASSWORD" \
    --env "NANGO_DB_NAME=@NANGO_DB_NAME" \
    --env "NANGO_DB_SSL=true" \
    --env "RECORDS_DATABASE_URL=@RECORDS_DATABASE_URL" \
    --env "NANGO_ENCRYPTION_KEY=@NANGO_ENCRYPTION_KEY" \
    --env "NANGO_SERVER_URL=@NANGO_SERVER_URL" \
    --env "NANGO_DASHBOARD_USERNAME=@NANGO_DASHBOARD_USERNAME" \
    --env "NANGO_DASHBOARD_PASSWORD=@NANGO_DASHBOARD_PASSWORD" \
    --env "FLAG_SERVE_CONNECT_UI=true" \
    --env "FLAG_AUTH_ENABLED=true" \
    --env "NANGO_LOGS_ENABLED=false" \
    --env "TELEMETRY=false" \
    --scale 1
}

deploy_mcp_drawio() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-drawio \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir mcp-drawio \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "8018:http" \
    --routes "/:8018" \
    --scale 1
}

deploy_mcp_firecrawl() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-firecrawl \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir firecrawl-mcp \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "3000:http" \
    --routes "/:3000" \
    --env "CLOUD_SERVICE=true" \
    --env "HOST=0.0.0.0" \
    --env "PORT=3000" \
    --scale 1
}

deploy_mcp_playwright() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-playwright \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir playwright-mcp \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type small \
    --regions "$KOYEB_REGION" \
    --ports "8021:http" \
    --routes "/:8021" \
    --scale 1
}

deploy_mcp_mydata() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-mydata \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir mydata-gov-mcp \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "8022:http" \
    --routes "/:8022" \
    --scale 1
}

deploy_mcp_excel() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-excel \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir excel-mcp \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "8023:http" \
    --routes "/:8023" \
    --checks "8023:http:/health" \
    --scale 1
}

deploy_mcp_markitdown() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service mcp-markitdown \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir mcp-markitdown \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "8024:http" \
    --routes "/:8024" \
    --scale 1
}

deploy_sandbox_service() {
  _CURRENT_APP="$KOYEB_APP"
  deploy_service sandbox-service \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir sandbox-service \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type small \
    --regions "$KOYEB_REGION" \
    --ports "8005:http" \
    --routes "/:8005" \
    --checks "8005:http:/health" \
    --privileged \
    --env "SANDBOX_IMAGE=@SANDBOX_IMAGE" \
    --env "SANDBOX_TIMEOUT=@SANDBOX_TIMEOUT" \
    --env "SANDBOX_MEMORY_LIMIT=@SANDBOX_MEMORY_LIMIT" \
    --env "SANDBOX_CPU_LIMIT=@SANDBOX_CPU_LIMIT" \
    --env "SANDBOX_MAX_SESSIONS=@SANDBOX_MAX_SESSIONS" \
    --env "SESSION_TTL_SECONDS=@SESSION_TTL_SECONDS" \
    --env "SANDBOX_NETWORK=@SANDBOX_NETWORK" \
    --scale 1
}

# ---------------------------------------------------------------------------
# Frontend service definitions (each in its own Koyeb app)
# ---------------------------------------------------------------------------

deploy_workflow_builder_frontend() {
  _CURRENT_APP="$KOYEB_BUILDER_APP"
  deploy_service workflow-builder-frontend \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir workflow-builder-frontend \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "80:http" \
    --routes "/:80" \
    --env "VITE_API_URL=/api" \
    --env "VITE_AUTH_URL=/auth" \
    --env "VITE_NANGO_PUBLIC_URL=@VITE_NANGO_PUBLIC_URL" \
    --env "VITE_NANGO_CONNECT_URL=@VITE_NANGO_CONNECT_URL" \
    --env "BACKEND_UPSTREAM=workflow-builder-backend.${KOYEB_APP}.internal:8000" \
    --env "AUTH_UPSTREAM=auth-gateway.${KOYEB_APP}.internal:8100" \
    --scale 1
}

deploy_chat_frontend() {
  _CURRENT_APP="$KOYEB_CHAT_APP"
  deploy_service chat-frontend \
    --git "github.com/$GITHUB_REPO" \
    --git-branch "$GIT_BRANCH" \
    --git-workdir chat-frontend \
    --git-builder docker \
    --git-docker-dockerfile Dockerfile \
    --instance-type nano \
    --regions "$KOYEB_REGION" \
    --ports "80:http" \
    --routes "/:80" \
    --env "VITE_API_URL=/api" \
    --env "VITE_AUTH_URL=/auth" \
    --env "VITE_NANGO_PUBLIC_URL=@VITE_NANGO_PUBLIC_URL" \
    --env "VITE_NANGO_CONNECT_URL=@VITE_NANGO_CONNECT_URL" \
    --env "BACKEND_UPSTREAM=workflow-builder-backend.${KOYEB_APP}.internal:8000" \
    --env "AUTH_UPSTREAM=auth-gateway.${KOYEB_APP}.internal:8100" \
    --scale 1
}

deploy_phoenix() {
  _CURRENT_APP="$KOYEB_PHOENIX_APP"
  deploy_service phoenix \
    --docker "arizephoenix/phoenix:latest" \
    --instance-type small \
    --regions "$KOYEB_REGION" \
    --ports "6006:http" \
    --routes "/:6006" \
    --env "PHOENIX_SQL_DATABASE_URL=@PHOENIX_SQL_DATABASE_URL" \
    --env "PHOENIX_GRPC_PORT=4317" \
    --env "PHOENIX_PORT=6006" \
    --env "PHOENIX_ENABLE_AUTH=true" \
    --env "PHOENIX_SECRET=@PHOENIX_SECRET" \
    --env "PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD=@PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD" \
    --scale 1
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
deploy_group() {
  local group_name="$1"
  shift
  local services=("$@")

  for svc in "${services[@]}"; do
    local func_name="deploy_${svc//-/_}"
    if declare -f "$func_name" &>/dev/null; then
      "$func_name" || warn "Service $svc failed — continuing with remaining services"
      echo ""
    else
      warn "No deploy function for $svc — skipping"
    fi
  done
}

# ---------------------------------------------------------------------------
# Run database migrations (calls run-migrations.sh)
# ---------------------------------------------------------------------------
run_migrations() {
  if $SKIP_MIGRATIONS; then
    info "Skipping database migrations (--skip-migrations)"
    return
  fi

  local migration_script="$SCRIPT_DIR/run-migrations.sh"
  if [[ ! -x "$migration_script" ]]; then
    warn "Migration script not found or not executable: $migration_script — skipping migrations"
    return
  fi

  info "Running database migrations..."
  echo ""
  "$migration_script" || {
    err "Database migrations failed. Fix the errors above or re-run with --skip-migrations."
    exit 1
  }
  echo ""
}

main() {
  # Parse flags before positional args
  local positional_args=()
  for arg in "$@"; do
    case "$arg" in
      --skip-migrations) SKIP_MIGRATIONS=true ;;
      *) positional_args+=("$arg") ;;
    esac
  done
  set -- "${positional_args[@]+"${positional_args[@]}"}"

  if [[ "${1:-}" == "--list" ]]; then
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

  if ! command -v koyeb &>/dev/null; then
    err "koyeb CLI not found. Install: curl -fsSL https://raw.githubusercontent.com/koyeb/koyeb-cli/master/install.sh | bash"
    exit 1
  fi

  if [[ "${1:-}" == "--backend" ]]; then
    run_migrations
    ensure_app "$KOYEB_APP"
    info "Deploying ${#BACKEND_SERVICES[@]} backend services to app=$KOYEB_APP region=$KOYEB_REGION"
    echo ""
    deploy_group "backend" "${BACKEND_SERVICES[@]}"
  elif [[ "${1:-}" == "--frontend" ]]; then
    ensure_app "$KOYEB_BUILDER_APP"
    ensure_app "$KOYEB_CHAT_APP"
    ensure_app "$KOYEB_PHOENIX_APP"
    ensure_app "$KOYEB_NANGO_APP"
    info "Deploying all frontend services"
    echo ""
    deploy_group "builder" "${BUILDER_SERVICES[@]}"
    deploy_group "chat" "${CHAT_SERVICES[@]}"
    deploy_group "phoenix" "${PHOENIX_SERVICES[@]}"
    deploy_group "nango" "${NANGO_SERVICES[@]}"
  elif [[ "${1:-}" == "--builder" ]]; then
    ensure_app "$KOYEB_BUILDER_APP"
    info "Deploying workflow-builder-frontend to app=$KOYEB_BUILDER_APP"
    echo ""
    deploy_group "builder" "${BUILDER_SERVICES[@]}"
  elif [[ "${1:-}" == "--chat" ]]; then
    ensure_app "$KOYEB_CHAT_APP"
    info "Deploying chat-frontend to app=$KOYEB_CHAT_APP"
    echo ""
    deploy_group "chat" "${CHAT_SERVICES[@]}"
  elif [[ "${1:-}" == "--phoenix" ]]; then
    ensure_app "$KOYEB_PHOENIX_APP"
    info "Deploying phoenix to app=$KOYEB_PHOENIX_APP"
    echo ""
    deploy_group "phoenix" "${PHOENIX_SERVICES[@]}"
  elif [[ "${1:-}" == "--nango" ]]; then
    ensure_app "$KOYEB_NANGO_APP"
    info "Deploying nango to app=$KOYEB_NANGO_APP"
    echo ""
    deploy_group "nango" "${NANGO_SERVICES[@]}"
  elif [[ $# -gt 0 ]]; then
    run_migrations
    for target in "$@"; do
      local func_name="deploy_${target//-/_}"
      if declare -f "$func_name" &>/dev/null; then
        info "Deploying single service: $target"
        "$func_name"
      else
        err "Unknown service: $target"
        err "Run with --list to see available services"
        exit 1
      fi
    done
  else
    run_migrations
    ensure_app "$KOYEB_APP"
    ensure_app "$KOYEB_BUILDER_APP"
    ensure_app "$KOYEB_CHAT_APP"
    ensure_app "$KOYEB_PHOENIX_APP"
    ensure_app "$KOYEB_NANGO_APP"

    info "Deploying ${#BACKEND_SERVICES[@]} backend services to app=$KOYEB_APP"
    echo ""
    deploy_group "backend" "${BACKEND_SERVICES[@]}"

    info "Deploying workflow-builder-frontend to app=$KOYEB_BUILDER_APP"
    echo ""
    deploy_group "builder" "${BUILDER_SERVICES[@]}"

    info "Deploying chat-frontend to app=$KOYEB_CHAT_APP"
    echo ""
    deploy_group "chat" "${CHAT_SERVICES[@]}"

    info "Deploying phoenix to app=$KOYEB_PHOENIX_APP"
    echo ""
    deploy_group "phoenix" "${PHOENIX_SERVICES[@]}"

    info "Deploying nango to app=$KOYEB_NANGO_APP"
    echo ""
    deploy_group "nango" "${NANGO_SERVICES[@]}"

    echo ""
    ok "All services deployed. Verify with:"
    echo "  koyeb services list --app $KOYEB_APP"
    echo "  koyeb services list --app $KOYEB_BUILDER_APP"
    echo "  koyeb services list --app $KOYEB_CHAT_APP"
    echo "  koyeb services list --app $KOYEB_PHOENIX_APP"
    echo "  koyeb services list --app $KOYEB_NANGO_APP"
  fi
}

main "$@"
