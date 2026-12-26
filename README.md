A **workflow builder** platform for designing and running **agentic AI workflows** via a visual drag-and-drop editor. Workflows are executed as LangGraph-based graphs, can be triggered by Telegram and Slack bots, scheduled, or run on demand. The system includes RAG (Retrieval-Augmented Generation), tool integrations (including MCP servers), and a separate chat frontend for conversing with workflows.

The application is **dockerized** and runs as a set of microservices.

---

## Architecture Overview

| Component | Description |
|-----------|-------------|
| **workflow-builder-backend** | FastAPI API: workflows, execution, channels, RAG, tools, LLM configs, analytics, scheduler, planner |
| **workflow-worker** | ARQ worker for async job processing (Redis-backed queue) |
| **workflow-builder-frontend** | React (Vite) UI for editing workflows, managing tools, RAG, prompts, LLM configs, usage, settings |
| **chat-frontend** | React UI for chatting with workflows (route messages, resume threads, manage conversations) |
| **sandbox-service** | Isolated code execution for workflow nodes (Docker-based sandbox) |
| **MCP servers** | Excel, Word, PowerPoint, PDF, MarkItDown, Draw.io, Yahoo Finance, web search (SearXNG), web pages (Crawl4AI) — used as tools by workflows |
| **mcp-runner** | Runs MCP servers of others that start with `uvx` or `npx` |
| **Infrastructure** | Neo4j (graph DB), Redis (queue + cache), Ollama (local LLM), ARQ UI (queue dashboard) |

---

## Core Functionalities

### 1. Workflows

- **CRUD**: Create, list, get, update, delete workflows.
- **Visual editor**: Workflows are graphs of **nodes** and **edges**. The frontend provides a canvas to add, move, connect, and remove nodes.
- **Manifest**: Each workflow has a manifest (nodes + edges) and optional state/memory; guardrails (e.g. PII) can be configured per workflow.
- **Node types**:
  - **Control flow**: `start`, `trigger`, `end`.
  - **Execution**: `agent` (LLM + tools, knowledge and files), `transformer` (**Code step**: a fixed calculation that the AI writes from a description and a person approves), `router` (**Decision**: chooses the next step by rules or by a decision model), `human` (**Approval**: a person approves or rejects, each with its own arrow, which may lead back to an earlier step). See the [invoice approval demo](docs/demo/invoice-approval/README.md). Agent nodes and code steps run code in a [sandbox](#sandboxes).
- **Compilation & execution**:
  - **Compile**: Build the LangGraph from the current manifest.
  - **Execute**: Run with a message (and optional thread ID, attachments); supports **streaming** (SSE).
  - **Threads**: Conversation history and interrupt/resume (e.g. after human approval) are managed per thread; threads can be terminated and history retrieved.

### 2. Channels & Triggers

- **Channels**: Telegram and Slack bots, each with its own bot token. A message to a bot is routed to a workflow, and the result returns to the same conversation. See [Telegram and Slack bots](#telegram-and-slack-bots).
- **Approvals**: Guarded actions wait for a reviewer, who answers on the **Approvals** page or, for shared Slack bots, with the buttons in Slack. An action that cannot be shown in full cannot be approved.
- **Routing logs**: List recent routing activity for observability.

### 3. Execution & Chat

- **Execution API**: Compile, execute (sync/stream), resume (sync/stream), terminate thread, get thread history.
- **Chat API**: List workflows for chat; route a message to a workflow (sync/stream); resume interrupted threads (stream); CRUD for conversations and conversation history. The **chat-frontend** consumes these to let users pick a workflow and chat (with resume/interrupt support).

### 4. RAG (Retrieval-Augmented Generation)

- **Stores**: CRUD for RAG stores (knowledge bases).
- **Documents**: Upload/delete documents; extract (and cancel) for processing into chunks; status and graph-sample for inspection.
- **Query**: Query a store (e.g. for testing or to check what an agent will find).
- **Evaluation**: Run evaluations and manage ground-truth Q&A; fetch latest evaluation results.
- **Knowledge of an agent**: choose the stores in the Knowledge tab of an Agent step. They use hybrid search (vector + keyword), optional reranking and multi-query, backed by Neo4j and configured embeddings.

### 5. Tools & Integrations

- **Tools**: CRUD for tools; test tool connection. They come from the MCP servers above, the code sandbox, and [other MCP servers that you add](deploy/README.md#your-own-mcp-servers): over HTTP or SSE, or started with `uvx` or `npx`.
- **Yahoo Finance**: a built-in tool for share prices, price history, financial statements and company news. It needs the `mcp` profile and no key. The data can be delayed and is for personal use: check the terms of Yahoo before commercial use.
- **Tool instructions**: Per-tool instructions (CRUD) to guide the agent on how to use each tool.

### 6. LLM & Prompts

- **Decision models**: models that answer typed questions with probabilities, such as which step comes next. In **Settings → Decision Models** choose a primary and a secondary one and a confidence threshold. A config of vendor `typesafe` and type *Decision* is Jev, asked at the System One API of TypeSafe; give a base URL for another host of that API, such as Azure AI Foundry. Without a key of its own, only `api.typesafe.ai` gets `TYPESAFE_API_KEY` of the server. At vendor `openrouter`, a config of type *Decision* (such as `typesafe/jev-1.16`) is asked at OpenRouter's own decisions API with the OpenRouter key (its own, or `OPENROUTER_API_KEY` of the server when no base URL is given). Any chat model, for example at OpenRouter, Azure or Ollama, can answer in its place; at OpenRouter it needs another type than *Decision*. A **router** of type *Decision model* chooses among the steps it is connected to, by their names and descriptions, and takes its route for unsure answers when the answer is less sure than the threshold or no decision model answers.

- **LLM configs**: CRUD and test connection for LLM provider configurations (used by workflow nodes and planner).
- **Prompts**: CRUD for reusable prompt templates. An agent that takes one keeps its own text and stays linked: its Prompt tab says when the library has a newer version, compares the two and updates when you choose to. **Used by** on the Prompts and Skills pages lists the agents and workflow steps that use each one.
- **Shared agents**: a workflow step can be linked to an agent instead of having a copy of it. It always has the newest version, or stays on the one you choose, and only its own extra instructions are kept in the step. **Used by** on the Agents page lists the linked steps, and an agent that steps follow cannot be deleted. An export contains the settings instead of the link.
- **Suggested agents**: before an agent is created or planned, and when a step is added to a workflow, the primary model names up to three existing agents that may already do the work, with the reason. You can always go on with a new one. The workflow planner knows the existing agents too, and shares one in a step when it does the whole work.
- **Approval of agent changes**: turn on **Require approval** in the editor of an agent, and what is saved stays a draft that only its test chat uses. Another person with the Builder role or higher sees the differences and approves it or sends it back; only then does it reach chats and linked workflow steps. Only an Admin can turn this off. Changes of the tools, skills and model configurations that the agent uses need no approval.
- **Version history**: every change of a prompt, a tool's texts, an agent or a skill is kept with who made it. Each version can be compared with the current one and restored. Keys are never kept.
### 7. Planner

- **Planner (stream)**: Natural-language workflow planning. Accepts a message and optional conversation history (and workflow ID); streams back a plan (e.g. suggested graph) via SSE. Used to generate or refine workflows from descriptions.

### 8. Scheduler

- **Schedules**: Attach schedules to workflows (interval presets or custom cron); get/delete schedule. A background **scheduler loop** runs workflows on their next run time.

### 9. Analytics & Usage

- **Analytics**: Summary, token usage over time, usage by model, usage by workflow (Phoenix-backed — self-hosted UI at port 6006).
- **Usage dashboard** in the frontend for monitoring consumption.

### 10. Other

- **Departments**: CRUD for departments (e.g. for organizing workflows or access).
- **Office**: Office/agents listing and status stream (internal or external integrations).
- **Settings**: System-wide settings (e.g. default LLM); get/update.
- **Attachments**: Upload attachments (e.g. for chat or execution).
- **Health**: Health check endpoint for the API.

---

## Frontend Pages (workflow-builder-frontend)

| Route | Purpose |
|-------|--------|
| `/` | Dashboard |
| `/workflows/:id` | Workflow editor (canvas, nodes, edges) |
| `/llm-configs` | LLM provider configs |
| `/tools` | Tools list and management |
| `/tools/:id/instructions` | Tool instructions for a tool |
| `/approvals` | What waits for a reviewer |
| `/prompts` | Prompt library |
| `/usage` | Usage dashboard |
| `/rag` | RAG stores list |
| `/rag/:id` | RAG store detail (documents, query, evaluate) |
| `/office` | Office/agents |
| `/settings` | Settings |
| `/documentation` | Documentation |

The **chat-frontend** provides the chat UI: select workflow, send messages, view history, and resume interrupted threads.

---

## Use Cases

1. **Support triage** — People write to a Telegram or Slack bot; the workflow classifies the request, drafts a reply using RAG over internal docs, and optionally pauses for human approval.
2. **Slack approval flows** — Run a workflow that proposes an action (e.g. spend, content publish); send an interactive Slack message; on Approve/Reject, the workflow continues and uses its tools.
3. **Scheduled reporting** — Attach a schedule to a workflow that pulls data (e.g. via tools or APIs), runs analysis or summarization with an LLM, and returns the report.
4. **Internal knowledge Q&A** — Build a RAG store from company docs; expose a chat workflow that queries the store and answers in natural language, with citations and optional human review for sensitive topics.
5. **Document creation** — Ask in the chat for a report, a spreadsheet or slides; agents write the Word, Excel, PowerPoint or PDF file.
6. **Content moderation pipeline** — Messages arrive via Telegram or Slack; workflow runs PII guardrails, uses an agent to assess policy compliance, and routes to an Approval step for borderline cases before archiving or escalating.
7. **Multi-step research agents** — Chat or trigger a workflow that plans tasks, calls tools (e.g. web search, Excel), uses knowledge graphs, and iterates through Decision and Approval steps until a final answer or deliverable is produced.
8. **Planner-driven workflow design** — Describe a process in natural language; use the planner to generate or refine a workflow graph; drop it into the editor, wire triggers and tools, then run and iterate.
9. **Department-specific bots** — Per department (or team), deploy workflows that combine shared RAG stores and prompts with department-specific tools (e.g. Excel for ops) and channels (Slack workspace, Telegram group).
10. **Auditable assistive workflows** — Run workflows that always pass sensitive steps through an Approval step; use the Approvals page or Slack buttons for traceability; track token usage and routing logs for cost and compliance.

---

## Value for Organizations

1. **Unified automation** — One platform to design, trigger, and run agentic workflows from chat, Telegram, Slack, and schedules instead of stitching separate scripts and services.
2. **Governance and control** — Human-in-the-loop nodes, guardrails, and approvals keep critical decisions and sensitive data under human oversight while automating the rest.
3. **Knowledge reuse** — RAG stores and shared prompts let workflows consistently use up-to-date internal knowledge without hardcoding it into each flow.
4. **Faster iteration** — Visual editor and natural-language planner reduce the time from idea to runnable workflow; streaming and thread resume improve feedback loops.
5. **Observability** — Routing logs, analytics, usage by workflow/model, and self-hosted Phoenix tracing support debugging, cost control, and compliance reporting.
6. **Channel flexibility** — Same workflow logic can be triggered or continued via the channel that fits the context (chat, Slack, Telegram, API), improving adoption and reach.
7. **Tool ecosystem** — MCP servers let workflows use existing tools (documents, spreadsheets, diagrams, web search) without one-off connectors.
8. **Scalable execution** — Async workers, Redis-backed queue, and scheduler allow many workflows and runs without blocking the API; rate limiting and backpressure protect downstream services.
9. **Separation of concerns** — Clear split between design (editor), conversation (chat frontend), and execution (backend/worker) supports different roles (builders, end-users, ops) and safe rollouts.
10. **Cost and efficiency** — Usage dashboards and per-workflow analytics help organizations optimize model choice, prompt design, and RAG usage to balance quality and cost.

---

## Running the Project

- **Docker**: Docker Compose 2.24 or newer. From the repo root, run `docker compose up --build -d`. It needs no `.env` files and no API keys; optional services (Ollama, MCP servers, Neo4j, monitoring, ...) are opt-in profiles. See [`deploy/README.md`](deploy/README.md). Backend: port **8000**; workflow-builder-frontend: **3000**; chat-frontend: **3001**; Redis publishes no port; Neo4j: **7474** (HTTP), **7687** (Bolt); Ollama: **11434**; ARQ UI: **8070** (this computer only); Phoenix UI: **6006**; MCP ports as in `docker-compose.yml`. Everything answers on this computer only, because the accounts of a fresh installation are public. To use the app from a phone at home, [set your own password first](deploy/README.md#from-a-phone-or-another-computer-at-home).
- **Windows + Docker Desktop (frontends “don’t load” in Chrome)**: Browsers often resolve `localhost` to IPv6 (`::1`). Published container ports are usually reachable on **IPv4 loopback only** (`127.0.0.1`), so `http://localhost:3000` may hang or show `ERR_CONNECTION_RESET` while **`http://127.0.0.1:3000`** (workflow builder) and **`http://127.0.0.1:3001`** (chat) work. If unsure, run `curl -v http://localhost:3000/` vs `curl -v http://127.0.0.1:3000/` from the same machine.
- **Environment**: Local defaults ship in `deploy/env/`; an optional `.env` per service (e.g. `workflow-builder-backend/.env`) overrides them (DB, Redis, LLM keys). Passwords and secrets belong in env only, not hardcoded.
- **Worker**: The workflow-worker runs the ARQ worker for queued jobs; ensure Redis is available.

---

## Telegram and Slack bots

Both services call the backend, so it needs a public HTTPS address. Set it as
`WEBHOOK_BASE_URL` in `.env` in the repo root, then run `docker compose up -d`:

- On a server: `https://builder.example.com/api` ([server setup](deploy/README.md#running-on-a-server)).
- On your own computer: the address of a tunnel to port 8000, for example from `ngrok http 8000`.
  A tunnel opens the backend to the internet, so first set your own `JWT_SECRET` in the same
  file: the default is public, and anyone could sign in with it.

There are two kinds of bots. A **personal** bot belongs to one person, who connects it in the
chat app under Settings, Connected Accounts. A **shared** bot belongs to everyone and is added
in the builder. Only shared Slack bots can send approvals.

**Telegram:** create a bot with [@BotFather](https://t.me/BotFather) and paste its token. Nothing
else is needed. In a group, only the person who asked can answer the bot's questions, and people
who write as a channel or as an anonymous admin cannot use it.
Up to ten files of up to 50 MB each come as files, the others as links.

**Slack:** [create an app](https://api.slack.com/apps) in your workspace.

1. Under **OAuth & Permissions**, add these bot token scopes and install the app:
   `app_mentions:read`, `chat:write`, `files:write`, `im:history`, `channels:history`, `groups:history`.
   Without `files:write` the bot sends a link that works for about an hour in the place of each file. To
   change that for an existing bot, add the scope and install the app again.
2. Paste the bot token (`xoxb-...`) and the signing secret (under **Basic Information**) into
   omen-flow. It then shows two URLs.
3. Paste the first under **Event Subscriptions**, and subscribe to the bot events `app_mention`,
   `message.im`, `message.channels` and `message.groups`.
4. Paste the second under **Interactivity & Shortcuts**. The Approve and Reject buttons need it.
5. Under **App Home**, allow messages from the Messages tab, so that people can write to the bot directly.
6. Invite the bot to each channel where it should read or post: `/invite @your-bot`.

---

## Sandboxes

Code that agents and steps write runs in `sandbox-service`, never in the backend. A **sandbox** is
one short-lived Docker container with a `/workspace` folder. By default it has 256 MB of memory,
half a CPU, at most 64 processes and **no network**, and a command may run for at most 120 seconds.

**Who uses one, and for how long**

| Who | Sandboxes | Ended |
|---|---|---|
| An agent with the **Sandbox** toolkit (shell, files, export) | One per agent node **per conversation**, made at its first sandbox call | After 15 minutes without use, or when it is replaced (below). Not at the end of a run |
| An agent in **Code Executor** mode | One per run of the agent; all its iterations share it | When the agent finishes |
| A **Code step** | One per run of the step | When the step finishes |

- One agent in one conversation uses **one** sandbox, however many calls it makes. Parallel calls
  wait for each other rather than making more.
- Each conversation has its own sandbox, so nobody sees the files of another person.
- **Two agent nodes of the same workflow have two sandboxes and do not share files.** A file that
  one agent writes is not there for the next one; pass the content on in the conversation, or use
  one agent for the whole file work.

**Limits.** All backends and workers share one sandbox service, so its limits hold for the whole
installation, not per agent:

| Setting (in `docker-compose.yml`) | Default | When it is reached |
|---|---|---|
| `SANDBOX_MAX_SESSIONS`: sandboxes of conversations (toolkit and Code Executor) | 10 | A new one **replaces the conversation sandbox used longest ago**. That conversation loses its files and gets a fresh sandbox at its next call; the agent is told that it is new. |
| `SANDBOX_MAX_STEP_SESSIONS`: sandboxes of Code steps | 4 | The step **waits** for a free one, up to a minute, then fails with "All sandboxes for steps are busy". It never ends another sandbox. |
| `SESSION_TTL_SECONDS` / `STEP_SESSION_TTL_SECONDS`: time without use before a sandbox ends | 900 / 180 | |
| `SANDBOX_MEMORY_LIMIT`, `SANDBOX_CPU_LIMIT`, `SANDBOX_PIDS_LIMIT` | 256m / 0.5 / 64 | Per sandbox |
| `SANDBOX_NETWORK` | `none` | `bridge` gives every sandbox the internet, Code steps included |

**Sizing.** At most `SANDBOX_MAX_SESSIONS + SANDBOX_MAX_STEP_SESSIONS` sandboxes run at once:
with the defaults, 14 × 256 MB ≈ 3.5 GB of memory. About ten people can use sandbox agents at the
same time without losing files. For more, raise the two limits as far as the server's memory
allows (roughly 256 MB per sandbox, plus headroom) and restart `sandbox-service`.

---

## Tests

GitHub runs all of them on every push (`.github/workflows/tests.yml`). These are the same commands,
from the repo root.

| Part | Needed | Command |
| --- | --- | --- |
| Both frontends | Node 20 | `cd chat-frontend && npm ci && npx tsc -b && npm test`, the same in `workflow-builder-frontend` |
| Files that both frontends share | | `scripts/check-shared-frontend.sh` |
| Backend | Python 3.12, Pango and Cairo (below) | `cd workflow-builder-backend && pip install -r requirements-dev.txt && python -m pytest` |
| `auth-gateway`, `documents-reader`, `sandbox-service`, `mcp-runner` | Python 3.12 | `cd auth-gateway && pip install -r requirements.txt && python -m pytest`, the same in the others |
| `mcp-yahoo-finance` | Python 3.12 | `cd mcp-yahoo-finance && pip install -r requirements.txt -r requirements-dev.txt && python -m pytest` |
| `mcp-markitdown` | Python 3.12 | `pip install pytest fastapi httpx "uvicorn[standard]" && python -m pytest mcp-markitdown/tests` |
| Migrations | Docker | `cd workflow-builder-backend && sh tests/migrations/run_078.sh`, the same for each other `run_*.sh` there |
| Queries in a real Postgres | Docker, the packages of the backend | `cd workflow-builder-backend && PYTHON=python sh tests/postgres/run_old_plan_records.sh` |
| The whole app in a browser | Docker, Python 3.12 | `e2e/run.sh`, see [e2e/README.md](e2e/README.md) |

Give each Python service a virtual environment of its own. On Debian or Ubuntu the backend needs
`apt-get install libpango-1.0-0 libpangoft2-1.0-0 libpangocairo-1.0-0 libcairo2`.

Which test proves which rule: [docs/testing](docs/testing).

---

## Project Conventions

- **Separation of responsibilities**: Routes, DTOs, models, DAL, utils, and feature logic are split per area (e.g. `routes/`, `dtos/`, `models/`, `dal/`, `utils/`, `features/`).
- **Tests**: New and modified functionality should have tests under a `tests/` folder per microservice.
- **Security & performance**: Endpoints and features follow consistent practices for security, performance, and scalability; credentials only in env.

---

## Summary

Omen Flow is an **AI workflow orchestration platform**: design agentic workflows in a visual editor, run them on demand or via Telegram and Slack bots or schedules, use RAG and tools (including MCP), and chat with workflows through a dedicated chat app. The backend is FastAPI with LangGraph execution; the frontends are React; and the stack is containerized with Docker.
