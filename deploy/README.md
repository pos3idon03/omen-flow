# Local deployment

The stack runs with **no `.env` files and no API keys**:

```bash
docker compose up --build -d
```

Then open <http://127.0.0.1:3000> (builder) or <http://127.0.0.1:3001> (chat).
On Windows use `127.0.0.1`, not `localhost` (IPv6 loopback vs Docker publish).
Sign in with a mock user: `admin` / `admin123` or `dev` / `dev12345`.

Requires Docker Compose 2.24 or newer (optional `env_file` entries).

## What runs by default (core)

| Service | Purpose |
|---|---|
| `auth-gateway` | Login and JWTs (mock users, no Supabase) |
| `workflow-builder-backend`, `workflow-worker` | API and queue worker |
| `workflow-builder-frontend`, `chat-frontend` | UIs |
| `redis`, `checkpoint-db` | Queue and LangGraph checkpoints |
| `app-db`, `db-migrate`, `postgrest`, `supabase-gateway` | Local Postgres (pgvector) behind a Supabase-compatible REST path |

`db-migrate` applies `workflow-builder-backend/migrations/*.sql` once each, so
new migrations are picked up on the next `docker compose up`.

## Optional modules (profiles)

Enable with `--profile <name>` or `COMPOSE_PROFILES=a,b`:

| Profile | Adds |
|---|---|
| `ollama` | Local LLM (`ollama`) and a model puller (`ollama-pull`) |
| `mcp` | MCP tool servers, Gotenberg, SearXNG |
| `ocr` | `documents-reader` (PaddleOCR, up to 8 GB RAM) |
| `graph` | Neo4j for graph RAG |
| `skyvern` | Skyvern, its Postgres, MCP proxy (needs `mcp-skyvern/skyvern.env`) |
| `browser-use` | browser-use MCP (needs LLM credentials in `browser-use-mcp/.env`) |
| `sandbox` | Code-execution sandbox (build `sandbox-base` first, see compose comments) |
| `tracing` | Phoenix + its Postgres (also set `PHOENIX_ENABLED=true`) |
| `monitoring` | Prometheus, Loki, Promtail, Grafana, cAdvisor, exporters, arq-ui |
| `all` | All of the above |

```bash
COMPOSE_PROFILES=ollama,mcp docker compose up --build -d
```

## LLM without an API key

With the `ollama` profile the backend uses `ollama/llama3.2:3b` by default (pulled
automatically). To change it:

- Different local model: set `OLLAMA_PULL_MODELS` (what gets pulled) and
  `LLM_MODEL=ollama/<name>` (what the backend uses).
- Ollama already running on your host: skip the profile and set
  `OLLAMA_API_BASE=http://host.docker.internal:11434`.
- Hosted model: `LLM_MODEL=gemini/gemini-2.5-flash` plus `GEMINI_API_KEY=...`
  (or the matching key for another provider).
- NVIDIA GPU: add `-f deploy/compose.gpu.yml`.

The backend also reads models configured in the UI (stored in the database),
which take precedence over `LLM_MODEL`.

## Overriding configuration

Shipped defaults live in `deploy/env/*.env`. Optional per-service files are
read after them and win:

| File | Applies to |
|---|---|
| `auth-gateway/.env` | `auth-gateway` |
| `workflow-builder-backend/.env` | backend and worker |
| `browser-use-mcp/.env` | `browser-use` |
| `mcp-skyvern/skyvern.env` | `skyvern` |

Deployment-wide values (ports, shared secrets) come from your shell or a root
`.env` through Compose interpolation: `JWT_SECRET`, `ENCRYPTION_KEY`,
`MOCK_USERS_JSON`, `APP_ENV`, `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DB_NAME`,
`APP_DB_PORT`, `OLLAMA_MEMORY_LIMIT`, and others referenced as `${VAR:-default}`
in `docker-compose.yml`.

> [!WARNING]
> The default `JWT_SECRET`, `ENCRYPTION_KEY`, database passwords and mock users
> are public development values. Set your own before exposing the stack beyond
> your machine.

## Limitations of the local database

- **No file storage.** The backend stores attachments and uploaded images in
  Supabase Storage, which the local gateway does not provide. Chat/RAG file
  uploads need a hosted Supabase: set `SUPABASE_URL`, `SUPABASE_KEY`,
  `SUPABASE_SERVICE_ROLE_KEY` in `workflow-builder-backend/.env`.
- **No Supabase Auth.** Identity comes from the auth-gateway. Foreign keys to
  `auth.users` are dropped by `deploy/db/migrate.sh` so mock-user ids can be
  stored.
- **No Nango.** Nango-backed integrations (Gmail, GitHub, ...) are not part of
  the local stack.
- `supabase-gateway` ignores API keys and runs every request as `service_role`.
  It is only reachable on the compose network; never publish its port.

## Resetting

```bash
docker compose down -v   # also deletes all volumes, including the databases
```
