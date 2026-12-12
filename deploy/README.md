# Deployment

This page covers your own computer first, then
[one Linux server](#running-on-a-server).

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

Deployment-wide values (ports, shared secrets) come from your shell or a root
`.env` through Compose interpolation: `JWT_SECRET`, `ENCRYPTION_KEY`,
`REDIS_PASSWORD`, `SANDBOX_API_KEY`, `MOCK_USERS_JSON`, `APP_ENV`, `APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DB_NAME`,
`APP_DB_PORT`, `OLLAMA_MEMORY_LIMIT`, and others referenced as `${VAR:-default}`
in `docker-compose.yml`.

> [!WARNING]
> The default keys, passwords and mock users are public development values. On
> a server, use the [server setup](#running-on-a-server), which refuses to start
> with them.

### Ports, Redis and the sandbox

Only the gateway, backend and the two frontends are open to your network. Every
other published port answers on `127.0.0.1` only. Redis and `sandbox-service`
publish no port.

- Redis asks for `REDIS_PASSWORD`. To look inside, run
  `docker exec -it redis redis-cli`, which already knows the password. If you use
  another Redis, put its address in `REDIS_URL`. A password inside that address
  must be percent-encoded, and wins over `REDIS_PASSWORD`.
- `sandbox-service` answers only calls with `SANDBOX_API_KEY`. The backend and the
  worker send it, and only they share a network with the service.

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

## Running on a server

For one Linux server with Docker: Contabo, or a virtual machine on Azure or AWS.

Use a virtual machine, not a managed container service (Azure Container Apps,
AWS Fargate): the sandbox starts containers itself and needs the Docker socket.

`docker-compose.server.yml` adds to the local setup: every password and key is
required, real accounts replace the mock users, and only the gateway, backend and
frontends publish a port, on `127.0.0.1`, for an HTTPS proxy on the same server.

### 1. Accounts

Real accounts (`AUTH_PROVIDER=real`) need a [Supabase](https://supabase.com)
project, hosted or your own. It holds the accounts and their roles. Workflows and
all other data stay in `app-db` on your server. There is no account store without
Supabase.

The gateway creates the first administrator at its first start, from
`SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD`. Sign in with it and change
the password.

Add other people on the builder's **Roles** page (`/roles`). They choose their first
password with **Forgot password**, which needs a mail server (`SMTP_*`). Without one,
create the person with a password in the Supabase dashboard (Authentication, Users)
and then give them a role on the Roles page.

### 2. Settings

```bash
git clone <your repository> omen-flow && cd omen-flow
cp deploy/server.env.example .env && chmod 600 .env
```

Fill in every empty value that is not marked optional. The file has the command
that creates each one. Do this before the first start: a database keeps the
password it was created with, so changing the file later is not enough. To change
it, also run `ALTER ROLE <name> PASSWORD '<new>'` in that database.

Keys of language models go in `workflow-builder-backend/.env`, for example
`LLM_MODEL` and `GEMINI_API_KEY`. Run `chmod 600` on that file too.

### 3. Start

```bash
# Only with the sandbox profile:
docker build -t sandbox-base:latest -f sandbox-service/Dockerfile.sandbox sandbox-service/

docker compose -f docker-compose.yml -f docker-compose.server.yml up -d --build
```

`COMPOSE_FILE` in `.env` names both files, so a plain `docker compose up -d` and
`./rebuild.sh` do the same. If a value is missing, the start stops and names it.

Check the gateway with `docker logs auth-gateway`. It says
`Seed admin: ensured SuperAdmin` once the administrator exists.

### 4. HTTPS proxy

Point both names at the server, install [Caddy](https://caddyserver.com) on it, and
put this in `/etc/caddy/Caddyfile`. Caddy gets the certificates by itself.

```caddyfile
(omen) {
	# No public sign-up, and no metrics or API description for strangers.
	@closed path /auth/signup /api/metrics /api/docs* /api/redoc* /api/openapi.json
	respond @closed 404
}

builder.example.com {
	import omen
	reverse_proxy 127.0.0.1:3000
}

chat.example.com {
	import omen
	reverse_proxy 127.0.0.1:3001
}
```

The frontends pass `/api` to the backend and `/auth` to the gateway, so the proxy
needs nothing else. With this file, `WEBHOOK_BASE_URL` is
`https://builder.example.com/api`.

Answers arrive as server-sent events, which the proxy must not hold back. Caddy
sends them on at once and has no read timeout, so it needs no setting. With another
proxy, turn off response buffering and compression for `/api/` and allow at least
300 seconds without data (in nginx: `proxy_buffering off; gzip off;
proxy_read_timeout 300s;`).

> [!IMPORTANT]
> Keep the `/auth/signup` line. The gateway lets anyone who reaches that address
> create an account. Such an account has no role, but it is an account.

### 5. Firewall

Open 80 and 443, and 22 (SSH), best from your own address only. Close the rest in
the firewall of your provider: the Contabo firewall, an Azure network security
group, or an AWS security group.

Do not rely on `ufw` alone. A port that Docker publishes goes around `ufw` and is
open even when `ufw` says it is closed. The server setup publishes on `127.0.0.1`
only, which is not reachable from outside. Keep it that way.

To open Grafana or another internal page, use an SSH tunnel to its container:

```bash
# On the server: the address of the container
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' grafana
# On your computer, then open http://127.0.0.1:3300
ssh -L 3300:<address>:3000 you@server
```

Code in the sandbox can reach the internet, and with it the address where Azure and
AWS hand out the credentials of the virtual machine (`169.254.169.254`). If you use
the sandbox, give the machine no managed identity or IAM role. On AWS, also require
IMDSv2 with a hop limit of 1.

### 6. Redis services

Keep the Redis that comes with the stack, or use a single Redis. The app runs a
script that does not work on a Redis **cluster**, and some Redis plans on Azure and
AWS are clustered.

### 7. Updating

Make a backup first.

```bash
git pull
docker compose up -d --build
```

`db-migrate` applies new migrations. If `sandbox-service/Dockerfile.sandbox`
changed, build `sandbox-base` again (step 3).

### 8. Backups

| What | Why |
|---|---|
| `.env` and `workflow-builder-backend/.env` | Without `ENCRYPTION_KEY`, the bot tokens and API keys in `app-db` cannot be read |
| `app-db` | Workflows, channels, conversations |
| `checkpoint-db` | Paused runs, waiting plans and approvals |
| `redis` volume | The job queue, and waiting plans |
| `shared-files` volume | Files and the version history of workflows |
| `neo4j` volume | Graph RAG, with the `graph` profile |
| The Supabase project | Accounts and roles. See its own backup settings |

`app-db`, `checkpoint-db` and Redis belong together, so stop the app while you copy
them:

```bash
B="$HOME/omen-backup"; mkdir -p "$B" && chmod 700 "$B"
docker compose stop workflow-builder-backend workflow-worker

docker exec app-db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$B/app-db.dump"
docker exec checkpoint-db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$B/checkpoint-db.dump"
docker run --rm --volumes-from redis -v "$B:/backup" alpine \
  tar czf /backup/redis.tar.gz -C /data .
docker run --rm --volumes-from workflow-worker -v "$B:/backup" alpine \
  tar czf /backup/shared-files.tar.gz -C /app/data/shared .

docker compose start workflow-builder-backend workflow-worker
```

Copy the folder to another machine, and try a restore before you need one.

## Resetting

```bash
docker compose down -v   # also deletes all volumes, including the databases
```
