# Project 1: remove Nango and unneeded integrations

Status: approved 2026-12-12
Date: 2026-12-12

## Intent

Simplify omen-flow: fewer services, folders and integrations to run and maintain.
Agents should rely on native web search, native document creation and sandboxes;
users bring anything else by registering their own MCP server.

That is four projects, designed and shipped one at a time. This document covers
only the first.

| # | Project | Outcome |
|---|---|---|
| **1** | **Remove Nango and unneeded integrations (this document)** | Less code to carry into the later projects |
| 2 | Replace Supabase | Plain Postgres through direct queries; login in `auth-gateway`; files on a local volume |
| 3 | File service and sandboxes | One `file-service` replaces the six file MCPs; agents can start several sandboxes; both share a run's files |
| 4 | User MCPs | Users register an MCP by URL with an API key or OAuth |

### Decisions already made for later projects

Recorded so that project 1 does not work against them.

- There is no Supabase data and there are no user accounts to migrate.
- File creation uses a file service plus sandboxes, rather than sandboxes alone or
  the existing servers repackaged into one container.
- Each user connects their own account to a user-registered MCP, for API keys as
  well as OAuth. A colleague running a shared workflow uses the colleague's account.
- Proposed, not objected to: scheduled and triggered runs use the workflow owner's
  account; a user's MCP is private unless they share it; built-in web search is SearXNG.

## Goals

1. No Nango code, configuration, dependency or UI remains.
2. No removed integration is offered in either UI, seeded in the database, built
   by Compose, or mentioned in docs and deploy scripts.
3. Telegram and Slack work as triggers using a pasted bot token.
4. Slack approvals keep working, using the same Slack bot.
5. The core stack still starts with `docker compose up --build -d` and no `.env`.

## Non-goals

- Replacing Supabase, PostgREST or the gateway (project 2).
- Changing the file MCPs or the sandbox (project 3).
- General OAuth for MCPs, MCP ownership or sharing (project 4).
- A generic inbound webhook trigger. None exists today and none is added.

## Anti-goals

- Leaving dead branches, empty pages or disabled buttons where an integration was.
- Breaking web search, file creation, chat, schedules or RAG while removing things.
- Bot tokens or signing secrets readable through an API response or a log line.

## Current state

- `workflow-builder-backend/app/features/tools/` holds 32 `nango_*_tools.py` files.
  `tool_manager.py` (2,742 lines) and `tool_tester.py` (1,328 lines) are mostly
  per-integration loaders and testers.
- Nango also supplies credentials for the Gmail, Outlook, Telegram, WhatsApp and
  Google Calendar triggers (`channels/nango_trigger_auth.py`) and for Slack
  approvals (`channels/slack_approval.py`).
- **Slack is not a trigger today.** Only outbound approval messages and their
  button callbacks exist, so the Slack trigger is new work.
- Telegram already stores a `bot_token` in its trigger or channel config. Only the
  chat app's activation route reads it from Nango.
- `/slack/interactivity` skips signature verification when `SLACK_SIGNING_SECRET`
  is unset, so anyone who can reach it can approve a workflow.
- The repository contains no backend tests, and `.gitignore` ignores every `tests`
  and `docs` folder. Both frontends have tests.
- A trigger node only marks a workflow as accepting a service. Bots are set up under
  Channels in the builder, or in the chat app's Connected Accounts.
- A channel message goes to a routing step that suggests a workflow and waits for
  the sender to reply YES, a number, or CLARIFY before it runs.

## Approaches considered

1. **Delete outright (chosen).** Remove the code, config and UI in one project. It
   gives the largest simplification, and there is no data to protect.
2. **Hide behind a flag.** Reversible, but keeps every line that is meant to go.
   Git history already gives us reversibility.
3. **Delete only as each replacement lands.** No gap in features, but the Supabase
   rewrite would then have to port code that is about to be deleted.

The accepted cost: until project 4, third-party services are reachable only through
the existing "add a tool by URL and key" option.

## What is removed

**Service folders, with their Compose services and volumes:** `mydata-gov-mcp`,
`playwright-mcp`, `firecrawl-mcp`, `mcp-skyvern` (with `skyvern` and
`skyvern-postgres`), `browser-use-mcp`, `yahoo-finance-mcp`, and `mcp-linkedin`
(a folder only; it has no Compose service). The `skyvern` and `browser-use`
profiles go too.

**Built-in tools:** every `nango_*` toolkit, and `mydata`, `playwright`,
`firecrawl`, `skyvern`, `browser_use`, `yahoo_finance`, `meta_ads`, `alphavantage`,
`stripe`, `todoist`, `slidespeak`, `canva`, `alai`, `mermaid_chart`, `semgrep`,
`openweathermap` and `tavily_search`.

**Backend support code:** the Nango client, auth, OAuth route, token refresher and
its startup task, connection DAL and DTOs; the legacy Microsoft and GitHub
per-user OAuth flow (`/user-oauth`) and its token managers; the `nango` tool type;
helpers used only by removed tools, such as the persistent Playwright session and
the browser result compressor; and matching entries in the tool catalogue,
governance policy, mock provider, approval formatter and prompts.

**Triggers:** Gmail, Outlook, WhatsApp and Google Calendar, including webhooks,
watch registration and renewal, repliers and attachment fetching. The older
per-workflow activation path (`trigger_manager.py`, its activate and deactivate
routes and the renewal loop) goes as well: no screen supplies it with a bot token,
and its runs never send a reply.

**Database:** a new migration drops `user_nango_connections` and
`user_oauth_tokens`, and deletes tool rows, triggers and channels that belong to
removed integrations. Workflow nodes for a removed trigger are deleted, and a
workflow left without a `chat` trigger node is given one, because automatic chat
routing considers only workflows that have it. Existing migrations are not edited.

**Frontends:** the chat app's Connected Accounts screen loses its Nango list and
keeps only the Telegram and Slack bots; the builder loses Nango connect flows,
removed channel types, icons and types. `@nangohq/frontend` and the `VITE_NANGO_*`
settings go from both apps.

**Operations:** matching parts of CI, `deployment/`, `deploy/`, `rebuild.sh` and the
READMEs, including the two Nango sync scripts.

## What stays

- **Search:** the five SearXNG tools.
- **Gemini-native tools:** `google_search`, `google_maps`, `url_context` and
  `code_execution`. They are model features and need no service.
- **Files:** the Word, Excel, PowerPoint, PDF, Draw.io and MarkItDown MCPs,
  Gotenberg and `file_download_toolkit`, unchanged until project 3.
- **Code:** `sandbox_toolkit`, unchanged until project 3.
- **Custom tools:** adding an MCP by URL with no auth, a bearer token or a query key.
- **`documents-reader`:** it serves RAG and attachments and is not an MCP.

## Triggers and Slack

Slack is available everywhere Telegram is: as a trigger node that marks a workflow
as accepting Slack, as a bot under Channels in the builder, and in the chat app's
Connected Accounts.

**Setup.** The user pastes a bot token (Telegram), or a bot token and signing secret
(Slack). For Slack we then show the two URLs to paste into their Slack app, because
Slack needs them set there. Both services need a public HTTPS `WEBHOOK_BASE_URL`;
if it is missing, activation fails with a message that says so.

```
Connect Slack
  Bot token        [ xoxb-…            ]
  Signing secret   [ ••••••••          ]
                              [ Connect ]
  ✓ Connected as @omen in Acme
  Paste these into your Slack app:
  Event URL          https://…/webhooks/slack/<id>/events          [copy]
  Interactivity URL  https://…/webhooks/slack/<id>/interactivity   [copy]
```

**Behaviour**

- A direct message to the bot, or a mention of it in a channel, starts a conversation.
  It uses the same routing step as Telegram: the bot suggests a workflow and runs it
  once the sender confirms.
- Every bot reply is posted in the thread of the message that started it.
- Inside that thread, the person who started it can answer without mentioning the bot
  again. Pending questions belong to that person in that thread, so nobody else can
  answer for them and two threads never mix.
- All other channel messages are ignored, as are messages from bots.
- A repeated delivery of the same event starts only one run.
- Text only in this project. Slack file attachments are not read.

**Approvals.** The approval settings name a shared Slack bot and a Slack channel.
Shared bots are those added in the builder under Channels. Bots that a user adds in
the chat app are personal: they are not offered in approval settings, and the backend
rejects them on save and at run time. If the chosen bot is missing or inactive, no
Slack message is sent, a warning is logged, and the approval still waits in the app.
The message is sent by that bot, and button clicks arrive at that bot's
interactivity URL. The global `/slack/interactivity` route and the
`SLACK_SIGNING_SECRET` variable are removed. Approvals cannot borrow another
user's Slack connection, which the current code does.

**Results after an approval.** A run started from Slack or Telegram remembers the
conversation it came from. When it resumes, its result is sent there, whether the
approval was given in Slack or in the app. If it is rejected, the conversation is told
so. If it pauses again, the result follows the last approval.

**Secrets**

- Bot tokens and signing secrets are encrypted at rest with the existing
  `ENCRYPTION_KEY`, never returned by the API and never logged. Responses say only
  whether a secret is set.
- A Slack request without a valid, recent signature is rejected. There is no
  unsigned mode.

## Behaviour after removal

- A workflow that still references a removed tool runs without it and logs a
  warning with the workflow, node and missing tool ID. It does not crash.
- A workflow whose only trigger was removed stays runnable from chat or a schedule,
  through the chat trigger node the migration adds.
- The removed API routes return 404.

## Done when

- Searching tracked files for `nango` finds only old migrations, the new cleanup
  migration and design documents. The same holds for each removed service name.
- The default stack and the `mcp` profile build and start from a clean volume, and
  also start on a volume created before this change.
- In the running app: SearXNG search returns results, a Word file is created, a
  custom MCP can be added and tested, and chat and a schedule each run a workflow.
- `.gitignore` no longer hides the backend tests or these design documents.
- New backend tests cover Telegram and Slack message handling, Slack signature
  rejection, duplicate events, approval clicks, refusal of
  personal bots for approvals, results returned to the originating conversation,
  secret redaction, and a workflow
  that references a removed tool.
- Both frontend test suites and type checks pass.
- `security-reviewer` and `maintainability-reviewer` have reviewed the diff, and the
  user has chosen which findings to fix.

A live Slack or Telegram check needs real bots and a public URL, which only the user
can supply. Without them it is reported as not done, not assumed to work.

## Left to the builder

- How `tool_manager.py` and `tool_tester.py` are split once the loaders are gone.
- Exact route, module and column names, and where duplicate-event ids are kept.
- Slack API details, checked against current Slack documentation.
- The order of deletions, provided the app imports and starts at each commit.
