# Connected apps through Composio

Status: phase 1 built and tested against a fake Composio. Open: a full sign-in with real test accounts, prices.
[What phase 1 does differently](#phase-1-as-built) from this design is below
Date: 2026-12-24

## Intent

People connect Gmail, Google Drive, Outlook, Teams, Slack, their CRM and their ERP
with one click, and agents work with those accounts. We do not register an OAuth app
with each provider or pass its review: Composio has done that for most of them, keeps
the tokens and refreshes them.

Two levels:

- An **admin** decides which apps exist, what agents may do in them, and which
  accounts belong to the company.
- A **person** connects their own account. They need no Composio account and no key.

### Why this is not Nango again

Nango was removed on 2026-12-12 together with 32 toolkit files that we had to
maintain. Here the actions come from Composio as data. There is one loader for all
apps, and adding an app adds a row and a short list of actions, not code. There is no
service to host. The price is a dependency on an outside company, see
[Risks](#risks-we-accept).

## Goals

1. An admin turns on an app from a catalogue without writing a URL or code.
2. A person connects, sees which account is connected, and disconnects, in the chat
   app under Settings > Connected accounts.
3. A run uses the account of the person it runs for, or the company account that the
   admin chose. Never another person's.
4. An action that changes something waits for approval unless a builder decided
   otherwise for that step.
5. Without `COMPOSIO_API_KEY` nothing of this is shown, and the app works as today.

## Non-goals

- Starting a workflow from an event, such as a new e-mail. It is phase 4, with a design
  of its own.
- Replacing the Telegram and Slack bots. Triggers and approvals stay on them.
- Replacing MCP servers that people add. They stay the way to reach what Composio lacks.
- Several accounts of one person for the same app.

## The apps

Read from the live API of both regions on 2026-12-24. We start in the **US region**.

| Group | One click in the US | Needs our own OAuth app or a key | One click in the EU too |
|---|---|---|---|
| Google | Gmail, Calendar, Drive, Docs, Sheets, Slides, Meet, Tasks | | All but Meet. Calendar and Tasks only through the combined toolkit `googlesuper` |
| Microsoft | Outlook with its calendar, OneDrive, SharePoint, Teams, Excel | | All |
| Team chat | Slack | | **No** |
| CRM and support | HubSpot, Salesforce, Zoho, Pipedrive, Dynamics 365, Attio, Zendesk, Intercom | | Only HubSpot, Salesforce, Zoho |
| ERP and accounting | QuickBooks | **Odoo**: address and API key. **SAP S/4HANA Cloud Public Edition**: a technical user with password. Xero, NetSuite: our own OAuth app | **No.** Odoo works with a key, SAP S/4HANA is missing |
| Commerce | Stripe | Shopify: our own OAuth app | No |
| Work and files | Notion, Airtable, Asana, ClickUp, Calendly, Dropbox | | Only Notion, Asana |

- An ERP that Composio lacks, such as SAP Business One or a local one, is added as an MCP server, as today.
- Microsoft Dynamics 365 Business Central exists in the US region, with our own OAuth app.
- **SAP** signs in with one technical user that an SAP administrator sets up, so it is a company
  account. Its 552 actions, like those of Business Central, have only the version `00000000_00`, so Composio can change them
  under us. For such apps we keep a hash of the definition of each allowed action. When it
  no longer fits, the action is not offered until an admin has confirmed it again.

Work or school accounts can also be blocked by their own organisation: a Google
Workspace or Microsoft 365 administrator may have to allow the app first. The message
after a refused sign-in says this.

### What they are for

The apps are ordered by these workflows. Each becomes a showcase workflow.

| Workflow | Apps | Waits for approval |
|---|---|---|
| Sort the inbox and draft answers | Gmail or Outlook | Sending |
| New enquiry to CRM, with research and a follow-up | Mail, HubSpot or another CRM, web search | Creating the deal, sending |
| Invoice in a mail to accounting | Mail, documents reader, QuickBooks, Xero or Odoo | Every booking |
| Brief before each meeting | Calendar, mail, Drive, CRM | Nothing, it only reads |
| Support ticket to a proposed answer | Zendesk or Intercom, knowledge store | Sending |
| Weekly sales or cash report | CRM, accounting, Sheets, Slack | Posting |

## Whose account

| Kind | Who connects | Whose account a run uses |
|---|---|---|
| **Personal** (default) | Each person | The person it runs for |
| **Company** | An admin, once | The company account, for everybody who may run the workflow |

The kind belongs to the tool, not to the app: "Slack (company)" and "Slack (mine)" are
two tools.

| Run started by | Personal tool | Company tool |
|---|---|---|
| Chat, or a personal bot | That person's account | Company account |
| Schedule | The account of whoever saved it. After a change of the workflow it must be saved again, as today | Company account |
| Shared bot | **Not available**, as a shared bot acts for nobody | Only when the admin allowed shared bots for this tool. Off by default |
| Resumed after an approval | The account of whoever started it, never the reviewer's | Company account |

`deploy/README.md` says that a shared bot uses the account of its owner. The code gives
shared bots no owner, so the tool is reported as not connected. That is the behaviour we
want; phase 1 corrects the text.

## Approaches considered

1. **Call Composio's REST API directly (chosen).** We load the definitions of the
   chosen actions at a fixed version, and execute them with an explicit connected
   account. What the admin approved is what runs.
2. **Composio's MCP address.** Composio gives an address per person and session, which
   the existing MCP loader could use. Less code to begin with, but we would store and
   renew sessions, and the account used would follow from the session rather than
   from each call.
3. **The Composio SDK.** The same calls as 1 with a large dependency. We need about eight
   endpoints, and `checked_client` already gives us guarded HTTP.

## Design

```
Chat: Connected accounts ──► backend /tools/{id}/account/start ──► Composio link page ──► Google, ...
                                        ▲                                                     │
                                        └────────── /oauth/callback ◄─────────────────────────┘

Agent step ──► tool_manager ──► loaders/composio.py ──► approval guard ──► Composio ──► Gmail, ...
```

### Configuration

| Variable | Meaning |
|---|---|
| `COMPOSIO_API_KEY` | Unset: the feature is off. Only the backend and the worker read it |
| `COMPOSIO_REGION` | `us` (default) or `eu`. The host follows from it, so nobody can enter another address |

**The region is chosen per installation, before the first connection.** Keys, apps and
connections exist in one region only, so everybody connects again after a change. In the US region
tokens and content are stored in the US. The screen where the admin chooses about logs says
so, and a customer who may not send personal data there uses `eu`, with fewer apps.

### Who keeps the content: a decision of each customer

Each customer's installation has its own Composio project and key, so one customer's choice
and data do not touch another's. Before the first app can be turned on, an admin chooses:

| Choice | Meaning | Composio plan |
|---|---|---|
| **Composio keeps logs** | Content of actions is kept for up to a year | Any, also the free one |
| **No content kept** (zero data retention) | Only metadata is kept | Paid, at extra cost |

- The screen says what each choice means and preselects neither. Who chose, and when, is
  recorded.
- The choice is shown to people next to Connect.
- The option itself is turned on in Composio's dashboard. If its API tells whether it is on,
  we check it and refuse to turn on apps while it contradicts the choice. If not,
  the screen says that we cannot check it. Phase 0 finds out.
- A customer who wants neither leaves `COMPOSIO_API_KEY` empty.

**Development uses the free plan, where Composio keeps the logs.** So it is used with test
accounts and invented data only, never with a customer's or a colleague's real mailbox.

### Data

New columns on `tools`:

| Column | Meaning |
|---|---|
| `composio_toolkit` | `gmail`, `outlook`, ... |
| `composio_auth_config_id` | Composio's record of how this app signs in. Never sent to people who are not admins |
| `composio_version` | The fixed version of the actions, such as `20261216_00` |
| `composio_actions` | The allowed actions: `[{"slug": "...", "reads_only": true, "always_asks": false}]` |
| `account_kind` | `personal` or `company` |
| `allow_shared_bots` | Company tools only. Default false |

`auth_method` gets the value `composio`. Today five places compare it with `oauth` to
mean "signs in per person": the tool manager, the schedule fingerprint, the list of
connections and two in the OAuth code. The first three ask one helper instead,
`signs_in_per_person(tool)`. **Missing one would let a loaded tool be reused for
the next person**, so a test covers each.

New table `composio_connections`: `tool_id`, `user_id` (NULL for the company account),
`connected_account_id` (encrypted), `account_label` (such as the mail address, shown to its
owner), `status`, timestamps. At most one row per tool and person, and one company row per
tool. It holds no token: those are at Composio.

New table `composio_removals`: connections that must still be removed at Composio. A
database trigger fills it whenever a connection row is deleted, also when a person or a
tool is deleted. The worker revokes the access at the provider, **then** deletes the
connection at Composio, and repeats until both are done. The order matters: deleting at
Composio does not revoke. Some providers offer no revoking; then the person is told
where to remove the access themselves.

### Catalogue

One JSON file per app in `app/features/tools/connected_apps/`: name, group, toolkit,
how it signs in, what the admin must prepare, and the recommended actions.

- **At most about 12 actions per app.** Outlook alone has 336 and Teams 394; an agent
  that sees them all chooses badly and costs more. An admin can change the selection.
- Composio marks actions with hints such as `readOnlyHint`. All 1714 actions of the eight apps that
  were checked in the US region have them. The hint fills in
  `reads_only`, and we check it by hand for the recommended actions. For any other action
  the admin confirms it. An action without a hint counts as changing something.
- **The sign-in asks only for the access that the actions need.** By default Composio asks for
  much more: HubSpot for its accounting and security data, `googlesuper` for mail, Drive and Ads
  together. Reducing it works with Composio's own apps, checked for Gmail, Calendar and Outlook in the EU region.
- A script compares the files with the live API, and is run before a version is raised.
  Raising the version of a tool shows the admin which actions changed.

### Connecting an account

**The attack to stop:** somebody starts a connection and sends the link to a colleague,
who signs in. The colleague's mailbox must not end up with the sender. The state and the
`connected_account_id` do not prevent it: Composio's page holds that id before anybody signs in,
which phase 0 confirmed. Composio's **callback identity verification** does:

1. The person presses Connect. The backend asks Composio for a link, with the user id
   `omen:<account uuid>` or `omen:company:<tool id>`. No name or mail address is sent. The
   browser gets only the address of the link page.
2. The person signs in at the provider. Composio does not activate the connection. It sends the
   browser to our page with a `session_uri` that is valid once and for ten minutes.
3. The page passes it to the backend, which calls `complete_auth` with the `session_uri` and the
   user id of **whoever is signed in to omen-flow in this browser**. For a company account it
   checks instead that this is the admin who started it.
4. Composio activates the connection only when this is the person it was started for. Then the
   row is saved. A colleague who was sent a link gets an error, and nothing is connected.

The address of our page is set once per Composio project, in Settings > General, and is one
page of the chat app, also for connections from the builder. **Without it Composio activates
connections by itself.** So a return without `session_uri` is refused and the connection is
removed, and an app cannot be turned on until a test connection has come back the right way.

Keys, as for Odoo, are entered on Composio's page and never pass through omen-flow. The
verification covers OAuth only, so apps with a key are company accounts for now.

### Running an action

`loaders/composio.py` is called from `_load_tool_from_config` and:

1. Reads the saved tool row, not the config written into a workflow, as
   `oauth_runtime.auth_for` does.
2. Finds the connection by the rules of [Whose account](#whose-account). Without one it
   raises `ToolNotConfiguredError`, so the agent works without the tool and says why.
3. Builds one tool per allowed action from its definition. Definitions are cached by
   toolkit and version, never with an account.
4. Executes with the fixed version, the user id and the `connected_account_id`.

| Composio answers | We do |
|---|---|
| Account expired or revoked | Mark it, tell the person to connect again, do not repeat |
| Rate limit | Wait and repeat, at most twice, reading actions only |
| Timeout or lost connection on an action that changes something | **Do not repeat.** The agent is told that it may have happened |
| No credit left, or a wrong API key | Tell the person that the admin must act, log an error |
| `successful: false` | A tool error with the provider's message, without secrets |

Long answers, such as a mailbox, go through the existing preprocessing of tool results.

### Approval

`build_guard_lookup` knows today only our own reading tools. It gets the `reads_only`
actions of Composio tools as well.

- When a builder adds a connected app to a step, approval is **on**. Reading actions run
  freely, and all others ask. A builder may turn it off per step, **with two exceptions
  that always ask**: sending from a personal account, and any change in an ERP or
  accounting app.
- Those actions carry `always_asks`. The backend enforces it when the step runs, whatever
  the workflow says, so an imported or older workflow cannot get around it. In apps of the
  ERP group it is set for every action that changes something. For an action
  that the admin adds, it is on until the admin says that the action sends nothing.
- For a personal account the person whose account it is decides by default, not a shared
  reviewer: the card can show their private mail.
- Imported workflows keep approval on, as for other tools that change something.

This is also the protection against instructions hidden in a mail or a document. An
agent that reads outside text can be talked into sending data away; it cannot do so
without somebody seeing the recipient and the content.

### Files

Drive, OneDrive and mail attachments go through Composio's temporary storage. A small
adapter turns a file of the run into a Composio upload and a returned address into a file of
the run, with the size limits and ownership rules of `shared_files`. It downloads only over
`checked_client`. This is phase 2: until then agents read and write text, Docs and Sheets,
and actions that need a file are left out of the catalogue.

### Rights

| Action | Who |
|---|---|
| Turn an app on or off, choose actions, connect the company account | Admin, SuperAdmin |
| Add an app that is on to a step | Builder and above |
| Connect and disconnect the own account | Everybody signed in |
| See which people have connected | Admin: the number only |

The general routes for tools refuse a Builder who tries to change a Composio tool. Export
of a workflow names the app but carries neither ids nor connections.

### Screens

**Builder, Tools > Connected apps (admin)**

```
Google
  Gmail        On    Personal   8 actions     [Settings]
  Drive        Off                            [Turn on]
ERP and accounting
  QuickBooks   On    Company    accounts@acme.example   [Settings]
  Xero         Off   Needs your own Xero app  [How to]
```

**Chat, Settings > Connected accounts**

```
Gmail     maria@acme.example   ✓ Connected     [Disconnect]
Outlook   Access has ended                     [Connect again]
HubSpot   Not connected                        [Connect]
Slack     Company account, nothing to do
```

Next to Connect: what agents may do, and that Composio processes the data. When a chat
needs an account that is missing, the answer has a Connect button.

## Privacy and security

- Composio holds the tokens and sees the content of each action. Whether it also keeps the
  content is [the customer's choice](#who-keeps-the-content-a-decision-of-each-customer).
  A customer with personal data also needs its data processing agreement, which Composio offers
  on paid plans, and an entry in their list of processors.
- The API key reaches every connection of the installation. It is stored like
  `ENCRYPTION_KEY`, is never logged or sent to a browser, and is not given to the sandbox
  or `mcp-runner`.
- **Runs now contain private mail.** Builders can open every run today. For runs that used
  a personal account, only the person who started it sees tool arguments and results;
  others see the action, the time and the outcome. Traces in Phoenix follow the same rule.
- Each action is recorded: person, app, action, account kind, result and Composio's log
  id. Not the content.

## Risks we accept

| Risk | What limits it |
|---|---|
| Composio is down | Agents say so. All other tools go on |
| Composio is breached | Short list of actions, no content kept where the customer chose so, revoking all connections with one script |
| Its prices change. Published figures on the free plan disagree today | Check before launch. The loader is one file, so the vendor can be exchanged |
| Its shared apps have shared rate limits, and its name is on the sign-in page | Move busy apps to our own OAuth app. **Everybody then connects again**, so do this early for apps where it is likely |
| Leaving Composio | Tokens cannot be moved: everybody connects again |

## Phases

| # | Phase | Done when |
|---|---|---|
| 0 | **Check with a real key**. Done: region, apps, hints, scopes, link page. Open: a full sign-in with test accounts, prices | The open questions below are answered |
| 1 | **Gmail, Calendar, Outlook, HubSpot**, reading and approved writing, personal accounts. **Slack** | Two people in one workflow each reach only their own mailbox |
| 2 | **Files**, with Drive, Docs, Sheets, OneDrive, SharePoint, Teams. **Company accounts** | An invoice from a mail is filed in Drive by a schedule |
| 3 | **ERP**: Odoo, QuickBooks, SAP S/4HANA Cloud Public Edition | An approved invoice is booked in each of them, and exactly once |
| Later | By demand: Xero, NetSuite, Pipedrive, Zoho, Dynamics 365, Zendesk | |
| 4 | **Start from events**: new mail, changed deal. Own design | A new mail starts a workflow without polling |

Phase 1 comes first because mail, calendar, chat and one CRM serve three of the six
workflows.

## Phase 1 as built

Where this differs from the sections above, this counts.

- **Personal accounts only**, so `tools` has no `account_kind` and no `allow_shared_bots` yet. Every app is one tool
  with a fixed id. The version, the rights and the kind of each action are in `connected_apps/catalogue.py`, not in the
  database: `composio_actions` holds only the names that an admin chose. An admin chooses among the actions of the
  catalogue. Apps that an admin adds are different, see [Added apps](#added-apps-2026-12-25).
- **Definitions of the actions are files**, made by `scripts/refresh_connected_apps.py` from the live API. So nothing is loaded
  from Composio when an agent starts, and a change of a definition is seen in a review. An argument that could name another
  mailbox or a file of the server is not in them, and is refused when a model sends it all the same.
- **The first account is connected by an admin.** Composio's API does not tell whether the address of the check is set. A return
  with a `session_uri` proves it, and until then nobody else can connect.
- **Connecting is only in the chat app**, as Composio knows one address. The builder has a page of its own for admins,
  Connected apps.
- **Each call reads the connection and the chosen actions again**, so disconnecting or turning off ends the access at once, also for
  an agent at work. The access at the app itself ends when the repairs of the worker come by.
- **Who approves**: without a setting the person in the chat is asked. In a schedule nobody is there, so the action is refused with
  a clear message, and never waits. A builder chooses the approvals page or Slack for schedules. Then the
  reviewers of that channel see the content.
  In the chat an admin can refuse for somebody else, but only the person who started the run can agree.
- **No action sends a draft.** The question would show only the id of the draft. Agents write drafts, and people send them in
  the app, or the agent sends the full text after a yes.
- **The test areas** of the builder read with the builder's own account and refuse everything that changes something. The test of a single step has no account at all.
- **Traces** of a run with a connected app have no texts, for anybody. The automatic notes of a workflow learn nothing from such runs, as
  everybody's runs read them, and the automatic judge does not score them. Once an app is on, the planner's traces have no
  texts either. Conversations stay as they are: their owner and admins can open them.
- **Changes in a calendar always ask**, as they can send invitations.
- Slack sends as the person, so sending there always asks too.

- **Gmail asks for the whole mailbox** (`https://mail.google.com/`) and the address, as Composio does by default. With the
  narrower `gmail.modify` Google blocks Composio's app: seen live on 2026-12-25.

Not in phase 1: a Connect button inside a chat, approval by the owner of the account only in schedules, attachments.

## Added apps, 2026-12-25

An admin adds any other app with a sign-in of Composio's own on the page Connected apps, without a deployment. The five
checked apps stay in the code.

- **Read once, then stored.** When the admin saves, the backend reads the chosen actions from Composio and keeps them with
  their version in `composio_added_apps`. Running an agent asks Composio for no definition. Saving again reads the
  newest version; an action that is gone is named and refused.
- **The kind comes from Composio's hints, and the server reads it.** `readOnlyHint` without a hint of creating, updating or
  deleting reads, unless the name of the action begins with a word such as SEND or DELETE. Everything else always asks,
  and no builder can turn that off. There is no `writes`.
- **Not offered**: deprecated actions, and those that need a file, an argument that says whose account is used, or one that
  LangChain takes for itself (`config`, `run_manager`, `self`). At most 30 actions and 300,000 characters per app.
- **Known by its id.** The id of the tool begins with 8 fixed bytes and goes on with a hash of the app. So `is_connected_app` needs
  no database and no cache, and everything that protects a checked app protects an added one: traces, notes, judge,
  approvals, imports, test areas.
- **Who may agree** stands in the question itself (`own_account`), set by the server from the tool. The list of the names of the
  checked apps stays for questions that waited before.
- **Two rows are saved one after the other.** An action exists only when it is stored and also chosen in `tools`, so a failure in
  between can only leave fewer actions. An agent that holds an action which has become another kind is refused.
- An action that asks, but whose name looks like reading, is called `..._execute` for agents, as what a run has done is judged by names.
  Two actions of an app never have the same name for agents.
- Lists that people read take `listed`, the same actions without their definitions. Agents use `actions` only.
- **The rights are changed last**, after the database: when only they fail, the admin reads that the actions are saved.
- **The planners know every app**, checked or added, from the next planning on: which of its chosen actions run freely and which
  ask first, by their labels, and not its description. `listed` is read once for each planning, and only when there is an
  added app. The steps of a deep agent's plan are offered none.
- The app does not know which action says whose account it is, so an added app shows no name of the account.

## Tests

With a fake Composio server, as `tests/features/tools/oauth_server.py` is for OAuth:

- Person A's run never uses B's account: also when one agent runs for both, after a
  resume, from a schedule, and with a workflow that names another person's connection.
- A shared bot reaches no personal tool, and a company tool only when allowed.
- A link that A started and B finished connects nothing, for A or for B.
- A return without `session_uri`, or with a used or expired one, is refused.
- An action that changes something asks first; one without a hint asks too; it is not
  repeated after a timeout. One with `always_asks` asks although the step turned approval off.
- No app can be turned on before the choice about logs is made.
- Deleting a person, a tool or a connection leads to revoking and then deleting, also after
  Composio was away.
- No key, connection id or content in API answers, logs or exports.
- Without the key: no screens, no routes, no calls.

A test with real accounts needs a Composio key and test accounts, which only the owner can
supply. Without them it is reported as not done.

## Decisions of the owner, 2026-12-24

1. **Composio and its logs**: each customer decides. Development uses the free plan, with logs.
2. **Region**: first EU, changed to US the same day for its apps. EU stays possible per installation.
3. **First apps**: HubSpot as CRM; QuickBooks, Odoo and SAP as ERP.
4. **Approval**: builders may turn it off per step, except for sending from a personal
   account and for changes in an ERP.

## Open questions for phase 0

- Does a full sign-in with the verification work as documented? The endpoint exists in both
  regions; the rest needs a public address and test accounts.
- Can the API tell whether zero data retention is on, and whether the verification is set?
- What does a run of each showcase workflow cost, with and without zero data retention?

Answered: providers support revoking for Gmail, Drive, Outlook, HubSpot, Salesforce, Zoho, OneDrive,
Teams, Notion, Slack and QuickBooks, but **not for SharePoint, Dynamics 365 and Attio**, where people remove the access themselves.

## Sources

- The live API at `backend.composio.dev/api/v3.1` and `backend-eu.composio.dev/api/v3.1`, 2026-12-24
- [Callback identity verification](https://docs.composio.dev/reference/api-reference/connected-accounts)
- [Managed OAuth apps](https://docs.composio.dev/toolkits/managed-auth) and
  [managed or own app](https://docs.composio.dev/docs/authentication/custom-app-vs-managed-app)
- [Connecting an account](https://docs.composio.dev/docs/tools-direct/authenticating-tools) and
  [completing a sign-in](https://docs.composio.dev/reference/api-reference/connected-accounts/postConnectedAccountsCompleteAuth)
- [Executing an action](https://docs.composio.dev/reference/api-reference/tools/postToolsExecuteByToolSlug)
- [EU region](https://docs.composio.dev/docs/deployment/eu-region),
  [data retention](https://docs.composio.dev/docs/security/data-retention),
  [zero data retention](https://docs.composio.dev/docs/security/zero-data-retention)
- [Moving to an own app](https://docs.composio.dev/docs/migration-guide/managed-to-own-app)
