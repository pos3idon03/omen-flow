import { create } from 'zustand';
import type { ChatMessage, Conversation, PendingRouteMatch } from '../types/chat';
import type { ApprovalDecision } from '../types/approval';
import type { Attachment, RoutingStep, DocumentProgress, SSEEvent } from '../types/execution';
import type { AgentEvaluation, TrajectoryStep } from '../types/evaluation';
import { uploadAttachment, matchWorkflowRoute, generateChatTitle } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { startRun, resumeRun, subscribeRunEvents, getRunStatus, type StartRunResponse } from '../api/runs';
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
import { clearActiveRun, getPersistedActiveRun, persistActiveRun, type PersistedRun } from './activeRun';
import {
  beginRun, conversationsOf, generateMsgId, IDLE, openQuestionIn, restoredQuestion, stopWatching, turnHandlers, type Turn,
} from './runTurn';
import { LEFT_QUESTION } from '../utils/runQuestions';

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
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

/** Names no question, so the server refuses the answer and says which question is open. */
const NO_SUCH_QUESTION = 'not-shown';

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
  activeThinking: string[];
  activeToolCalls: string[];
  controller: AbortController | null;
  loadingHistory: boolean;
  hasMore: Record<string, boolean>;
  /** A sentence about a conversation that is not part of it, for example why an answer was refused. */
  notice: { conversationId: string; text: string; failed: boolean } | null;
  /** What was sent and not taken by the server: it goes back into the message box. */
  returned: { conversationId: string; text: string; attachments: Attachment[] } | null;
  /** The conversations whose run was asked to stop and has not said how it ended. */
  stopping: Set<string>;
  pendingRouteMatch: PendingRouteMatch | null;
  activeTrajectory: TrajectoryStep[];
  runStartedAt: number | null;
  evaluations: Record<string, AgentEvaluation>;
  activeRoutingSteps: RoutingStep[];
  activeDocumentProgress: DocumentProgress | null;
  expectedDuration: number | null;
  completionData: { actualDuration: number; stepsCount: number; expectedDuration: number | null } | null;
  runningConversationIds: Set<string>;
  runningConversationId: string | null;

  hydrate: () => Promise<void>;
  createConversation: () => Promise<string>;
  switchConversation: (id: string) => Promise<void>;
  deleteConversation: (id: string) => Promise<void>;
  loadMoreMessages: () => Promise<void>;
  setMode: (mode: 'manual' | 'auto') => void;
  setPositionMode: (mode: 'agents' | 'workflows' | 'free_planning') => void;
  setSelectedWorkflowId: (id: string | null) => void;
  setSelectedAgentId: (id: string | null) => void;
  setSelectedLlmConfigId: (id: string | null) => void;
  setSelectedJobPositionId: (id: string | null) => void;
  sendMessage: (
    text: string,
    files?: File[],
    options?: { documentContext?: string; preUploadedAttachments?: Attachment[] },
  ) => Promise<void>;
  confirmWorkflow: () => Promise<void>;
  rejectWorkflow: (reason: string) => void;
  submitRoutingClarification: (clarificationText: string) => Promise<void>;
  selectAlternative: (workflowId: string) => Promise<void>;
  cancelRouteMatch: () => void;
  startFreshChat: () => void;
  resetChat: () => void;
  clearAll: () => void;
  _executeWorkflow: (
    workflowId: string,
    message: string,
    workflowName?: string,
    attachments?: Attachment[],
    files?: File[],
    documentContext?: string,
    userMessageId?: string,
    existingMessageRecordId?: string,
    /** Where it was sent: another conversation can be selected by now. */
    conversationId?: string,
  ) => Promise<void>;
  _executeAgent: (
    agentId: string,
    message: string,
    agentName?: string,
    attachments?: Attachment[],
    files?: File[],
    userMessageId?: string,
    existingMessageRecordId?: string,
    /** Where it was sent: another conversation can be selected by now. */
    conversationId?: string,
  ) => Promise<void>;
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
      attachments: Array.isArray(responseAttachments) && responseAttachments.length > 0
        ? responseAttachments : undefined,
      ...(isClarifier ? { ...restoredQuestion(r.response, metadata ?? {}), recordId: r.id } : {}),
    });
  }
  return msgs;
}

function navigateToConversation(conversationId: string | null): void {
  if (!_navigate) return;
  _navigate(conversationId ? `/threads/${conversationId}` : '/threads');
}

function asError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err));
}

export const useChatStore = create<ChatStore>((set, get) => {
  const { find, patch, add, save, leave, watch, stop, sendStop, forgetStop } = conversationsOf(get, set);

  /** Names a new conversation after its first message. */
  const nameConversation = (convId: string, message: string, workflowId: string | undefined, fallback: string) => {
    const rename = (title: string) => {
      if (find(convId)?.title !== 'New Chat') return;
      patch(convId, () => ({ title }));
      apiUpdateConversation(convId, { title }).catch(() => {});
    };
    if (find(convId)?.title !== 'New Chat') return;
    generateChatTitle(message, get().selectedJobPositionId ?? undefined, workflowId)
      .then(rename)
      .catch(() => rename(fallback));
  };

  const loadExpectedDuration = (workflowId: string) => {
    fetchWorkflowAvgDuration(workflowId).then((result) => {
      if (result.avg_duration_ms) set({ expectedDuration: result.avg_duration_ms * 1.15 });
    }).catch(() => {});
  };

  /** Uploads the files of a new request, and saves it so that it is there after a reload. */
  const prepare = async (turn: Turn, files: File[] | undefined, options: { workflowId?: string }) => {
    if (!turn.attachments?.length && files?.length) {
      set({ uploading: true });
      try {
        const uploaded = await Promise.all(files.map((f) => uploadAttachment(f, options)));
        turn.attachments = uploaded.map((r) => r.attachment);
      } finally {
        set({ uploading: false });
      }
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
      startedAt: get().runStartedAt ?? undefined,
      workflowId: turn.workflowId,
      message: turn.query,
      messageRecordId: turn.recordId,
      attachments: turn.attachments,
    });
    apiUpdateConversation(convId, { thread_id: run.thread_id })?.catch(() => {});
    void sendStop(convId);
    set({ controller: subscribeRunEvents(run.run_id, handlers.onEvent, handlers.onError, handlers.onDone) });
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
    if (!question || !conv.threadId || get().runningConversationIds.has(conv.id)) return;

    const { id: convId, threadId } = conv;
    const agentId = question.askedBy?.agentId ?? (conv.conversationType === 'agent' ? conv.agentId : undefined);
    const workflowId = agentId
      ? undefined
      : question.askedBy?.workflowId || conv.workflowId || get().selectedWorkflowId || undefined;
    if (!agentId && !workflowId) return;

    const turn: Turn = {
      convId,
      query: asksOnly ? undefined : text,
      attachments,
      agentId,
      workflowId,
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
    const { onEvent, onError, onDone } = handlers;

    if (agentId) {
      set({
        controller: decision
          ? resumeAgentChat(agentId, threadId, decision, feedback, onEvent, onError, onDone, interruptId)
          : streamAgentChat(agentId, text, onEvent, onError, onDone, threadId, attachments, interruptId),
      });
      return;
    }
    try {
      const run = await resumeRun(workflowId!, threadId, text, attachments, interruptId);
      turn.answers!.queued = true;
      await save(turn, { response: '', message_type: 'pending' });
      follow(turn, run, handlers);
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
  });

  return {
  conversations: [],
  activeConversationId: null,
  mode: 'manual',
  positionMode: 'workflows',
  selectedWorkflowId: null,
  selectedAgentId: null,
  selectedLlmConfigId: null,
  selectedJobPositionId: null,
  running: false,
  uploading: false,
  streamingContent: '',
  activeNodeName: null,
  activeThinking: [],
  activeToolCalls: [],
  controller: null,
  loadingHistory: false,
  hasMore: {},
  notice: null,
  returned: null,
  stopping: new Set(),
  pendingRouteMatch: null,
  activeTrajectory: [],
  runStartedAt: null,
  evaluations: {},
  activeRoutingSteps: [],
  activeDocumentProgress: null,
  expectedDuration: null,
  completionData: null,
  runningConversationIds: new Set(),
  runningConversationId: null,

  hydrate: async () => {
    try {
      const convs = await apiListConversations();
      const existing = get().conversations;
      const existingById = new Map(existing.map((c) => [c.id, c]));
      const conversations: Conversation[] = convs.map((c) => {
        const prev = existingById.get(c.id);
        return {
          id: c.id,
          title: c.title,
          mode: c.mode as 'manual' | 'auto',
          workflowId: c.workflow_id ?? undefined,
          threadId: prev?.threadId ?? c.thread_id ?? undefined,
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

      const savedRouteMatch = getPersistedPendingRouteMatch();
      if (savedRouteMatch) {
        set({
          pendingRouteMatch: savedRouteMatch,
          activeRoutingSteps: savedRouteMatch.matchedWorkflow
            ? [
                { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'completed' },
                { step: 'evaluating', detail: 'Evaluating available workflows…', stepNumber: 2, totalSteps: 3, status: 'completed' },
                { step: 'matched', detail: `Selected: ${savedRouteMatch.matchedWorkflow.name}`, stepNumber: 3, totalSteps: 3, status: 'completed' },
              ]
            : [],
        });
      }

      const savedRun = getPersistedActiveRun();
      if (savedRun) {
        try {
          const status = await getRunStatus(savedRun.runId);
          if (status.status === 'running' || status.status === 'queued') {
            const hydrateConvId = savedRun.conversationId;
            if (get().activeConversationId !== hydrateConvId) {
              await get().switchConversation(hydrateConvId);
            }
            const existingCtrl = get().controller;
            beginRun(get, set, hydrateConvId, savedRun.startedAt);
            patch(hydrateConvId, () => ({ activeRunId: savedRun.runId }));
            set({
              activeNodeName: savedRun.activeNodeName ?? null,
              activeTrajectory: savedRun.activeTrajectory ?? [],
            });
            if (savedRun.workflowId) loadExpectedDuration(savedRun.workflowId);

            existingCtrl?.abort();
            const { onEvent, onError, onDone } = turnHandlers(get, set, turnBefore(savedRun));
            set({ controller: subscribeRunEvents(savedRun.runId, onEvent, onError, onDone, status.last_event_id) });
          } else {
            if (savedRun.messageRecordId && status.last_event) {
              // It ended while nobody looked. The history is loaded later, so it only has to be in there.
              const loaded = (find(savedRun.conversationId)?.messages.length ?? 0) > 0;
              const turn = turnBefore(savedRun);
              turnHandlers(get, set, turn).onEvent(status.last_event as unknown as SSEEvent);
              if (!loaded) {
                stopWatching(savedRun.conversationId);
                patch(savedRun.conversationId, () => ({ messages: [] }));
              }
              await turn.saving;
            }
            clearActiveRun(savedRun.runId);
          }
        } catch {
          clearActiveRun(savedRun.runId);
        }
      }
    } catch {
      /* backend unavailable — start with empty list */
    }
  },

  createConversation: async () => {
    const { mode, selectedWorkflowId, selectedJobPositionId, positionMode, selectedAgentId } = get();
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
      const local: Conversation = {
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
      };
      set({
        conversations: [local, ...get().conversations],
        activeConversationId: conv.id,
      });
      navigateToConversation(conv.id);
      return conv.id;
    } catch {
      const fallbackId = `local-${Date.now()}`;
      const local: Conversation = {
        id: fallbackId,
        title: 'New Chat',
        mode,
        workflowId: selectedWorkflowId ?? undefined,
        messages: [],
        createdAt: new Date().toISOString(),
        jobPositionId: selectedJobPositionId ?? undefined,
        agentId: selectedAgentId ?? undefined,
        conversationType: convType as 'workflow' | 'agent' | 'free_planning',
      };
      set({
        conversations: [local, ...get().conversations],
        activeConversationId: fallbackId,
      });
      navigateToConversation(fallbackId);
      return fallbackId;
    }
  },

  switchConversation: async (id) => {
    const runsHere = get().runningConversationIds.has(id) && get().runningConversationId !== id;
    set({
      activeConversationId: id,
      streamingContent: '',
      // One run is shown at a time: from now on this one.
      ...(runsHere ? { ...IDLE, controller: get().controller, running: true, runningConversationId: id } : {}),
    });

    const conv = get().conversations.find((c) => c.id === id);
    if (conv && conv.messages.length === 0) {
      set({ loadingHistory: true });
      try {
        const result = await apiFetchMessages(id, 5, 0);
        const messages = toMessages(result.messages);
        const conversations = get().conversations.map((c) =>
          c.id === id ? { ...c, messages } : c,
        );
        set({
          conversations,
          hasMore: { ...get().hasMore, [id]: result.has_more },
          loadingHistory: false,
        });
      } catch {
        set({ loadingHistory: false });
      }
    }
    const question = openQuestionIn(find(id)?.messages ?? [])?.question;
    if (question?.forReviewer && question.runId) watch(id, question.runId);
  },

  deleteConversation: async (id) => {
    stopWatching(id);
    const wasActive = get().activeConversationId === id;
    const conversations = get().conversations.filter((c) => c.id !== id);
    const activeId = wasActive ? null : get().activeConversationId;
    set({ conversations, activeConversationId: activeId });
    if (wasActive) {
      navigateToConversation(null);
    }
    try {
      await apiDeleteConversation(id);
    } catch {
      /* best-effort */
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
    const question = openQuestionIn(get().getActiveMessages());
    if (question) return get().resumeInterrupt(text, options?.preUploadedAttachments);

    const state = get();
    const { mode, selectedLlmConfigId } = state;
    const convId = state.activeConversationId ?? await get().createConversation();

    const existingConv = get().conversations.find((c) => c.id === convId);
    const isFollowUp = existingConv && existingConv.messages.length > 0;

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
    const say = (role: 'system' | 'assistant', content: string) => add(convId, role, content);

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
        metadata: { query_attachments: [] },
      });
      messageRecordId = record.id;
    } catch { /* non-blocking */ }

    forgetStop(convId);
    beginRun(get, set, convId);

    const request = displayContent || text.trim();
    const topic = text.trim() || documentContext || 'Chat';
    const uploads = !preUploaded && inputFiles.length > 0 ? inputFiles : undefined;
    nameConversation(convId, topic, selectedWorkflowId ?? undefined, topic.slice(0, 40));

    if ((selectedJobPositionId && positionMode === 'agents' && selectedAgentId) ||
        (isFollowUp && selectedAgentId && existingConv.conversationType === 'agent')) {
      return get()._executeAgent(selectedAgentId, request, undefined, preUploaded, uploads, userMsg.id, messageRecordId, convId);
    }

    if (selectedJobPositionId && positionMode === 'free_planning') {
      endRun(convId);
      const { getJobPosition } = await import('../api/jobPositions');
      try {
        const pos = await getJobPosition(selectedJobPositionId);
        const agentIds = pos.agents.map((a) => a.id);
        if (agentIds.length === 0) {
          say('system', 'No agents are allocated to this job position. Please allocate agents in the workflow builder first.');
          return;
        }

        const { useDeepAgentStore } = await import('./deepAgentStore');
        await useDeepAgentStore.getState().sendMessage(request, agentIds, 'free_planning');

        const deepConvId = useDeepAgentStore.getState().conversationId;
        if (_navigate && deepConvId) {
          _navigate(`/deep-agent/${deepConvId}`);
        }
      } catch (err) {
        say('system', `Free planning failed: ${err instanceof Error ? err.message : 'Unknown error'}`);
      }
      return;
    }

    const execute = (workflowId: string, name?: string) =>
      get()._executeWorkflow(workflowId, request, name, preUploaded, uploads, documentContext, userMsg.id, messageRecordId, convId);

    if (selectedWorkflowId && (selectedJobPositionId || isFollowUp)) return execute(selectedWorkflowId);

    if (mode === 'auto') {
      set({ activeRoutingSteps: [
        { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'active' },
      ] });
      try {
        const conv = get().getActiveConversation();
        const prevMessages = (conv?.messages ?? [])
          .filter((m) => m.role === 'user' || m.role === 'assistant')
          .slice(0, -1)
          .map((m) => ({ role: m.role, content: m.content }));

        set({ activeRoutingSteps: [
          { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'completed' },
          { step: 'evaluating', detail: 'Evaluating available workflows…', stepNumber: 2, totalSteps: 3, status: 'active' },
        ] });

        const matchResult = await matchWorkflowRoute(
          request,
          selectedLlmConfigId ?? undefined,
          {
            documentContext,
            conversationHistory: prevMessages.length > 0 ? prevMessages : undefined,
            jobPositionId: selectedJobPositionId ?? undefined,
          },
        );

        if (!matchResult.matched_workflow) {
          const noMatchContent = buildNoMatchMessage(matchResult.available_workflows ?? []);
          say('assistant', noMatchContent);
          endRun(convId);
          apiSaveMessage(convId, {
            query: request,
            response: noMatchContent,
            message_type: 'no_match',
          }).catch(() => {});
          return;
        }

        set({
          activeRoutingSteps: [
            { step: 'analyzing', detail: 'Analyzing your request…', stepNumber: 1, totalSteps: 3, status: 'completed' },
            { step: 'evaluating', detail: 'Evaluating available workflows…', stepNumber: 2, totalSteps: 3, status: 'completed' },
            { step: 'matched', detail: `Selected: ${matchResult.matched_workflow.name}`, stepNumber: 3, totalSteps: 3, status: 'completed' },
          ],
        });

        if (selectedJobPositionId) {
          return execute(matchResult.matched_workflow.id, matchResult.matched_workflow.name);
        } else {
          const routeMatch: PendingRouteMatch = {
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
        }
      } catch (err) {
        const errContent = `Routing failed: ${err instanceof Error ? err.message : 'Unknown error'}`;
        say('system', errContent);
        endRun(convId);
        apiSaveMessage(convId, {
          query: request,
          response: errContent,
          message_type: 'error',
        }).catch(() => {});
      }
      return;
    }

    if (!selectedWorkflowId) {
      say('system', 'Please select a workflow first.');
      endRun(convId);
      return;
    }

    return execute(selectedWorkflowId);
  },

  confirmWorkflow: async () => {
    const pending = get().pendingRouteMatch;
    if (!pending?.matchedWorkflow) return;

    const { matchedWorkflow, userMessage, attachments, files, documentContext, userMessageId, messageRecordId } = pending;
    set({ pendingRouteMatch: null });
    clearPendingRouteMatch();

    get()._executeWorkflow(
      matchedWorkflow.id,
      userMessage,
      matchedWorkflow.name,
      attachments,
      files,
      documentContext,
      userMessageId,
      messageRecordId,
    );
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

    const { selectedLlmConfigId } = get();
    const clarConvId = get().activeConversationId;
    set({ running: true, runStartedAt: Date.now(), runningConversationId: clarConvId });
    try {
      const conv = get().getActiveConversation();
      const prevMessages = (conv?.messages ?? [])
        .filter((m) => m.role === 'user' || m.role === 'assistant')
        .map((m) => ({ role: m.role, content: m.content }));
      const matchResult = await matchWorkflowRoute(
        pending.userMessage,
        selectedLlmConfigId ?? undefined,
        {
          documentContext: pending.documentContext,
          attachmentSummaries: pending.documentContext,
          routingContext: {
            prior_suggested_workflow_id: pending.matchedWorkflow.id,
            prior_suggested_workflow_name: pending.matchedWorkflow.name,
            clarification_notes: trimmed,
          },
          conversationHistory: prevMessages.length > 0 ? prevMessages : undefined,
        },
      );
      const reRouted: PendingRouteMatch = {
          ...pending,
          matchedWorkflow: matchResult.matched_workflow,
          alternatives: matchResult.alternatives,
          rejected: false,
          rejectionReason: undefined,
      };
      set({ running: false, runStartedAt: null, runningConversationId: null, pendingRouteMatch: reRouted });
      persistPendingRouteMatch(reRouted);
    } catch (err) {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Clarification routing failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
        timestamp: new Date().toISOString(),
      };
      const convId = get().activeConversationId;
      if (convId) {
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, messages: [...c.messages, errMsg] } : c,
        );
        set({ conversations });
      }
      set({ running: false, runStartedAt: null, runningConversationId: null });
    }
  },

  selectAlternative: async (workflowId) => {
    const pending = get().pendingRouteMatch;
    if (!pending) return;

    const alt = pending.alternatives.find((a) => a.id === workflowId);
    const wfName = alt?.name;
    const { userMessage, attachments, files, documentContext, userMessageId, messageRecordId } = pending;
    set({ pendingRouteMatch: null });
    clearPendingRouteMatch();

    get()._executeWorkflow(
      workflowId,
      userMessage,
      wfName,
      attachments,
      files,
      documentContext,
      userMessageId,
      messageRecordId,
    );
  },

  cancelRouteMatch: () => {
    const pending = get().pendingRouteMatch;
    const convId = get().activeConversationId;
    if (pending && convId) {
      const response = pending.matchedWorkflow
        ? `Suggested workflow "${pending.matchedWorkflow.name}" was dismissed.`
        : 'No existing Workflow meets your request.';
      apiSaveMessage(convId, {
        query: pending.userMessage,
        response,
        message_type: 'dismissed',
      }).catch(() => {});
    }
    set({ pendingRouteMatch: null });
    clearPendingRouteMatch();
  },

  startFreshChat: () => {
    set({
      activeConversationId: null,
      running: false,
      runStartedAt: null,
      runningConversationId: null,
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
      notice: null,
      pendingRouteMatch: null,
    });
    clearPendingRouteMatch();
  },

  resetChat: () => {
    const { controller } = get();
    controller?.abort();
    set({
      activeConversationId: null,
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
      notice: null,
      pendingRouteMatch: null,
      running: false,
      runStartedAt: null,
      runningConversationId: null,
      controller: null,
    });
    navigateToConversation(null);
    clearPendingRouteMatch();
  },

  clearAll: () => {
    const { controller } = get();
    controller?.abort();
    stopWatching();
    set({
      conversations: [],
      activeConversationId: null,
      mode: 'manual',
      positionMode: 'workflows',
      selectedWorkflowId: null,
      selectedAgentId: null,
      selectedLlmConfigId: null,
      selectedJobPositionId: null,
      running: false,
      runStartedAt: null,
      runningConversationId: null,
      uploading: false,
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      activeRoutingSteps: [],
      activeDocumentProgress: null,
      expectedDuration: null,
      completionData: null,
      controller: null,
      loadingHistory: false,
      hasMore: {},
      notice: null,
      returned: null,
      stopping: new Set(),
      pendingRouteMatch: null,
      evaluations: {},
      runningConversationIds: new Set(),
    });
    clearPendingRouteMatch();
  },

  _executeWorkflow: async (
    workflowId, message, workflowName, attachments, files, _documentContext, messageId, recordId, conversationId,
  ) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { convId, query: message, recordId, attachments, messageId, workflowId, name: workflowName };
    nameConversation(convId, message, workflowId, workflowName || message.slice(0, 40));
    beginRun(get, set, convId);
    loadExpectedDuration(workflowId);
    const handlers = turnHandlers(get, set, turn);
    try {
      await prepare(turn, files, { workflowId });
      follow(turn, await startRun(workflowId, message, threadId, turn.attachments), handlers);
    } catch (err) {
      handlers.onError(asError(err));
    }
  },

  _executeAgent: async (agentId, message, agentName, attachments, files, messageId, recordId, conversationId) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { convId, query: message, recordId, attachments, messageId, agentId, name: agentName };
    nameConversation(convId, message, undefined, agentName || message.slice(0, 40));
    beginRun(get, set, convId);
    const { onEvent, onError, onDone } = turnHandlers(get, set, turn);
    try {
      await prepare(turn, files, {});
      set({ controller: streamAgentChat(agentId, message, onEvent, onError, onDone, threadId, turn.attachments) });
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
    leave(activeConversationId, LEFT_QUESTION);
  },

  subscribeToApprovalRun: (runId, threadId, workflowId) => {
    const convId = get().conversations.find((c) => c.threadId === threadId)?.id;
    if (!convId) return null;
    void get().switchConversation(convId).then(() => watch(convId, runId, { query: '(approval resolved)', workflowId }));
    return convId;
  },

  stopExecution: async () => {
    const { activeConversationId } = get();
    if (activeConversationId) await stop(activeConversationId);
  },
  };
});
