import { create } from 'zustand';
import type { ChatMessage, Conversation, PendingRouteMatch } from '../types/chat';
import type { Attachment, SSEEvent, RoutingStep, DocumentProgress } from '../types/execution';
import type { AgentEvaluation, TrajectoryStep } from '../types/evaluation';
import { uploadAttachment, terminateThread, matchWorkflowRoute, generateChatTitle } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import { pollEvaluation } from '../api/evaluations';
import { streamAgentChat } from '../api/agents';
import type { AgentChatSSEEvent } from '../api/agents';
import {
  startRun,
  resumeRun,
  subscribeRunEvents,
  terminateRun,
  getRunStatus,
} from '../api/runs';
import {
  createConversation as apiCreateConversation,
  listConversations as apiListConversations,
  updateConversation as apiUpdateConversation,
  deleteConversation as apiDeleteConversation,
  fetchMessages as apiFetchMessages,
  saveMessage as apiSaveMessage,
  updateMessage as apiUpdateMessage,
} from '../api/history';
import type { MessageRecord } from '../api/history';
import { useApprovalStore } from './approvalStore';
import { fileToDisplayAttachment } from '../utils/attachmentDisplay';
import { buildNoMatchMessage } from '../utils/noMatchMessage';

const ACTIVE_RUN_STORAGE_KEY = 'chat-active-run';
const PENDING_ROUTE_MATCH_STORAGE_KEY = 'chat-pending-route-match';

const _processedDoneRuns = new Set<string>();

type NavigateFn = (path: string) => void;
let _navigate: NavigateFn | null = null;

export function setChatNavigate(fn: NavigateFn): void {
  _navigate = fn;
}

export function clearChatNavigate(): void {
  _navigate = null;
}

interface PersistedRun {
  conversationId: string;
  runId: string;
  startedAt?: number;
  workflowId?: string;
  message?: string;
  messageRecordId?: string;
  attachments?: Attachment[];
  activeNodeName?: string;
  activeTrajectory?: TrajectoryStep[];
}

function persistActiveRun(
  conversationId: string,
  runId: string,
  extra?: {
    startedAt?: number;
    workflowId?: string;
    message?: string;
    messageRecordId?: string;
    attachments?: Attachment[];
  },
): void {
  try {
    localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, JSON.stringify({ conversationId, runId, ...extra }));
  } catch { /* no-op */ }
}

function clearActiveRun(): void {
  try {
    localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
  } catch { /* no-op */ }
}

function getPersistedActiveRun(): PersistedRun | null {
  try {
    const raw = localStorage.getItem(ACTIVE_RUN_STORAGE_KEY);
    if (!raw) return null;
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

function updatePersistedRunProgress(nodeName: string, trajectory: TrajectoryStep[]): void {
  try {
    const raw = localStorage.getItem(ACTIVE_RUN_STORAGE_KEY);
    if (!raw) return;
    const run = JSON.parse(raw);
    run.activeNodeName = nodeName;
    run.activeTrajectory = trajectory;
    localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, JSON.stringify(run));
  } catch { /* no-op */ }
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

interface ChatStore {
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
  interruptPending: boolean;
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
  ) => void;
  _executeAgent: (
    agentId: string,
    message: string,
    agentName?: string,
    attachments?: Attachment[],
    files?: File[],
    userMessageId?: string,
    existingMessageRecordId?: string,
  ) => void;
  resumeInterrupt: (input: string) => Promise<void>;
  subscribeToApprovalRun: (runId: string, threadId: string, workflowId: string) => void;
  stopExecution: () => Promise<void>;
  getActiveConversation: () => Conversation | undefined;
  getActiveMessages: () => ChatMessage[];
  getRunningConversations: () => Conversation[];
}

function isConversationInterrupted(conv: Conversation | undefined): boolean {
  if (!conv || conv.messages.length === 0) return false;
  return conv.messages[conv.messages.length - 1].role === 'interrupt';
}

export function toMessages(records: MessageRecord[]): ChatMessage[] {
  const msgs: ChatMessage[] = [];
  for (const r of records) {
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
    const isSystemReply = r.message_type === 'error' || r.message_type === 'dismissed';
    const interruptNode = typeof metadata?.interrupt_node === 'string' ? metadata.interrupt_node : undefined;
    const interruptContent = typeof metadata?.interrupt_content === 'string' ? metadata.interrupt_content : undefined;
    const interruptType = typeof metadata?.interrupt_type === 'string' ? metadata.interrupt_type : undefined;
    const notificationChannel = typeof metadata?.notification_channel === 'string'
      ? metadata.notification_channel
      : undefined;
    const responseRole = isClarifier ? 'interrupt' : isSystemReply ? 'system' : 'assistant';
    const responseAttachments = metadata?.response_attachments as Attachment[] | undefined;
    msgs.push({
      id: `${r.id}-r`,
      role: responseRole,
      content: r.response,
      timestamp: r.created_at,
      workflowName: r.workflow_name ?? undefined,
      attachments: Array.isArray(responseAttachments) && responseAttachments.length > 0
        ? responseAttachments : undefined,
      interruptNode,
      interruptContent,
      interruptType,
      notificationChannel,
    });
  }
  return msgs;
}

function navigateToConversation(conversationId: string | null): void {
  if (!_navigate) return;
  _navigate(conversationId ? `/threads/${conversationId}` : '/threads');
}

function generateMsgId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function removeRunningId(get: () => ChatStore, set: (partial: Partial<ChatStore>) => void, convId: string): void {
  const ids = new Set(get().runningConversationIds);
  ids.delete(convId);
  set({ runningConversationIds: ids });
}

function addRunningId(get: () => ChatStore, set: (partial: Partial<ChatStore>) => void, convId: string): void {
  const ids = new Set(get().runningConversationIds);
  ids.add(convId);
  set({ runningConversationIds: ids });
}

function clearRunningUIIfCurrent(
  get: () => ChatStore,
  set: (partial: Partial<ChatStore>) => void,
  convId: string,
): void {
  if (get().runningConversationId !== convId) return;
  set({
    running: false,
    runStartedAt: null,
    runningConversationId: null,
    controller: null,
    activeNodeName: null,
    activeThinking: [],
    activeToolCalls: [],
    activeTrajectory: [],
    activeRoutingSteps: [],
    activeDocumentProgress: null,
  });
}

export const useChatStore = create<ChatStore>((set, get) => ({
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
  interruptPending: false,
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
            const convs = get().conversations.map((c) =>
              c.id === hydrateConvId
                ? { ...c, activeRunId: savedRun.runId }
                : c,
            );
            const restoredStartedAt = savedRun.startedAt ?? Date.now();
            const hydrateRunningIds = new Set(get().runningConversationIds);
            hydrateRunningIds.add(hydrateConvId);
            set({
              conversations: convs,
              running: true,
              runStartedAt: restoredStartedAt,
              runningConversationId: hydrateConvId,
              streamingContent: '',
              activeNodeName: savedRun.activeNodeName ?? null,
              activeThinking: [],
              activeToolCalls: [],
              activeTrajectory: savedRun.activeTrajectory ?? [],
              activeRoutingSteps: [],
              activeDocumentProgress: null,
              completionData: null,
              runningConversationIds: hydrateRunningIds,
            });
            if (get().activeConversationId !== hydrateConvId) {
              await get().switchConversation(hydrateConvId);
            }

            if (savedRun.workflowId) {
              fetchWorkflowAvgDuration(savedRun.workflowId).then((result) => {
                if (result.avg_duration_ms) set({ expectedDuration: result.avg_duration_ms * 1.15 });
              }).catch(() => {});
            }

            const hydrateAddMessage = (msg: ChatMessage) => {
              const conversations = get().conversations.map((c) =>
                c.id === hydrateConvId ? { ...c, messages: [...c.messages, msg] } : c,
              );
              set({ conversations });
            };

            let hydrateReceivedTerminal = false;

            const onEvent = (event: SSEEvent) => {
              if (event.type === 'thinking' && event.content) {
                set({ activeThinking: [...get().activeThinking, event.content] });
              }
              if (event.type === 'tool_call' && event.name) {
                set({ activeToolCalls: [...get().activeToolCalls, event.name] });
                const traj = get().activeTrajectory;
                if (traj.length > 0) {
                  const last = traj[traj.length - 1];
                  const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
                  set({ activeTrajectory: updated });
                }
              }
              if (event.type === 'chunk' && event.node) {
                set({ activeNodeName: event.node });
                const traj = get().activeTrajectory;
                const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
                if (!updated.some((s) => s.node === event.node)) {
                  updated.push({ node: event.node, status: 'active', tools: [] });
                }
                set({ activeTrajectory: updated });
                updatePersistedRunProgress(event.node, updated);
              }
              if (event.type === 'interrupt') {
                const interruptMsg: ChatMessage = {
                  id: generateMsgId(),
                  role: 'interrupt',
                  content: event.interrupt_prompt || 'Human input required',
                  timestamp: new Date().toISOString(),
                  interruptNode: event.interrupt_node,
                  interruptContent: event.interrupt_content,
                  interruptType: event.interrupt_type,
                  notificationChannel: event.notification_channel,
                };
                hydrateAddMessage(interruptMsg);
                set({
                  streamingContent: '',
                  activeNodeName: null,
                  activeThinking: [],
                  activeToolCalls: [],
                  activeTrajectory: [],
                  interruptPending: true,
                });
                const hydrateInterruptMeta = {
                  interrupt_node: event.interrupt_node,
                  interrupt_content: event.interrupt_content,
                  interrupt_type: event.interrupt_type,
                  notification_channel: event.notification_channel,
                  query_attachments: savedRun.attachments ?? [],
                };
                if (savedRun.messageRecordId) {
                  apiUpdateMessage(hydrateConvId, savedRun.messageRecordId, {
                    response: event.interrupt_prompt || 'Human input required',
                    message_type: 'clarifier',
                    metadata: hydrateInterruptMeta,
                  }).catch(() => {});
                } else if (savedRun.message) {
                  apiSaveMessage(hydrateConvId, {
                    query: savedRun.message,
                    response: event.interrupt_prompt || 'Human input required',
                    message_type: 'clarifier',
                    metadata: hydrateInterruptMeta,
                  }).catch(() => {});
                }
                if (event.notification_channel === 'approvals_page') {
                  useApprovalStore.getState().fetchApprovals();
                }
                hydrateReceivedTerminal = true;
              }
              if (event.type === 'done') {
                const doneKey = `done:${savedRun.runId}`;
                if (_processedDoneRuns.has(doneKey)) return;
                _processedDoneRuns.add(doneKey);

                const content = event.response || get().streamingContent;
                const msgId = generateMsgId();
                const assistantMsg: ChatMessage = {
                  id: msgId,
                  role: 'assistant',
                  content,
                  timestamp: new Date().toISOString(),
                  workflowName: event.workflow_name,
                  attachments: event.attachments?.length ? event.attachments : undefined,
                };
                hydrateAddMessage(assistantMsg);

                const pathTaken = event.path_taken || get().activeTrajectory.map((s) => s.node);
                if (pathTaken.length > 0) {
                  const pendingEval: AgentEvaluation = {
                    threadId: '', traceId: event.trace_id || null,
                    overallScore: null, dimensions: [], pathTaken, status: 'pending',
                  };
                  set({ evaluations: { ...get().evaluations, [msgId]: pendingEval } });
                }

                const actualDuration = restoredStartedAt ? Date.now() - restoredStartedAt : 0;
                const stepsCount = get().activeTrajectory.length;
                set({
                  completionData: { actualDuration, stepsCount, expectedDuration: get().expectedDuration },
                });

                set({
                  streamingContent: '',
                  activeNodeName: null,
                  activeThinking: [],
                  activeToolCalls: [],
                  activeTrajectory: [],
                  activeRoutingSteps: [],
                  activeDocumentProgress: null,
                  interruptPending: false,
                });

                const hydrateDoneMeta = {
                  query_attachments: savedRun.attachments ?? [],
                  response_attachments: event.attachments ?? [],
                };
                if (savedRun.messageRecordId) {
                  apiUpdateMessage(hydrateConvId, savedRun.messageRecordId, {
                    response: content,
                    workflow_name: event.workflow_name,
                    message_type: 'exchange',
                    metadata: hydrateDoneMeta,
                  }).catch(() => {});
                } else {
                  const queryText = savedRun.message
                    || [...(get().conversations.find((c) => c.id === hydrateConvId)?.messages ?? [])].reverse().find((m) => m.role === 'user')?.content;
                  if (queryText) {
                    apiSaveMessage(hydrateConvId, {
                      query: queryText,
                      response: content,
                      workflow_name: event.workflow_name,
                      metadata: hydrateDoneMeta,
                    }).catch(() => {});
                  }
                }

                const conv = get().conversations.find((c) => c.id === hydrateConvId);
                const threadId = conv?.threadId;
                if (threadId && pathTaken.length > 0) {
                  pollEvaluation(threadId).then((evalResult) => {
                    if (evalResult) {
                      set({ evaluations: { ...get().evaluations, [msgId]: evalResult } });
                    }
                  }).catch(() => {});
                }
                hydrateReceivedTerminal = true;
              }
              if (event.type === 'error') {
                hydrateReceivedTerminal = true;
                const errorDetail = event.message || 'An unexpected error occurred';
                const errorMsg: ChatMessage = {
                  id: generateMsgId(),
                  role: 'system',
                  content: `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${errorDetail}`,
                  timestamp: new Date().toISOString(),
                };
                hydrateAddMessage(errorMsg);
                set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
                if (savedRun.messageRecordId) {
                  apiUpdateMessage(hydrateConvId, savedRun.messageRecordId, {
                    response: errorMsg.content,
                    message_type: 'error',
                    metadata: { query_attachments: savedRun.attachments ?? [], error: errorDetail },
                  }).catch(() => {});
                }
              }
              if (event.type === 'terminated') {
                hydrateReceivedTerminal = true;
                const terminatedMsg: ChatMessage = {
                  id: generateMsgId(),
                  role: 'system',
                  content: 'The workflow was terminated before it could complete. No results were produced. You can try sending your message again.',
                  timestamp: new Date().toISOString(),
                };
                hydrateAddMessage(terminatedMsg);
                set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
                if (savedRun.messageRecordId) {
                  apiUpdateMessage(hydrateConvId, savedRun.messageRecordId, {
                    response: terminatedMsg.content,
                    message_type: 'terminated',
                    metadata: { query_attachments: savedRun.attachments ?? [] },
                  }).catch(() => {});
                }
              }
            };

            const onError = (err: Error) => {
              const errMsg: ChatMessage = {
                id: generateMsgId(),
                role: 'system',
                content: `Error: ${err.message}`,
                timestamp: new Date().toISOString(),
              };
              hydrateAddMessage(errMsg);
              clearRunningUIIfCurrent(get, set, hydrateConvId);
              removeRunningId(get, set, hydrateConvId);
              clearActiveRun();
            };

            const onDone = () => {
              if (!hydrateReceivedTerminal) {
                const fallbackMsg: ChatMessage = {
                  id: generateMsgId(),
                  role: 'system',
                  content: 'The workflow completed without producing a response. This may indicate an internal issue. Please try again.',
                  timestamp: new Date().toISOString(),
                };
                hydrateAddMessage(fallbackMsg);
              }
              clearRunningUIIfCurrent(get, set, hydrateConvId);
              removeRunningId(get, set, hydrateConvId);
              clearActiveRun();
            };

            const existingCtrl = get().controller;
            if (existingCtrl) {
              existingCtrl.abort();
            }

            const ctrl = subscribeRunEvents(
              savedRun.runId,
              onEvent,
              onError,
              onDone,
              status.last_event_id,
            );
            set({ controller: ctrl });
          } else {
            if (savedRun.messageRecordId && status.last_event) {
              const evt = status.last_event as Record<string, unknown>;
              if (evt.type === 'done' || evt.type === 'interrupt') {
                const response = (evt.response as string) || (evt.interrupt_prompt as string) || '';
                const msgType = evt.type === 'interrupt' ? 'clarifier' : 'exchange';
                apiUpdateMessage(savedRun.conversationId, savedRun.messageRecordId, {
                  response,
                  message_type: msgType,
                  workflow_name: evt.workflow_name as string | undefined,
                  metadata: {
                    query_attachments: savedRun.attachments ?? [],
                    response_attachments: (evt.attachments as Attachment[]) ?? [],
                  },
                }).catch(() => {});
              }
            }
            clearActiveRun();
          }
        } catch {
          clearActiveRun();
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
    set({ activeConversationId: id, streamingContent: '' });

    const conv = get().conversations.find((c) => c.id === id);
    if (conv && conv.messages.length === 0) {
      set({ loadingHistory: true });
      try {
        const result = await apiFetchMessages(id, 5, 0);
        const messages = toMessages(result.messages);
        const lastMsg = messages[messages.length - 1];
        const interrupted = lastMsg?.role === 'interrupt';
        const conversations = get().conversations.map((c) =>
          c.id === id ? { ...c, messages } : c,
        );
        set({
          conversations,
          hasMore: { ...get().hasMore, [id]: result.has_more },
          loadingHistory: false,
          interruptPending: interrupted,
        });
      } catch {
        set({ loadingHistory: false });
      }
    } else if (conv) {
      set({ interruptPending: isConversationInterrupted(conv) });
    }
  },

  deleteConversation: async (id) => {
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
        c.id === convId ? { ...c, messages: [...older, ...c.messages] } : c,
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
    const activeConv = get().getActiveConversation();
    if (isConversationInterrupted(activeConv)) {
      return get().resumeInterrupt(text);
    }

    const state = get();
    const { mode, selectedLlmConfigId } = state;
    let convId = state.activeConversationId;
    if (!convId) {
      convId = await get().createConversation();
    }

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
    const hasAttachments = inputFiles.length > 0 || (preUploaded && preUploaded.length > 0);
    const documentContext = options?.documentContext?.trim();
    let attachments: Attachment[] | undefined = preUploaded;

    const displayContent = [text.trim(), documentContext].filter(Boolean).join('\n\n');
    const displayAttachments = preUploaded && preUploaded.length > 0
      ? preUploaded
      : inputFiles.length > 0
        ? inputFiles.map(fileToDisplayAttachment)
        : undefined;

    const userMsg: ChatMessage = {
      id: generateMsgId(),
      role: 'user',
      content: displayContent,
      attachments: displayAttachments,
      timestamp: new Date().toISOString(),
    };

    const addMessage = (msg: ChatMessage) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, messages: [...c.messages, msg] } : c,
      );
      set({ conversations });
    };

    const updateTitle = (title: string) => {
      const conv = get().conversations.find((c) => c.id === convId);
      if (conv && conv.title === 'New Chat') {
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, title } : c,
        );
        set({ conversations });
        apiUpdateConversation(convId!, { title }).catch(() => {});
      }
    };

    const updateThreadId = (threadId: string) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, threadId } : c,
      );
      set({ conversations });
      apiUpdateConversation(convId!, { thread_id: threadId }).catch(() => {});
    };

    addMessage(userMsg);

    {
      const currentConv = get().conversations.find((c) => c.id === convId);
      if (currentConv && currentConv.messages.length <= 1) {
        apiUpdateConversation(convId!, { initial_query: text.trim().slice(0, 500) }).catch(() => {});
      }
    }

    let messageRecordId: string | undefined;
    try {
      const record = await apiSaveMessage(convId!, {
        query: displayContent || text.trim(),
        response: '',
        message_type: 'pending',
        metadata: { query_attachments: [] },
      });
      messageRecordId = record.id;
    } catch { /* non-blocking */ }

    const sendRunningIds = new Set(get().runningConversationIds);
    sendRunningIds.add(convId!);
    set({ running: true, runStartedAt: Date.now(), runningConversationId: convId!, streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeRoutingSteps: [], activeDocumentProgress: null, completionData: null, runningConversationIds: sendRunningIds });

    const conv = get().conversations.find((c) => c.id === convId);
    const threadId = conv?.threadId;

    let sendRunId: string | undefined;
    let sendReceivedTerminal = false;

    const onEvent = (event: SSEEvent) => {
      if (event.type === 'routing_step' && event.step && event.detail) {
        const steps = get().activeRoutingSteps.map((s) =>
          s.status === 'active' ? { ...s, status: 'completed' as const } : s,
        );
        steps.push({
          step: event.step,
          detail: event.detail,
          stepNumber: event.step_number ?? steps.length + 1,
          totalSteps: event.total_steps ?? 3,
          status: 'active',
        });
        set({ activeRoutingSteps: steps });
      }
      if (event.type === 'doc_progress' && event.filename) {
        set({
          activeDocumentProgress: {
            filename: event.filename,
            step: event.step ?? 'processing',
            progress: event.progress ?? 0,
            page: event.page,
            totalPages: event.total_pages,
            method: event.method,
            done: false,
          },
        });
      }
      if (event.type === 'doc_done') {
        set({
          activeDocumentProgress: get().activeDocumentProgress
            ? { ...get().activeDocumentProgress!, done: true, progress: 1 }
            : null,
        });
      }
      if (event.type === 'thread_id' && event.thread_id) {
        updateThreadId(event.thread_id);
      }
      if (event.type === 'routed' && event.workflow_name) {
        updateTitle(event.workflow_name);
        if (event.workflow_id) {
          const conversations = get().conversations.map((c) =>
            c.id === convId ? { ...c, workflowId: event.workflow_id } : c,
          );
          set({ conversations });
          apiUpdateConversation(convId!, { workflow_id: event.workflow_id }).catch(() => {});
        }
      }
      if (event.type === 'thinking' && event.content) {
        set({ activeThinking: [...get().activeThinking, event.content] });
      }
      if (event.type === 'tool_call' && event.name) {
        set({ activeToolCalls: [...get().activeToolCalls, event.name] });
        const traj = get().activeTrajectory;
        if (traj.length > 0) {
          const last = traj[traj.length - 1];
          const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
          set({ activeTrajectory: updated });
        }
      }
      if (event.type === 'chunk') {
        if (event.node) {
          set({ activeNodeName: event.node });
          const traj = get().activeTrajectory;
          const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
          const exists = updated.some((s) => s.node === event.node);
          if (!exists) {
            updated.push({ node: event.node, status: 'active', tools: [] });
          }
          set({ activeTrajectory: updated });
          updatePersistedRunProgress(event.node, updated);
        }
      }
      if (event.type === 'interrupt') {
        const interruptWfId = event.workflow_id || get().selectedWorkflowId;
        const interruptMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'interrupt',
          content: event.interrupt_prompt || 'Human input required',
          timestamp: new Date().toISOString(),
          interruptNode: event.interrupt_node,
          interruptContent: event.interrupt_content,
          interruptType: event.interrupt_type,
          notificationChannel: event.notification_channel,
        };
        addMessage(interruptMsg);
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: interruptWfId ?? undefined } : c,
        );
        set({
          conversations,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          interruptPending: true,
        });
        if (interruptWfId) {
          apiUpdateConversation(convId!, { workflow_id: interruptWfId }).catch(() => {});
        }

        const interruptMeta = {
          interrupt_node: event.interrupt_node,
          interrupt_content: event.interrupt_content,
          interrupt_type: event.interrupt_type,
          notification_channel: event.notification_channel,
          query_attachments: attachments ?? [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId!, messageRecordId, {
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: interruptMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: interruptMeta,
          }).catch(() => {});
        }

        if (event.notification_channel === 'approvals_page') {
          useApprovalStore.getState().fetchApprovals();
        }
        sendReceivedTerminal = true;
      }
      if (event.type === 'done') {
        if (sendRunId) {
          const doneKey = `done:${sendRunId}`;
          if (_processedDoneRuns.has(doneKey)) return;
          _processedDoneRuns.add(doneKey);
        }

        const content = event.response || get().streamingContent;
        const msgId = generateMsgId();
        const assistantMsg: ChatMessage = {
          id: msgId,
          role: 'assistant',
          content,
          timestamp: new Date().toISOString(),
          workflowName: event.workflow_name,
          attachments: event.attachments?.length ? event.attachments : undefined,
        };
        addMessage(assistantMsg);

        const pathTaken = event.path_taken || get().activeTrajectory.map((s) => s.node);
        if (pathTaken.length > 0) {
          const pendingEval: AgentEvaluation = {
            threadId: '', traceId: event.trace_id || null,
            overallScore: null, dimensions: [], pathTaken, status: 'pending',
          };
          set({ evaluations: { ...get().evaluations, [msgId]: pendingEval } });
        }

        const startedAt = get().runStartedAt;
        const actualDuration = startedAt ? Date.now() - startedAt : 0;
        const stepsCount = get().activeTrajectory.length;
        set({
          completionData: { actualDuration, stepsCount, expectedDuration: get().expectedDuration },
        });

        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: undefined } : c,
        );
        set({
          conversations,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          activeRoutingSteps: [],
          activeDocumentProgress: null,
          interruptPending: false,
        });

        const doneMeta = {
          query_attachments: attachments ?? [],
          response_attachments: event.attachments ?? [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId!, messageRecordId, {
            response: content,
            workflow_name: event.workflow_name,
            message_type: 'exchange',
            metadata: doneMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
            response: content,
            workflow_name: event.workflow_name,
            metadata: doneMeta,
          }).catch(() => {});
        }

        const conv = get().conversations.find((c) => c.id === convId);
        const threadId = conv?.threadId;
        if (threadId && pathTaken.length > 0) {
          pollEvaluation(threadId).then((evalResult) => {
            if (evalResult) {
              set({ evaluations: { ...get().evaluations, [msgId]: evalResult } });
            }
          }).catch(() => {});
        }
        sendReceivedTerminal = true;
      }
      if (event.type === 'error') {
        sendReceivedTerminal = true;
        const errorDetail = event.message || 'An unexpected error occurred';
        const errorMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${errorDetail}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errorMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId!, messageRecordId, {
            response: errorMsg.content,
            message_type: 'error',
            metadata: { query_attachments: attachments ?? [], error: errorDetail },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
            response: errorMsg.content,
            message_type: 'error',
            metadata: { error: errorDetail },
          }).catch(() => {});
        }
      }
      if (event.type === 'terminated') {
        sendReceivedTerminal = true;
        const terminatedMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow was terminated before it could complete. No results were produced. You can try sending your message again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(terminatedMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId!, messageRecordId, {
            response: terminatedMsg.content,
            message_type: 'terminated',
            metadata: { query_attachments: attachments ?? [] },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
            response: terminatedMsg.content,
            message_type: 'terminated',
          }).catch(() => {});
        }
      }
    };

    const onError = (err: Error) => {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Error: ${err.message}`,
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      clearRunningUIIfCurrent(get, set, convId!);
      removeRunningId(get, set, convId!);
      clearActiveRun();
    };

    const onDone = () => {
      if (!sendReceivedTerminal) {
        const fallbackMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow completed without producing a response. This may indicate an internal issue. Please try again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(fallbackMsg);
        if (messageRecordId) {
          apiUpdateMessage(convId!, messageRecordId, {
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { query_attachments: attachments ?? [], error: 'no_terminal_event' },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { error: 'no_terminal_event' },
          }).catch(() => {});
        }
      }
      clearRunningUIIfCurrent(get, set, convId!);
      removeRunningId(get, set, convId!);
      clearActiveRun();
    };

    generateChatTitle(
      text.trim() || documentContext || 'Chat',
      selectedJobPositionId ?? undefined,
      selectedWorkflowId ?? undefined,
    ).then((title) => updateTitle(title)).catch(() => {
      updateTitle((text.trim() || documentContext || 'Chat').slice(0, 40));
    });

    if ((selectedJobPositionId && positionMode === 'agents' && selectedAgentId) ||
        (isFollowUp && selectedAgentId && existingConv.conversationType === 'agent')) {
      set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
      get()._executeAgent(
        selectedAgentId,
        displayContent || text.trim(),
        undefined,
        preUploaded,
        !preUploaded && inputFiles.length > 0 ? inputFiles : undefined,
        userMsg.id,
        messageRecordId,
      );
      return;
    }

    if (selectedJobPositionId && positionMode === 'free_planning') {
      set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
      const { getJobPosition } = await import('../api/jobPositions');
      try {
        const pos = await getJobPosition(selectedJobPositionId);
        const agentIds = pos.agents.map((a) => a.id);
        if (agentIds.length === 0) {
          const noAgentsMsg: ChatMessage = {
            id: generateMsgId(),
            role: 'system',
            content: 'No agents are allocated to this job position. Please allocate agents in the workflow builder first.',
            timestamp: new Date().toISOString(),
          };
          addMessage(noAgentsMsg);
          set({ running: false, runStartedAt: null, runningConversationId: null });
          return;
        }

        const { useDeepAgentStore } = await import('./deepAgentStore');
        await useDeepAgentStore.getState().sendMessage(displayContent || text.trim(), agentIds, 'free_planning');

        const deepConvId = useDeepAgentStore.getState().conversationId;
        if (_navigate && deepConvId) {
          _navigate(`/deep-agent/${deepConvId}`);
        }
      } catch (err) {
        const errMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `Free planning failed: ${err instanceof Error ? err.message : 'Unknown error'}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errMsg);
        set({ running: false, runStartedAt: null, runningConversationId: null });
      }
      return;
    }

    if (selectedWorkflowId && selectedJobPositionId) {
      set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
      get()._executeWorkflow(
        selectedWorkflowId,
        displayContent || text.trim(),
        undefined,
        preUploaded,
        !preUploaded && inputFiles.length > 0 ? inputFiles : undefined,
        documentContext,
        userMsg.id,
        messageRecordId,
      );
      return;
    }

    if (isFollowUp && selectedWorkflowId && !selectedJobPositionId) {
      set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
      get()._executeWorkflow(
        selectedWorkflowId,
        displayContent || text.trim(),
        undefined,
        preUploaded,
        !preUploaded && inputFiles.length > 0 ? inputFiles : undefined,
        documentContext,
        userMsg.id,
        messageRecordId,
      );
      return;
    }

    if (mode === 'auto') {
      set({ running: true, runStartedAt: Date.now(), runningConversationId: convId!, activeRoutingSteps: [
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
          displayContent || text.trim(),
          selectedLlmConfigId ?? undefined,
          {
            documentContext,
            conversationHistory: prevMessages.length > 0 ? prevMessages : undefined,
            jobPositionId: selectedJobPositionId ?? undefined,
          },
        );

        if (!matchResult.matched_workflow) {
          const noMatchContent = buildNoMatchMessage(matchResult.available_workflows ?? []);
          const noMatchMsg: ChatMessage = {
            id: generateMsgId(),
            role: 'assistant',
            content: noMatchContent,
            timestamp: new Date().toISOString(),
          };
          addMessage(noMatchMsg);
          set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
          apiSaveMessage(convId!, {
            query: displayContent || text.trim(),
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
          set({ running: false, runStartedAt: null, runningConversationId: null, activeRoutingSteps: [] });
          get()._executeWorkflow(
            matchResult.matched_workflow.id,
            displayContent || text.trim(),
            matchResult.matched_workflow.name,
            preUploaded,
            !preUploaded && inputFiles.length > 0 ? inputFiles : undefined,
            documentContext,
            userMsg.id,
            messageRecordId,
          );
        } else {
          const routeMatch: PendingRouteMatch = {
              userMessage: displayContent || text.trim(),
              documentContext,
              files: !preUploaded && inputFiles.length > 0 ? inputFiles : undefined,
              attachments: preUploaded,
              matchedWorkflow: matchResult.matched_workflow,
              alternatives: matchResult.alternatives,
              rejected: false,
              userMessageId: userMsg.id,
              messageRecordId,
          };
          set({ running: false, runStartedAt: null, runningConversationId: null, pendingRouteMatch: routeMatch });
          persistPendingRouteMatch(routeMatch);
        }
      } catch (err) {
        const errContent = `Routing failed: ${err instanceof Error ? err.message : 'Unknown error'}`;
        const errMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: errContent,
          timestamp: new Date().toISOString(),
        };
        addMessage(errMsg);
        set({ running: false, runStartedAt: null, runningConversationId: null });
        apiSaveMessage(convId!, {
          query: displayContent || text.trim(),
          response: errContent,
          message_type: 'error',
        }).catch(() => {});
      }
      return;
    }

    if (!selectedWorkflowId) {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: 'Please select a workflow first.',
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      set({ running: false, runStartedAt: null, runningConversationId: null });
      return;
    }

    if (!attachments && inputFiles.length > 0) {
      set({ uploading: true });
      try {
        const uploaded = await Promise.all(
          inputFiles.map((f) => uploadAttachment(f, { workflowId: selectedWorkflowId ?? undefined })),
        );
        attachments = uploaded.map((r) => r.attachment);
        const conversations = get().conversations.map((c) =>
          c.id === convId
            ? {
                ...c,
                messages: c.messages.map((m) =>
                  m.id === userMsg.id ? { ...m, attachments } : m,
                ),
              }
            : c,
        );
        set({ conversations });
      } catch {
        set({ uploading: false, running: false, runStartedAt: null, runningConversationId: null });
        return;
      }
      set({ uploading: false });
    }

    fetchWorkflowAvgDuration(selectedWorkflowId).then((result) => {
      if (result.avg_duration_ms) set({ expectedDuration: result.avg_duration_ms * 1.15 });
    }).catch(() => {});

    try {
      const runResult = await startRun(selectedWorkflowId, displayContent || text.trim(), threadId, attachments);
      sendRunId = runResult.run_id;
      updateThreadId(runResult.thread_id);
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, activeRunId: runResult.run_id } : c,
      );
      set({ conversations });
      persistActiveRun(convId, runResult.run_id, { startedAt: get().runStartedAt ?? undefined, workflowId: selectedWorkflowId, message: displayContent || text.trim(), messageRecordId, attachments });
      const ctrl = subscribeRunEvents(runResult.run_id, onEvent, onError, onDone);
      set({ controller: ctrl });
    } catch (err) {
      onError(err instanceof Error ? err : new Error(String(err)));
    }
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
      interruptPending: false,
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
      interruptPending: false,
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
      interruptPending: false,
      pendingRouteMatch: null,
      evaluations: {},
      runningConversationIds: new Set(),
    });
    clearPendingRouteMatch();
  },

  _executeWorkflow: (workflowId, message, workflowName, attachments, files, _documentContext, userMessageId, existingMessageRecordId) => {
    const convId = get().activeConversationId;
    if (!convId) return;

    const conv = get().conversations.find((c) => c.id === convId);
    const threadId = conv?.threadId;

    {
      const current = get().conversations.find((c) => c.id === convId);
      if (current && current.title === 'New Chat') {
        const { selectedJobPositionId } = get();
        generateChatTitle(
          message,
          selectedJobPositionId ?? undefined,
          workflowId,
        ).then((title) => {
          const conv = get().conversations.find((c) => c.id === convId);
          if (conv && conv.title === 'New Chat') {
            const conversations = get().conversations.map((c) =>
              c.id === convId ? { ...c, title } : c,
            );
            set({ conversations });
            apiUpdateConversation(convId, { title }).catch(() => {});
          }
        }).catch(() => {
          const fallback = workflowName || message.slice(0, 40);
          const conv = get().conversations.find((c) => c.id === convId);
          if (conv && conv.title === 'New Chat') {
            const conversations = get().conversations.map((c) =>
              c.id === convId ? { ...c, title: fallback } : c,
            );
            set({ conversations });
            apiUpdateConversation(convId, { title: fallback }).catch(() => {});
          }
        });
      }
    }

    const addMessage = (msg: ChatMessage) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, messages: [...c.messages, msg] } : c,
      );
      set({ conversations });
    };

    addRunningId(get, set, convId);
    set({ running: true, runStartedAt: Date.now(), runningConversationId: convId, streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, completionData: null });

    let resolvedAttachments = attachments;
    let messageRecordId: string | undefined = existingMessageRecordId;
    let execRunId: string | undefined;
    let receivedTerminalEvent = false;

    const onEvent = (event: SSEEvent) => {
      if (event.type === 'routing_step' && event.step && event.detail) {
        const steps = get().activeRoutingSteps.map((s) =>
          s.status === 'active' ? { ...s, status: 'completed' as const } : s,
        );
        steps.push({
          step: event.step,
          detail: event.detail,
          stepNumber: event.step_number ?? steps.length + 1,
          totalSteps: event.total_steps ?? 3,
          status: 'active',
        });
        set({ activeRoutingSteps: steps });
      }
      if (event.type === 'doc_progress' && event.filename) {
        set({
          activeDocumentProgress: {
            filename: event.filename,
            step: event.step ?? 'processing',
            progress: event.progress ?? 0,
            page: event.page,
            totalPages: event.total_pages,
            method: event.method,
            done: false,
          },
        });
      }
      if (event.type === 'doc_done') {
        set({
          activeDocumentProgress: get().activeDocumentProgress
            ? { ...get().activeDocumentProgress!, done: true, progress: 1 }
            : null,
        });
      }
      if (event.type === 'thread_id' && event.thread_id) {
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, threadId: event.thread_id } : c,
        );
        set({ conversations });
        apiUpdateConversation(convId, { thread_id: event.thread_id }).catch(() => {});
      }
      if (event.type === 'routed' && event.workflow_id) {
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, workflowId: event.workflow_id } : c,
        );
        set({ conversations });
        apiUpdateConversation(convId, { workflow_id: event.workflow_id }).catch(() => {});
      }
      if (event.type === 'thinking' && event.content) {
        set({ activeThinking: [...get().activeThinking, event.content] });
      }
      if (event.type === 'tool_call' && event.name) {
        set({ activeToolCalls: [...get().activeToolCalls, event.name] });
        const traj = get().activeTrajectory;
        if (traj.length > 0) {
          const last = traj[traj.length - 1];
          const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
          set({ activeTrajectory: updated });
        }
      }
      if (event.type === 'chunk' && event.node) {
        set({ activeNodeName: event.node });
        const traj = get().activeTrajectory;
        const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
        if (!updated.some((s) => s.node === event.node)) {
          updated.push({ node: event.node, status: 'active', tools: [] });
        }
        set({ activeTrajectory: updated });
        updatePersistedRunProgress(event.node, updated);
      }
      if (event.type === 'interrupt') {
        const interruptWfId = event.workflow_id || workflowId;
        const interruptMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'interrupt',
          content: event.interrupt_prompt || 'Human input required',
          timestamp: new Date().toISOString(),
          interruptNode: event.interrupt_node,
          interruptContent: event.interrupt_content,
          interruptType: event.interrupt_type,
          notificationChannel: event.notification_channel,
        };
        addMessage(interruptMsg);
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: interruptWfId ?? undefined } : c,
        );
        set({ conversations, streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], interruptPending: true });
        const execInterruptMeta = {
          interrupt_node: event.interrupt_node,
          interrupt_content: event.interrupt_content,
          interrupt_type: event.interrupt_type,
          notification_channel: event.notification_channel,
          query_attachments: resolvedAttachments ?? [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: execInterruptMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: execInterruptMeta,
          }).catch(() => {});
        }

        if (event.notification_channel === 'approvals_page') {
          useApprovalStore.getState().fetchApprovals();
        }
        receivedTerminalEvent = true;
      }
      if (event.type === 'done') {
        if (execRunId) {
          const doneKey = `done:${execRunId}`;
          if (_processedDoneRuns.has(doneKey)) return;
          _processedDoneRuns.add(doneKey);
        }

        const content = event.response || get().streamingContent;
        const msgId = generateMsgId();
        const assistantMsg: ChatMessage = {
          id: msgId,
          role: 'assistant',
          content,
          timestamp: new Date().toISOString(),
          workflowName: event.workflow_name || workflowName,
          attachments: event.attachments?.length ? event.attachments : undefined,
        };
        addMessage(assistantMsg);

        const pathTaken = event.path_taken || get().activeTrajectory.map((s) => s.node);
        if (pathTaken.length > 0) {
          const pendingEval: AgentEvaluation = {
            threadId: '', traceId: event.trace_id || null,
            overallScore: null, dimensions: [], pathTaken, status: 'pending',
          };
          set({ evaluations: { ...get().evaluations, [msgId]: pendingEval } });
        }

        const startedAt2 = get().runStartedAt;
        const actualDuration2 = startedAt2 ? Date.now() - startedAt2 : 0;
        const stepsCount2 = get().activeTrajectory.length;
        set({
          completionData: { actualDuration: actualDuration2, stepsCount: stepsCount2, expectedDuration: get().expectedDuration },
        });

        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: undefined } : c,
        );
        set({ conversations, streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        const execDoneMeta = {
          query_attachments: resolvedAttachments ?? [],
          response_attachments: event.attachments ?? [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: content,
            workflow_name: event.workflow_name || workflowName,
            message_type: 'exchange',
            metadata: execDoneMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: content,
            workflow_name: event.workflow_name || workflowName,
            metadata: execDoneMeta,
          }).catch(() => {});
        }

        const conv = get().conversations.find((c) => c.id === convId);
        const threadId = conv?.threadId;
        if (threadId && pathTaken.length > 0) {
          pollEvaluation(threadId).then((evalResult) => {
            if (evalResult) {
              set({ evaluations: { ...get().evaluations, [msgId]: evalResult } });
            }
          }).catch(() => {});
        }
        receivedTerminalEvent = true;
      }
      if (event.type === 'error') {
        receivedTerminalEvent = true;
        const errorDetail = event.message || 'An unexpected error occurred';
        const errMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${errorDetail}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: errMsg.content,
            message_type: 'error',
            metadata: { query_attachments: resolvedAttachments ?? [], error: errorDetail },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: errMsg.content,
            message_type: 'error',
            metadata: { error: errorDetail },
          }).catch(() => {});
        }
      }
      if (event.type === 'terminated') {
        receivedTerminalEvent = true;
        const terminatedMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow was terminated before it could complete. No results were produced. You can try sending your message again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(terminatedMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: terminatedMsg.content,
            message_type: 'terminated',
            metadata: { query_attachments: resolvedAttachments ?? [] },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: terminatedMsg.content,
            message_type: 'terminated',
          }).catch(() => {});
        }
      }
    };

    const onError = (err: Error) => {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Error: ${err.message}`,
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    const onDone = () => {
      if (!receivedTerminalEvent) {
        const fallbackMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow completed without producing a response. This may indicate an internal issue. Please try again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(fallbackMsg);
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { query_attachments: resolvedAttachments ?? [], error: 'no_terminal_event' },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { error: 'no_terminal_event' },
          }).catch(() => {});
        }
      }
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    fetchWorkflowAvgDuration(workflowId).then((result) => {
      if (result.avg_duration_ms) set({ expectedDuration: result.avg_duration_ms * 1.15 });
    }).catch(() => {});

    (async () => {
      if ((!resolvedAttachments || resolvedAttachments.length === 0) && files && files.length > 0) {
        set({ uploading: true });
        try {
          const uploaded = await Promise.all(
            files.map((f) => uploadAttachment(f, { workflowId })),
          );
          resolvedAttachments = uploaded.map((r) => r.attachment);
        } catch (err) {
          set({ uploading: false });
          onError(err instanceof Error ? err : new Error(String(err)));
          return;
        }
        set({ uploading: false });
      }

      if (userMessageId && resolvedAttachments && resolvedAttachments.length > 0) {
        const conversations = get().conversations.map((c) =>
          c.id === convId
            ? {
                ...c,
                messages: c.messages.map((m) =>
                  m.id === userMessageId ? { ...m, attachments: resolvedAttachments } : m,
                ),
              }
            : c,
        );
        set({ conversations });
      }

      if (!messageRecordId) {
        try {
          const record = await apiSaveMessage(convId, {
            query: message,
            response: '',
            message_type: 'pending',
            metadata: { query_attachments: resolvedAttachments ?? [] },
          });
          messageRecordId = record.id;
        } catch { /* non-blocking */ }
      }

      try {
        const runResult = await startRun(workflowId, message, threadId, resolvedAttachments);
        execRunId = runResult.run_id;
        const convs = get().conversations.map((c) =>
          c.id === convId ? { ...c, threadId: runResult.thread_id, activeRunId: runResult.run_id } : c,
        );
        set({ conversations: convs });
        persistActiveRun(convId, runResult.run_id, { startedAt: get().runStartedAt ?? undefined, workflowId, message, messageRecordId, attachments: resolvedAttachments });
        apiUpdateConversation(convId, { thread_id: runResult.thread_id }).catch(() => {});
        const ctrl = subscribeRunEvents(runResult.run_id, onEvent, onError, onDone);
        set({ controller: ctrl });
      } catch (err) {
        onError(err instanceof Error ? err : new Error(String(err)));
      }
    })();
  },

  _executeAgent: (agentId, message, agentName, attachments, files, userMessageId, existingMessageRecordId) => {
    const convId = get().activeConversationId;
    if (!convId) return;

    const conv = get().conversations.find((c) => c.id === convId);
    const threadId = conv?.threadId;

    {
      const current = get().conversations.find((c) => c.id === convId);
      if (current && current.title === 'New Chat') {
        const { selectedJobPositionId } = get();
        generateChatTitle(message, selectedJobPositionId ?? undefined).then((title) => {
          const conv = get().conversations.find((c) => c.id === convId);
          if (conv && conv.title === 'New Chat') {
            const conversations = get().conversations.map((c) =>
              c.id === convId ? { ...c, title } : c,
            );
            set({ conversations });
            apiUpdateConversation(convId, { title }).catch(() => {});
          }
        }).catch(() => {
          const fallback = agentName || message.slice(0, 40);
          const conv = get().conversations.find((c) => c.id === convId);
          if (conv && conv.title === 'New Chat') {
            const conversations = get().conversations.map((c) =>
              c.id === convId ? { ...c, title: fallback } : c,
            );
            set({ conversations });
            apiUpdateConversation(convId, { title: fallback }).catch(() => {});
          }
        });
      }
    }

    const addMessage = (msg: ChatMessage) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, messages: [...c.messages, msg] } : c,
      );
      set({ conversations });
    };

    addRunningId(get, set, convId);
    set({ running: true, runStartedAt: Date.now(), runningConversationId: convId, streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, completionData: null });

    let resolvedAttachments = attachments;
    let messageRecordId: string | undefined = existingMessageRecordId;
    let receivedTerminalEvent = false;

    const onEvent = (event: AgentChatSSEEvent) => {
      if (event.type === 'thread_id' && event.thread_id) {
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, threadId: event.thread_id } : c,
        );
        set({ conversations });
        apiUpdateConversation(convId, { thread_id: event.thread_id }).catch(() => {});
      }
      if (event.type === 'thinking' && event.content) {
        set({ activeThinking: [...get().activeThinking, event.content] });
      }
      if (event.type === 'tool_call' && event.name) {
        set({ activeToolCalls: [...get().activeToolCalls, event.name] });
        const traj = get().activeTrajectory;
        if (traj.length > 0) {
          const last = traj[traj.length - 1];
          const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
          set({ activeTrajectory: updated });
        }
      }
      if (event.type === 'chunk' && event.node) {
        set({ activeNodeName: event.node });
        const traj = get().activeTrajectory;
        const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
        if (!updated.some((s) => s.node === event.node)) {
          updated.push({ node: event.node, status: 'active', tools: [] });
        }
        set({ activeTrajectory: updated });
      }
      if (event.type === 'interrupt') {
        const interruptMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'interrupt',
          content: event.interrupt_prompt || 'Human input required',
          timestamp: new Date().toISOString(),
          interruptNode: event.interrupt_node,
          interruptContent: event.interrupt_content,
          interruptType: event.interrupt_type,
          notificationChannel: event.notification_channel,
        };
        addMessage(interruptMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], interruptPending: true });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: { interrupt_node: event.interrupt_node, query_attachments: resolvedAttachments ?? [] },
          }).catch(() => {});
        }
        receivedTerminalEvent = true;
      }
      if (event.type === 'done') {
        const content = event.response || get().streamingContent;
        const msgId = generateMsgId();
        const assistantMsg: ChatMessage = {
          id: msgId,
          role: 'assistant',
          content,
          timestamp: new Date().toISOString(),
          workflowName: agentName,
          attachments: event.attachments?.length ? event.attachments : undefined,
        };
        addMessage(assistantMsg);

        const startedAt = get().runStartedAt;
        const actualDuration = startedAt ? Date.now() - startedAt : 0;
        const stepsCount = get().activeTrajectory.length;
        set({ completionData: { actualDuration, stepsCount, expectedDuration: get().expectedDuration } });

        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: content,
            workflow_name: agentName,
            message_type: 'exchange',
            metadata: { query_attachments: resolvedAttachments ?? [], response_attachments: event.attachments ?? [] },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: message,
            response: content,
            workflow_name: agentName,
            metadata: { query_attachments: resolvedAttachments ?? [], response_attachments: event.attachments ?? [] },
          }).catch(() => {});
        }
        receivedTerminalEvent = true;
      }
      if (event.type === 'error') {
        receivedTerminalEvent = true;
        const errorDetail = event.message || 'An unexpected error occurred';
        const errorMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `The agent encountered an error. Please try again.\n\nDetails: ${errorDetail}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errorMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: errorMsg.content,
            message_type: 'error',
            metadata: { query_attachments: resolvedAttachments ?? [], error: errorDetail },
          }).catch(() => {});
        }
      }
      if (event.type === 'terminated') {
        receivedTerminalEvent = true;
        const terminatedMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The agent was terminated before it could complete.',
          timestamp: new Date().toISOString(),
        };
        addMessage(terminatedMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
      }
    };

    const onError = (err: Error) => {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Error: ${err.message}`,
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
    };

    const onDone = () => {
      if (!receivedTerminalEvent) {
        const fallbackMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The agent completed without producing a response. Please try again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(fallbackMsg);
      }
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
    };

    (async () => {
      if ((!resolvedAttachments || resolvedAttachments.length === 0) && files && files.length > 0) {
        set({ uploading: true });
        try {
          const uploaded = await Promise.all(
            files.map((f) => uploadAttachment(f, {})),
          );
          resolvedAttachments = uploaded.map((r) => r.attachment);
        } catch (err) {
          set({ uploading: false });
          onError(err instanceof Error ? err : new Error(String(err)));
          return;
        }
        set({ uploading: false });
      }

      if (userMessageId && resolvedAttachments && resolvedAttachments.length > 0) {
        const conversations = get().conversations.map((c) =>
          c.id === convId
            ? {
                ...c,
                messages: c.messages.map((m) =>
                  m.id === userMessageId ? { ...m, attachments: resolvedAttachments } : m,
                ),
              }
            : c,
        );
        set({ conversations });
      }

      if (!messageRecordId) {
        try {
          const record = await apiSaveMessage(convId, {
            query: message,
            response: '',
            message_type: 'pending',
            metadata: { query_attachments: resolvedAttachments ?? [] },
          });
          messageRecordId = record.id;
        } catch { /* non-blocking */ }
      }

      const ctrl = streamAgentChat(
        agentId,
        message,
        onEvent,
        onError,
        onDone,
        threadId,
        resolvedAttachments,
      );
      set({ controller: ctrl });
    })();
  },

  resumeInterrupt: async (input) => {
    const conv = get().getActiveConversation();
    if (!conv?.threadId) return;

    const workflowId = conv.interruptWorkflowId || conv.workflowId || get().selectedWorkflowId;
    if (!workflowId) return;

    const convId = conv.id;

    const userMsg: ChatMessage = {
      id: generateMsgId(),
      role: 'user',
      content: input,
      timestamp: new Date().toISOString(),
    };

    const addMessage = (msg: ChatMessage) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, messages: [...c.messages, msg] } : c,
      );
      set({ conversations });
    };

    addMessage(userMsg);

    let messageRecordId: string | undefined;
    try {
      const record = await apiSaveMessage(convId, {
        query: input,
        response: '',
        message_type: 'pending',
        metadata: { query_attachments: [] },
      });
      messageRecordId = record.id;
    } catch { /* non-blocking */ }

    addRunningId(get, set, convId);
    set({
      running: true,
      runStartedAt: Date.now(),
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      interruptPending: false,
    });

    let resumeRunId: string | undefined;
    let receivedResumeTerminalEvent = false;

    const onEvent = (event: SSEEvent) => {
      if (event.type === 'thinking' && event.content) {
        set({ activeThinking: [...get().activeThinking, event.content] });
      }
      if (event.type === 'tool_call' && event.name) {
        set({ activeToolCalls: [...get().activeToolCalls, event.name] });
        const traj = get().activeTrajectory;
        if (traj.length > 0) {
          const last = traj[traj.length - 1];
          const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
          set({ activeTrajectory: updated });
        }
      }
      if (event.type === 'chunk' && event.node) {
        set({ activeNodeName: event.node });
        const traj = get().activeTrajectory;
        const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
        if (!updated.some((s) => s.node === event.node)) {
          updated.push({ node: event.node, status: 'active', tools: [] });
        }
        set({ activeTrajectory: updated });
        updatePersistedRunProgress(event.node, updated);
      }
      if (event.type === 'interrupt') {
        const newInterruptWfId = event.workflow_id || workflowId;
        const interruptMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'interrupt',
          content: event.interrupt_prompt || 'Human input required',
          timestamp: new Date().toISOString(),
          interruptNode: event.interrupt_node,
          interruptContent: event.interrupt_content,
          interruptType: event.interrupt_type,
          notificationChannel: event.notification_channel,
        };
        addMessage(interruptMsg);
        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: newInterruptWfId ?? undefined } : c,
        );
        set({
          conversations,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          interruptPending: true,
        });

        const resumeInterruptMeta = {
          interrupt_node: event.interrupt_node,
          interrupt_content: event.interrupt_content,
          interrupt_type: event.interrupt_type,
          notification_channel: event.notification_channel,
          query_attachments: [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: resumeInterruptMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: input,
            response: event.interrupt_prompt || 'Human input required',
            message_type: 'clarifier',
            metadata: resumeInterruptMeta,
          }).catch(() => {});
        }
        if (event.notification_channel === 'approvals_page') {
          useApprovalStore.getState().fetchApprovals();
        }
        receivedResumeTerminalEvent = true;
      }
      if (event.type === 'done') {
        if (resumeRunId) {
          const doneKey = `done:${resumeRunId}`;
          if (_processedDoneRuns.has(doneKey)) return;
          _processedDoneRuns.add(doneKey);
        }

        const content = event.response || get().streamingContent;
        const msgId = generateMsgId();
        const assistantMsg: ChatMessage = {
          id: msgId,
          role: 'assistant',
          content,
          timestamp: new Date().toISOString(),
          attachments: event.attachments?.length ? event.attachments : undefined,
        };
        addMessage(assistantMsg);

        const pathTaken = event.path_taken || get().activeTrajectory.map((s) => s.node);
        if (pathTaken.length > 0) {
          const pendingEval: AgentEvaluation = {
            threadId: '', traceId: event.trace_id || null,
            overallScore: null, dimensions: [], pathTaken, status: 'pending',
          };
          set({ evaluations: { ...get().evaluations, [msgId]: pendingEval } });
        }

        const startedAt3 = get().runStartedAt;
        const actualDuration3 = startedAt3 ? Date.now() - startedAt3 : 0;
        const stepsCount3 = get().activeTrajectory.length;
        set({
          completionData: { actualDuration: actualDuration3, stepsCount: stepsCount3, expectedDuration: get().expectedDuration },
        });

        const conversations = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: undefined } : c,
        );
        set({
          conversations,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          activeRoutingSteps: [],
          activeDocumentProgress: null,
          interruptPending: false,
        });

        const resumeDoneMeta = {
          query_attachments: [],
          response_attachments: event.attachments ?? [],
        };
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: content,
            message_type: 'exchange',
            metadata: resumeDoneMeta,
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: input,
            response: content,
            metadata: resumeDoneMeta,
          }).catch(() => {});
        }

        if (conv.threadId && pathTaken.length > 0) {
          pollEvaluation(conv.threadId).then((evalResult) => {
            if (evalResult) {
              set({ evaluations: { ...get().evaluations, [msgId]: evalResult } });
            }
          }).catch(() => {});
        }
        receivedResumeTerminalEvent = true;
      }
      if (event.type === 'error') {
        receivedResumeTerminalEvent = true;
        const errorDetail = event.message || 'An unexpected error occurred';
        const errorMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${errorDetail}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errorMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: errorMsg.content,
            message_type: 'error',
            metadata: { query_attachments: [], error: errorDetail },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: input,
            response: errorMsg.content,
            message_type: 'error',
            metadata: { error: errorDetail },
          }).catch(() => {});
        }
      }
      if (event.type === 'terminated') {
        receivedResumeTerminalEvent = true;
        const terminatedMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow was terminated before it could complete. No results were produced. You can try sending your message again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(terminatedMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: terminatedMsg.content,
            message_type: 'terminated',
            metadata: { query_attachments: [] },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: input,
            response: terminatedMsg.content,
            message_type: 'terminated',
          }).catch(() => {});
        }
      }
    };

    const onError = (err: Error) => {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Error: ${err.message}`,
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    const onDone = () => {
      if (!receivedResumeTerminalEvent) {
        const fallbackMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow completed without producing a response. This may indicate an internal issue. Please try again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(fallbackMsg);
        if (messageRecordId) {
          apiUpdateMessage(convId, messageRecordId, {
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { query_attachments: [], error: 'no_terminal_event' },
          }).catch(() => {});
        } else {
          apiSaveMessage(convId, {
            query: input,
            response: fallbackMsg.content,
            message_type: 'error',
            metadata: { error: 'no_terminal_event' },
          }).catch(() => {});
        }
      }
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    try {
      const runResult = await resumeRun(workflowId, conv.threadId, input);
      resumeRunId = runResult.run_id;
      const convs = get().conversations.map((c) =>
        c.id === convId ? { ...c, activeRunId: runResult.run_id } : c,
      );
      set({ conversations: convs });
      persistActiveRun(convId, runResult.run_id, { startedAt: get().runStartedAt ?? undefined, workflowId, message: input, messageRecordId });
      const ctrl = subscribeRunEvents(runResult.run_id, onEvent, onError, onDone);
      set({ controller: ctrl });
    } catch (err) {
      onError(err instanceof Error ? err : new Error(String(err)));
    }
  },

  subscribeToApprovalRun: (runId, threadId, workflowId) => {
    const conv = get().conversations.find((c) => c.threadId === threadId);
    if (!conv) return;

    const convId = conv.id;

    navigateToConversation(convId);

    const addMessage = (msg: ChatMessage) => {
      const conversations = get().conversations.map((c) =>
        c.id === convId ? { ...c, messages: [...c.messages, msg] } : c,
      );
      set({ conversations });
    };

    let messageRecordId: string | undefined;

    const convs = get().conversations.map((c) =>
      c.id === convId ? { ...c, activeRunId: runId } : c,
    );
    addRunningId(get, set, convId);
    set({
      conversations: convs,
      activeConversationId: convId,
      running: true,
      runStartedAt: Date.now(),
      streamingContent: '',
      activeNodeName: null,
      activeThinking: [],
      activeToolCalls: [],
      activeTrajectory: [],
      interruptPending: false,
    });
    persistActiveRun(convId, runId, { startedAt: Date.now(), workflowId });

    let approvalReceivedTerminal = false;

    const onEvent = (event: SSEEvent) => {
      if (event.type === 'thinking' && event.content) {
        set({ activeThinking: [...get().activeThinking, event.content] });
      }
      if (event.type === 'tool_call' && event.name) {
        set({ activeToolCalls: [...get().activeToolCalls, event.name] });
        const traj = get().activeTrajectory;
        if (traj.length > 0) {
          const last = traj[traj.length - 1];
          const updated = [...traj.slice(0, -1), { ...last, tools: [...last.tools, event.name] }];
          set({ activeTrajectory: updated });
        }
      }
      if (event.type === 'chunk' && event.node) {
        set({ activeNodeName: event.node });
        const traj = get().activeTrajectory;
        const updated = traj.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
        if (!updated.some((s) => s.node === event.node)) {
          updated.push({ node: event.node, status: 'active', tools: [] });
        }
        set({ activeTrajectory: updated });
        updatePersistedRunProgress(event.node, updated);
      }
      if (event.type === 'interrupt') {
        const newInterruptWfId = event.workflow_id || workflowId;
        const interruptMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'interrupt',
          content: event.interrupt_prompt || 'Human input required',
          timestamp: new Date().toISOString(),
          interruptNode: event.interrupt_node,
          interruptContent: event.interrupt_content,
          interruptType: event.interrupt_type,
          notificationChannel: event.notification_channel,
        };
        addMessage(interruptMsg);
        const conversations2 = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: newInterruptWfId ?? undefined } : c,
        );
        set({
          conversations: conversations2,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          interruptPending: true,
        });

        if (event.notification_channel === 'approvals_page') {
          useApprovalStore.getState().fetchApprovals();
        }
        approvalReceivedTerminal = true;
      }
      if (event.type === 'done') {
        const doneKey = `done:${runId}`;
        if (_processedDoneRuns.has(doneKey)) return;
        _processedDoneRuns.add(doneKey);

        const content = event.response || get().streamingContent;
        const msgId = generateMsgId();
        const assistantMsg: ChatMessage = {
          id: msgId,
          role: 'assistant',
          content,
          timestamp: new Date().toISOString(),
          attachments: event.attachments?.length ? event.attachments : undefined,
        };
        addMessage(assistantMsg);

        const pathTaken = event.path_taken || get().activeTrajectory.map((s) => s.node);
        if (pathTaken.length > 0) {
          const pendingEval: AgentEvaluation = {
            threadId: '', traceId: event.trace_id || null,
            overallScore: null, dimensions: [], pathTaken, status: 'pending',
          };
          set({ evaluations: { ...get().evaluations, [msgId]: pendingEval } });
        }

        const startedAt = get().runStartedAt;
        const actualDuration = startedAt ? Date.now() - startedAt : 0;
        const stepsCount = get().activeTrajectory.length;
        set({
          completionData: { actualDuration, stepsCount, expectedDuration: get().expectedDuration },
        });

        const conversations3 = get().conversations.map((c) =>
          c.id === convId ? { ...c, interruptWorkflowId: undefined } : c,
        );
        set({
          conversations: conversations3,
          streamingContent: '',
          activeNodeName: null,
          activeThinking: [],
          activeToolCalls: [],
          activeTrajectory: [],
          activeRoutingSteps: [],
          activeDocumentProgress: null,
          interruptPending: false,
        });

        const doneMeta = {
          query_attachments: [],
          response_attachments: event.attachments ?? [],
        };
        apiSaveMessage(convId, {
          query: '(approval resolved)',
          response: content,
          metadata: doneMeta,
        }).catch(() => {});

        if (threadId && pathTaken.length > 0) {
          pollEvaluation(threadId).then((evalResult) => {
            if (evalResult) {
              set({ evaluations: { ...get().evaluations, [msgId]: evalResult } });
            }
          }).catch(() => {});
        }
        approvalReceivedTerminal = true;
      }
      if (event.type === 'error') {
        approvalReceivedTerminal = true;
        const errorDetail = event.message || 'An unexpected error occurred';
        const errorMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${errorDetail}`,
          timestamp: new Date().toISOString(),
        };
        addMessage(errorMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
      }
      if (event.type === 'terminated') {
        approvalReceivedTerminal = true;
        const terminatedMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow was terminated before it could complete. No results were produced. You can try sending your message again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(terminatedMsg);
        set({ streamingContent: '', activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null, interruptPending: false });
      }
    };

    const onError = (err: Error) => {
      const errMsg: ChatMessage = {
        id: generateMsgId(),
        role: 'system',
        content: `Error: ${err.message}`,
        timestamp: new Date().toISOString(),
      };
      addMessage(errMsg);
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    const onDone = () => {
      if (!approvalReceivedTerminal) {
        const fallbackMsg: ChatMessage = {
          id: generateMsgId(),
          role: 'system',
          content: 'The workflow completed without producing a response. This may indicate an internal issue. Please try again.',
          timestamp: new Date().toISOString(),
        };
        addMessage(fallbackMsg);
      }
      clearRunningUIIfCurrent(get, set, convId);
      removeRunningId(get, set, convId);
      clearActiveRun();
    };

    const ctrl = subscribeRunEvents(runId, onEvent, onError, onDone);
    set({ controller: ctrl });
  },

  stopExecution: async () => {
    const { controller } = get();
    controller?.abort();

    const conv = get().getActiveConversation();
    if (conv?.activeRunId) {
      try {
        await terminateRun(conv.activeRunId);
      } catch { /* best-effort */ }
    } else if (conv?.threadId) {
      try {
        await terminateThread(conv.threadId);
      } catch { /* best-effort */ }
    }
    set({ running: false, runStartedAt: null, runningConversationId: null, controller: null, activeNodeName: null, activeThinking: [], activeToolCalls: [], activeTrajectory: [], activeRoutingSteps: [], activeDocumentProgress: null });
  },
}));
