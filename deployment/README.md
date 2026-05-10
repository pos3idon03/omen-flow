# Omen Flow — Koyeb Deployment Guide

This folder contains everything needed to deploy the Omen Flow platform to
[Koyeb](https://www.koyeb.com) as **separate services spread across five Koyeb
apps**, connected via Koyeb's private mesh network.

## Architecture Overview

Production services are distributed across five Koyeb apps so that each
public-facing frontend gets its own unique URL.

```
Internet
  │
  ├─► omen-flow-builder  (Koyeb app)
  │     └─ workflow-builder-frontend  (public, nginx + SPA)
  │            ├─ /api/  ──► workflow-builder-backend  (cross-app mesh)
  │            ├─ /auth/ ──► auth-gateway              (cross-app mesh)
  │            └─ /admin/ ─► auth-gateway              (cross-app mesh)
  │
  ├─► omen-flow-chat  (Koyeb app)
  │     └─ chat-frontend              (public, nginx + SPA)
  │            ├─ /api/  ──► workflow-builder-backend
  │            ├─ /auth/ ──► auth-gateway
  │            └─ /admin/ ─► auth-gateway
  │
  ├─► omen-flow-phoenix  (Koyeb app)
  │     └─ phoenix                    (public, observability UI)
  │
  └─► omen-flow-nango  (Koyeb app)
        └─ nango-server               (public, integration platform UI)

omen-flow  (Koyeb app — backend + private services)
  │
  ├─ auth-gateway             ──► Supabase Postgres
  │
  ├─ workflow-builder-backend ──► Redis
  │                           ──► Neo4j (AuraDB)
  │                           ──► Supabase Postgres
  │                           ──► All MCP services
  │                           ──► sandbox-service
  │                           ──► documents-reader
  │
  ├─ workflow-worker (ARQ)    ──► Redis, Neo4j, MCP services
  │
  ├─ MCP tool servers (6 services, all private)
  │   drawio, firecrawl, playwright,
  │   mydata, excel, markitdown
  │
  ├─ documents-reader (OCR + PDF extraction)
  │
  ├─ sandbox-service (privileged code execution)
  │
  └─ redis (7-alpine)
```

All application services deploy from the **same GitHub monorepo**, each
targeting a different subdirectory via `--git-workdir`.

## Prerequisites

1. **Koyeb account** — sign up at <https://app.koyeb.com>
2. **Koyeb CLI** — install and authenticate:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/koyeb/koyeb-cli/master/install.sh | bash
   koyeb login
   ```
3. **GitHub repo** connected to Koyeb — link the repository in the Koyeb
   dashboard under *Settings > GitHub*.
4. **psql** — required for database migrations:
   ```bash
   sudo apt install postgresql-client -y
   ```
5. **External managed services** provisioned (see below).

## Managed Services Setup

Stateful services run **outside** Koyeb:

### Supabase (Postgres + Auth)

1. Create a project at <https://supabase.com/dashboard>
2. Note the project URL, anon key, service role key, and DB connection string
3. Set `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_DB_URL`
   in your `.env.production`
4. For backend: set `BACKEND_SUPABASE_URL` and `BACKEND_SUPABASE_KEY`

### Redis (self-hosted on Koyeb mesh)

Redis runs as a service inside the `omen-flow` backend app using `redis:7-alpine`.
Backend and worker reference it via `redis://redis.omen-flow.internal:6379/0`.

### Neo4j (AuraDB)

1. Create an instance at <https://console.neo4j.io>
2. Note the `neo4j+s://` URI, username, and password
3. Set `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` in your `.env.production`

### Phoenix Postgres

1. Provision a managed Postgres database (Koyeb Postgres, Neon, etc.)
2. Create a database for Phoenix
3. Set `PHOENIX_SQL_DATABASE_URL` in your `.env.production`

### Checkpoint DB (LangGraph persistence)

1. Provision a Postgres database (can reuse Supabase or separate)
2. Set `CHECKPOINT_DB_URI` in your `.env.production`

### Nango Postgres

1. Provision a managed Postgres database (Koyeb Postgres, Neon, etc.)
2. Set `NANGO_DB_HOST`, `NANGO_DB_PORT`, `NANGO_DB_USER`, `NANGO_DB_PASSWORD`,
   `NANGO_DB_NAME`, and `RECORDS_DATABASE_URL` in your `.env.production`

## Deployment Steps

### 1. Prepare environment

```bash
cd deployment
cp .env.template .env.production
# Edit .env.production with real values
```

### 2. Populate Koyeb secrets

```bash
./scripts/setup-secrets.sh .env.production

# Preview what would be set:
./scripts/setup-secrets.sh .env.production --dry-run
```

This reads every KEY=VALUE pair and creates a corresponding Koyeb secret.
The deploy script references these secrets via `@KEY` syntax.

### 3. Run database migrations

Migrations are automatically run by `deploy.sh` before deploying services
(unless `--skip-migrations` is passed). You can also run them independently:

```bash
./scripts/run-migrations.sh

# Preview only:
./scripts/run-migrations.sh --dry-run

# Or point to a specific DB:
SUPABASE_DB_URL='postgresql://...' ./scripts/run-migrations.sh
```

The script applies two SQL schema files in order:
1. `schema_auth_gateway.sql` — auth-gateway tables
2. `schema_backend.sql` — workflow-builder-backend tables

### 4. Deploy all services

```bash
export GITHUB_REPO="your-org/your-repo"
export KOYEB_APP="omen-flow"
export KOYEB_BUILDER_APP="omen-flow-builder"
export KOYEB_CHAT_APP="omen-flow-chat"
export KOYEB_PHOENIX_APP="omen-flow-phoenix"
export KOYEB_NANGO_APP="omen-flow-nango"
export KOYEB_REGION="fra"

./scripts/deploy.sh
```

The script automatically creates all five Koyeb apps if they don't exist.

#### Deploy by group

```bash
./scripts/deploy.sh --backend         # backend app services only
./scripts/deploy.sh --frontend        # all 4 frontend apps
./scripts/deploy.sh --builder         # workflow-builder-frontend only
./scripts/deploy.sh --chat            # chat-frontend only
./scripts/deploy.sh --phoenix         # phoenix only
./scripts/deploy.sh --nango           # nango only
```

#### Deploy a single service

```bash
./scripts/deploy.sh auth-gateway
./scripts/deploy.sh mcp-markitdown
```

#### Skip migrations

```bash
./scripts/deploy.sh --skip-migrations
./scripts/deploy.sh --skip-migrations --backend
```

#### List available services

```bash
./scripts/deploy.sh --list
```

### 5. Create a SuperAdmin user

After the first deployment, create an initial SuperAdmin user:

```bash
./scripts/create-superadmin.sh
./scripts/create-superadmin.sh --email admin@example.com
```

The script creates a user in Supabase Auth and assigns the `SuperAdmin`
platform role via direct DB insert. It reads credentials from
`.env.production` automatically.

### 6. Sync Nango Integrations to Production

After deploying the Nango server, replicate all locally configured integrations
(OAuth credentials, scopes, client IDs/secrets) to the production instance:

```bash
# Dry run — preview what would be synced:
./scripts/sync-nango-integrations.sh --dry-run

# Sync all integrations:
./scripts/sync-nango-integrations.sh

# Skip integrations that already exist on production:
./scripts/sync-nango-integrations.sh --skip-existing

# Overwrite existing integrations on production:
./scripts/sync-nango-integrations.sh --force

# Custom target URL:
./scripts/sync-nango-integrations.sh --target-url https://my-nango.example.com
```

The script reads credentials directly from the local `nango-db` container
(to avoid masked secrets from the API) and pushes them via the Nango REST API.
Requires: local Nango running, `jq`, `curl`, `docker`, and a production
`NANGO_SECRET_KEY` (from `--target-key`, env var, or `.env.production`).

### 7. Verify

```bash
koyeb services list --app omen-flow
koyeb services list --app omen-flow-builder
koyeb services list --app omen-flow-chat
koyeb services list --app omen-flow-phoenix
koyeb services list --app omen-flow-nango
```

Once healthy, your services will be available at:
- Builder: `https://workflow-builder-frontend-<org>.koyeb.app`
- Chat: `https://chat-frontend-<org>.koyeb.app`
- Phoenix: `https://phoenix-<org>.koyeb.app`
- Nango: `https://nango-server-<org>.koyeb.app`

## CI/CD — GitHub Actions

The `.github/workflows/deploy.yml` workflow automates deployments:

**Triggers:**
- **Tag push** — pushing a `version-*` tag redeploys all services
- **Manual dispatch** — select a single service (or `all`) from the Actions tab

**Pipeline stages:**
1. **Vulnerability scan** — Trivy scans source dependencies and Dockerfile
   misconfigurations for HIGH/CRITICAL issues
2. **Docker image scan** — builds each service image and scans it with Trivy
3. **Deploy** — runs `koyeb service redeploy` for the selected services (only
   after both scan jobs pass)

To trigger a deploy:

```bash
git tag version-1.2.3
git push origin version-1.2.3
```

## File Structure

```
deployment/
├── README.md                                # This file
├── .env.template                            # Environment variable template
├── .env.production                          # Production values (git-ignored)
├── nginx/
│   ├── workflow-builder-frontend.koyeb.conf # Nginx for Koyeb mesh
│   └── chat-frontend.koyeb.conf             # Nginx for Koyeb mesh
└── scripts/
    ├── deploy.sh                            # Create apps + deploy all services
    ├── setup-secrets.sh                     # Populate Koyeb secrets from .env
    ├── run-migrations.sh                    # Apply SQL schemas to Supabase
    ├── create-superadmin.sh                 # Create initial SuperAdmin user
    ├── schema_auth_gateway.sql              # Auth-gateway DB schema
    ├── schema_backend.sql                   # Backend DB schema
    ├── drop_all_tables.sql                  # Nuclear option — drops everything
    ├── teardown.sh                          # Delete all services and apps
    └── sync-nango-integrations.sh           # Sync integrations local → production
```

## Service Reference

| Service | App | Type | Port | Instance | Visibility | Health Check |
|---------|-----|------|------|----------|------------|--------------|
| workflow-builder-frontend | omen-flow-builder | web | 80 | nano | public | — |
| chat-frontend | omen-flow-chat | web | 80 | nano | public | — |
| phoenix | omen-flow-phoenix | web | 6006 | small | public | — |
| nango-server | omen-flow-nango | web | 3003 | small | public | — |
| auth-gateway | omen-flow | web | 8100 | small | private | `/health` |
| workflow-builder-backend | omen-flow | web | 8000 | medium | private | `/health` |
| workflow-worker | omen-flow | worker | — | medium | — | — |
| documents-reader | omen-flow | web | 8030 | large | private | `/health` |
| redis | omen-flow | tcp | 6379 | nano | private | — |
| mcp-drawio | omen-flow | web | 8018 | nano | private | — |
| mcp-firecrawl | omen-flow | web | 3000 | nano | private | — |
| mcp-playwright | omen-flow | web | 8021 | small | private | — |
| mcp-mydata | omen-flow | web | 8022 | nano | private | — |
| mcp-excel | omen-flow | web | 8023 | nano | private | `/health` |
| mcp-markitdown | omen-flow | web | 8024 | nano | private | — |
| sandbox-service | omen-flow | web | 8005 | small | private | `/health` |

**Total: 16 services across 5 Koyeb apps**

> **Local-only services:** `mcp-word` (8025), `mcp-powerpoint` (8026),
> `mcp-pdf` (8027), and `gotenberg` are defined in `docker-compose.yml` for
> local development but are **not deployed to Koyeb** in the current
> production configuration.

## MCP Internal Authentication

All MCP tool servers are protected by a shared API key passed in the
`x-mcp-api-key` HTTP header. The backend and worker include this key
automatically on every outgoing MCP connection.

Generate the key:
```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set `MCP_INTERNAL_API_KEY` in `.env.production` — it is consumed by the
backend, worker, and all `mcp-*` services.

## Updating a Service

To redeploy after code changes:

```bash
# Via CI: push a version tag
git tag version-1.2.4 && git push origin version-1.2.4

# Manual via CLI:
koyeb services redeploy workflow-builder-backend --app omen-flow
koyeb services redeploy chat-frontend --app omen-flow-chat
```

To update environment variables:

```bash
koyeb services update workflow-builder-backend --app omen-flow \
  --env "LLM_MODEL=gemini/gemini-2.5-pro"
```

## Teardown

```bash
./scripts/teardown.sh          # interactive confirmation
./scripts/teardown.sh --force  # skip confirmation
```

> **Note:** The teardown script only removes the main `omen-flow` backend app.
> To remove frontend apps, set `KOYEB_APP` to each app name and re-run, or
> delete them manually from the Koyeb dashboard.

## Inter-Service Communication

Services within the same Koyeb app communicate via private mesh DNS:
```
http://<service-name>.<app-name>.internal:<port>
```

### Backend app mesh (omen-flow)

- Backend -> DrawIO MCP: `http://mcp-drawio.omen-flow.internal:8018`
- Backend -> Firecrawl MCP: `http://mcp-firecrawl.omen-flow.internal:3000`
- Backend -> Playwright MCP: `http://mcp-playwright.omen-flow.internal:8021`
- Backend -> MyData MCP: `http://mcp-mydata.omen-flow.internal:8022`
- Backend -> Excel MCP: `http://mcp-excel.omen-flow.internal:8023`
- Backend -> MarkItDown MCP: `http://mcp-markitdown.omen-flow.internal:8024`
- Backend -> Documents Reader: `http://documents-reader.omen-flow.internal:8030`
- Backend -> Sandbox: `http://sandbox-service.omen-flow.internal:8005`
- Backend -> Redis: `redis://redis.omen-flow.internal:6379/0`
- Backend -> Neo4j: external `neo4j+s://` URL (AuraDB)
- Backend -> Phoenix: external public URL of the `omen-flow-phoenix` app (gRPC)

### Cross-app mesh (frontends -> backend)

Frontends in their own Koyeb apps reach backend services via cross-app mesh.
The nginx reverse-proxy inside each frontend container uses configurable
upstream env vars:

- `BACKEND_UPSTREAM=workflow-builder-backend.omen-flow.internal:8000`
- `AUTH_UPSTREAM=auth-gateway.omen-flow.internal:8100`

These are set automatically by `deploy.sh`.

**Important**: Free-tier instances are excluded from the mesh network and
cannot use `.internal` DNS. Use paid instances (nano or above) for all services.

## Environment Variables

The `.env.template` file documents every variable, grouped by service.
Key groups:

| Group | Variables | Consumed by |
|-------|-----------|-------------|
| Global | `APP_ENV`, `JWT_SECRET`, `ENFORCE_AUTH` | auth-gateway, backend, worker |
| Supabase | `SUPABASE_URL`, `SUPABASE_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_DB_URL` | auth-gateway, backend |
| LLM | `LLM_MODEL`, `LLM_TEMPERATURE`, `VERTEXAI_PROJECT`, etc. | backend, worker |
| Encryption | `ENCRYPTION_KEY` | backend |
| PII Guard | `PII_GUARD_ENABLED`, `PII_GUARD_STRATEGY`, etc. | backend |
| Governance | `GOVERNANCE_ENABLED`, `GOVERNANCE_POLICY_PATH`, etc. | backend |
| MCP Auth | `MCP_INTERNAL_API_KEY` | backend, worker, all mcp-* |
| Redis / Queue | `QUEUE_MAX_CONCURRENT`, `QUEUE_RATE_LIMIT_*` | backend |
| Graph Extraction | `GRAPH_LLM_CALL_TIMEOUT`, `GRAPH_BATCH_TIMEOUT`, etc. | worker |
| Neo4j | `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` | backend, worker |
| Phoenix | `PHOENIX_ENABLED`, `PHOENIX_COLLECTOR_ENDPOINT`, `PHOENIX_SECRET` | backend, phoenix |
| SMTP | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | auth-gateway |
| TOTP 2FA | `TOTP_ENCRYPTION_KEY`, `TOTP_ISSUER_NAME` | auth-gateway |
| Nango | `NANGO_DB_*`, `NANGO_SECRET_KEY`, `NANGO_SERVER_URL` | nango-server, backend |
| Frontend | `VITE_NANGO_PUBLIC_URL`, `VITE_NANGO_CONNECT_URL` | frontends |
| Koyeb | `KOYEB_APP`, `KOYEB_BUILDER_APP`, `KOYEB_CHAT_APP`, etc. | deploy.sh |

## Known Limitations

### Shared volumes

The local Docker Compose setup uses a `shared-files` volume shared between
backend, documents-reader, excel-mcp, and markitdown. Koyeb volumes cannot be
shared across services. For file sharing in production, migrate to
S3-compatible object storage (Cloudflare R2, AWS S3, or Supabase Storage).

### Sandbox service

The sandbox service requires Docker-in-Docker and deploys with `--privileged`.
This requires a Koyeb plan that supports privileged containers.

### Auto-deploy scope

Koyeb rebuilds a service whenever the tracked branch is pushed. In a monorepo,
a push triggers rebuilds for *all* services even if only one folder changed.
Disable auto-deploy on services that change infrequently:
```bash
koyeb services update mcp-drawio --app omen-flow --git-no-deploy-on-push
```

### Teardown is single-app

The `teardown.sh` script only targets the `KOYEB_APP` (backend) app. Frontend
apps (`omen-flow-builder`, `omen-flow-chat`, `omen-flow-phoenix`,
`omen-flow-nango`) must be deleted separately or via the Koyeb dashboard.

## Troubleshooting

### Service stuck in "Starting"
```bash
koyeb services logs <service-name> --app omen-flow
```
Check for missing env vars or failed health checks.

### Mesh DNS not resolving
Ensure the target service is healthy and both services are in the same region.
Free instances do not participate in the mesh. For cross-app mesh, both apps
must be in the same region.

### Build failures
```bash
koyeb deployments list --app omen-flow --service <service-name>
koyeb deployments logs <deployment-id>
```

### Health check failing
The deploy script sets HTTP health checks for services with `/health` endpoints.
If your service has a different health endpoint, update:
```bash
koyeb services update <service-name> --app omen-flow --checks <port>:http:/health
```

### Migration failures
```bash
# Re-run migrations independently:
./scripts/run-migrations.sh

# Or skip them during deploy:
./scripts/deploy.sh --skip-migrations
```
