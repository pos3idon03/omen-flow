# Deployment

This page covers your own computer first, then
[one Linux server](#running-on-a-server).

The stack runs with **no `.env` files and no API keys**:

```bash
docker compose up --build -d
```

Then open <http://127.0.0.1:3000> (builder) or <http://127.0.0.1:3001> (chat).
On Windows use `127.0.0.1`, not `localhost` (IPv6 loopback vs Docker publish).
Sign in with a mock user: `admin@local` / `admin123` or `dev@local` / `dev12345`.

Requires Docker Compose 2.24 or newer (optional `env_file` entries).

## What runs by default (core)

| Service | Purpose |
|---|---|
| `auth-gateway` | Login and JWTs (mock users, or real accounts in `app-db`) |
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
| `crawl` | Crawl4AI: agents read whole web pages with the Web Page Reader tool (up to 3 GB RAM) |
| `mcp-runner` | Runs MCP servers that start with `uvx` or `npx` (up to 2 GB RAM) |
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
- NVIDIA GPU, on your own computer:
  `docker compose -f docker-compose.yml -f deploy/compose.gpu.yml --profile ollama up -d`.
  On a server, append the file to `COMPOSE_FILE` in `.env` instead
  ([why](#3-start)).

The backend also reads models configured in the UI (stored in the database),
which take precedence over `LLM_MODEL`.

An agent whose PDF mode is `auto`, such as the General Assistant, reads attached files in the backend:
PDF, Word, Excel, PowerPoint, HTML and text files, without another service. Only the scanned pages of
a PDF go to a model, with one call per page. `PDF_OCR_MAX_PAGES` (default 50) limits those pages for
one PDF; pages with text are always read. With `llm_ocr` a model reads every page of a PDF, and the
limit is for all of them. The agent is told which pages were not read. Files are read in short
processes, at most 3 at once in the backend and 3 in the worker. A normal Word file needs 200 MB and a
PDF 60 MB. Each process may reserve 900 MB of addresses, which is at most about 620 MB of memory. One
file gets 180 seconds of work and about 10 million characters of text. The agent is told when there
was more.

## Your own MCP servers

In the builder, under Tools, add a server in one of three ways:

| Connection | For |
|---|---|
| HTTP (streamable) | Remote servers, with a bearer token, a key in the address, or headers of your own |
| SSE | Older remote servers |
| Command | Servers that start with `uvx` or `npx`. Needs the `mcp-runner` profile, and a `JWT_SECRET` of your own |

"Paste JSON config" reads the `mcpServers` block that most servers have in their documentation.
For example, for [Alpaca](https://docs.alpaca.markets/us/docs/trading-api-mcp):

```json
{"mcpServers": {"alpaca": {"command": "uvx", "args": ["alpaca-mcp-server"],
  "env": {"ALPACA_API_KEY": "...", "ALPACA_SECRET_KEY": "...", "ALPACA_PAPER_TRADE": "true"}}}}
```

This server can place orders. It trades on paper unless `ALPACA_PAPER_TRADE` is `false`, and
`ALPACA_TOOLSETS`, for example `account,stock-data`, limits what it offers.

- All commands run in one container, as one user. A harmful package there can read the keys of the
  other servers in it, so add only packages that you trust, best with a fixed version, as in
  `some-server==1.2.3`. Everybody with the role Builder or higher can add them.
- If you no longer trust a package, deleting its tool is not enough, as it may have left a process
  or files in the container. Run `docker compose up -d --force-recreate mcp-runner`, and replace
  the keys of all servers that start with a command.
- The runner can reach the backend. With the public `JWT_SECRET` of the local setup a package
  could sign itself in as an administrator, so the app refuses commands until you set your own:
  `JWT_SECRET=` with the output of `openssl rand -hex 32` in the root `.env`. Everybody then signs
  in again.
- Keys belong in the environment variables, which are stored encrypted. Every Builder can
  read the arguments. When the command or a variable changes, the saved keys must be entered again.
- The first start downloads the package and can take two minutes. A server that is not used for 15
  minutes stops, and starts again when it is needed.
- At most 8 run at once, as one can need 200 MB. `MCP_RUNNER_MAX_SERVERS` in `.env` changes that;
  raise the memory of `mcp-runner` in `docker-compose.yml` with it.
- Not supported: servers that start with `docker`.

### Servers with an OAuth login

Choose **OAuth** as the authentication of an HTTP or SSE server. Each person then connects their own
account: in the builder under Tools, in the chat under Settings > Connected accounts. A run uses the
account of the person it runs for; a schedule that of whoever last saved the schedule. A shared bot acts for
nobody, so it has no account. Without a connection the agent runs without the tool and says so.

- Leave **Client ID** empty when the server registers clients itself. Otherwise create an app at the
  provider, enter its client ID (and secret, if it has one), and give the provider both addresses that
  the form shows: `${FRONTEND_URL}/oauth/callback` and `${CHAT_FRONTEND_URL}/oauth/callback`.
- Tokens are stored encrypted, one per person and tool. Changing the address, the client or the scopes
  of a tool removes all its connections.
- A provider that gives no refresh token, such as Meta, asks people to connect again when the token
  ends. Meta Ads: URL `https://mcp.facebook.com/ads`, your Meta app ID as client ID, and scopes
  `ads_mcp_management ads_read` (add `ads_management` only for agents that may change ads). A token
  of a system user with the role Employee also works, with **Bearer** instead of OAuth.

## Connected apps: Gmail, Calendar, Outlook, Slack, HubSpot

People can connect their own accounts of these apps, without an app of your own at each provider. The
service [Composio](https://composio.dev) stands between: it has the sign-ins, and every request and
answer passes through it. An account belongs to one person, and only runs that act for this person use it.

1. Create a project at Composio, and set its API key as `COMPOSIO_API_KEY` in `.env`, with
   `COMPOSIO_REGION=us` or `eu`, as the project has it. Restart the backend and the worker.
2. Decide about the logs. On the free plan Composio keeps what agents read and write. Without logs you
   need a plan there that can turn them off. An admin says in the builder, under **Connected apps**,
   how it is set; people see it before they connect.
3. Enter `${CHAT_FRONTEND_URL}/oauth/callback` at Composio under Settings > General, as the address that
   checks who signed in. Without it no account can be connected: a link that somebody passed on could
   otherwise give away an account.
4. Turn on an app under **Connected apps**, and connect the first account yourself in the chat, under
   Settings > Connected accounts. That proves step 3, and from then on everybody can connect.

- **Add app** on the same page adds any other app that Composio can sign in to by itself, without a deployment.
  Choose up to 30 of its actions. Nobody has checked such an app for you: try it with a test account first. What
  Composio does not clearly mark as reading asks a person each time, and no builder can turn that off.
- The actions of an added app stay as they were when you saved. Save them again to get the newest version.
- After you change the actions of any app that is on, the schedule of each workflow with it must be saved again (not the
  workflow), or it does not run.
- **Rights** changes what the sign-in asks for, for new connections only. A provider can block a sign-in that asks
  for other rights than Composio's own: Google does so for some rights of Gmail.
- Was Gmail already on before the update that brought **Add app**? Open its **Rights** and enter `https://mail.google.com/` and
  `https://www.googleapis.com/auth/userinfo.email`, or Google goes on blocking the sign-in.
- Whatever changes something asks a person first. A builder can turn that off for an agent, but not for
  sending from a personal account, nor in an added app. In a schedule nobody is in the chat: choose the approvals page or
  Slack in the agent's approval settings, or the action is refused.
- Disconnecting ends the access here at once, and at the app within minutes. When Composio cannot be
  reached it is tried again until it works, so keep the key until then.
- The audit log has who used which action, never what was read or written. Traces of such runs have no
  texts. Conversations with an agent are kept like any other, and admins can open them.
- To move to another project at Composio, turn every app off first and wait some minutes.

## Web search for agents

- **SearXNG** (`mcp` profile) needs no key. Google, Startpage and others block it, so
  `searxng/settings.yml` lists engines that answered when it was last tested. When searches
  find little, the answer of the tool names the engines that refused.
- **Web Page Reader** (`crawl` profile) reads the pages behind the links of a search. Add it to
  an agent next to its search tools. A page can try to make an agent send data away in an
  address, so switch on the approval of this tool for agents that see private data.
  `CRAWL4AI_URL` names another Crawl4AI server than the one of this profile.
- **Google Maps** finds places, companies, addresses and routes worldwide. It asks Google's
  server, so no profile is needed, but a key is: in Google Cloud, enable billing and the API
  "Maps Experience agent tools" (`mapstools.googleapis.com`), make a key that may use only this
  API, and set a daily quota, because Google bills the requests after the free ones of each
  month. Enter the key in the builder under Tools. Google's terms ask for its links next to the
  results, and limit how long results are stored and what models may learn from them.

## Overriding configuration

Shipped defaults live in `deploy/env/*.env`. Optional per-service files are
read after them and win:

| File | Applies to |
|---|---|
| `auth-gateway/.env` | `auth-gateway` |
| `workflow-builder-backend/.env` | backend and worker |

To close sign-up on your own computer, set `SIGNUP_ENABLED=false` in both the root
`.env`, which hides the form, and `auth-gateway/.env`, which refuses it.

Deployment-wide values (ports, shared secrets) come from your shell or a root
`.env` through Compose interpolation: `LISTEN_ADDRESS`, `JWT_SECRET`, `ENCRYPTION_KEY`,
`AUTH_SERVICE_KEY`, `AUTH_GATEWAY_URL`, `REDIS_PASSWORD`, `SANDBOX_API_KEY`, `SANDBOX_NETWORK`, `MOCK_USERS_JSON`, `APP_ENV`,
`APP_DB_USER`, `APP_DB_PASSWORD`, `APP_DB_NAME`, `OLLAMA_MEMORY_LIMIT`, and others referenced as `${VAR:-default}`
in `docker-compose.yml`.

> [!WARNING]
> The default keys, passwords and mock users are public development values. On
> a server, use the [server setup](#running-on-a-server), which refuses to start
> with them.

### Ports, Redis and the sandbox

Every published port answers on `127.0.0.1` only, so nothing else in your network
reaches the app. Redis, `app-db` and `sandbox-service` publish no port.

- **Redis** asks for `REDIS_PASSWORD`. To look inside, run
  `docker exec -it redis redis-cli`, which already knows the password.
- **Another Redis:** put its address in `REDIS_URL` in
  `workflow-builder-backend/.env`. The root `.env` does not work for it.

  | `REDIS_URL` | Password used |
  |---|---|
  | `redis://host:6379/0` | `REDIS_PASSWORD` |
  | `redis://:secret@host:6379/0` | `secret` |
  | `redis://user:secret@host:6379/0` | `secret`, for `user` |
  | `redis://:@host:6379/0` | None, for a Redis without a password |

  Percent-encode special characters in the address. `REDIS_PASSWORD` needs none.
- **The app database:** `docker exec -it app-db psql -U omen`. To open port 5434 on
  `127.0.0.1` for a database program, use `deploy/compose.app-db-port.yml`. On a
  server, append it to `COMPOSE_FILE` ([why](#3-start)).
- **A website of your own that calls the app:** no other website may call the gateway or the
  backend from a browser. Name it in `CORS_ORIGINS` (separated by commas), at home in `auth-gateway/.env`
  and `workflow-builder-backend/.env`, on a server in the root `.env`. The builder and the chat need no entry. `*` lets in every website.
- **`sandbox-service`** answers only calls with `SANDBOX_API_KEY`. The backend and the
  worker send it, and only they share a network with the service.

### From a phone or another computer at home

> [!WARNING]
> The passwords of `admin@local` and `dev@local` are public, and so is the default `JWT_SECRET`, with
> which anyone can sign in without a password. Set both values below first. Do this only in a network
> that you trust, and never forward these ports in your router. For the internet, use the
> [server setup](#running-on-a-server).

In the root `.env`, with your own password and with the key that `openssl rand -hex 32` prints:

```
LISTEN_ADDRESS=0.0.0.0
JWT_SECRET=<the key>
MOCK_USERS_JSON=[{"username":"admin","password":"<your password>","email":"admin@local","platform_role":"SuperAdmin"}]
```

Run `docker compose up -d`. Then open `http://<address of this computer>:3001` (chat) or `:3000`
(builder) on the phone. `hostname -I` (Linux), `ipconfig` (Windows) or the network settings show the
address, such as `192.168.1.20`. If nothing opens, allow the two ports in the firewall of the computer.

`LISTEN_ADDRESS` also opens the gateway (8100) and the backend (8000). With the address of this
computer in your network in place of `0.0.0.0`, only that network reaches it, but `127.0.0.1` no longer works.

### How long a sign-in lasts

Seven days from the password (`JWT_EXPIRE_DAYS`). It ends earlier, on every device, when the password,
the second factor or the role changes or the person is deleted; whoever changes their own password stays
signed in there. A change reaches the backend with the next token, so within 15 minutes
(`ACCESS_TOKEN_MINUTES`). A run or a plan that is under way then still goes on to its end. More in
[auth-gateway/README.md](../auth-gateway/README.md#when-a-sign-in-ends).

### How long a step may work

There is no limit on how long a step of a plan works, only on how long it does nothing. Models answer
word by word, and each word, tool call and tool result counts. Set these in `workflow-builder-backend/.env`:

- `LLM_IDLE_TIMEOUT_SECONDS` (default 300): one model call that sends nothing for that long is given up and
  asked again, up to three times, then the fallback models are. A call that cannot answer word by word (Gemini
  through an AI Studio key when it has tools) sends its whole answer at the end, so
  there this is the limit of the whole answer, and it goes to the fallback models without being asked again.
  Raise it if such long answers are cut; the limit of a step follows.
- `DEEP_AGENT_STEP_IDLE_SECONDS` (default: the call limit + 90, so 390): a step that does nothing for that long
  stops with what it had done so far. It is checked about every 15 seconds. Set lower than the call limit + 90,
  a call that hangs may not be asked again before its step stops (the log says so).
- `VIDEO_WAIT_SECONDS` (default 1200): how long a run waits for a video. After that it goes on without it, and the
  video is put into the conversation when it is ready.
- `VIDEO_OPEN_PER_USER` (default 3): how many videos may be made at the same time for one person. For a workflow
  that a message to a shared bot started, that is its sender. Where nobody is known, as for a schedule without an
  owner, it is one conversation. Tests of agents and workflows count too. The steps of one run or plan do not count
  among themselves, and a video counts for 2 hours at most. Each is paid. One more is refused until one is ready.
- `LLM_TIMEOUT_SECONDS` (default 300): the limit of one request to a model, for each read of a reply that
  streams and for the whole of one that does not (such as a plan, a title, a check), and for Gemini on Vertex.
- `DEEP_AGENT_JOB_TIMEOUT` (default 7200): a whole plan, against an agent that never ends.
- `AGENT_MAX_ITERATIONS` (default 100): the most rounds an agent may take, whatever its settings ask for.

`LLM_CALL_TIMEOUT` and `DEEP_AGENT_STEP_TIMEOUT` are no longer read.

### Personal bots and the gateway

A person's own Slack or Telegram bot starts only the workflows that they may run at that
moment. For this the backend and the worker ask the gateway, at `AUTH_GATEWAY_URL`, with
`AUTH_SERVICE_KEY`. All three need the same key. If it is missing or wrong, or the gateway
does not answer, personal bots start nothing and say so. Shared bots and schedules do
not ask.

With the same key the backend asks for the name and the email address of who sent an
approval, to show them to the reviewer. If that fails, the approval is listed all the same,
and only senders who have a reviewer role themselves are named.

With `ENFORCE_AUTH=false` no rights are asked for and a personal bot may start everything, as
everybody may in the app.

### Models and MCP servers in your own network

Builders enter the addresses of models and MCP servers in the app. The backend refuses
an address in a private network when it is saved, tested and used, also after a
redirect. Otherwise such an address could lead to Redis or the databases.

To use Ollama, LM Studio or an MCP server in your own network, name its host in
`ALLOWED_PRIVATE_HOSTS` in the root `.env`, then run `docker compose up -d`:

```
ALLOWED_PRIVATE_HOSTS=host.docker.internal,gpu.lan,192.168.1.20
```

- Write host names or IP addresses without ports, separated by commas.
- On your own computer the default is `host.docker.internal`, which is the computer
  itself. Keep it in the list when you add others. On a server the list is empty.
- `host.docker.internal` covers every port of that computer that containers can reach.
- The services of `docker-compose.yml`, such as `redis` or `postgrest`, are refused even
  when they are in the list.
- The bundled MCP services, and the model server in `OLLAMA_API_BASE` or `LLM_API_BASE`,
  need no entry.

### What sandbox code can reach

Nothing: by default it has no network at all. It cannot call web addresses or install
packages. Python is there with pandas, numpy, scipy, matplotlib, openpyxl, XlsxWriter,
python-docx, pypdf and yfinance. yfinance is installed, but it fetches prices from Yahoo,
so it only gets data with `SANDBOX_NETWORK=bridge`.

`SANDBOX_NETWORK=bridge` in the root `.env`, then `docker compose up -d`, gives it the internet.
It stays cut off from Redis, the databases and `sandbox-service`, but the code, which a model
wrote, can then also send your data anywhere and reach your computer and your local network:

- **Docker Desktop:** every port that is open on your computer, `127.0.0.1` included,
  through `host.docker.internal`. That covers the published ports of this stack (the
  gateway with its public development users, Neo4j, Grafana and the other modules you
  turned on, and `app-db` if you opened its port) and any other program you run.
- **Docker Engine on Linux:** the ports that are open to your network, with `LISTEN_ADDRESS`
  also the gateway, backend and frontends, but not those on `127.0.0.1`.
- **Both:** the other devices in your network, such as the router, a NAS or a printer.

## The local database and files

- **Files.** Attachments, documents of knowledge bases, templates, exports and files that agents made lie in the
  `file-storage` volume. A link to a file works for one hour, for whoever has it. In texts,
  also those of bots, it begins with `WEBHOOK_BASE_URL`, and without one with
  `http://127.0.0.1:3000/api`. A model is given no private address, so without a public
  `WEBHOOK_BASE_URL` it does not see an attached picture. With the `ocr` profile it gets
  the text in it.
- **Space.** The app never deletes attachments, exports and files that agents made, so `file-storage` grows. With less than
  1 GB free on its disk the app refuses new files and says that the disk is full. The log of
  the backend has the reason. To see the size of each volume: `docker system df -v`.
- **Another storage.** The backend keeps files itself only while the host in `SUPABASE_URL` is
  `supabase-gateway`, so do not rename that service. With a hosted Supabase there, files go to
  its storage, but so does all other data of the backend: what is in `app-db` and
  `file-storage` does not move there.
- **Accounts.** Identity comes from the auth-gateway, which keeps real accounts in
  `auth.users` of `app-db`. Foreign keys to `auth.users` are dropped by
  `deploy/db/migrate.sh` so mock-user ids can be stored.
- `supabase-gateway` ignores API keys and runs every request as `service_role`.
  It is only reachable on the compose network; never publish its port.

## Running on a server

For one Linux server: Contabo, or a virtual machine on Azure or AWS. It needs
Docker Engine 28 or newer and Docker Compose 2.24.4 or newer (`docker version`,
`docker compose version`). Before version 28, other machines on the same network
could reach ports that Docker publishes on `127.0.0.1`.

Use a virtual machine, not a managed container service (Azure Container Apps,
AWS Fargate): the sandbox starts containers itself and needs the Docker socket.

`docker-compose.server.yml` adds to the local setup: every password and key is
required, real accounts replace the mock users, and only the gateway, backend and
frontends publish a port, on `127.0.0.1`, for an HTTPS proxy on the same server.

### 1. Accounts

Real accounts (`AUTH_PROVIDER=real`) live in `app-db`, with all other data: the
table `auth.users` holds the people and their password hashes (bcrypt), the schema
`auth_gateway` their roles. Profile pictures are in the volume `avatars`. Nothing
else is needed.

The auth-gateway signs in to `app-db` with its own account, `auth_gateway`, not the
database administrator. `db-migrate` creates it and sets its password from
`AUTH_DB_PASSWORD` at every start, so a new password in `.env` and
`docker compose up -d` are enough. It owns only `auth.users` and its schema
`auth_gateway`, and cannot read the app's tables.

The gateway creates the first administrator at its first start, from
`SEED_ADMIN_EMAIL` and `SEED_ADMIN_PASSWORD`. Sign in with it and change
the password.

Add other people on the builder's **Roles** page (`/roles`). They choose their first
password with **Forgot password**, which needs a mail server (`SMTP_*`). Without one,
turn on sign-up for a moment (`SIGNUP_ENABLED=true`), let the person sign up, turn it
off again and give them a role on the Roles page.

Public sign-up is closed, and the builder and the chat hide it.
`SIGNUP_ENABLED=true` in `.env` opens it.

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

Use plain `docker compose` from here on. `-f` replaces `COMPOSE_FILE`, so a command
that names only some of the files leaves the server setup out. To add a file, append
it in `.env`, for example for an NVIDIA GPU:

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.server.yml:deploy/compose.gpu.yml
```

If it happens anyway, `AUTH_PROVIDER=real` in `.env` makes the gateway refuse to
start, so the mock users do not work. That is why the server setup does not start
without this line.

Check the gateway with `docker logs auth-gateway`. It says
`Seed admin: ensured SuperAdmin` once the administrator exists.

### 4. HTTPS proxy

Point both names at the server, install [Caddy](https://caddyserver.com) on it, and
put this in `/etc/caddy/Caddyfile`. Caddy gets the certificates by itself.

```caddyfile
(omen) {
	# Not for strangers: metrics, the state of the queue, the API description.
	# The other /api/webhooks addresses stay open: Slack and Telegram call them.
	# /internal is only for the backend, which asks the gateway directly.
	@closed path /internal/* /api/metrics /api/webhooks/queue/status /api/docs* /api/redoc* /api/openapi.json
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
needs nothing else. If you do put the gateway itself (port 8100) behind a proxy, pass on
only `/auth/*` and `/admin/*`, never `/internal/*`. With this file, `WEBHOOK_BASE_URL` is
`https://builder.example.com/api`.

Answers arrive as server-sent events, which the proxy must not hold back. Caddy
sends them on at once and has no read timeout, so it needs no setting. With another
proxy, turn off response buffering and compression for `/api/` and allow at least
300 seconds without data (in nginx: `proxy_buffering off; gzip off;
proxy_read_timeout 300s;`).

Sign-in attempts are limited per visitor. The gateway takes the visitor's address
from `X-Forwarded-For`, which Caddy sets itself: it ignores what a visitor sends.
If something stands in front of Caddy, such as a cloud load balancer, set
`trusted_proxies` in Caddy, or all visitors share one limit. Another proxy must
replace the header too, not add to it (in nginx:
`proxy_set_header X-Forwarded-For $remote_addr;`). All addresses of one IPv6 /64
network count as one visitor.

The frontends believe the address that a proxy on a private network names, and close
the paths of `@closed` under `/api` themselves too. So nothing but your proxy may reach
them on a private network. On a server where Caddy runs in Docker and serves other
apps too, give it a network of its own with the frontends, as
[`deploy/compose.contabo.yml`](compose.contabo.yml) does, never one that all apps
share. Its site blocks then name the containers
(`reverse_proxy workflow-builder-frontend:80`, `reverse_proxy chat-frontend:80`) and
keep `import omen`.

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

Code in the sandbox has no network. If you give it the internet with
`SANDBOX_NETWORK=bridge`, it also reaches the address where Azure and AWS hand out the
credentials of the virtual machine (`169.254.169.254`). Then give the machine no
managed identity or IAM role. On AWS, also require IMDSv2 with a hop limit of 1.

The same holds for the `crawl` profile: its browser opens pages of strangers and needs the
internet. Crawl4AI refuses private addresses itself. Let the server refuse them too, so that a
flaw there opens nothing. The rules only stop connections that the browser begins, and are
gone after a restart unless you save them, for example with `iptables-persistent`:

```bash
for net in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 169.254.0.0/16; do
  sudo iptables -I DOCKER-USER -i omen-crawl -d $net -m conntrack --ctstate NEW -j DROP
done
sudo iptables -I INPUT -i omen-crawl -m conntrack --ctstate NEW -j DROP
```

The `mcp-runner` profile runs packages that somebody else wrote. With it these rules are not
optional: run them once more with `omen-mcp-runner` in place of `omen-crawl`, and give the machine no
managed identity or IAM role, as above. An MCP server that must reach your own network needs an
exception above them. The backend stays reachable for the runner, and asks for a login.

The service for Yahoo Finance (profile `mcp`) also needs the internet: it runs packages that others wrote
(yfinance and what that needs) and reads what Yahoo sends. It shares a network only with the backend and the
worker. Run the same rules with `omen-yahoo`, so that a flaw there does not reach your own network.

### 6. Redis services

Keep the Redis that comes with the stack, or use a single Redis. The app runs a
script that does not work on a Redis **cluster**, and some Redis plans on Azure and
AWS are clustered.

Run only one `workflow-worker` for a Redis: as it starts, it takes over every job that a
killed worker had left, so a second one would run the jobs of the first again.

### 7. Updating

Make a backup first.

```bash
git pull
# New: the key with which the backend asks the gateway (adds it once)
grep -q '^AUTH_SERVICE_KEY=.' .env || printf '\nAUTH_SERVICE_KEY=%s\n' "$(openssl rand -hex 32)" >> .env
docker compose up -d --build
```

If `.env` misses another value that the new version needs, the start stops and names it.
`deploy/server.env.example` describes all of them.

Update the backend, the worker and both frontends together, as this command does:
an older page cannot answer the approvals of a newer backend. People who have the
builder or the chat open must reload the page.

Choose an embedding model in Settings: `MEMORY_EMBEDDING_MODEL` and the old default are gone, and without one no new memories are made and only pinned ones are found.

From a version with Google Search, Google Maps, URL Context and Code Execution:

- These four tools worked only with Gemini models and are gone. Agents that had one run without
  it. Give them SearXNG search, Web Page Reader, the sandbox or the new Google Maps tool, which
  works with every model and needs a key (see "Web search for agents").
- Web Page Reader needs `crawl` in `COMPOSE_PROFILES` and a `CRAWL4AI_API_TOKEN` in `.env`.
- Migration `083` deletes the four tools and takes them out of saved agents and workflows. Stop
  the old backend and worker before it runs: an old backend that starts after it adds the tools
  again, and the migration does not run twice.

From a version in which every new node got the model Gemini 2.5 Flash (before migration `084`):

- Nodes and agents that still have that old default use the primary model from now on. Their prompts
  and data go to the vendor of that model. A model that somebody chose stays.
- Before the update, set a primary model in Settings, or `LLM_MODEL`. Without either, the small
  local Ollama model is used.
- The migration cannot be undone. To be able to go back, dump the tables `nodes` and
  `standalone_agents` first, into a file that only you can read, as it can hold keys:

  ```bash
  (umask 077; docker exec app-db sh -c \
    'pg_dump -Fc -t nodes -t standalone_agents -U "$POSTGRES_USER" "$POSTGRES_DB"' > ~/before-084.dump)
  ```

- Reload open builder pages: an old page still gives new nodes the old default.
- An old export brings the old default back when it is imported. Choose the model again there.
- A model of Vertex AI that was saved with a web address as its base URL no longer works. Empty the
  field or enter a Google location, such as `europe-west1`.

From a version before sign-ins had an end (gateway migration `007`):

- Put a new `JWT_SECRET` in `.env`. Older tokens last for days, and the gateway would still renew
  them. Everybody signs in once more.
- `.env` still has `SANDBOX_NETWORK=bridge` from the older example. Change it to `none`, unless the
  code in the sandbox needs the internet. With the `sandbox` profile, build `sandbox-base` again.

`db-migrate` applies new migrations, and the gateway its own when it starts. If
`sandbox-service/Dockerfile.sandbox` changed, build `sandbox-base` again (step 3).

With the `sandbox` profile: at its start `sandbox-service` removes the sandboxes that it
left behind when it was stopped. It knows them by the name of the Compose project. Those
of older versions carry no name and stay. Remove them once, before `docker compose up`,
if no other installation uses the same Docker:

```bash
docker compose stop sandbox-service
docker ps -aq --filter label=sandbox.session | xargs -r docker rm -f
```

### 8. Backups

| What | Why |
|---|---|
| `.env` and `workflow-builder-backend/.env` | Without `ENCRYPTION_KEY`, the bot tokens and API keys in `app-db` cannot be read |
| `app-db` | Workflows, channels, conversations |
| `checkpoint-db` | Paused runs, waiting plans and approvals |
| `redis` volume | The job queue, and waiting plans |
| `shared-files` volume | Files that tools work on, and the version history of workflows |
| `file-storage` volume | Attachments, documents of knowledge bases, templates, exports and files that agents made |
| `documents-reader-data` volume | Files that waiting runs still have to read, for up to 7 days, with the `ocr` profile |
| `neo4j` volume | Graph RAG, with the `graph` profile |
| `avatars` volume | Profile pictures |

The app deletes its internal record of a finished plan from `checkpoint-db` after 30 days without activity; those of plans that wait, were stopped or asked the user a question stay.

`app-db`, `checkpoint-db`, `file-storage` and Redis belong together, so stop the app while you copy
them:

```bash
B="$HOME/omen-backup"; mkdir -p "$B" && chmod 700 "$B"
docker compose stop workflow-builder-backend workflow-worker

find . -maxdepth 2 -name .env | tar czf "$B/env-files.tar.gz" -T -
docker exec app-db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$B/app-db.dump"
docker exec checkpoint-db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$B/checkpoint-db.dump"
docker run --rm --volumes-from redis -v "$B:/backup" alpine \
  tar czf /backup/redis.tar.gz -C /data .
docker run --rm --volumes-from workflow-worker -v "$B:/backup" alpine \
  tar czf /backup/shared-files.tar.gz -C /app/data/shared .
docker run --rm --volumes-from workflow-worker -v "$B:/backup" alpine \
  tar czf /backup/file-storage.tar.gz -C /app/data/files .

# Only with the ocr profile:
docker run --rm --volumes-from documents-reader -v "$B:/backup" alpine \
  tar czf /backup/documents.tar.gz -C /app/data/documents .

# Only with the graph profile. Neo4j must not run while its files are copied.
docker compose stop neo4j
docker run --rm --volumes-from neo4j -v "$B:/backup" alpine \
  tar czf /backup/neo4j.tar.gz -C /data .
docker compose start neo4j

docker compose start workflow-builder-backend workflow-worker
```

Leave out the command for `file-storage` when the running version does not have that volume yet,
and when you restore such a backup.

The folder now holds every password. Copy it to another machine, encrypted, and try
a restore before you need one.

### 9. Restoring

On a new server, or after `docker compose down -v`, which deletes all data. Use the
same version of the code as the backup, and run this in the repository.

> [!WARNING]
> This overwrites the `.env` files in the repository, with every key and password
> in them, and replaces both databases. Do not run it over data you still need: the
> Redis, shared, stored, document and Neo4j files would be mixed with those of the backup. The first
> command keeps a copy of the present `.env` files in your home folder.

```bash
(umask 077; find . -maxdepth 2 -name .env |
  tar czf "$HOME/env-before-restore-$(date +%Y%m%d-%H%M%S).tar.gz" -T -)

B="$HOME/omen-backup"
tar xzf "$B/env-files.tar.gz"
docker compose up --no-start --build        # creates empty volumes, starts nothing

docker run --rm --volumes-from redis -v "$B:/backup" alpine \
  tar xzf /backup/redis.tar.gz -C /data
docker run --rm --volumes-from workflow-worker -v "$B:/backup" alpine \
  tar xzf /backup/shared-files.tar.gz -C /app/data/shared
docker run --rm --volumes-from workflow-worker -v "$B:/backup" alpine \
  tar xzf /backup/file-storage.tar.gz -C /app/data/files
# Only with the ocr profile:
docker run --rm --volumes-from documents-reader -v "$B:/backup" alpine \
  tar xzf /backup/documents.tar.gz -C /app/data/documents
# Only with the graph profile:
docker run --rm --volumes-from neo4j -v "$B:/backup" alpine \
  tar xzf /backup/neo4j.tar.gz -C /data

docker compose up -d app-db checkpoint-db
for db in app-db checkpoint-db; do
  until docker exec $db pg_isready -q -h 127.0.0.1; do sleep 1; done
  docker exec -i $db sh -c \
    'pg_restore --clean --if-exists --create -U "$POSTGRES_USER" -d postgres' < "$B/$db.dump"
done

docker compose up -d
```

## Resetting

```bash
docker compose down -v   # also deletes all volumes, including the databases
```
