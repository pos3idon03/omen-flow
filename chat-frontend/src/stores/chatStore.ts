import { create } from 'zustand';
import type { ChatMessage, Conversation, PendingRouteMatch } from '../types/chat';
import type { ApprovalDecision } from '../types/approval';
import type { Attachment, RoutingStep, DocumentProgress, SSEEvent } from '../types/execution';
import type { AgentEvaluation, TrajectoryStep } from '../types/evaluation';
import type { AgentPlan } from '../utils/runProgress';
import { uploadAttachment, matchWorkflowRoute, generateChatTitle } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { startRun, resumeRun, subscribeRunEvents, getRunStatus, type RunStatusResponse, type StartRunResponse } from '../api/runs';
import {
  createConversation as apiCreateConversation,
  listConversations as apiListConversations,
  updateConversation as apiUpdateConversation,
  deleteConversation as apiDeleteConversation,
  fetchMessages as apiFetchMessages,
  saveMessage as apiSaveMessage,
} from '../api/history';
import type { MessageRecord } from '../api/history';
import { fileToDisplayAttachment } from '../utils/attachmentDisplay';
import { buildNoMatchMessage } from '../utils/noMatchMessage';
import { clearActiveRun, forgetActiveRuns, getPersistedRuns, persistActiveRun, type PersistedRun } from './activeRun';
import {
  beginRun, conversationsOf, dropRuns, IDLE, isBusy, openQuestionIn, restoredQuestion, shownRun, stopWatching, turnHandlers,
  type Turn,
} from './runTurn';
import { sameSession } from './session';
import { isStillQueued } from '../api/waitForReviewer';
import { isRefused } from '../utils/failedRequest';
import { ANSWERED_LONG_AGO, LEFT_QUESTION } from '../utils/runQuestions';
import { whyOtherPlanStays, whyPlanStays } from '../utils/whyPlanStays';

const PENDING_ROUTE_MATCH_STORAGE_KEY = 'chat-pending-route-match';

type NavigateFn = (path: string) => void;
let _navigate: NavigateFn | null = null;

export function setChatNavigate(fn: NavigateFn): void {
  _navigate = fn;
}

export function clearChatNavigate(): void {
  _navigate = null;
}

function persistPendingRouteMatch(match: PendingRouteMatch): void {
  try {
    const { files, ...serializable } = match;
    localStorage.setItem(PENDING_ROUTE_MATCH_STORAGE_KEY, JSON.stringify(serializable));
  } catch { /* no-op */ }
}

function clearPendingRouteMatch(): void {
  try {
    localStorage.removeItem(PENDING_ROUTE_MATCH_STORAGE_KEY);
  } catch { /* no-op */ }
}

function getPersistedPendingRouteMatch(): PendingRouteMatch | null {
  try {
    const raw = localStorage.getItem(PENDING_ROUTE_MATCH_STORAGE_KEY);
    if (!raw) return null;
    const match = JSON.parse(raw);
    // An older one does not say which conversation it is of.
    return match?.conversationId ? match : null;
  } catch {
    return null;
  }
}

const ANALYZING: [string, string] = ['analyzing', 'Analyzing your request…'];
const EVALUATING: [string, string] = ['evaluating', 'Evaluating available workflows…'];
const matched = (name: string): [string, string] => ['matched', `Selected: ${name}`];

/** The steps of a search for a workflow. All but the last are done. */
function routingSteps(steps: [step: string, detail: string][], isDone: boolean): RoutingStep[] {
  return steps.map(([step, detail], i) => ({
    step, detail, stepNumber: i + 1, totalSteps: 3, status: isDone || i < steps.length - 1 ? 'completed' : 'active',
  }));
}

/** For a run whose last event is gone. */
const UNKNOWN_END: SSEEvent = {
  type: 'error',
  message: 'It is not known how this ended. The server keeps that only for an hour. It may be done, or partly done.',
};

/** Names no question, so the server refuses the answer and says which question is open. */
const NO_SUCH_QUESTION = 'not-shown';

interface ExecuteOptions {
  /** Of the workflow or agent. */
  name?: string;
  attachments?: Attachment[];
  /** They are uploaded first, when there are no attachments. */
  files?: File[];
  /** The message of the request, and the record in which it is saved. */
  messageId?: string;
  recordId?: string;
  /** Where it was sent: another conversation can be selected by now. */
  conversationId?: string;
}

export interface ChatStore {
  conversations: Conversation[];
  activeConversationId: string | null;
  mode: 'manual' | 'auto';
  positionMode: 'agents' | 'workflows' | 'free_planning';
  selectedWorkflowId: string | null;
  selectedAgentId: string | null;
  selectedLlmConfigId: string | null;
  selectedJobPositionId: string | null;
  running: boolean;
  uploading: boolean;
  streamingContent: string;
  activeNodeName: string | null;
  /** What the agent does now. None from a server that does not say it. */
  activeStatus: string | null;
  /** The agents with a plan, the one that reported last at the end. */
  activePlans: AgentPlan[];
  /** The agents that were heard of in this run. */
  activeAgents: string[];
  loadingHistory: boolean;
  /** Why the messages of a conversation could not be loaded. */
  historyErrors: Record<string, string>;
  hasMore: Record<string, boolean>;
  /** A sentence about a conversation that is not part of it, for example why an answer was refused. */
  notice: { conversationId: string; text: string; failed: boolean; planId?: string } | null;
  /** What was sent and not taken by the server: it goes back into the message box. */
  returned: { conversationId: string; text: string; attachments: Attachment[] } | null;
  /** The conversations whose run was asked to stop and has not said how it ended. */
  stopping: Set<string>;
  pendingRouteMatch: PendingRouteMatch | null;
  activeTrajectory: TrajectoryStep[];
  runStartedAt: number | null;
  evaluations: Record<string, AgentEvaluation>;
  activeRoutingSteps: RoutingStep[];
  /** The files that are being read now. */
  activeDocumentProgress: DocumentProgress[] | null;
  expectedDuration: number | null;
  completionData: { actualDuration: number; stepsCount: number; expectedDuration: number | null } | null;
  runningConversationIds: Set<string>;
  runningConversationId: string | null;

  hydrate: () => Promise<void>;
  /** With an agent, it is of that agent whatever is selected, and fails when the server does not make it. */
  createConversation: (agentId?: string) => Promise<string>;
  switchConversation: (id: string) => Promise<void>;
  deleteConversation: (id: string) => Promise<void>;
  loadMoreMessages: () => Promise<void>;
  /** Loads the messages of the conversation on the screen again, after that has failed. */
  reloadHistory: () => Promise<void>;
  setMode: (mode: 'manual' | 'auto') => void;
  setPositionMode: (mode: 'agents' | 'workflows' | 'free_planning') => void;
  setSelectedWorkflowId: (id: string | null) => void;
  setSelectedAgentId: (id: string | null) => void;
  setSelectedLlmConfigId: (id: string | null) => void;
  setSelectedJobPositionId: (id: string | null) => void;
  sendMessage: (
    text: string,
    files?: File[],
    options?: {
      documentContext?: string;
      preUploadedAttachments?: Attachment[];
      /** Begins a new thread with this agent, whatever is open or selected. Fails when there is no thread. */
      newThreadAgentId?: string;
    },
  ) => Promise<void>;
  confirmWorkflow: () => Promise<void>;
  rejectWorkflow: (reason: string) => void;
  submitRoutingClarification: (clarificationText: string) => Promise<void>;
  selectAlternative: (workflowId: string) => Promise<void>;
  cancelRouteMatch: () => void;
  startFreshChat: () => void;
  resetChat: () => void;
  clearAll: () => void;
  _executeWorkflow: (workflowId: string, message: string, options?: ExecuteOptions) => Promise<void>;
  _executeAgent: (agentId: string, message: string, options?: ExecuteOptions) => Promise<void>;
  /** Answers the open question with a text. */
  resumeInterrupt: (input: string, attachments?: Attachment[]) => Promise<void>;
  /** Answers the open question with a button. */
  decideInterrupt: (decision: ApprovalDecision, feedback?: string) => Promise<void>;
  /** Gets an action whose arguments are not here, for example after a reload. Decides nothing. */
  reloadInterrupt: () => Promise<void>;
  takeReturned: () => void;
  /** Goes on without the answer of a reviewer. The question stays open for them. */
  leaveInterrupt: () => void;
  /** Shows what comes after an answer on the approvals page. Returns the conversation, or null when it is not here. */
  subscribeToApprovalRun: (runId: string, threadId: string, workflowId: string) => string | null;
  /** Stops the run of the conversation on the screen, or the question that it waits with. */
  stopExecution: () => Promise<void>;
  getActiveConversation: () => Conversation | undefined;
  getActiveMessages: () => ChatMessage[];
  getRunningConversations: () => Conversation[];
}

/** No conversation is on the screen. */
const NO_CONVERSATION = {
  ...IDLE,
  activeConversationId: null,
  expectedDuration: null,
  completionData: null,
  notice: null,
  pendingRouteMatch: null,
} satisfies Partial<ChatStore>;

/** The data of a page that has loaded nothing. Sign-out goes back to it. */
const initialState = () => ({
  ...NO_CONVERSATION,
  conversations: [],
  mode: 'manual',
  positionMode: 'workflows',
  selectedWorkflowId: null,
  selectedAgentId: null,
  selectedLlmConfigId: null,
  selectedJobPositionId: null,
  uploading: false,
  loadingHistory: false,
  historyErrors: {},
  hasMore: {},
  returned: null,
  stopping: new Set<string>(),
  evaluations: {},
  runningConversationIds: new Set<string>(),
}) satisfies Partial<ChatStore>;

export function toMessages(records: MessageRecord[]): ChatMessage[] {
  const msgs: ChatMessage[] = [];
  for (const r of records) {
    // The server did not take it, and it went back into the message box.
    if (r.message_type === 'withdrawn') continue;
    const metadata = r.metadata as Record<string, unknown> | null | undefined;
    const queryAttachments = metadata?.query_attachments as Attachment[] | undefined;
    msgs.push({
      id: `${r.id}-q`,
      role: 'user',
      content: r.query,
      attachments: Array.isArray(queryAttachments) ? queryAttachments : undefined,
      timestamp: r.created_at,
    });
    if (r.message_type === 'pending') {
      continue;
    }
    const isClarifier = r.message_type === 'clarifier';
    const isSystemReply = ['error', 'terminated', 'dismissed'].includes(r.message_type);
    const responseAttachments = metadata?.response_attachments as Attachment[] | undefined;
    msgs.push({
      id: `${r.id}-r`,
      role: isClarifier ? 'interrupt' : isSystemReply ? 'system' : 'assistant',
      content: r.response,
      timestamp: r.created_at,
      workflowName: r.workflow_name ?? undefined,
      runSummary: typeof metadata?.run_summary === 'string' ? metadata.run_summary : undefined,
      attachments: Array.isArray(responseAttachments) && responseAttachments.length > 0
        ? responseAttachments : undefined,
      ...(isClarifier ? { ...restoredQuestion(r.response, metadata ?? {}), recordId: r.id } : {}),
    });
  }
  return msgs;
}

/** The plan of a conversation. Each message that came after it names it. */
function planIdOf(records: MessageRecord[]): string | undefined {
  const ids = records.map((r) => r.metadata?.plan_id).filter((id) => typeof id === 'string');
  return ids[ids.length - 1] as string | undefined;
}

function navigateToConversation(conversationId: string | null): void {
  if (!_navigate) return;
  _navigate(conversationId ? `/threads/${conversationId}` : '/threads');
}

function asError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err));
}

export const useChatStore = create<ChatStore>((set, get) => {
  const { find, patch, add, save, close, leave, watch, stop, sendStop, forgetStop } = conversationsOf(get, set);

  /** Names a new conversation after its first message. */
  const nameConversation = (convId: string, message: string, workflowId: string | undefined, fallback: string) => {
    const rename = (title: string) => {
      if (find(convId)?.title !== 'New Chat') return;
      patch(convId, () => ({ title }));
      apiUpdateConversation(convId, { title }).catch(() => {});
    };
    if (find(convId)?.title !== 'New Chat') return;
    generateChatTitle(message, find(convId)?.jobPositionId ?? get().selectedJobPositionId ?? undefined, workflowId)
      .then(rename)
      .catch(() => rename(fallback));
  };

  const loadExpectedDuration = (convId: string, workflowId: string) => {
    fetchWorkflowAvgDuration(workflowId).then((result) => {
      if (result.avg_duration_ms && get().runningConversationId === convId) set({ expectedDuration: result.avg_duration_ms * 1.15 });
    }).catch(() => {});
  };

  /** Uploads the files of a new request, and saves it so that it is there after a reload. */
  const prepare = async (
    turn: Turn, files: File[] | undefined, isWanted: () => boolean,
  ) => {
    if (!turn.attachments?.length && files?.length) {
      set({ uploading: true });
      try {
        const uploaded = await Promise.all(files.map((f) => uploadAttachment(f)));
        turn.attachments = uploaded.map((r) => r.attachment);
      } finally {
        set({ uploading: false });
      }
      if (!isWanted()) return;
    }
    const { attachments, messageId, convId } = turn;
    if (messageId && attachments?.length) {
      patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === messageId ? { ...m, attachments } : m)) }));
    }
    if (!turn.recordId) await save(turn, { response: '', message_type: 'pending' });
  };

  /** Shows a run that the server has taken. */
  const follow = (turn: Turn, run: StartRunResponse, handlers: ReturnType<typeof turnHandlers>) => {
    const { convId } = turn;
    turn.runId = run.run_id;
    patch(convId, () => ({ threadId: run.thread_id, activeRunId: run.run_id }));
    persistActiveRun({
      conversationId: convId,
      runId: run.run_id,
      startedAt: turn.startedAt,
      workflowId: turn.workflowId,
      message: turn.query,
      messageRecordId: turn.recordId,
      attachments: turn.attachments,
    });
    apiUpdateConversation(convId, { thread_id: run.thread_id })?.catch(() => {});
    void sendStop(convId);
    turn.stream = subscribeRunEvents(run.run_id, handlers.onEvent, handlers.onError, handlers.onDone);
  };

  /** The request is over before a run has begun. */
  const endRun = (convId: string, keepSteps = false) => {
    const { activeRoutingSteps, runningConversationId, runningConversationIds } = get();
    const ids = new Set(runningConversationIds);
    ids.delete(convId);
    forgetStop(convId);
    if (runningConversationId === convId) set(keepSteps ? { ...IDLE, activeRoutingSteps } : IDLE);
    set({ runningConversationIds: ids });
  };

  interface Answer {
    text: string;
    /** Set for a button. */
    decision?: ApprovalDecision;
    feedback?: string;
    attachments?: Attachment[];
    /** Only asks which question is open. */
    asksOnly?: boolean;
  }

  /** Sends an answer to the question that is on the screen, to whoever asked it. */
  const answer = async ({ text, decision, feedback, attachments, asksOnly = false }: Answer) => {
    const conv = get().getActiveConversation();
    const question = conv && openQuestionIn(conv.messages);
    if (!question || get().runningConversationIds.has(conv.id)) return;

    const { id: convId, threadId } = conv;
    const agentId = question.askedBy?.agentId ?? (conv.conversationType === 'agent' ? conv.agentId : undefined);
    const workflowId = agentId
      ? undefined
      : question.askedBy?.workflowId || conv.workflowId;
    if (!threadId || (!agentId && !workflowId)) {
      const reason = 'This question cannot be answered: it is not known any more who asked it.';
      close(convId, question, reason);
      set({
        notice: { conversationId: convId, text: `${reason} You can send your text as a new request.`, failed: true },
        ...(decision ? {} : { returned: { conversationId: convId, text, attachments: attachments ?? [] } }),
      });
      return;
    }

    const turn: Turn = {
      convId,
      query: asksOnly ? undefined : text,
      attachments,
      agentId,
      workflowId,
      isSent: true,
      answers: {
        question,
        messageId: asksOnly ? undefined : add(convId, 'user', text, { attachments }).id,
        typed: decision ? undefined : text,
      },
    };
    forgetStop(convId);
    const interruptId = asksOnly ? NO_SUCH_QUESTION : question.question?.id;
    beginRun(get, set, convId);
    const handlers = turnHandlers(get, set, turn);
    const { onEvent, onError, onDone, isWanted } = handlers;

    if (agentId) {
      turn.stream = decision
        ? resumeAgentChat(agentId, threadId, decision, feedback, onEvent, onError, onDone, interruptId)
        : streamAgentChat(agentId, text, onEvent, onError, onDone, threadId, attachments, interruptId);
      return;
    }
    try {
      const run = await resumeRun(workflowId!, threadId, text, attachments, interruptId);
      if (!isWanted()) return;
      turn.answers!.queued = true;
      await save(turn, { response: '', message_type: 'pending' });
      if (isWanted()) follow(turn, run, handlers);
    } catch (err) {
      onError(asError(err));
    }
  };

  /** The turn of a run that was at work before a reload. */
  const turnBefore = (run: PersistedRun): Turn => ({
    convId: run.conversationId,
    runId: run.runId,
    recordId: run.messageRecordId,
    query: run.message
      ?? [...(find(run.conversationId)?.messages ?? [])].reverse().find((m) => m.role === 'user')?.content,
    attachments: run.attachments,
    workflowId: run.workflowId,
    startedAt: run.startedAt,
  });

  /** Gets the latest messages of a conversation that has none here. What was added meanwhile stays. */
  const loadHistory = async (convId: string) => {
    const hasFailed = convId in get().historyErrors;
    if (!hasFailed && find(convId)?.messages.length !== 0) return;
    const isMine = sameSession();
    const { [convId]: _error, ...historyErrors } = get().historyErrors;
    set({ loadingHistory: true, historyErrors });
    try {
      const result = await apiFetchMessages(convId, 5, 0);
      if (!isMine()) return;
      const loaded = toMessages(result.messages);
      // What came after the failure has an id of its own here, and may be saved by now.
      const isLoaded = (m: ChatMessage) =>
        loaded.some((known) => known.id === m.id || (hasFailed && known.role === m.role && known.content === m.content));
      patch(convId, (c) => ({
        messages: [...loaded, ...c.messages.filter((m) => !isLoaded(m))],
        planId: c.planId ?? planIdOf(result.messages),
      }));
      set({ hasMore: { ...get().hasMore, [convId]: result.has_more } });
    } catch (err) {
      if (isMine()) set({ historyErrors: { ...get().historyErrors, [convId]: asError(err).message } });
    }
    if (isMine()) set({ loadingHistory: false });
  };

  /** Shows a run again that was at work before a reload, or what came of it. */
  const pickUp = async (run: PersistedRun) => {
    const { conversationId: convId, runId } = run;
    const isMine = sameSession();
    /** Another page can have picked it up or shown its end in the meantime, or the person has signed out. */
    const isTaken = () => !isMine() || isBusy(convId) || !getPersistedRuns().some((r) => r.runId === runId);
    if (isTaken()) return;
    let status: RunStatusResponse;
    try {
      status = await getRunStatus(runId);
    } catch (err) {
      // Without an answer nothing is known, and it is asked for again later.
      if (!isMine() || !isRefused(err)) return;
      status = { run_id: runId, status: 'refused', last_event: { type: 'error', message: (err as Error).message } };
    }
    if (isTaken()) return;

    const isAtWork = ['running', 'queued'].includes(status.status) || (status.status === 'pending' && isStillQueued(run.startedAt));
    if (isAtWork) {
      // Whoever has opened another conversation stays there.
      if (get().activeConversationId) await loadHistory(convId);
      else await get().switchConversation(convId);
      if (isTaken()) return;
      const turn = turnBefore(run);
      beginRun(get, set, convId, run.startedAt);
      patch(convId, () => ({ activeRunId: runId }));
      if (run.workflowId) loadExpectedDuration(convId, run.workflowId);
      const { onEvent, onError, onDone } = turnHandlers(get, set, turn);
      // From its first event on, so that the steps, the plan and the count of tools are whole again.
      turn.stream = subscribeRunEvents(runId, onEvent, onError, onDone);
      return;
    }

    if (run.messageRecordId) {
      // It ended while nobody looked. The history is loaded later, so it only has to be in there.
      const loaded = (find(convId)?.messages.length ?? 0) > 0;
      const turn = turnBefore(run);
      turnHandlers(get, set, turn).onEvent((status.last_event as unknown as SSEEvent | undefined) ?? UNKNOWN_END);
      if (!loaded) {
        stopWatching(convId);
        patch(convId, () => ({ messages: [] }));
      }
      await turn.saving;
    }
    if (isMine()) clearActiveRun(runId);
  };

  /** Steps of the search for a workflow. They are shown only with the run of this conversation. */
  const showRouting = (convId: string, steps: [step: string, detail: string][], isDone = false) => {
    if (get().runningConversationId !== convId) return;
    set({ activeRoutingSteps: routingSteps(steps, isDone) });
  };

  const dropProposal = () => {
    set({ pendingRouteMatch: null });
    clearPendingRouteMatch();
  };

  /** Runs the request of the proposal with this workflow, in its own conversation. */
  const runProposal = (workflowId: string, name?: string) => {
    const pending = get().pendingRouteMatch;
    if (!pending) return;
    const { conversationId, userMessage, attachments, files, userMessageId, messageRecordId } = pending;
    dropProposal();
    void get()._executeWorkflow(workflowId, userMessage, {
      name, attachments, files, messageId: userMessageId, recordId: messageRecordId, conversationId,
    });
  };

  /** What was said before in a conversation, for the search for a workflow. */
  const historyOf = (messages: ChatMessage[]) => {
    const said = messages.filter((m) => m.role === 'user' || m.role === 'assistant').map(({ role, content }) => ({ role, content }));
    return said.length > 0 ? said : undefined;
  };

  return {
  ...initialState(),

  hydrate: async () => {
    const isMine = sameSession();
    try {
      const convs = await apiListConversations();
      if (!isMine()) return;
      const existing = get().conversations;
      const existingById = new Map(existing.map((c) => [c.id, c]));
      const conversations: Conversation[] = convs.map((c) => {
        const prev = existingById.get(c.id);
        return {
          ...prev,
          id: c.id,
          title: c.title,
          mode: c.mode as 'manual' | 'auto',
          workflowId: c.workflow_id ?? undefined,
          threadId: (prev?.threadId ?? c.thread_id) || undefined,
          messages: prev?.messages ?? [],
          createdAt: c.created_at,
          jobPositionId: c.job_position_id ?? undefined,
          agentId: c.agent_id ?? undefined,
          conversationType: (c.conversation_type as 'workflow' | 'agent' | 'free_planning') ?? undefined,
        };
      });
      const apiIds = new Set(convs.map((c) => c.id));
      for (const prev of existing) {
        if (!apiIds.has(prev.id)) conversations.unshift(prev);
      }
      set({ conversations });
    } catch {
      return; // backend unavailable: start with what is here
    }

    // The one on the page still has its files.
    const proposal = get().pendingRouteMatch ? null : getPersistedPendingRouteMatch();
    if (proposal) {
      set({
        pendingRouteMatch: proposal,
        ...(get().running ? {} : {
          activeRoutingSteps: proposal.matchedWorkflow
            ? routingSteps([ANALYZING, EVALUATING, matched(proposal.matchedWorkflow.name)], true)
            : [],
        }),
      });
    }

    // The latest one first: it is shown, when nothing else is.
    for (const run of getPersistedRuns().reverse()) await pickUp(run);
  },

  createConversation: async (agentId) => {
    const { activeConversationId } = get();
    const { mode, selectedWorkflowId, selectedJobPositionId, positionMode, selectedAgentId } = agentId
      ? { mode: 'manual' as const, selectedWorkflowId: null, selectedJobPositionId: null, positionMode: 'agents', selectedAgentId: agentId }
      : get();
    const page = _navigate;
    const isMine = sameSession();
    /** Opens it, unless the person has opened another one in the meantime. */
    const open = (local: Conversation) => {
      if (!isMine()) return local.id;
      // Behind a new thread with an agent, an older run can be picked up: only who has left the page stays there.
      const stays = agentId ? _navigate !== page : get().activeConversationId !== activeConversationId;
      set({
        conversations: [local, ...get().conversations],
        // It is new, so there is nothing to load.
        hasMore: { ...get().hasMore, [local.id]: false },
        ...(stays ? {} : { activeConversationId: local.id }),
      });
      if (!stays) navigateToConversation(local.id);
      return local.id;
    };
    const convType = positionMode === 'agents' ? 'agent'
      : positionMode === 'free_planning' ? 'free_planning'
      : 'workflow';
    try {
      const conv = await apiCreateConversation({
        title: 'New Chat',
        mode,
        workflow_id: selectedWorkflowId ?? undefined,
        job_position_id: selectedJobPositionId ?? undefined,
        conversation_type: convType as 'workflow' | 'agent' | 'free_planning',
        agent_id: selectedAgentId ?? undefined,
      });
      return open({
        id: conv.id,
        title: conv.title,
        mode: conv.mode as 'manual' | 'auto',
        workflowId: conv.workflow_id ?? undefined,
        threadId: conv.thread_id ?? undefined,
        messages: [],
        createdAt: conv.created_at,
        jobPositionId: conv.job_position_id ?? undefined,
        agentId: conv.agent_id ?? undefined,
        conversationType: (conv.conversation_type as 'workflow' | 'agent' | 'free_planning') ?? undefined,
      });
    } catch (err) {
      if (agentId) throw err;
      return open({
        id: `local-${Date.now()}`,
        title: 'New Chat',
        mode,
        workflowId: selectedWorkflowId ?? undefined,
        messages: [],
        createdAt: new Date().toISOString(),
        jobPositionId: selectedJobPositionId ?? undefined,
        agentId: selectedAgentId ?? undefined,
        conversationType: convType as 'workflow' | 'agent' | 'free_planning',
      });
    }
  },

  switchConversation: async (id) => {
    const runsHere = get().runningConversationIds.has(id) && get().runningConversationId !== id;
    set({
      activeConversationId: id,
      streamingContent: '',
      // One run is shown at a time: from now on this one.
      ...(runsHere ? shownRun(id) : {}),
    });
    await loadHistory(id);
    const question = openQuestionIn(find(id)?.messages ?? [])?.question;
    if (question?.forReviewer && question.runId) watch(id, question.runId);
  },

  deleteConversation: async (id) => {
    // The server first: a failure leaves the conversation, its run and its place on the screen as they were.
    try {
      await apiDeleteConversation(id);
    } catch (err) {
      // A conversation the server no longer knows is gone, which is what was asked for.
      if ((err as { status?: number } | null)?.status !== 404) throw err;
    }
    dropRuns(id);
    forgetActiveRuns(id);
    endRun(id);
    if (get().pendingRouteMatch?.conversationId === id) dropProposal();
    const wasActive = get().activeConversationId === id;
    const conversations = get().conversations.filter((c) => c.id !== id);
    const activeId = wasActive ? null : get().activeConversationId;
    set({ conversations, activeConversationId: activeId });
    if (wasActive) {
      navigateToConversation(null);
    }
  },

  loadMoreMessages: async () => {
    const convId = get().activeConversationId;
    if (!convId || get().loadingHistory) return;

    const conv = get().conversations.find((c) => c.id === convId);
    if (!conv) return;

    const currentPairCount = Math.floor(conv.messages.length / 2);
    if (!get().hasMore[convId]) return;

    set({ loadingHistory: true });
    try {
      const result = await apiFetchMessages(convId, 5, currentPairCount);
      const older = toMessages(result.messages);
      const conversations = get().conversations.map((c) =>
        c.id === convId
          ? { ...c, messages: [...older.filter((m) => !c.messages.some((known) => known.id === m.id)), ...c.messages] }
          : c,
      );
      set({
        conversations,
        hasMore: { ...get().hasMore, [convId]: result.has_more },
        loadingHistory: false,
      });
    } catch {
      set({ loadingHistory: false });
    }
  },

  reloadHistory: async () => {
    const { activeConversationId } = get();
    if (activeConversationId) await get().switchConversation(activeConversationId);
  },

  setMode: (mode) => set({ mode, ...(mode === 'auto' ? { selectedLlmConfigId: null } : {}) }),
  setPositionMode: (mode) => set({ positionMode: mode, selectedWorkflowId: null, selectedAgentId: null }),
  setSelectedWorkflowId: (id) => set({ selectedWorkflowId: id }),
  setSelectedAgentId: (id) => set({ selectedAgentId: id }),
  setSelectedLlmConfigId: (id) => set({ selectedLlmConfigId: id }),
  setSelectedJobPositionId: (id) => {
    if (id === get().selectedJobPositionId) return;
    set({ selectedJobPositionId: id, selectedWorkflowId: null, selectedAgentId: null });
  },

  getActiveConversation: () => {
    const { conversations, activeConversationId } = get();
    return conversations.find((c) => c.id === activeConversationId);
  },

  getActiveMessages: () => {
    return get().getActiveConversation()?.messages ?? [];
  },

  getRunningConversations: () => {
    const { conversations, runningConversationIds } = get();
    return conversations.filter((c) => runningConversationIds.has(c.id));
  },

  sendMessage: async (text, files, options) => {
    const newThreadAgentId = options?.newThreadAgentId;
    const question = !newThreadAgentId && openQuestionIn(get().getActiveMessages());
    if (question) return get().resumeInterrupt(text, options?.preUploadedAttachments);

    const state = get();
    const { mode, selectedLlmConfigId } = state;
    const isMine = sameSession();
    const convId = (newThreadAgentId ? null : state.activeConversationId) ?? await get().createConversation(newThreadAgentId);
    /** Not after the person has signed out or deleted the conversation. */
    const isHere = () => isMine() && !!find(convId);
    if (!isHere()) return;

    const existingConv = get().conversations.find((c) => c.id === convId);
    // A thread with an agent stays with it, also when it is new or its only message went back into the box.
    const isFollowUp = existingConv && (existingConv.messages.length > 0 || existingConv.conversationType === 'agent');

    const selectedWorkflowId = isFollowUp
      ? existingConv.workflowId ?? state.selectedWorkflowId
      : state.selectedWorkflowId;
    const selectedJobPositionId = isFollowUp
      ? existingConv.jobPositionId ?? state.selectedJobPositionId
      : state.selectedJobPositionId;
    const selectedAgentId = isFollowUp
      ? existingConv.agentId ?? state.selectedAgentId
      : state.selectedAgentId;
    const positionMode = isFollowUp
      ? (existingConv.conversationType === 'agent' ? 'agents'
        : existingConv.conversationType === 'free_planning' ? 'free_planning'
        : state.positionMode)
      : state.positionMode;

    const preUploaded = options?.preUploadedAttachments;
    const inputFiles = files ?? [];
    const documentContext = options?.documentContext?.trim();

    const displayContent = [text.trim(), documentContext].filter(Boolean).join('\n\n');
    const displayAttachments = preUploaded && preUploaded.length > 0
      ? preUploaded
      : inputFiles.length > 0
        ? inputFiles.map(fileToDisplayAttachment)
        : undefined;

    const userMsg = add(convId, 'user', displayContent, { attachments: displayAttachments });

    {
      const currentConv = get().conversations.find((c) => c.id === convId);
      if (currentConv && currentConv.messages.length <= 1) {
        apiUpdateConversation(convId, { initial_query: text.trim().slice(0, 500) }).catch(() => {});
      }
    }

    let messageRecordId: string | undefined;
    try {
      const record = await apiSaveMessage(convId, {
        query: displayContent || text.trim(),
        response: '',
        message_type: 'pending',
        metadata: { query_attachments: [], plan_id: existingConv?.planId },
      });
      messageRecordId = record.id;
    } catch { /* non-blocking */ }
    if (!isHere()) return;

    forgetStop(convId);
    beginRun(get, set, convId);

    const request = displayContent || text.trim();
    const planOfIt = () => ({ plan_id: find(convId)?.planId });
    /** Answers the request itself: no run comes of it. */
    const reply = (role: 'system' | 'assistant', content: string, type: 'error' | 'no_match') => {
      add(convId, role, content);
      endRun(convId);
      const turn: Turn = { convId, query: request, recordId: messageRecordId, attachments: preUploaded };
      void save(turn, { response: content, message_type: type, metadata: planOfIt() });
    };
    /** The message goes back into the box, with the reason. */
    const giveBack = (reason: string, planId: string) => {
      patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== userMsg.id) }));
      if (messageRecordId) {
        const turn: Turn = { convId, recordId: messageRecordId, attachments: preUploaded };
        void save(turn, { message_type: 'withdrawn', metadata: planOfIt() });
      }
      endRun(convId);
      set({
        returned: { conversationId: convId, text: request, attachments: preUploaded ?? [] },
        notice: { conversationId: convId, text: reason, failed: true, planId },
      });
    };
    const topic = text.trim() || documentContext || 'Chat';
    const uploads = !preUploaded && inputFiles.length > 0 ? inputFiles : undefined;
    const sent: ExecuteOptions = {
      attachments: preUploaded, files: uploads, messageId: userMsg.id, recordId: messageRecordId, conversationId: convId,
    };
    nameConversation(convId, topic, selectedWorkflowId ?? undefined, topic.slice(0, 40));

    if ((selectedJobPositionId && positionMode === 'agents' && selectedAgentId) ||
        (isFollowUp && selectedAgentId && existingConv.conversationType === 'agent')) {
      return get()._executeAgent(selectedAgentId, request, sent);
    }

    if (selectedJobPositionId && positionMode === 'free_planning') {
      try {
        const { getJobPosition } = await import('../api/jobPositions');
        const pos = await getJobPosition(selectedJobPositionId);
        if (!isHere()) return;
        const agentIds = pos.agents.map((a) => a.id);
        if (agentIds.length === 0) {
          reply('system', 'No agents are allocated to this job position. Please allocate agents in the workflow builder first.', 'error');
          return;
        }

        const { useDeepAgentStore } = await import('./deepAgentStore');
        const plans = useDeepAgentStore.getState();
        const known = find(convId)?.planId;
        const other = plans.conversationId;
        const otherReason = other && other !== known && whyOtherPlanStays(plans);
        if (otherReason) {
          giveBack(`${otherReason} This was not sent.`, other);
          return;
        }
        // The plan on the screen can be of another conversation.
        if (known && known !== plans.conversationId) await plans.loadConversation(known);
        else if (!known) plans.clear();
        if (!isHere()) return;
        const reason = known && whyPlanStays(useDeepAgentStore.getState());
        if (reason) {
          giveBack(`${reason} This was not sent.`, known);
          return;
        }
        // The box uploads its files first; others still have to be uploaded here.
        const attachments = preUploaded
          ?? (uploads && (await Promise.all(uploads.map((f) => uploadAttachment(f)))).map((r) => r.attachment));
        if (!isHere()) return;
        const planId = await plans.sendMessage(request, { agentIds, origin: 'free_planning', attachments });
        if (!isHere()) return;
        endRun(convId);
        if (!planId) throw new Error(useDeepAgentStore.getState().error ?? 'The plan could not be started');
        patch(convId, () => ({ planId }));
        const turn: Turn = { convId, query: request, recordId: messageRecordId, attachments };
        void save(turn, { metadata: planOfIt() });
        if (get().activeConversationId === convId) _navigate?.(`/deep-agent/${planId}`);
      } catch (err) {
        if (isHere()) reply('system', `Free planning failed: ${err instanceof Error ? err.message : 'Unknown error'}`, 'error');
      }
      return;
    }

    const execute = (workflowId: string, name?: string) =>
      get()._executeWorkflow(workflowId, request, { ...sent, name });

    if (selectedWorkflowId && (selectedJobPositionId || isFollowUp)) return execute(selectedWorkflowId);

    if (mode === 'auto') {
      showRouting(convId, [ANALYZING, EVALUATING]);
      try {
        const matchResult = await matchWorkflowRoute(
          request,
          selectedLlmConfigId ?? undefined,
          {
            documentContext,
            conversationHistory: historyOf((find(convId)?.messages ?? []).filter((m) => m.id !== userMsg.id)),
            jobPositionId: selectedJobPositionId ?? undefined,
          },
        );
        if (!isHere()) return;

        if (!matchResult.matched_workflow) {
          reply('assistant', buildNoMatchMessage(matchResult.available_workflows ?? []), 'no_match');
          return;
        }

        showRouting(convId, [ANALYZING, EVALUATING, matched(matchResult.matched_workflow.name)], true);

        if (selectedJobPositionId) {
          return execute(matchResult.matched_workflow.id, matchResult.matched_workflow.name);
        }
        const routeMatch: PendingRouteMatch = {
          conversationId: convId,
          userMessage: request,
          documentContext,
          files: uploads,
          attachments: preUploaded,
          matchedWorkflow: matchResult.matched_workflow,
          alternatives: matchResult.alternatives,
          rejected: false,
          userMessageId: userMsg.id,
          messageRecordId,
        };
        endRun(convId, true);
        set({ pendingRouteMatch: routeMatch });
        persistPendingRouteMatch(routeMatch);
      } catch (err) {
        if (isHere()) reply('system', `Routing failed: ${err instanceof Error ? err.message : 'Unknown error'}`, 'error');
      }
      return;
    }

    if (!selectedWorkflowId) {
      reply('system', 'Please select a workflow first.', 'error');
      return;
    }

    return execute(selectedWorkflowId);
  },

  confirmWorkflow: async () => {
    const workflow = get().pendingRouteMatch?.matchedWorkflow;
    if (workflow) runProposal(workflow.id, workflow.name);
  },

  rejectWorkflow: (reason) => {
    const pending = get().pendingRouteMatch;
    if (!pending) return;
    const updated = { ...pending, rejected: true, rejectionReason: reason };
    set({ pendingRouteMatch: updated });
    persistPendingRouteMatch(updated);
  },

  submitRoutingClarification: async (clarificationText) => {
    const pending = get().pendingRouteMatch;
    const trimmed = clarificationText.trim();
    if (!pending?.matchedWorkflow || !trimmed) return;

    const convId = pending.conversationId;
    /** Not after it was dismissed, or replaced by a newer one. */
    const isPending = () => get().pendingRouteMatch === pending;
    beginRun(get, set, convId);
    try {
      const matchResult = await matchWorkflowRoute(
        pending.userMessage,
        get().selectedLlmConfigId ?? undefined,
        {
          documentContext: pending.documentContext,
          attachmentSummaries: pending.documentContext,
          routingContext: {
            prior_suggested_workflow_id: pending.matchedWorkflow.id,
            prior_suggested_workflow_name: pending.matchedWorkflow.name,
            clarification_notes: trimmed,
          },
          conversationHistory: historyOf(find(convId)?.messages ?? []),
        },
      );
      if (isPending()) {
        const reRouted: PendingRouteMatch = {
          ...pending,
          matchedWorkflow: matchResult.matched_workflow,
          alternatives: matchResult.alternatives,
          rejected: false,
          rejectionReason: undefined,
        };
        set({ pendingRouteMatch: reRouted });
        persistPendingRouteMatch(reRouted);
      }
    } catch (err) {
      if (isPending()) add(convId, 'system', `Clarification routing failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
    }
    // A run that began there in the meantime goes on.
    if (!isBusy(convId)) endRun(convId);
  },

  selectAlternative: async (workflowId) =>
    runProposal(workflowId, get().pendingRouteMatch?.alternatives.find((a) => a.id === workflowId)?.name),

  cancelRouteMatch: () => {
    const pending = get().pendingRouteMatch;
    if (!pending) return;
    const { conversationId, userMessage, messageRecordId, attachments, matchedWorkflow } = pending;
    const response = matchedWorkflow
      ? `Suggested workflow "${matchedWorkflow.name}" was dismissed.`
      : 'No existing Workflow meets your request.';
    const turn: Turn = { convId: conversationId, query: userMessage, recordId: messageRecordId, attachments };
    void save(turn, { response, message_type: 'dismissed' });
    dropProposal();
  },

  startFreshChat: () => {
    set(NO_CONVERSATION);
    clearPendingRouteMatch();
  },

  resetChat: () => {
    get().startFreshChat();
    navigateToConversation(null);
  },

  clearAll: () => {
    dropRuns();
    forgetActiveRuns();
    set(initialState());
    clearPendingRouteMatch();
  },

  _executeWorkflow: async (workflowId, message, { files, conversationId, ...request } = {}) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { ...request, convId, query: message, workflowId };
    nameConversation(convId, message, workflowId, request.name || message.slice(0, 40));
    beginRun(get, set, convId);
    loadExpectedDuration(convId, workflowId);
    const handlers = turnHandlers(get, set, turn);
    try {
      await prepare(turn, files, handlers.isWanted);
      if (!handlers.isWanted()) return;
      turn.isSent = true;
      const run = await startRun(workflowId, message, threadId, turn.attachments);
      if (handlers.isWanted()) follow(turn, run, handlers);
    } catch (err) {
      handlers.onError(asError(err));
    }
  },

  _executeAgent: async (agentId, message, { files, conversationId, ...request } = {}) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { ...request, convId, query: message, agentId };
    nameConversation(convId, message, undefined, request.name || message.slice(0, 40));
    beginRun(get, set, convId);
    const { onEvent, onError, onDone, isWanted } = turnHandlers(get, set, turn);
    try {
      await prepare(turn, files, isWanted);
      if (!isWanted()) return;
      turn.isSent = true;
      turn.stream = streamAgentChat(agentId, message, onEvent, onError, onDone, threadId, turn.attachments);
    } catch (err) {
      onError(asError(err));
    }
  },

  resumeInterrupt: (input, attachments) => answer({ text: input, attachments }),

  /** The server reads the comment of a rejection after the colon. */
  decideInterrupt: (decision, comment) => {
    const feedback = decision === 'rejected' ? comment : undefined;
    return answer({ text: feedback ? `${decision}: ${feedback}` : decision, decision, feedback });
  },

  // A no, so that nothing could run even if it counted.
  reloadInterrupt: () => answer({ text: 'no', decision: 'rejected', asksOnly: true }),

  takeReturned: () => set({ returned: null }),

  leaveInterrupt: () => {
    const { activeConversationId } = get();
    if (!activeConversationId) return;
    forgetStop(activeConversationId);
    const isExpired = openQuestionIn(get().getActiveMessages())?.question?.state === 'expired';
    leave(activeConversationId, isExpired ? ANSWERED_LONG_AGO : LEFT_QUESTION);
  },

  subscribeToApprovalRun: (runId, threadId, workflowId) => {
    const convId = get().conversations.find((c) => c.threadId === threadId)?.id;
    if (!convId) return null;
    void get().switchConversation(convId).then(() => {
      if (find(convId)) watch(convId, runId, { query: '(approval resolved)', workflowId });
    });
    return convId;
  },

  stopExecution: async () => {
    const { activeConversationId } = get();
    if (activeConversationId) await stop(activeConversationId);
  },
  };
});
