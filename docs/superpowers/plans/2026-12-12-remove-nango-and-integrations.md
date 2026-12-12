# Remove Nango and Unneeded Integrations: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove Nango and every integration the spec lists, and make Telegram and Slack work as bot-token triggers, with Slack approvals sent by a shared bot.

**Architecture:** Delete first (services, tool loaders, Nango/OAuth, old triggers), keeping the app importable at every commit. Then build Slack on the existing channel path: webhook → arq queue → `routing_agent` → `channel_liaison_flow`. Every approval, Slack or app, becomes one row in `approvals` and resolves through `approval_manager.resolve_approval`, so results are returned to the originating conversation from one place, the worker.

**Tech Stack:** Python 3.12, FastAPI, LangGraph, arq/Redis, httpx, supabase-py over PostgREST, Postgres; React, TypeScript, Vite, Vitest; Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-12-remove-nango-and-integrations-design.md`

## Global Constraints

- `docker compose up --build -d` must work with no `.env`.
- Existing migrations are not edited. The new one is `078`.
- The backend must import and start at every commit: `python -c "import app.main"` passes.
- Bot tokens and signing secrets: encrypted with `ENCRYPTION_KEY`, never in an API response, never in a log line or an exception message that is logged.
- A Slack request without a valid, recent signature is always rejected. There is no unsigned mode.
- Only shared Slack bots (`trigger_channels.user_id IS NULL`) may send or receive approvals.
- Slack is text only. Do not change the file MCPs, the sandbox, Supabase, PostgREST or the gateway.
- Leave no dead branches, empty pages or disabled buttons where an integration was.
- Keep: the five `searxng_*` tools; `google_search`, `google_maps`, `url_context`, `code_execution`; `word`, `excel`, `powerpoint`, `pdf`, `drawio`, `markitdown`, `file_download` and `sandbox` toolkits; custom MCP by URL (none, bearer, query key); `documents-reader`; `gotenberg`.
- Work on branch `feature/remove-nango`, cut from `main`. Commit per task; do not push. End commit messages with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

**Removed tool sources** (called REMOVED_SOURCES below): every `nango_*_toolkit`, `mydata_toolkit`, `playwright_toolkit`, `firecrawl_toolkit`, `skyvern_toolkit`, `browser_use_toolkit`, `yahoo_finance_toolkit`, `meta_ads_toolkit`, `alphavantage`, `stripe_toolkit`, `todoist_toolkit`, `slidespeak_toolkit`, `canva_toolkit`, `alai_toolkit`, `mermaid_chart_toolkit`, `semgrep_toolkit`, `openweathermap`, `tavily_search`.

## Review Focus

1. **One mention, two events.** A channel mention can arrive as both `app_mention` and `message`, with different event IDs. It must start one run. (Task 8)
2. **A forged approval.** Someone with a personal bot knows its signing secret, so they can sign a click naming any approval. It must be refused. (Task 9)
3. **"YES" typed outside the thread.** In a DM, people often reply below the thread instead of inside it. The bot should say where to reply, not treat "YES" as a new request. (Task 8)
4. **Renaming a bot.** Saving a bot without retyping its token must keep the stored token. (Task 6)
5. **Approval outcome lost.** An approval given before the run has finished pausing, or a run that fails after approval, must still reach the conversation. (Task 10)

## Order and owners

| Task | Owner | Can run alongside |
|---|---|---|
| 1 Test baseline | `fastapi-engineer` | none, goes first |
| 2 Services and Compose | main session (no specialist owns Compose) | 3, 4, 5 |
| 3 Built-in tools | `fastapi-engineer` | 2 |
| 4 Nango and user OAuth | `fastapi-engineer` | 2 |
| 5a Old triggers | `fastapi-engineer` | 2 |
| 5b Migration 078 | `db-schema-designer` | 2, 3, 4, 5a |
| 6 Channel secrets | `fastapi-engineer` | none |
| 7 Slack client and activation | `fastapi-engineer` | none |
| 8 Slack conversations | `fastapi-engineer` | none |
| 9 Slack approvals | `fastapi-engineer` | none |
| 10 Results after approval | `fastapi-engineer` | 11, 12 |
| 11 Builder UI | `uiux-pro` | 10, 12 |
| 12 Chat UI | `uiux-pro` | 10, 11 |
| 13 Docs, CI, deploy scripts | main session | none |
| 14 Full verification | main session | none |
| 15 Review | `security-reviewer`, `maintainability-reviewer` | each other |

Tasks 3, 4 and 5a edit the same files, so they run in that order. Tasks that run alongside each other need separate worktrees or staged commits limited to their own files.

Backend paths are relative to `workflow-builder-backend/`. Backend tests run from that folder in a Python 3.12 environment (`uv venv --python 3.12 .venv && uv pip install -r requirements.txt pytest pytest-asyncio`); the machine's own Python is 3.14.

---

### Task 1: Backend test baseline

**Owner:** `fastapi-engineer`. **Done when:** `pytest` runs green in a fresh environment and git sees the tests and design docs.

**Files:**
- Modify: `.gitignore`, `workflow-builder-backend/pytest.ini`
- Create: `tests/conftest.py`, `tests/test_app_starts.py`

**Interfaces:**
- Produces: fixture `fake_db` (patches `app.dal.database.db_manager.table` with an in-memory table supporting the chained calls the DALs use: `select/insert/update/delete/eq/in_/is_/order/limit/execute`); fixture `fake_redis` (patches `redis_manager`, with `set(nx=, ex=)`, `delete`, and an `arq_pool.enqueue_job` that records calls); fixture `client` (httpx `ASGITransport` client over `app.main.app`, lifespan not run). `conftest.py` sets a generated `ENCRYPTION_KEY`, `WEBHOOK_BASE_URL=https://omen.example` and `ENFORCE_AUTH` off before importing `app`.

- [ ] **Step 1: Un-ignore the files.** After the `tests` line in `.gitignore` add:

```gitignore
!/docs/
!/workflow-builder-backend/tests/
```

- [ ] **Step 2: Verify.** Run `git check-ignore docs/superpowers/specs/2026-12-12-remove-nango-and-integrations-design.md workflow-builder-backend/tests/conftest.py`. Expected: no output, exit code 1.
- [ ] **Step 3: Write the tests**

```python
async def test_health(client):
    assert (await client.get("/health")).status_code == 200

async def test_fake_db_round_trip(fake_db):
    row = await trigger_channel_dal.create_channel({"id": "c1", "channel_type": "telegram", "name": "t", "config": {}})
    assert (await trigger_channel_dal.get_channel("c1"))["name"] == row["name"]
```

- [ ] **Step 4:** Run `pytest -q`. Expected: FAIL, fixtures not defined.
- [ ] **Step 5:** Implement the fixtures. Delete the whole `addopts` ignore list from `pytest.ini`; none of those files exist.
- [ ] **Step 6:** Run `pytest -q`. Expected: 2 passed.
- [ ] **Step 7:** Commit `test: add backend test baseline`, including the spec and this plan.

---

### Task 2: Remove services from Compose

**Owner:** main session. **Done when:** no removed service can be built or started, and the default stack still validates without an `.env`.

**Files:**
- Delete: `mydata-gov-mcp/`, `playwright-mcp/`, `firecrawl-mcp/`, `mcp-skyvern/`, `browser-use-mcp/`, `yahoo-finance-mcp/`, `mcp-linkedin/`
- Modify: `docker-compose.yml`, `rebuild.sh`, `.gitignore` (the `skyvern.env` line)

- [ ] **Step 1:** Delete the folders with `git rm -r`.
- [ ] **Step 2:** In `docker-compose.yml` remove services `mcp-firecrawl`, `mcp-playwright`, `mcp-mydata`, `mcp-yahoo-finance`, `skyvern-postgres`, `skyvern`, `mcp-skyvern`, `browser-use`; volumes `skyvern-db-data`, `skyvern-artifacts`, `skyvern-videos`; every `depends_on`, URL, key and `VITE_NANGO_*`/`NANGO_*` variable that refers to them; and the `skyvern` and `browser-use` profiles.
- [ ] **Step 3:** Add `WEBHOOK_BASE_URL: ${WEBHOOK_BASE_URL:-}` to the environment shared by `workflow-builder-backend` and `workflow-worker`. It is not passed through today, so no bot could be activated under Compose.
- [ ] **Step 4:** Remove the same services from `rebuild.sh`.
- [ ] **Step 5: Verify.**

```bash
docker compose config -q && docker compose --profile mcp config -q
docker compose --profile '*' config --services | grep -E 'firecrawl|playwright|mydata|yahoo|skyvern|browser-use'
bash -n rebuild.sh
```

Expected: the first and third succeed silently; the second prints nothing.
- [ ] **Step 6:** Commit `chore: remove unused MCP services`.

---

### Task 3: Remove built-in tools and warn about missing ones

**Owner:** `fastapi-engineer`. **Done when:** only the kept sources can load, and a workflow that references a deleted tool runs and logs a warning.

**Files:**
- Delete: `app/features/tools/nango_*_tools.py` (32), `yahoo_finance_tools.py`, `semgrep_tools.py`, `instructions/*.json` whose `source_tool` is in REMOVED_SOURCES, `app/utils/browser_result_compressor.py`
- Create: `app/features/tools/loaders/{__init__,searxng,native,files,sandbox,mcp}.py`
- Modify: `app/features/tools/{tool_manager,tool_tester,tool_seeder,tool_instructions,tool_playground}.py`, `app/features/agents/tool_catalogue.py`, `app/features/approvals/approval_formatter.py`, `app/features/simulator/mock_tool_provider.py`, `app/features/workflow/{tool_relevance,prompt_builder}.py`, `app/features/agents/deep_agent_orchestrator.py`, `app/graph/nodes/final_response_node.py`, `app/graph/nodes/supervisor_node/factory.py`, `app/graph/nodes/agent_node/{factory,solo_loop,tool_execution,schema_utils}.py`, `app/utils/{config,tool_error_classifier,email_formatter,document_context_pruner}.py`, `app/utils/llm_compat/gemini.py`, `governance-policy.yaml`, `requirements.txt`
- Test: `tests/features/tools/test_tool_sources.py`, `tests/features/tools/test_missing_tools.py`

**Interfaces:**
- Produces: `tool_manager` keeps the public names `get_tools_for_node`, `get_tools_and_instructions_for_node` and `BUILTIN_LOADERS`. `get_tools_and_instructions_for_node` and `_resolve_tool_refs` gain keyword arguments `workflow_id: str = ""` and `node_name: str = ""`, and lose `skip_persistent`. Loader bodies move to `loaders/` unchanged.

- [ ] **Step 1: Write the failing tests**

```python
KEPT = {
    "searxng_search", "searxng_news_search", "searxng_image_search",
    "searxng_academic_search", "searxng_discussion_search",
    "google_search", "google_maps", "url_context", "code_execution",
    "word_toolkit", "excel_toolkit", "powerpoint_toolkit", "pdf_toolkit",
    "drawio_toolkit", "markitdown_toolkit", "file_download_toolkit", "sandbox_toolkit",
}

def test_only_kept_sources_have_loaders():
    tool_manager._register_builtin_loaders()
    assert set(tool_manager.BUILTIN_LOADERS) <= KEPT

def test_only_kept_sources_are_seeded():
    assert {s["source_tool"] for s in all_instruction_files()} <= KEPT

async def test_missing_tool_is_skipped_with_a_warning(fake_db, caplog):
    refs = [{"id": "gone-123"}]   # use the ref shape _resolve_tool_refs accepts
    assert await tool_manager._resolve_tool_refs(refs, workflow_id="wf-1", node_name="Writer") == []
    message = caplog.text
    assert "wf-1" in message and "Writer" in message and "gone-123" in message
```

Also `test_agent_node_runs_when_its_only_tool_is_gone`: build an agent node whose config references `gone-123`, with a stubbed LLM returning `"done"`; assert the node returns that text and no `tools_failed_to_load` action.

- [ ] **Step 2:** Run `pytest tests/features/tools -q`. Expected: FAIL.
- [ ] **Step 3:** Delete the removed loaders, testers, instruction files and tool modules. Move the kept loaders to `loaders/`. Remove `PersistentMCPSession`, the Playwright session and retry helpers, `get_playwright_*` settings and the browser result compressor, with their uses in the agent node.
- [ ] **Step 4:** Remove matching entries from the catalogue, relevance rules, formatter, mock provider, governance policy, prompts and comments. Drop the `include_tavily_time_sensitive_guidance` parameter and its Tavily text, and update its three callers.
- [ ] **Step 5:** Add the warning in `_resolve_tool_refs`. Pass the workflow ID and node name from `agent_node/factory.py`; if the compiled node config lacks the workflow ID, set `config["_workflow_id"]` in `workflow_compiler.py`.
- [ ] **Step 6:** In `requirements.txt` drop only packages with no remaining import: check `pyowm` now; leave the Google and Microsoft packages to Tasks 4 and 5a.
- [ ] **Step 7:** Run `pytest -q && python -c "import app.main, app.features.queue.worker"`. Expected: PASS.
- [ ] **Step 8:** Commit `refactor: remove unused built-in tools`.

---

### Task 4: Remove Nango and the old per-user OAuth

**Owner:** `fastapi-engineer`. **Done when:** no Nango or `/user-oauth` code is left outside the trigger files that Task 5a removes, and the routes return 404.

**Files:**
- Delete: `app/features/tools/auth/{nango_auth,user_oauth}.py`, `app/features/integrations/nango_token_refresher.py`, `app/dal/{nango_connection_dal,user_oauth_dal}.py`, `app/routes/{nango_oauth,user_oauth}.py`, `app/dtos/oauth_dto.py`, `app/utils/{nango_client,oauth_token_manager,user_oauth_token_manager,o365_account}.py`
- Modify: `app/main.py`, `app/routes/__init__.py`, `app/features/auth/middleware.py`, `app/models/enums.py` (`ToolType.NANGO`), `app/dtos/tool_dto.py`, `app/features/tools/tool_manager.py` (user OAuth section, `OAUTH_SOURCE_TOOLS`), `app/graph/nodes/agent_node/factory.py` (OAuth swap and helpers), `app/features/evaluation/eval_utils.py`, `app/features/simulator/trace_evaluator.py`, `requirements.txt`
- Test: `tests/routes/test_removed_routes.py`

`channel_manager.py`, `channel_replier.py`, `trigger_manager.py` and `user_triggers.py` import some of these modules. Where one still does, remove the branch that needs it here instead of keeping the module alive.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("path", [
    "/user-oauth/google/callback", "/user-oauth/o365/callback",
    "/user-oauth/github/callback", "/user-oauth/status",
])
async def test_removed_routes_are_gone(client, path):
    assert (await client.get(path)).status_code == 404

def test_public_prefixes_hold_no_removed_routes():
    assert not [p for p in _PUBLIC_PREFIXES if "oauth" in p]
```

Add to the parametrize list the real paths declared in `routes/nango_oauth.py` before deleting it.

- [ ] **Step 2:** Run the file. Expected: FAIL.
- [ ] **Step 3:** Delete and unhook, including the refresh task in `lifespan`.
- [ ] **Step 4:** Drop `O365` from `requirements.txt` if `git grep -n "O365" -- app` is empty.
- [ ] **Step 5:** Run `pytest -q && python -c "import app.main, app.features.queue.worker"`. Expected: PASS.
- [ ] **Step 6:** Commit `refactor: remove Nango and per-user OAuth`.

---

### Task 5a: Remove the old triggers

**Owner:** `fastapi-engineer`. **Done when:** Telegram is the only channel type that can run, through the channel path only.

**Files:**
- Delete: `app/features/channels/{trigger_manager,nango_trigger_auth}.py`, `app/dal/trigger_dal.py`, `app/dtos/trigger_dto.py` (check for other importers first)
- Modify: `app/features/channels/{webhook_handler,channel_manager,channel_replier,attachment_fetcher}.py`, `app/routes/{webhooks,user_triggers}.py`, `app/main.py` (`_watch_renewal_loop`), `app/features/queue/{queue_manager,worker}.py` (`enqueue_legacy_trigger`, `run_legacy_trigger`), `app/models/enums.py`, `app/features/workflow/workflow_executor.py` (trigger message templates), `app/graph/nodes/agent_node/triggers.py`, `app/dal/trigger_channel_dal.py` (`list_expiring`), `requirements.txt`
- Test: `tests/features/channels/test_telegram.py`

**Interfaces:**
- Produces: `TriggerService` = `CHAT`, `TELEGRAM`, `SLACK`. `/queue/status` stays.

- [ ] **Step 1: Write the tests**

```python
async def test_telegram_message_is_queued(client, telegram_channel, fake_redis):
    await client.post("/webhooks/telegram/secret1", json=telegram_update(text="hello"))
    job = fake_redis.jobs[0]
    assert job.name == "run_routed_trigger"
    assert job.args[:3] == (telegram_channel["id"], "telegram", "hello")

async def test_unknown_telegram_secret_is_ignored(client, fake_redis):
    await client.post("/webhooks/telegram/nope", json=telegram_update(text="hi"))
    assert fake_redis.jobs == []

@pytest.mark.parametrize("path", ["/webhooks/gmail", "/webhooks/outlook", "/webhooks/whatsapp", "/webhooks/google-calendar"])
async def test_removed_webhooks_are_gone(client, path):
    assert (await client.post(path, json={})).status_code == 404
```

Add the old per-workflow routes to the same check: `POST /webhooks/{id}/activate`, `/activate-all`, `/deactivate`, `/deactivate-all` and `GET /webhooks/{id}/status`.

Also `test_bot_message_is_ignored`, and `test_agent_prompt_for_telegram_names_no_tool`: the context built by `triggers.py` for a Telegram event says the reply is delivered automatically and contains no tool name.

- [ ] **Step 2:** Run the file. Expected: removed-route and prompt tests FAIL.
- [ ] **Step 3:** Remove the code. In `user_triggers.py`, take the Telegram token from the request body only. In `channel_liaison_flow._execute_selected`, drop `_channel_tool_id` and set `trigger_user_id = channel.get("user_id")`, so a payload can never name the user a run acts as.
- [ ] **Step 4:** Drop `google-api-python-client` and `langchain-google-community[drive]` if nothing in `app` imports them.
- [ ] **Step 5:** Run `pytest -q && python -c "import app.main, app.features.queue.worker"`. Expected: PASS.
- [ ] **Step 6:** Commit `refactor: remove unused triggers`.

---

### Task 5b: Migration 078

**Owner:** `db-schema-designer`. **Done when:** it applies to an empty database and to one with old data, and leaves what the spec describes.

**Files:**
- Create: `migrations/078_remove_integrations.sql`, `tests/migrations/{078_fixture.sql,078_assert.sql,run_078.sh}`
- Modify: `deployment/scripts/{schema_backend.sql,drop_all_tables.sql}` to match

**Interfaces:**
- Produces: table `run_origins(thread_id text PRIMARY KEY, workflow_id uuid NOT NULL REFERENCES workflows(id) ON DELETE CASCADE, channel_id uuid NOT NULL REFERENCES trigger_channels(id) ON DELETE CASCADE, channel_type text NOT NULL, sender_key text NOT NULL, event_payload jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now())`, with the same grants and row security policies as `pending_interrupts`.

The migration, in this order:

1. Drop `triggers` (the old per-workflow path, which references `tools`), `user_nango_connections` and `user_oauth_tokens`.
2. Delete `tools` rows where `source_tool` is in REMOVED_SOURCES, or `tool_type = 'nango'`.
3. Delete `trigger_channels` rows for `gmail`, `outlook`, `whatsapp`, `google_calendar`.
4. For `telegram` channels, remove `bot_token` from `config` and set `is_active = false`. Those tokens are in plaintext and SQL cannot encrypt them; the user said there is no data to keep, so the bot is reconnected by hand.
5. Delete `nodes` with `node_type = 'trigger'` and one of the four removed services in `config->>'trigger_service'`. Edges cascade.
6. Add a `chat` trigger node where none exists, reusing the insert from `046`.
7. Create `run_origins`; end with `NOTIFY pgrst, 'reload schema';`.

- [ ] **Step 1:** Write the fixture (applied after 077): workflow A with only a `gmail` trigger node joined by an edge to an agent; workflow B with `chat` and `telegram` nodes; one Nango tool, one `tavily_search` tool, one `searxng_search` tool and one custom MCP; a `gmail` channel and a `telegram` channel with a token; a `triggers` row pointing at the Nango tool.
- [ ] **Step 2:** Write the assertions as `DO $$ … ASSERT …` blocks: A has exactly one trigger node, `chat`; A's agent node remains; B is unchanged; only the SearXNG and custom tools remain; the Telegram channel is inactive with no `bot_token` key; the three tables are gone; `run_origins` exists.
- [ ] **Step 3:** Write `run_078.sh`: start a throwaway container from the image `app-db` uses, apply `001`–`077`, the fixture, `078`, then the assertions; remove the container on exit. A second pass applies `001`–`078` with no fixture.
- [ ] **Step 4:** Run it before writing the migration. Expected: FAIL at the assertions.
- [ ] **Step 5:** Write the migration and rerun. Expected: both passes exit 0.
- [ ] **Step 6:** Commit `feat(db): remove integration data and add run origins`.

---

### Task 6: Encrypt and hide channel secrets

**Owner:** `fastapi-engineer`. **Done when:** no secret is readable in the database, an API response or a log.

**Files:**
- Create: `app/features/channels/channel_secrets.py`
- Modify: `app/features/channels/{channel_manager,channel_replier,webhook_handler}.py`, `app/routes/channels.py`, `app/dtos/trigger_channel_dto.py`
- Test: `tests/features/channels/test_channel_secrets.py`

**Interfaces:**
- Produces:
  - `SECRET_FIELDS: dict[str, tuple[str, ...]] = {"telegram": ("bot_token",), "slack": ("bot_token", "signing_secret")}`
  - `merge_config(channel_type: str, stored: dict, incoming: dict) -> dict`: encrypts incoming secrets and keeps stored ones where the incoming value is missing or blank
  - `redact_config(channel_type: str, config: dict) -> dict`: replaces each secret with `<field>_set: bool`
  - `get_secret(channel: dict, field: str) -> str`: the decrypted value, or `""`
  - `scrub(text: str, *secrets: str) -> str`: replaces secrets with `***`
  - `ChannelResponse.is_shared: bool` (true when `user_id` is null)

- [ ] **Step 1: Write the failing tests**

```python
async def test_token_is_encrypted_and_never_returned(client, fake_db):
    r = await client.post("/channels", json={"channel_type": "telegram", "name": "t", "config": {"bot_token": "123:SECRET"}})
    assert "SECRET" not in r.text
    assert r.json()["config"] == {"bot_token_set": True}
    assert "SECRET" not in str(fake_db.rows("trigger_channels"))

async def test_rename_keeps_the_token(client, fake_db):
    cid = await make_channel(client, bot_token="123:SECRET")
    await client.put(f"/channels/{cid}", json={"name": "new", "config": {"bot_token_set": True}})
    assert get_secret(fake_db.rows("trigger_channels")[0], "bot_token") == "123:SECRET"

async def test_failed_send_does_not_log_the_token(caplog, telegram_channel, httpx_raises):
    httpx_raises(httpx.ConnectError("https://api.telegram.org/bot123:SECRET/sendMessage"))
    assert await send_channel_message(telegram_channel, "telegram", "1", "hi") is False
    assert "SECRET" not in caplog.text
```

Also assert that `GET /channels`, `GET /channels/{id}` and the activate response contain no secret, and that `*_set` keys sent back by a client are not stored.

- [ ] **Step 2:** Run the file. Expected: FAIL.
- [ ] **Step 3:** Implement the module and use it at every place that reads or writes `config.bot_token`. Find them with `git grep -n bot_token -- app`.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(channels): encrypt and redact bot secrets`.

---

### Task 7: Slack client and activation

**Owner:** `fastapi-engineer`. **Done when:** a Slack bot can be connected from both the shared and the personal route, and returns its two setup URLs.

**Files:**
- Create: `app/features/channels/slack_client.py`
- Modify: `app/features/channels/channel_manager.py`, `app/routes/{channels,user_triggers}.py`, `app/dtos/{trigger_channel_dto,user_trigger_dto}.py`, `app/models/enums.py` if Slack is missing anywhere
- Test: `tests/features/channels/test_slack_client.py`, `tests/features/channels/test_slack_activation.py`

**Interfaces:**
- Consumes: `merge_config`, `get_secret`, `scrub` (Task 6).
- Produces, in `slack_client.py`:
  - `class SlackError(Exception)` with `code: str`
  - `@dataclass SlackIdentity(bot_user_id: str, bot_name: str, team_id: str, team_name: str)`
  - `async auth_test(bot_token: str) -> SlackIdentity`
  - `async post_message(bot_token: str, channel: str, text: str, *, thread_ts: str | None = None, blocks: list[dict] | None = None) -> None`: splits text over 3,500 characters at line breaks and sends the parts in order
  - `async post_response(response_url: str, text: str) -> None`: refuses any URL not starting with `https://hooks.slack.com/`
  - `verify_signature(signing_secret: str, timestamp: str, body: bytes, signature: str, *, now: float | None = None) -> bool`: `v0` HMAC-SHA256 over `v0:{timestamp}:{raw body}`, constant-time compare, false if older than 300 seconds, or if any argument is empty or malformed
- Produces, in DTOs: `setup_urls: {"events": str, "interactivity": str} | None` on `ChannelResponse`, `ChannelActivateResponse`, and the user-trigger status and activate responses. The user-trigger responses also carry `connected: bool`, `bot_name: str | None`, `team_name: str | None`. `ActivateUserTriggerRequest` gains `signing_secret: str | None`.
- Produces: `DELETE /{service}` on the user-triggers router, which deletes the caller's own bot.

- [ ] **Step 1: Write the failing tests**

```python
def test_signature():
    sig = sign("s3cret", "1000", b"payload")
    assert verify_signature("s3cret", "1000", b"payload", sig, now=1000)
    assert not verify_signature("s3cret", "1000", b"changed", sig, now=1000)
    assert not verify_signature("s3cret", "1000", b"payload", sig, now=1301)
    assert not verify_signature("", "1000", b"payload", sig, now=1000)
    assert not verify_signature("s3cret", "abc", b"payload", sig, now=1000)

async def test_activation_returns_setup_urls(client, slack_api):
    slack_api.auth_test(user_id="U1", user="omen", team_id="T1", team="Acme")
    body = (await activate_shared_slack(client, token="xoxb-1", secret="sig")).json()
    key = body["setup_urls"]["events"].split("/")[-2]
    assert body["setup_urls"] == {
        "events": f"https://omen.example/webhooks/slack/{key}/events",
        "interactivity": f"https://omen.example/webhooks/slack/{key}/interactivity",
    }
```

Further cases:
- `test_reactivation_keeps_the_same_urls`: deactivate, activate, and the key is unchanged, because it is already pasted into Slack.
- `test_bad_token_is_explained`: `auth.test` returns `invalid_auth`; the response is 400, names `invalid_auth` and omits the token.
- `test_missing_public_url_is_explained` (Telegram and Slack): with `WEBHOOK_BASE_URL` empty or `http://…`, activation returns 400 and the message contains `WEBHOOK_BASE_URL` and `HTTPS`.
- `test_missing_signing_secret_is_rejected`: 400.
- `test_new_token_replaces_the_old_one`: activating a connected personal bot with a new token stores the new token and checks it with `auth_test`.
- `test_user_cannot_delete_someone_elses_bot`: the other user's row is still there.
- `test_long_message_is_split`: 8,000 characters give 3 posts whose joined text equals the input.

- [ ] **Step 2:** Run both files. Expected: FAIL.
- [ ] **Step 3:** Implement. Activation calls `auth_test`, then stores `bot_user_id`, `bot_name`, `team_id` and `team_name` in `config`. Read `WEBHOOK_BASE_URL` at call time, not import time. The Slack facts used here were checked on 2026-12-12 at docs.slack.dev (signatures, `auth.test`, `thread_ts`, the 3-second limit, retries); look up the current `chat.postMessage` text limit and lower 3,500 if needed.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(slack): connect Slack bots with a token`.

---

### Task 8: Slack conversations

**Owner:** `fastapi-engineer`. **Done when:** a DM or mention goes through suggest, confirm, run and reply, inside one thread.

**Files:**
- Create: `app/features/channels/slack_events.py`, `app/features/channels/event_dedup.py`, `app/routes/slack_webhooks.py`
- Modify: `app/routes/__init__.py`, `app/features/channels/channel_replier.py`, `app/features/workflow/{routing_agent,workflow_executor}.py`, `app/graph/nodes/agent_node/triggers.py`, `app/graph/nodes/human_node.py`
- Test: `tests/features/channels/test_slack_events.py`, `tests/features/workflow/test_routing_replies.py`

**Interfaces:**
- Consumes: `verify_signature`, `post_message` (Task 7); `get_secret` (Task 6).
- Produces:
  - `POST /webhooks/slack/{event_key}/events`
  - `async load_verified_slack_channel(request: Request, event_key: str) -> tuple[dict, bytes]` in `slack_webhooks.py`: the active channel and raw body; raises 404 for an unknown key, 401 for a bad signature
  - Slack `event_payload`: `{"slack_channel", "thread_ts", "ts", "slack_user_id", "text", "is_dm"}`, where `thread_ts` falls back to `ts`
  - `extract_sender_key("slack", p) -> f"{slack_channel}:{thread_ts}:{slack_user_id}"`
  - `async event_dedup.claim(key: str, ttl_seconds: int = 3600) -> bool` and `async release(key: str) -> None`

**Rules:**

| Event | Result |
|---|---|
| `message` in a DM | Start, or continue the thread |
| `app_mention`, or a channel `message` containing `<@bot_user_id>` | Start, or continue the thread |
| Channel thread `message` without a mention | Accept only if this sender key has a pending route selection or pending interrupt |
| Has `bot_id`, is from the bot itself, or has a subtype other than `file_share` or `thread_broadcast` | Ignore |
| Anything else, or empty text after removing the mention | Ignore |

The duplicate key is `slack:{channel row id}:{slack_channel}:{ts}`, not Slack's `event_id`, so the two copies of a mention collapse into one.

- [ ] **Step 1: Write the failing tests**

```python
async def test_mention_delivered_twice_starts_one_run(slack, fake_redis):
    await slack.event(type="app_mention", event_id="Ev1", channel="C1", ts="1.1", user="U9", text="<@UBOT> write a memo")
    await slack.event(type="message", event_id="Ev2", channel="C1", ts="1.1", user="U9", text="<@UBOT> write a memo")
    assert len(fake_redis.jobs) == 1
    assert fake_redis.jobs[0].args[2] == "write a memo"

async def test_unsigned_request_is_rejected(client, slack_channel, fake_redis):
    r = await client.post(f"/webhooks/slack/{slack_channel['event_key']}/events", json={"type": "url_verification", "challenge": "x"})
    assert r.status_code == 401

async def test_bare_answer_outside_the_thread_gets_a_hint(slack, pending_confirm, fake_redis):
    await slack.dm(ts="5.0", user="U9", text="YES")
    assert fake_redis.jobs == []
    assert slack.sent[-1].text == "Please reply in the thread under my question so I know which request you mean."
```

`pending_confirm` is a pending route selection for `U9` in another thread of the same DM. The hint applies only to a new top-level DM that is exactly one of `yes`, `y`, `ok`, `accept`, `sure`, `go`, `no`, `n`, `reject`, `cancel`, `1`, `2` or `3`, ignoring case.

Further cases:
- A signed `url_verification` returns the challenge.
- A retry with the same `ts` queues nothing.
- If queueing fails, the key is released and the response is 503, so Slack's retry works.
- Another person's unmentioned reply in the thread is ignored; the starter's is queued.
- The same person in two threads has two separate pending questions.
- Messages with `bot_id` and edited messages are ignored.
- Slack's `&amp;`, `&lt;` and `&gt;` are decoded.
- The reply is sent with the original `thread_ts`.
- A human node set to `notification_channel="trigger"` in a Slack run asks in the thread and stores a pending interrupt.
- For both channel types, no matching workflow sends `I couldn't find a workflow for that. Try describing it another way.`, and a bot with no model sends `This bot isn't ready to run workflows yet. Ask whoever set it up to choose a model for it.` Both are silent today.

- [ ] **Step 2:** Run both files. Expected: FAIL.
- [ ] **Step 3:** Implement. The route only verifies, filters, claims and queues, so it answers within Slack's 3 seconds. Remove `_TRIGGER_CONTEXT_MAP` from `human_node.py`: it maps a Slack run to the external-approval path using our channel row ID as if it were a Slack channel ID.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(slack): run workflows from Slack messages`.

---

### Task 9: Slack approvals from a shared bot

**Owner:** `fastapi-engineer`. **Done when:** a Slack approval is also visible in the app, either place can resolve it once, and personal bots cannot take part.

**Files:**
- Delete: `app/routes/slack_interactivity.py`
- Modify: `app/features/channels/{slack_approval,channel_manager}.py`, `app/routes/{slack_webhooks,nodes,agents,__init__}.py`, `app/features/auth/middleware.py` (`/slack/`), `app/features/approvals/approval_manager.py`, `app/dal/approval_dal.py`, `app/features/workflow/{workflow_executor,interrupt_notify}.py`, `app/models/nodes.py`, `app/graph/nodes/human_node.py`, `app/graph/nodes/agent_node/tool_execution.py`, `app/graph/nodes/supervisor_node/guards.py`, `app/features/exchange/sanitizer.py`
- Create: `app/features/approvals/approval_settings.py`
- Test: `tests/features/approvals/test_slack_approvals.py`

**Interfaces:**
- Consumes: `load_verified_slack_channel` (Task 8); `post_message`, `post_response` (Task 7).
- Produces:
  - `slack_tool_id` is renamed to `slack_bot_id` everywhere, and holds a `trigger_channels.id`
  - `async channel_manager.get_shared_slack_bot(bot_id: str, *, require_active: bool = True) -> dict | None`
  - `async approval_settings.validate_approval_settings(config: dict) -> None`: checks the top level, every `skill_approval_configs` entry and `gate_config`; raises a 400 `WorkflowBuilderError` if a non-empty `slack_bot_id` is not a shared Slack bot. Missing fields are allowed, because the editor saves unfinished settings
  - `async send_approval_message(*, approval_id: str, slack_bot_id: str, slack_channel_id: str, prompt: str, content: str | None) -> bool`
  - `async approval_dal.resolve_if_pending(approval_id: str, updates: dict) -> dict | None`
  - `resolve_approval(..., resolved_via: str | None = None)`, stored in the approval's `metadata`
  - `async workflow_executor._dispatch_approval(interrupt, thread_id, workflow_id, *, requested_by, workflow_name, user_message, user_attachments=None) -> None`, replacing the two-way branch at all five call sites
  - `POST /webhooks/slack/{event_key}/interactivity`. A button's value is `{approval_id}|approved` or `{approval_id}|rejected`

- [ ] **Step 1: Write the failing tests**

```python
async def test_personal_bot_cannot_approve(slack, personal_bot, pending_slack_approval, fake_redis):
    r = await slack.click(personal_bot, f"{pending_slack_approval['id']}|approved")   # correctly signed
    assert r.status_code == 403
    assert (await approval_dal.get_approval(pending_slack_approval["id"]))["status"] == "pending"
    assert fake_redis.jobs == []

async def test_second_click_changes_nothing(slack, shared_bot, pending_slack_approval, fake_redis):
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|approved")
    await slack.click(shared_bot, f"{pending_slack_approval['id']}|rejected")
    assert [j.name for j in fake_redis.jobs] == ["run_user_resume"]
    assert (await approval_dal.get_approval(pending_slack_approval["id"]))["status"] == "approved"

async def test_missing_bot_still_waits_in_the_app(dispatch, fake_db, slack, caplog):
    await dispatch(slack_bot_id="deleted", slack_channel_id="C1")
    assert fake_db.rows("approvals")[0]["status"] == "pending"
    assert slack.sent == [] and "deleted" in caplog.text
```

Further cases:
- A different shared bot's click on this approval returns 403.
- An unsigned click returns 401.
- One pause sends exactly one Slack message. Today both the executor and `interrupt_notify` send it.
- Approving in the app, then clicking in Slack, posts `This request was already approved.` to the `response_url`.
- A `response_url` outside `hooks.slack.com` is never called.
- Saving a node or agent with a personal bot in each of the three places returns 400.
- A bot made inactive after saving behaves like a missing one.
- `/slack/interactivity` returns 404.

- [ ] **Step 2:** Run the file. Expected: FAIL.
- [ ] **Step 3:** Implement. `_dispatch_approval` creates the approval row first, then sends the Slack message with its ID. The click handler requires that the channel is shared and equals `interrupt_data["slack_bot_id"]` before it reads anything else from the approval. Acknowledge the click, then update the Slack message in a background task. Remove the approval dispatch from `interrupt_notify.py`; the executor already does it.
- [ ] **Step 4:** Run `pytest -q`, then `git grep -nE "slack_tool_id|SLACK_SIGNING_SECRET" -- app`. Expected: PASS, then no output.
- [ ] **Step 5:** Commit `feat(slack): send approvals from shared bots`.

---

### Task 10: Return results after an approval

**Owner:** `fastapi-engineer`. **Done when:** a run started in Slack or Telegram reports its outcome there, wherever the approval was given.

**Files:**
- Create: `app/dal/run_origin_dal.py`, `app/features/workflow/run_origin.py`
- Modify: `app/features/workflow/{channel_liaison_flow,routing_agent,interrupt_notify,workflow_executor}.py`, `app/features/queue/worker.py` (`run_user_resume`)
- Test: `tests/features/workflow/test_run_origin.py`

**Interfaces:**
- Consumes: table `run_origins` (Task 5b); `send_channel_message`; `store_and_notify_trigger_interrupt`.
- Produces:
  - `execute_from_trigger(..., thread_id: str | None = None)`
  - `async record_origin(*, thread_id, workflow_id, channel_id, channel_type, sender_key, event_payload) -> None`
  - `async clear_origin(thread_id: str) -> None`
  - `async deliver_resumed_result(*, thread_id: str, workflow_id: str, human_input: str, result: dict) -> None`: does nothing when the thread has no origin, and never raises

`_execute_selected` generates the thread ID and records the origin **before** it starts the run, so an approval given early still finds it.

| Outcome of the resumed run | Sent to the conversation | Origin |
|---|---|---|
| Completed | The response | Cleared |
| Rejected | `Your request was not approved.`, plus ` Reason: {feedback}` if given; then the response, if any | Cleared if finished |
| Paused for another approval | Nothing | Kept |
| Paused with a question for the sender | The question, stored as a pending interrupt | Kept |
| Failed after an approval | `Your request was approved, but the workflow failed. Please try again.` | Cleared |
| Failed after a rejection | Only the rejection line | Cleared |

- [ ] **Step 1: Write the failing tests**

```python
async def test_result_returns_to_the_thread(origin, resume_returns, slack):
    resume_returns({"status": "completed", "response": "Memo ready"})
    await run_user_resume({}, "r1", origin["workflow_id"], origin["thread_id"], "approved")
    assert (slack.sent[-1].thread_ts, slack.sent[-1].text) == ("1.1", "Memo ready")

async def test_origin_exists_before_the_run_starts(execute_selected, fake_db):
    seen = []
    await execute_selected(on_execute=lambda thread_id: seen.append(
        thread_id in [r["thread_id"] for r in fake_db.rows("run_origins")]))
    assert seen == [True]

async def test_failure_after_approval_is_reported(origin, resume_raises, slack, fake_db):
    resume_raises(RuntimeError("boom"))
    await run_user_resume({}, "r1", origin["workflow_id"], origin["thread_id"], "approved")
    assert slack.sent[-1].text == "Your request was approved, but the workflow failed. Please try again."
    assert fake_db.rows("run_origins") == []
```

Also one test per remaining table row; a two-approval run that sends only one final result; the same completed case on Telegram; a run started in the app, with no origin, that sends nothing; and a run that finishes without pausing and leaves no origin behind. A failure that `resume_workflow_to_stream` returns as `{"status": "error"}` must behave the same as one it raises.

- [ ] **Step 2:** Run the file. Expected: FAIL.
- [ ] **Step 3:** Implement, calling `deliver_resumed_result` from `run_user_resume`. Task 9 sends every approval through that worker function.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `feat(channels): return results after an approval`.

---

### Task 11: Builder UI

**Owner:** `uiux-pro`. **Done when:** the builder offers only what still exists, Slack can be set up end to end, and tests and build pass.

**Files** (under `workflow-builder-frontend/`):
- Delete: `src/api/triggers.ts`, `src/hooks/useToolAuthStatus.ts` with its test (after removing its uses in `AgentConfigTabs`, `WorkflowNodeConfigTabs` and `ToolsPage`), `src/__tests__/MermaidChartTool.test.tsx`
- Modify: `package.json` and lockfile (`@nangohq/frontend`), `src/utils/runtimeConfig.ts`, `src/vite-env.d.ts`, Dockerfiles and entrypoint (`VITE_NANGO_*`), `src/types/{channel,node,workflow,tool}.ts`, `src/api/{tools,channels}.ts`, `src/stores/channelStore.ts`, `src/components/modals/AddChannelModal.tsx`, `src/components/shared/{ApprovalChannelConfig,BrandIcon}.tsx`, `src/components/channels/ChannelsSidebar.tsx`, `src/components/dashboard/RoutingLogsTable.tsx`, `src/components/editor/{CustomNodes/TriggerNode,NodeConfigPanel,NodePalette,WorkflowNodeConfigTabs}.tsx`, `src/components/agents/AgentConfigTabs.tsx`, `src/pages/{ToolsPage,DashboardPage,WorkflowEditorPage,DocumentationPage,SimulatorPage}.tsx`, `src/utils/nodeDefaults.ts`, and the tests that use removed names as samples

**Interfaces:**
- Consumes: `ChannelResponse` with `is_shared`, `setup_urls` and `config.{bot_token_set, signing_secret_set, bot_name, team_name}`; `slack_bot_id` in approval settings.
- Produces: `type ChannelType = 'telegram' | 'slack'`.

`OfficePage.tsx` and `GraphVisualizationTab.tsx` matched the search on the word "canvas". Leave them alone.

- [ ] **Step 1: Write the failing tests**
  - `AddChannelModal`: offers exactly Telegram and Slack; Slack asks for a bot token and a signing secret, both masked; after activation it shows `Connected as @omen in Acme` and both URLs, each with a copy button.
  - `AddChannelModal` when editing: secret fields are empty with the placeholder `Saved. Leave blank to keep it.`, and saving without typing sends no secret.
  - `AddChannelModal` on a 400: shows the server's message and keeps what the user typed.
  - `ApprovalChannelConfig`: lists only active channels with `channel_type === 'slack' && is_shared`; with none, it shows `Add a shared Slack bot under Channels first.`; the approver role is shown for Slack too, with the help text `They can also approve in the app.`
  - `NodePalette`: trigger services are exactly Chat, Telegram and Slack.
- [ ] **Step 2:** Run `npm test`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement. Keep the app's existing styling and components.
- [ ] **Step 4:** Run `npm test && npm run build`, then `git grep -niE "nango|gmail|outlook|whatsapp|google_calendar" -- src package.json`. Expected: pass, then no output.
- [ ] **Step 5:** Commit `feat(builder): manage Telegram and Slack bots`.

---

### Task 12: Chat app UI

**Owner:** `uiux-pro`. **Done when:** Connected Accounts holds only the user's Telegram and Slack bots, and tests and build pass.

**Files** (under `chat-frontend/`):
- Delete: `src/api/userOAuth.ts`
- Modify: `package.json` and lockfile, `src/components/settings/ConnectedAccounts.tsx` and its test, `src/api/userTriggers.ts`, `src/types/connectedAccount.ts`, `src/components/shared/BrandIcon.tsx`, `src/pages/SettingsPage.tsx`, `src/utils/runtimeConfig.ts`, `src/vite-env.d.ts`, `Dockerfile`, `Dockerfile.dev`, `docker-entrypoint.sh`, `MOBILE_APP.md`, and tests that use removed names

**Interfaces:**
- Consumes: the user-trigger status, activate, deactivate and delete routes from Task 7.

- [ ] **Step 1: Write the failing tests**
  - Exactly two entries, Telegram and Slack. No search box or category tabs, which two rows do not need.
  - Slack's form asks for a bot token and signing secret; success shows `Connected as @omen in Acme` and both URLs with copy buttons. The URLs are still there after a reload, because Slack setup happens in another tab.
  - A connected bot can be switched off and on, its token replaced, or disconnected.
  - A failed activation shows the server's message.
  - The Slack entry says `Personal bots can't send approvals.`
- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Rewrite the 650-line component as a small list and one form per service, working at phone width.
- [ ] **Step 4:** Run `npm test && npm run build`, then `git grep -ni nango -- .`. Expected: pass, then no output.
- [ ] **Step 5:** Commit `feat(chat): connect Telegram and Slack bots`.

---

### Task 13: Docs, CI and deploy scripts

**Owner:** main session. **Done when:** nothing tells a reader or a pipeline to use a removed service.

**Files:**
- Delete: `deployment/scripts/{feed-nango-integrations-to-local,sync-nango-integrations}.sh`
- Modify: `.github/workflows/deploy.yml` (service options, jobs and `KOYEB_NANGO_APP`), `deployment/{.env.template,README.md}`, `deployment/scripts/{deploy,teardown,setup-secrets}.sh`, `deploy/README.md`, `deploy/env/*`, `README.md`

- [ ] **Step 1:** Remove the references. Add a short "Telegram and Slack bots" section to `README.md`: set a public HTTPS `WEBHOOK_BASE_URL`; the Slack bot scopes `app_mentions:read`, `chat:write`, `im:history`, `channels:history` and `groups:history`; the events `app_mention`, `message.im`, `message.channels` and `message.groups`; where to paste the two URLs; and that the bot must be invited to a channel before it can post there. Confirm each scope in Slack's documentation first.
- [ ] **Step 2: Verify.**

```bash
for f in deployment/scripts/*.sh rebuild.sh; do bash -n "$f" || echo "BAD $f"; done
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/deploy.yml'))"
git grep -niE 'nango|mydata|playwright-mcp|firecrawl|skyvern|browser-use|yahoo-finance|mcp-linkedin|alphavantage|openweather|tavily|slidespeak|todoist' -- ':!docs/superpowers' ':!workflow-builder-backend/migrations' ':!*/tests/migrations/*' ':!*package-lock.json'
```

Expected: no output from any of them.
- [ ] **Step 3:** Commit `docs: describe bot setup and drop removed services`.

---

### Task 14: Full verification

**Owner:** main session. **Done when:** each line below has been run and its real result recorded. Nothing is assumed.

Use a separate Compose project name (`-p omen-verify`) so the user's own volumes are never touched. The project name alone is not enough, because `docker-compose.yml` fixes every `container_name`: add a temporary override file, kept outside the repository, that sets `container_name: !reset null` for each service, and check with `docker compose config` that volumes and networks carry the new prefix. If ports clash with a running stack, stop and tell the user; do not stop their containers. Remove only the `omen-verify` projects afterwards.

- [ ] **Step 1:** Run the backend, auth-gateway and both frontend test suites, both frontend builds, and `tests/migrations/run_078.sh`.
- [ ] **Step 2:** Clean volume: run `docker compose -p omen-verify --profile mcp up --build -d` from a fresh worktree with no `.env`. Every container is healthy or exits 0 (`db-migrate`).
- [ ] **Step 3:** Old volume: from a worktree of `main`, start `app-db` and `db-migrate` under a second project name, then start this branch on that volume. Migration `078` applies and the backend is healthy.
- [ ] **Step 4:** In the running app: a SearXNG search returns results; an agent creates a Word file that opens; a custom MCP is added and tested; a chat message runs a workflow; a schedule runs a workflow. These need a working model; if none is available, report them as not done.
- [ ] **Step 5:** Connect a Slack bot without `WEBHOOK_BASE_URL` in both apps, and check that the message explains the problem.
- [ ] **Step 6:** Send correctly signed Slack requests to the running backend with a test signing secret, and check that a mention is queued once and a bad signature gets 401.
- [ ] **Step 7:** Live Slack and Telegram: only if the user supplies bots and a public URL. Otherwise report "not done".

---

### Task 15: Review

**Owner:** `security-reviewer` and `maintainability-reviewer`, in parallel, both read-only. **Done when:** the user has chosen which findings to fix and those fixes pass the tests.

- [ ] **Step 1:** Give each reviewer the diff `main...feature/remove-nango`, the spec path and the Global Constraints. Point the security reviewer at the Slack routes, `channel_secrets.py`, the shared-bot checks, `response_url`, and who may resolve an approval through the existing app route.
- [ ] **Step 2:** Report findings grouped by severity and ask which to fix. Change nothing before the answer.
- [ ] **Step 3:** Fix the chosen findings with the agent that owns the area, test first, then rerun Task 14 Step 1.
