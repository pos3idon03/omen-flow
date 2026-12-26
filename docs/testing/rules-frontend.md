# Rules of the two web apps, and the tests that prove them

`chat` is `chat-frontend/src/`, `builder` is `workflow-builder-frontend/src/`. A name without a folder is in
`__tests__/` there. Rules that only the server keeps are not in this list. What only a browser can show (sizes,
touch, scrolling) belongs to the end-to-end tests.

Run the tests of an app with `npm test` in its folder.

## Approvals and questions

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| A person sees what waits for them, what they asked for, and what is done; only the first can be answered | `components/approvals/__tests__/ApprovalGrid`, `components/approvals/__tests__/ApprovalDetailModal` | `ApprovalsPage` |
| The person who waits sees who must answer | `chatReviewer` | `agentChatReviewer`, `executeModalWaiting` |
| While a reviewer is asked, no text can be typed, so typing never answers for them | `chatReviewer` | `agentChatReviewer`, `executeModalWaiting` |
| A tool is approved only with a button, never with a typed "yes" | `chatQuestions` | `agentChatReviewer`, `executeModalWaiting` |
| An answer names its question | `chatQuestions` | `answerNamesQuestion` |
| An answer to an outdated question approves nothing: the open question is shown instead | `chatQuestions`, `runQuestions` | `agentChatReviewer`, `executeModalWaiting`, `runQuestions` |
| One press is one answer, also with a double click | `onePress` | `onePress` |
| Two tabs: a question that was answered in one is replaced or closed in the other | `chatQuestions`, `approvalRowDialog` | `agentChatReviewer`, `executeModalWaiting`, `ApprovalsPage` |
| Two tabs: a plan is approved once | `approvalAfterReload` | - |
| An action is shown exactly as it runs: hidden characters, real addresses, no shortened value where it is decided | `ActionArguments` | `ActionArguments`, `ApprovalsPage` |
| What a reviewer is asked is shown like a reply, with its tables, and loads no image, but a stored video has its player; about a tool it stays plain text | `components/chat/__tests__/InterruptPrompt`, `RequestText` | `executeModalWaiting`, `agentChatReviewer`, `ApprovalsPage`, `RequestText` |
| Hidden characters are marked in it too. The plain-text view shows everything, and it says when the formatted one may leave something out | `RequestText` | `RequestText` |
| What is not shown in full cannot be approved, only rejected | `chatQuestions`, `components/approvals/__tests__/ApprovalDetailModal` | `ApprovalsPage`, `executeModalWaiting` |
| A warning that the action may be partly done stands above the action | `components/approvals/__tests__/ApprovalDetailModal` | `ApprovalsPage`, `agentChatGuards` |
| A tool that keeps failing: "Try again" or "Go on without it", never "Approved" | `chatReviewer`, `components/approvals/__tests__/ApprovalDetailModal` | `ApprovalsPage`, `executeModalWaiting` |
| A question that was left or closed stays closed after a reload and on another device; the server is told until it has heard it | `chatReviewer` | - |
| A closed question says why, and is not called stopped or answered | `chatReviewer`, `approvalText` | `ApprovalsPage`, `executeModalWaiting`, `approvalText` |
| A question that was closed or answered so long ago that the events of its run are gone can be left | `chatReviewer` | `executeModalWaiting`; the test chat shows what is saved: `agentChatReviewer` |
| A request that nobody answered in time is under Expired with the closed ones, says "No answer in time." and is never called rejected | `components/approvals/__tests__/ApprovalGrid`, `components/approvals/__tests__/ApprovalSummary`, `components/approvals/__tests__/ApprovalCard`, `components/approvals/__tests__/ApprovalDetailModal`, `approvalRowDialog` | `ApprovalsPage` |
| Whoever waits is told that nobody answered in time, not that a reviewer did | `chatReviewer`, `waitForReviewer` | `executeModalWaiting`, `waitForReviewer` |
| An open request says when it expires, with the year when it is another one, and after that time that it has ended | `components/approvals/__tests__/ApprovalCard`, `components/approvals/__tests__/ApprovalDetailModal` | `approvalText`, `ApprovalsPage` |
| The period of an Approval is stored in minutes, empty is never, and an invalid one is never sent to the server | - | `approvalExpiryField` |
| Only an Approval that asks a reviewer has a period, not the approval of a tool | - | `approvalExpiryField` |
| A period with an arrow for every answer warns that the next step still runs, and can be saved | - | `approvalExpiryField`, `WorkflowNodeEditorPage` |
| A waiting page asks for the state once a minute, not while it is hidden, and stops with the first event | `waitForReviewer` | `waitForReviewer` |
| A list stays on its page when it is read again | `components/approvals/__tests__/ApprovalColumn` | `ApprovalsPage` |

## Runs, plans and their events

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| Stop while it works, while it waits, before the run has an id, and after the connection was lost | `runEnds`, `chatReviewer`, `planWaits`, `lostConnection` | `agentChatReviewer`, `executeModalWaiting`, `lostConnection` |
| Stop just when the run ends: the last event says how it ended, in either order | `runEnds` | `agentChatReviewer`, `executeModalWaiting` |
| The second press of a double click on Send does not reach Stop, which takes its place | `onePress`, `VoiceRecorder` | `onePress`, `VoiceRecorder` |
| A late answer to a stop does not touch the next run | `runEnds` | `agentChatReviewer` |
| After a stop the person is told that an action may be partly done | `runEnds` | `executeModalWaiting` |
| A reload shows each state again: at work, waiting, asking, ended, failed, not known | `reloadedRuns`, `reloadedPlans`, `plansOnTheServer`, `chatReviewer`, `chatQuestions`, `approvalAfterReload` | `lostConnection` (the test chat and the planner when a conversation is opened, the dialog of a workflow when it is opened) |
| An event that comes twice is shown once | `doneEventDedup`, `conversationRuns`, `olderServer` | `agentChatReviewer`, `lostConnection` (also when the history has it already) |
| Nothing is shown after the last event, and nothing is connected again | `sse` | `sse` |
| Events are whole wherever the connection cuts them, also inside a letter | `sse` | `sse` |
| A lost connection goes on after the last event that was read. A run or plan is never given up: the pauses stay short, and it is tried at once when the network or the page is back | `sse`, `sseReconnect`, `lostConnection` | `sse`, `runs`, `lostConnection` |
| While the connection is lost, one quiet line says that the agent or workflow goes on on the server; it is no error, and the progress stays | `lostConnection` | `lostConnection` |
| A run that ended while nobody was connected shows its result, also when its events are gone | `lostConnection`, `chatReviewer` | `lostConnection`, `agentChatReviewer` |
| The server keeps the turns of a run: the browser writes no request, result or question of it and remembers no run, so another device shows the same; this is true of plans too | `reloadedRuns`, `chatQuestions`, `lostConnection`, `plansOnTheServer` | - |
| The rows that the tests give the page are those that the server writes: both are held to `workflow-builder-backend/tests/fixtures/chat_rows.json`, and what is shown live is what a reload shows | `chatRows` | - |
| A workflow is searched for on the server, also while the page is closed. What it proposes is a row of the conversation, so it can be confirmed, changed or dismissed on every device | `proposals` | - |
| Leaving the page, another conversation and signing out stop only the reading, never the run | `conversationRuns`, `lostConnection` | `lostConnection` (leaving the page, another thread) |
| Each press of Send or of a decision has an id of its own, also on a page without https | `lostConnection` | `lostConnection` |
| Conversations with a run at work are marked as running after a reload and on another device, until the run ends; no run is read for that, and the list is asked for lightly and not while the page is hidden | `runningThreads`; plans, when the list is read: `ThreadsPage` | `lostConnection` (the threads of an agent) |
| A run that was begun on another device is shown in the open conversation, and a message sent beside it goes back into the box with the reason | `runningThreads`, `refusals` | `lostConnection` (the test chat, when its thread is opened or is busy) |
| A stream that ends without a last event is called neither complete nor failed | `planWaits` | `SimulatorPage` |
| Connection lost before the server took a request: the text is back in the box, and it is never sent again without the person | `lostConnection` | `lostConnection`, `refusals` |
| Connection lost when the server may have taken it, or a 5xx answer without `refused`: the app gives up on the request by its id, and follows the run when it had begun. Both apps use the same `api/askForRun.ts` | `askForRun`, `lostConnection`, `plansOnTheServer` | `askForRun`, `lostConnection`; nobody can tell: `executeModalWaiting`, `agentChatReviewer` |
| A run or plan stays in its conversation, also when another one is on the screen | `conversationRuns`, `conversationPlans` | `agentChatReviewer` |
| A new message does not replace a plan that works or waits | `messageWhilePlanRuns` | - |
| Only the newest plan can be approved | `approvalAfterReload`, `planCard` | - |
| A run at its step limit is not called complete | `runEnds` | `LiveViewTable` |
| While an agent works, one line says what it does now: the newest action, each for at least a second, and after a reload not the old ones one after another | `runProgress` | `agentChatProgress` |
| Files that are read at the same time are one line with their count, which goes down; the last one is shown as a single file, and nothing of them stays after a stop, an error or a new message | `runProgress` | `agentChatProgress` |
| The plan of an agent is shown as counts with the step at work, and whole on request; a failed step is called failed in both | `runProgress` | `agentChatProgress` |
| A hidden test chat goes on without announcing anything, and is right on return; after a reviewer's answer the status, plan and time are of the run that goes on | - | `agentChatProgress` |
| The test chat shows the reasoning of an agent only on request | - | `agentChatProgress`, `agentThinking` |
| What a run does now is shown only in its own conversation, and is there again on the way back | `runProgress` | - |
| A server that does not say what an agent does, or says something unknown, changes nothing else on the screen | `runProgress`, `planWaits` | `agentChatProgress` |
| The steps, tools and time of an answer are one line at it, in the chat also after a reload; none without a plan and tools | `runProgress` | `agentChatProgress` |
| A step of a plan that failed is called failed, and its plan "Not complete", also after a reload | `planWaits` | - |
| A failed test run or tool test is not called a success | - | `SimulatorPage`, `saveRefused` |
| Where a tool that needs a reviewer is not run (tool playground, instruction test, comparison of models), the whole reason is in sight | - | `guardedToolNotRun` |

## People, roles and secrets

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| Sign-out leaves nothing of the person in the stores or the browser | `signOut`, `conversationRuns`, `conversationPlans` | `Sidebar` |
| What arrives after a sign-out is not shown or saved for the next person | `approvalRowDialog`, `botHint`, `conversationRuns` | `Sidebar` (the page is loaded anew) |
| A token that has run out is renewed with the first 401, and the request is sent once more; without a clock, so also in a hidden tab and during a long run | `expiredSignIn` | `expiredSignIn`, `useExtractionProgress` |
| Only when the gateway says that the sign-in has ended, the app goes to the sign-in page: once, with a sentence, and back to the same page afterwards | `expiredSignIn`, `signInAgain` | `expiredSignIn`, `signInAgain` |
| What stood in the message box when the sign-in ended is there again for the same person on the same page (up to 20,000 characters; not files, and not what stands in other forms) | `signInAgain`, `refusedPlanText` | `signInAgain`, `plannerSignInEnds` |
| A changed password or second factor ends the other sign-ins, not the one on this device | `expiredSignIn` | `expiredSignIn` |
| A server that cannot be reached does not sign anybody out | `AuthGuard`, `authStore`, `expiredSignIn` | `AuthGuard`, `expiredSignIn` |
| After a sign-in only an address of this app is opened | `sanitizeRedirect` | `sanitizeRedirect` |
| Sign-up is offered only where it is open | `signUpClosed` | `signUpClosed` |
| Each role sees only what it may do; the roles of the server are in `workflow-builder-backend/tests/features/auth/test_who_may_use_each_route.py` | - | `roleGates`, `runRights`, `viewerPages`, `modelKey`, `guardSettings` |
| The form of an agent offers no "Max Iterations", because nothing counts them, and says what "Max LLM Retries" counts | - | `guardSettings` |
| A Viewer reads job positions, vendors, knowledge bases, settings, templates, departments and the instructions of a tool, also at an address typed by hand; one sentence says who may change them, and nothing is sent when a field is left | - | `viewerPages` |
| What only a Builder may read (the tools of an MCP server, memories) is not offered to a Viewer and not asked for | - | `viewerPages` |
| The password is asked for before two-factor authentication is turned on or off; a wrong one is told at the field, and it is gone after use and after Cancel | `twoFactorPassword` | `twoFactorPassword` |
| While two-factor authentication is turned on, the focus goes to the title of each new step, not when the page is opened; a wrong code is told at its field | `twoFactorPassword` | `twoFactorPassword` |
| A second factor that is active already is told when another one is set up | `secondFactorActive` | `secondFactorActive` |
| Codes and tokens are not in the address, the storage or the log, and are not shown again | `components/settings/__tests__/pairing`, `components/settings/__tests__/ConnectedAccounts` | `AddChannelModal` |
| A personal bot answers nobody until its owner has sent the code; an expired code goes away | `components/settings/__tests__/pairing`, `botHint` | - |
| A shared bot says that it answers everybody who can write to it | - | `saveRefused` |
| The saved key of a model is not sent to another address | - | `modelKey` |
| The saved key of an MCP server is asked for again when its address changes | - | `ToolsPageAuthMethod` |
| The list says whether the built-in Google Maps tool has its key or needs one; the form says what the key must allow and that Google bills for it | - | `builtinToolKey` |
| The key of Google Maps is replaced when a new one is typed, and kept when the field is left empty | - | `builtinToolKey` |
| The key of Google Maps is removed only after a question that says what follows; the form stays open with what was typed | - | `builtinToolKey` |
| The saved key of Google Maps is never shown, only that there is one | - | `builtinToolKey` |
| A built-in tool is saved without its address, source or auth method, and a refused save is told at its form | - | `builtinToolKey` |
| Who chooses OpenRouter, or opens a saved entry of it, reads that it may pass data to providers that store it or train on it, with a link to where that is restricted | - | `LLMVendorPrice` |
| A new node or agent has no model of its own | - | `nodeDefaults` |
| Where no model was chosen, or the saved one is empty, the form, the panel beside the canvas and the list of agents say that the system default is used | - | `systemDefaultModel` |
| A person can go back from a chosen model to the system default, also when no configuration is saved; the save then has no `llm_config` | - | `systemDefaultModel` |
| Only a SuperAdmin gets the controls for SuperAdmins; others read who may change them | - | `superAdmins` |
| An admin adds an app from Composio's list: search, actions and rights, then "Turn on"; not before the question about the logs is answered | - | `addConnectedApp`, `ConnectedAppsPage` |
| Whoever adds an app, or changes its actions, reads that nobody has checked it, and which actions always ask first | - | `addConnectedApp` |
| An added app has 1 to 30 actions: with fewer or more it cannot be saved, and the window says why | - | `addConnectedApp` |
| After the actions of an app that is on were changed, the page says that the schedules of workflows with it must be saved again; not at the first turning on, and for a checked app not when nothing changed | - | `ConnectedAppsPage`, `addConnectedApp` |
| The rights of an app are changed only with the sentence that the provider can block the sign-in and that new connections count; unchanged rights are neither judged nor sent with the actions | - | `ConnectedAppsPage`, `addConnectedApp` |
| A slow answer to an older search for apps never replaces a newer one; when Composio is away there is "Try again"; a refused save keeps the choice and reloads the list, because a part can be saved; "Back to the search" asks before a choice is lost | - | `addConnectedApp` |
| There are only Telegram and Slack bots | `components/settings/__tests__/ConnectedAccounts` | `AddChannelModal` |

## Building a workflow

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| The steps are offered in three groups; Start and End only while the workflow has none | - | `NodePalette` |
| A new Code step, Decision and Approval have the settings that the server expects; the prompt of a new agent speaks of the step before and the next one | - | `nodeDefaults` |
| An arrow is saved as soon as it is drawn, in the direction it was drawn, also back to an earlier step; a refused one is not shown, and the reason is told | - | `flowStore` |
| An Approval has one arrow for "Approved" and one for "Rejected", and says on the canvas who answers | - | `ApprovalNode`, `flowStore`, `flowHelpers` |
| An arrow says when it is taken: the answer of an Approval, or the rule of a Decision. One that leads back runs beside the steps | - | `flowHelpers` |
| Every stored arrow is drawn, also when its place on the step is gone | - | `flowHelpers` |
| A Decision decides by rule or by decision model. Rules have an order | - | `RuleRouterFields`, `WorkflowNodeConfigTabs` |
| A rule compares sizes only with a plain number, and looks only for a text that is not empty: the field says what to write, and the step is not saved before | - | `RuleRouterFields`, `WorkflowNodeConfigTabs` |
| A Decision of an old kind is saved as one by rule, and says that new rules replace its old ones | - | `WorkflowNodeEditorPage`, `RuleRouterFields` |
| Rules that the API or an import stored in another shape break neither the canvas nor the form | - | `flowHelpers`, `RuleRouterFields` |
| "Code needs approval" stands only on a step that runs code | - | `TransformerNode` |
| The next step is chosen by its name, connected ones first; one that is not connected yet or was deleted is called so | - | `RuleRouterFields`, `DecisionRouterFields` |
| An Approval asks for the question of the reviewer, and shows no prompt, because nothing reads one | - | `WorkflowNodeConfigTabs` |

## Refusals, texts and edges

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| A refusal is known by its code, not by its sentence | `sse`, `refusals` | `sse`, `refusals` |
| After a refusal the text is kept and the person can go on; a refused approval or change leaves the plan as it was | `refusals`, `plansOnTheServer` | `refusals`, `saveRefused` |
| A refused save is shown at its form, which stays open | `components/settings/__tests__/ConnectedAccounts` | `saveRefused`, `AddChannelModal`, `modelKey` |
| A name that is taken (vendor, job position, department) is told at its form, which keeps what was typed | - | `refusedValues` |
| An impossible size of a knowledge base is told at its field and is not sent; after a refused configuration no extraction begins | - | `refusedValues` |
| A list that could not be loaded says so and can be asked for again, and is not called empty | `historyLoad`, `ThreadsPage` | `ApprovalsPage`, `RolesManagement` |
| HTML and scripts in the text of a model, a tool or a person do nothing | `textFromOutside`, `typedText`, `ActionArguments` | `textFromOutside`, `ChatMarkdown` |
| An image in the text of a model is loaded only when it is in the text itself (`data:`) or in the storage of the app; that address comes from the own server. Any other is a link that shows its whole address, and nothing is asked before a click | `textFromOutside` | `textFromOutside` |
| A link to a stored `.mp4` is a player, in an approval too. It loads only the address that the own server gives, never plays by itself, and goes on at the same place when that address has ended. A file that is gone stays a link, and every other link stays as it is | `modelVideo`, `textFromOutside`, `pagePolicy` | `modelVideo`, `textFromOutside`, `pagePolicy`, `executeModalWaiting` |
| An agent can have a video model: its options, what one video costs, and that it takes minutes. A step that needs a chat model is offered none | - | `LLMConfigModal`, `chatModelPickers` |
| A run says what it does now, also in the test of a workflow; the test of one step shows for how long it works | `RunningDialog` | `executeModalWaiting`, `NodeTestPanel` |
| A file of the storage that could run in the app, such as an SVG or HTML file, is never shown as a picture | `textFromOutside` | `textFromOutside` |
| nginx logs no address that is a key: links to files and those of bots (`nginx.conf`) | `pagePolicy` | `pagePolicy` |
| The page itself loads pictures only from its own address, is in no frame of another page, and looks up no names of links ahead (`nginx.conf`) | `pagePolicy` | `pagePolicy` |
| A finished prompt of the planner is divided only at its numbered headings, also when its document has headings of its own; any other answer offers no "Use this prompt" | - | `parsePlannedPrompt`, `usePlannedPrompt` |
| "Use this prompt" fills the prompt and adds the ticked tools, names those it did not find or that several tools are called, leaves no field of the prompt without a value, asks before it replaces what the person wrote, drops the link to the library, names the button that saves, and saves nothing | - | `usePlannedPrompt`, `planPromptOfAgent` |
| An agent keeps its own text of a prompt of the library, with its examples. It says when the library has a newer one or the text was changed here, shows the difference, and asks before it replaces changed text. Saving an agent never writes to the library; that has a button of its own | - | `promptLink` |
| Prompts and skills show who uses them, and name them before they are deleted. An error is not shown as "nobody" | - | `usedBy` |
| Agents and skills have the history that prompts and tools have. A version that cannot come back says why | - | `versionHistory` |
| A new step shares its agent unless a copy is chosen. A linked step shows no field that the agent decides, says when its version is not the newest, and asks before an agent replaces its own settings | - | `linkedAgents`, `AgentSelectorModal` |
| The editor opens the draft of an agent, saves to it and tests it in a new chat. Whoever approves sees the changes, their note and whether a key changed, and approves exactly that draft | - | `publishingAnAgent` |
| Who creates or plans an agent, or adds one to a workflow, sees agents that may already do it. It is asked once for the same text, and a failed look stops nothing | - | `similarAgents` |
| The planner page says in its title that this is a new agent, and its button creates it | - | `usePlannedPrompt` |
| A Builder can plan the prompt of an agent that exists on its own page: what was not saved stays, saving changes this agent, and nothing of it goes to the next agent | - | `planPromptOfAgent` |
| Going from the chat of an agent to the planner and back loses nothing: typed text, an open question or choice of tools, a reply that goes on; the sign-in keeps the text of the one that is shown | - | `planPromptOfAgent` |
| A new chat can begin while a run goes on after the answer of a reviewer | - | `agentChatReviewer` |
| The planner works on the server: the browser saves no message and makes no conversation, a choice of tools or a result is there again after a reload, and a wish that came with the page is sent once, also when the page is loaded again | - | `lostConnection`, `usePlannedPrompt` |
| The dialog of a workflow shows the latest run when it is opened: one at work is followed and can be stopped, one that has ended says how. What was typed stays, and "New run" leaves a run without stopping it | - | `lostConnection` |
| A run that has said nothing for 3 seconds is called waiting for a free place, not while the connection is lost | `lostConnection`, `plansOnTheServer` | `lostConnection` |
| "Plan with AI" on the Agents page is for Builders. It opens the planner with the earlier conversations and sends nothing; a conversation that is opened there goes on, also after a reload | - | `roleGates`, `usePlannedPrompt` |
| An error of the planner is shown in the words of the server | - | `usePlannedPrompt` |
| The workflow planner is offered to Builders only, and `/workflows/planner` is a page and not a workflow | - | `roleGates`, `AppRoutes`, `WorkflowPlannerPage` |
| Both planners share the chat (`usePlanner`, `PlannerChat`): sending once, stop, waiting for a place, a lost connection and a reload are the same. The choice of tools is known only to the planner of prompts, also when a lost run ended in one. An example fills the box and sends nothing | - | `lostConnection` (with the planner of prompts), `WorkflowPlannerPage` |
| A proposed workflow is a diagram that cannot be changed and never touches the workflow of the editor. The list beside it says the same in words, also why each step is there and what comes next; a step that is chosen in one is marked in the other | - | `WorkflowPlannerPage` |
| Two arrows of a proposal never lie over each other, no label stands on a step, and an arrow back goes round all steps | - | `proposal` |
| All that is approved can be read on the page: the instructions of an agent, its tools and its need for documents, the code and its sample, each rule in full, the question and the choices of a decision, the time to answer an approval. A step that asks before each action of a tool says so | - | `WorkflowPlannerPage` |
| A proposed step that shares an agent names it, with a link that opens it beside the page, and shows the instructions of the step | - | `WorkflowPlannerPage` |
| A proposal is approved before it can be downloaded or created, and only when each claim about its tools is confirmed. A new proposal, a claim that is taken back and a reload ask again. An older proposal can be looked at, is called so, and cannot be approved | - | `WorkflowPlannerPage` |
| The proposal stays while the planner works on a change. When no workflow came of it, each reason is told once, with how to go on | - | `WorkflowPlannerPage` |
| What is downloaded or created has the places of the diagram, so that the editor does not lay it out again | - | `WorkflowPlannerPage` |
| A workflow is created once per proposal, also with a double click. The tab remembers it: after a reload the page offers the workflow, and a second one only after "Create it again" and a new approval | - | `WorkflowPlannerPage` |
| The warnings of the import are shown, with a link to the editor. A refusal keeps everything and stands at the button in the words of the server until the next message or another conversation; when another one is open by then, it is a notice. A lost answer says to look first | - | `WorkflowPlannerPage` |
| A step of a proposal that makes images or videos shows its model, options and price without being opened; an unknown price is called so | - | `WorkflowPlannerPage` |
| "Change with AI" is a chat beside the canvas, for Builders. It shows only conversations about this workflow, and is there again after a reload and after a step was opened | - | `changeWithAI`, `workflowPlannerApi`, `roleGates` |
| The planner's changes of a saved workflow are a list for the person: nothing on the page writes to this workflow, and a tick says only what the person ticked. What needs less approval than before stands first | - | `changeWithAI` |
| Each change says where it is made and why, with the old and the new text and the words that differ. "Open this step" leads to the right tab, and the way back to the same change | - | `changeWithAI`, `textDiff`, `WorkflowNodeEditorPage` |
| When the workflow has changed since the list was made, that is said when the list opens, the person comes back to the tab or the canvas beside it is edited, and never when it could not be read | - | `changeWithAI` |
| A new step is added with its name alone. Then the list opens it, for each of its fields and for what comes later, but never guesses between two steps of one name. The code box of a Code step can be reached before there is code | - | `changeWithAI`, `CodeStepEditor`, `WorkflowNodeEditorPage` |
| Characters that cannot be seen are shown in the texts of a change, and Copy says that they are copied | - | `changeWithAI` |
| An unsent message is still in the box after a step was opened | - | `changeWithAI` |
| "Create a changed copy" makes a new workflow only after its dialog, with every point confirmed, and once with a double click. The tab remembers it, and another one is a choice of its own. When the workflow has changed since, there is no copy, and a new list can be asked for | - | `changeWithAI`, `workflowPlannerApi` |
| What is stored under "Templates / Artifacts" is filtered by category, with a picture, a logo on a checkered ground or the colors with their codes. A picture above 10 MB, and a color without a name or a right code, are told before anything is sent. A file is not uploaded before its category is chosen | - | `artifacts` |
| Before an artifact is deleted, the page says which agents and workflows use it, or that this could not be checked | - | `artifacts` |
| An agent or a step chooses saved artifacts, and a new one is chosen as soon as it is stored. A refused upload changes nothing in the agent and keeps what was typed. An agent has one logo: another takes its place, and that is said | - | `artifacts` |
| What happens with images, colors and the logo is said for the kind of model. The corner and size of the logo are asked only when the agent makes images and has one. With a chosen image it is said that the price leaves it out, or that the guard holds it back | - | `artifacts` |
| A chosen artifact that was deleted is told, and the next change drops it. Without a list nothing is dropped | - | `artifacts` |
| The Agent Planner shows the saved artifacts that it recommends, and each can be left out. Of several logos one is ticked, also with "Select all". "Use this prompt" adds the others to those of the agent, each once. The logo of the agent stays, and that is said. Without recommendations nothing changes | - | `plannerArtifacts` |
| A planned step names its artifacts, and a change of them leads to the tab "Templates / Artifacts" | - | `WorkflowPlannerPage`, `changeWithAI` |
| "Fill with AI" at the SOUL description opens the Soul Agent, for Builders. The conversation stays while the page is open and is stored nowhere. A message without an answer is in the box again | - | `soulAgent` |
| Of what the Soul Agent proposes, only the ticked sections are saved, after "Approve and save". What else is typed or chosen in the settings stays. A section that was changed in the form since is marked. Only the newest proposal can be approved, and it keeps the sections that still wait; the agent gets those that are ticked. The replaced text stays under "Text before" | - | `soulAgent` |
| "Use Soul" is on for each agent and workflow until it is turned off. For an agent it is saved with the agent. For a workflow it is saved at once, for Builders, without touching the canvas; a failed save leaves it as it was and says so | - | `useSoul` |
| Settings that could not be loaded are not shown as empty fields and cannot be saved | - | `soulAgent` |
| Of the settings only what was changed here is sent, also an emptied section and a model that is "Not configured". What is typed during a save stays, and what another Builder has saved is shown where nothing was typed | - | `soulAgent` |
| The answers of the planners and of the Soul Agent show the real address of each link and mark characters that cannot be seen | - | `soulAgent` |
| A message or conversation that cannot be exported says why | `MessageExport` (messages) | `MessageExport`, `ConversationExport` |
| Nothing but spaces is not sent; a very long text is sent complete | `typedText` | `typedText` |
| A file that is not there for this person, or not their upload, is told in a sentence; nothing is opened or goes on waiting | `components/shared/__tests__/MessageAttachments`, `components/shared/__tests__/MarkdownContent`, `refusals` | `refusals` |
| A file that was taken away is never sent, also when it was still on its way | `components/chat/__tests__/ChatInputDeferredUpload` | `ExecuteModalDeferredUpload` |
| A late answer does not replace what was opened after it, or take the person away from another page | `positionChange`, `ThreadsPage`, `conversationRuns` | `lateAnswers` |
| The microphone is off when the person leaves, and nothing of it is sent | `VoiceRecorder` | `VoiceRecorder` |
| Fields that an older server does not send are not needed | `olderServer` | `olderServer` |
| Days and times are those of the person, or the days that the server counted | `ThreadsPage` | `ScheduleModal`, `EvaluationTrendChart` |
| Controls have names and work with the keyboard | `sidebarNames`, `planCard`, `ThreadsTable` | `keyboard`, `Sidebar`, `RolesManagement`, `knowledgeBaseUpload` |
| The focus goes to a question and back to the box | `chatQuestions` | `agentChatReviewer`, `ApprovalsPage` |

Files that both apps have are the same in both: `scripts/check-shared-frontend.sh`.

## Keyboard, contrast and small mishaps

| Rule | Test in the chat | Test in the builder |
| --- | --- | --- |
| In a dialog Tab stays inside; the focus goes in on opening and back to what opened it; Escape closes it (after asking, where input would be lost), and only the dialog on top answers | `dialogFocus` | `dialogFocus` |
| The menu of a phone is a dialog with the same rules | `phoneMenu`, `sidebarNames` | - |
| Every text colour reaches 4.5:1 on every ground it is used on, and the edge of a control 3:1, in the light and in the dark theme | `theme` | `theme` |
| A thread or planner conversation that cannot be deleted stays in the list, and the person is told | `deleteThread` | `sidebarFailures` |
| A list of conversations that could not be loaded says so and offers "Try again", instead of "No threads yet" | - | `sidebarFailures` |
| Enter twice on a new test suite, and a double click on Duplicate, make one | - | `madeOnce` |
| A long name on a label of the office stops with an ellipsis | - | `fitLabel` |
| A page names no colour of its own: all of them come from `src/theme/theme.css` | `theme` | `theme` |
| Light, dark or as the system says: the choice is remembered, set before the page is drawn, and can be made with the keyboard | `themeChoice` | `themeChoice` |
| A question before something is deleted is a dialog of the app that starts on Cancel | `themeChoice` | `themeChoice` |
| A form with typed input is not thrown away by Escape or a click outside: both ask first; Close and Cancel close at once | `dialogFocus` | `dialogFocus`, `unsavedInput`, `AddChannelModal` |
| The office says "could not be loaded" with "Try again" when the departments or the job positions fail or come in the wrong shape | - | `officeFailures` |

Only a browser shows: that disabled controls stay readable (a rule in `index.css`), that the focus ring is seen inside a
dialog, and the full name on the canvas of the office.

## Faults that were repaired

Each has a test that fails without its repair.

| Commit | Behaviour | Test |
| --- | --- | --- |
| `3f0e5f5` | What is approved is shown exactly, and a page says when waiting ends | builder `ActionArguments`, `executeModalWaiting`, `waitForReviewer` |
| `a0fe0cf` | A Viewer gets no node palette and no node test | builder `roleGates` |
| `d501376` | Warnings and real addresses stay in sight | builder `ActionArguments`, `ApprovalsPage` |
| `a918613` | Only what is shown in full can be approved | builder `ApprovalsPage`, `executeModalWaiting` |
| `e45dcfb` | An answer is for the question on the screen | builder `answerNamesQuestion`, `executeModalWaiting` |
| `b9a810e` | Messages stay, outdated questions go | builder `runQuestions`, `executeModalWaiting` |
| `eaad069` | The history is there before a message can be sent | builder `agentChatReviewer` |
| `8df088c` | Every run stays in its conversation | chat `conversationRuns`, `conversationPlans` |
| `2a82e63` | Runs go on after a reload, also from the queue | chat `reloadedRuns`, `reloadedPlans` |
| `6995751` | An ended run is shown once, a failed plan can be loaded again | chat `conversationRuns`, `conversationPlans` |
| `69b051f` | An expired result is called so | builder `waitForReviewer`, `agentChatReviewer` |
| `4da37df` | A running plan is not lost from sight | chat `reloadedPlans`, `messageWhilePlanRuns` |
| `2fb85d0` | A stream that ends without a last event is connected again | chat `sseReconnect`, `planWaits` |
| `7398024` | Nobody is signed out because the server is away | both `AuthGuard`; chat `authStore` |
| `2d396c2` | An answer counts as refused only when the server refused it | chat `chatQuestions` |
| `3e93d94` | An answered approval does not come back with an older list | chat `stores/__tests__/approvalStore` |
| `e76656f` | Only the newest plan can be approved | chat `components/deepAgent/__tests__/DeepAgentChat` |
| `b8180c3` | A conversation that could not be loaded says so | chat `historyLoad` |
| `fb19576` | A lost request and an unfinished stream are called so | builder `executeModalWaiting`, `agentChatReviewer`, `lostConnection` |
| `e3fa4ed` | A role that could not be changed says why | builder `RolesManagement` |
| `11749ea` | Sign-out loads the page anew | builder `Sidebar` |
| `a773611` | A plan can be approved after a reload, once | chat `approvalAfterReload` |
| `c77a697` | A plan that is made or waits is kept | chat `messageWhilePlanRuns` |
| `e24ca94` | The X of the box for changes closes it and sends nothing | chat `planCard` |
| `1838ab3` | A plan for an agent that ends without a last word is called so (it is a run now, which always ends with one) | builder `lostConnection` |
| `b930634` | A role is made once, and opens with the keyboard | builder `RolesManagement` |
| `ae0223a` | The collapsed sidebar names its buttons | builder `Sidebar` |
| `d7f840d` | The button that deletes a role keeps its name | builder `RolesManagement` |
| `e37aedf` | The key is asked for when the address of a model changes | builder `modelKey` |
| `e216158` | The buttons of the menu have names | chat `sidebarNames` |
| `1f2784c` | The links of a closed menu group are not in the tab order | builder `Sidebar` |
| `d0beb49` | The planner says below the choice of tools why it stopped | builder `lostConnection` |
| `dfef266` | A failed test run is not called complete | builder `SimulatorPage` |
| `4609c33` | The text stays after a refusal | chat `refusals` |
| `6fb3e30` | The text stays after a refusal | builder `refusals` |
| `2fa7884` | What only a builder may do is left out for others | builder `runRights` |
| `c2e0452` | A refused save stays at its form | builder `saveRefused`, `savedModel` |
| `cba1989` | The menu on a phone closes when the hint about a bot is followed | chat `botHint` |
| `ccbbaa4` | The save button stays in reach beside a long error | only in a browser |
| `f9148c5` | A refusal is known by its code; a stream ends with its last event | both `refusals`, `sse` |
| `1153cee` | Saved chats and the collapsed menu work with the keyboard | builder `keyboard` |
| `d4fc792` | The menu on a phone closes with each of its links | chat `sidebarNames`, `components/settings/__tests__/SettingsSidebar` |
| `d4eafb3` | Threads are found by the day of the person | chat `ThreadsPage`, `ThreadsFilters` |
| `31b97e1` | Charts show the day that the server counted | builder `EvaluationTrendChart` |
| `2a58543` | A code block without a language keeps its lines | both `textFromOutside` |
| `9ff514b` | The controls of the threads have names and work by touch and keyboard; sizes only in a browser | chat `ThreadsTable`, `ThreadsFilters` |
| `a93eaae` | A narrow window begins with the menu closed; sizes only in a browser | builder `windowSize` |
| `09a1aff` | A stream that finds the sign-in expired leads to the sign-in page | both `expiredSignIn` |
| `d5581b6` | One workflow or knowledge base is never shown or run in place of another | builder `lateAnswers` |
| `ddffc91` | A file that was taken away is not sent | chat `components/chat/__tests__/ChatInputDeferredUpload`, builder `ExecuteModalDeferredUpload` |
| `68df7e9` | Only the work of the open position is offered | chat `positionChange` |
| `6758a3e` | A double click starts a run and does not stop it; the microphone is off on leaving | both `onePress`, `VoiceRecorder` |
| `48ea113` | A list of approvals stays on its page | chat `components/approvals/__tests__/ApprovalColumn` |
| `e73b871` | A second factor that is active already is told | both `secondFactorActive` |
| `fb818a2` | A Viewer gets no control that the server refuses, and reads the rest | builder `viewerPages` |
| `fb818a2` | A name that is taken and an impossible size are told at the form; after a refused configuration no extraction begins | builder `refusedValues` |
| `c48bbf8` | A text cannot make the page ask another server for an image | both `textFromOutside`, `pagePolicy` |
| `a24b1c2` | A step that failed is not shown as done | chat `planWaits` |
| `dfaed0a` | The upload of a knowledge base works with the keyboard and a screen reader | builder `knowledgeBaseUpload` |
| `91ae011` | The key of an MCP server is asked for again when its address changes | builder `ToolsPageAuthMethod` |
| `230e810` | Only a SuperAdmin gets the controls for SuperAdmins | builder `superAdmins` |
| `eebc9e8` | A token is renewed, and a sign-in that ends loses no text in the message box | both `expiredSignIn`, `signInAgain`; chat `refusedPlanText`; builder `plannerSignInEnds` |
| `1d809a3` | The sign-in page comes once | both `signInAgain` |
| `496f2da` | A file of a message that cannot be opened is told | chat `components/shared/__tests__/MessageAttachments`, `components/shared/__tests__/MarkdownContent` |
| `0560558` | Two-factor authentication is turned on only with the password | both `twoFactorPassword` |
| `d612106` | The reason why a tool was not run is shown in full | builder `guardedToolNotRun` |
| `acbf196` | An export that failed says why | both `MessageExport`; builder `ConversationExport` |
