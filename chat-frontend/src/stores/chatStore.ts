import { create } from 'zustand';
import type { ChatMessage, Conversation, WorkflowMatch } from '../types/chat';
import type { ApprovalDecision } from '../types/approval';
import type { Attachment, RoutingStep, DocumentProgress } from '../types/execution';
import type { AgentEvaluation, TrajectoryStep } from '../types/evaluation';
import type { AgentPlan } from '../utils/runProgress';
import { uploadAttachment, startRoute, generateChatTitle } from '../api/chat';
import { resumeAgentRun, startAgentRun } from '../api/agents';
import { resumeRun, startRun, type SavedIn } from '../api/runs';
import {
  createConversation as apiCreateConversation,
  listConversations as apiListConversations,
  updateConversation as apiUpdateConversation,
  deleteConversation as apiDeleteConversation,
  fetchMessages as apiFetchMessages,
  updateMessage as apiUpdateMessage,
} from '../api/history';
import { fileToDisplayAttachment } from '../utils/attachmentDisplay';
import {
  beginRun, conversationsOf, dropRuns, IDLE, isBusy, isKnownRun, openProposalIn, openQuestionIn, shownRun, turnHandlers,
  type Turn,
} from './runTurn';
import { toMessages } from './storedRows';
import { onSignOut, sameSession } from './session';
import type { PlanAnswer } from './deepAgentStore';
import type { RunConnection } from '../components/shared/LostConnection';
import { ANSWERED_LONG_AGO, LEFT_QUESTION, TIMED_OUT } from '../utils/runQuestions';
import { whyOtherPlanStays, whyPlanStays } from '../utils/whyPlanStays';

// Runs and proposals were remembered here until the server did it.
['chat-active-run', 'chat-pending-route-match'].forEach((key) => localStorage.removeItem(key));

type NavigateFn = (path: string) => void;
let _navigate: NavigateFn | null = null;

export function setChatNavigate(fn: NavigateFn): void {
  _navigate = fn;
}

export function clearChatNavigate(): void {
  _navigate = null;
}

/** Names no question, so the server refuses the answer and says which question is open. */
const NO_SUCH_QUESTION = 'not-shown';

interface ExecuteOptions {
  /** Of the workflow or agent. */
  name?: string;
  attachments?: Attachment[];
  /** They are uploaded first, when there are no attachments. */
  files?: File[];
  /** The message of the request. */
  messageId?: string;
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
  notice: { conversationId: string | null; text: string; failed: boolean; planId?: string } | null;
  /** What was sent and not taken by the server: it goes back into the message box. No conversation: there is none yet. */
  returned: { conversationId: string | null; text: string; attachments: Attachment[] } | null;
  /** The conversations whose run was asked to stop and has not said how it ended. */
  stopping: Set<string>;
  activeTrajectory: TrajectoryStep[];
  runStartedAt: number | null;
  evaluations: Record<string, AgentEvaluation>;
  activeRoutingSteps: RoutingStep[];
  /** The files that are being read now. */
  activeDocumentProgress: DocumentProgress[] | null;
  /** To the run. It goes on while its events cannot be read. */
  connection: RunConnection;
  /** The server has the run, and nothing has come of it yet. */
  isQueued: boolean;
  expectedDuration: number | null;
  completionData: { actualDuration: number; stepsCount: number; expectedDuration: number | null } | null;
  runningConversationIds: Set<string>;
  runningConversationId: string | null;

  hydrate: () => Promise<void>;
  /** Gets the list of conversations. Their messages stay. */
  loadConversations: () => Promise<void>;
  /** With an agent, it is of that agent whatever is selected. Fails when the server does not make it. */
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
  /** Runs this workflow for the request of the proposal on the screen. */
  chooseWorkflow: (workflow: WorkflowMatch) => Promise<void>;
  /** Searches again for the request of the proposal, with what the person said about it. */
  clarifyProposal: (text: string) => Promise<void>;
  dismissProposal: () => void;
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
  subscribeToApprovalRun: (runId: string, threadId: string) => string | null;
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

function navigateToConversation(conversationId: string | null): void {
  if (!_navigate) return;
  _navigate(conversationId ? `/threads/${conversationId}` : '/threads');
}

function asError(err: unknown): Error {
  return err instanceof Error ? err : new Error(String(err));
}

export { toMessages };

/** The requests for the list of conversations: an older answer does not replace a newer one. */
let lastAsked = 0;
let lastShown = 0;

export const useChatStore = create<ChatStore>((set, get) => {
  const { find, patch, add, close, tell, leave, watch, stop, forgetStop, endRun, showRows, start } = conversationsOf(get, set);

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

  /** Where the server keeps a turn: in a new row, or in that of the proposal. What only asks has no place there. */
  const savedIn = ({ convId, recordId, requestId, query }: Turn): SavedIn => ({
    request_id: requestId,
    ...(query === undefined ? {} : { conversation_id: convId, message_id: recordId }),
  });

  /** Uploads the files of a new request first. Then it is sent, once. */
  const run = async (turn: Turn, files: File[] | undefined, request: Parameters<typeof start>[2]) => {
    const { convId, messageId } = turn;
    beginRun(get, set, convId);
    const handlers = turnHandlers(get, set, turn);
    if (!turn.attachments?.length && files?.length) {
      set({ uploading: true });
      try {
        turn.attachments = (await Promise.all(files.map((f) => uploadAttachment(f)))).map((r) => r.attachment);
      } catch (err) {
        if (handlers.isWanted()) handlers.refuse(asError(err));
        return;
      } finally {
        set({ uploading: false });
      }
      if (!handlers.isWanted()) return;
    }
    const { attachments } = turn;
    if (messageId && attachments?.length) {
      patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === messageId ? { ...m, attachments } : m)) }));
    }
    await start(turn, handlers, request);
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
      question,
      messageId: asksOnly ? undefined : add(convId, 'user', text, { attachments }).id,
      typed: decision ? undefined : text,
    };
    forgetStop(convId);
    const interruptId = asksOnly ? NO_SUCH_QUESTION : question.question?.id;
    await run(turn, undefined, () => {
      // Never in the row of the question: the answer gets one of its own.
      const place = savedIn(turn);
      if (!agentId) return resumeRun(workflowId!, threadId, text, attachments, interruptId, place);
      return decision
        ? resumeAgentRun(agentId, threadId, decision, feedback, interruptId, place)
        : startAgentRun(agentId, text, threadId, attachments, interruptId, place);
    });
  };

  /** Gets the latest messages of a conversation. The server has the truth: another device can have added some. */
  const loadHistory = async (convId: string) => {
    const hasFailed = convId in get().historyErrors;
    // What is followed is up to date.
    if (!find(convId) || (isBusy(convId) && !hasFailed)) return;
    const isMine = sameSession();
    const isEmpty = () => find(convId)?.messages.length === 0;
    const { [convId]: _error, ...historyErrors } = get().historyErrors;
    const isShown = isEmpty() || hasFailed;
    set({ historyErrors, ...(isShown ? { loadingHistory: true } : {}) });
    try {
      const result = await apiFetchMessages(convId, 5, 0);
      if (!isMine()) return;
      showRows(convId, result.messages);
      if (hasFailed || !(convId in get().hasMore)) set({ hasMore: { ...get().hasMore, [convId]: result.has_more } });
    } catch (err) {
      if (isMine() && (hasFailed || isEmpty())) {
        set({ historyErrors: { ...get().historyErrors, [convId]: asError(err).message } });
      }
    }
    if (isMine() && isShown) set({ loadingHistory: false });
  };

  /** A new turn about the proposal on the screen. Everything that comes of it takes the place of the proposal. */
  const turnOfProposal = (): Turn | null => {
    const conv = get().getActiveConversation();
    const proposal = conv && openProposalIn(conv.messages);
    const asked = proposal && conv.messages.find((m) => m.recordId === proposal.recordId && m.role === 'user');
    if (!asked || get().runningConversationIds.has(conv.id)) return null;
    const { id: messageId, content, attachments, recordId } = asked;
    forgetStop(conv.id);
    return {
      convId: conv.id, query: content, typed: content, attachments, messageId, recordId, questionId: proposal.id, isOfProposal: true,
    };
  };

  return {
  ...initialState(),

  loadConversations: async () => {
    const isMine = sameSession();
    lastAsked += 1;
    const mine = lastAsked;
    const before = new Set(get().conversations.map((c) => c.id));
    try {
      const listed = await apiListConversations();
      if (!isMine() || mine < lastShown) return;
      lastShown = mine;
      const existing = get().conversations;
      // Not what was deleted in the meantime.
      const convs = listed.filter((c) => !before.has(c.id) || find(c.id));
      const existingById = new Map(existing.map((c) => [c.id, c]));
      const conversations: Conversation[] = convs.map((c) => {
        const prev = existingById.get(c.id);
        return {
          ...prev,
          id: c.id,
          // Its new name can still be on the way.
          title: c.title === 'New Chat' && prev ? prev.title : c.title,
          mode: c.mode as 'manual' | 'auto',
          workflowId: c.workflow_id ?? undefined,
          runningRunId: c.running_run_id ?? undefined,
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
        if (!apiIds.has(prev.id)) conversations.unshift({ ...prev, runningRunId: undefined });
      }
      set({ conversations });
      const { activeConversationId } = get();
      const atWork = activeConversationId && find(activeConversationId)?.runningRunId;
      // Begun on another device. One whose messages were never opened is loaded when it is.
      if (atWork && !isKnownRun(atWork) && activeConversationId in get().hasMore) void loadHistory(activeConversationId);
    } catch { /* backend unavailable: start with what is here */ }
  },

  hydrate: () => get().loadConversations(),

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
  },

  switchConversation: async (id) => {
    const runsHere = get().runningConversationIds.has(id) && get().runningConversationId !== id;
    set({
      activeConversationId: id,
      // One run is shown at a time: from now on this one.
      ...(runsHere ? shownRun(id) : {}),
    });
    await loadHistory(id);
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
    endRun(id);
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

    const loadedRows = new Set(conv.messages.map((m) => m.recordId).filter(Boolean)).size;
    if (!get().hasMore[convId]) return;

    set({ loadingHistory: true });
    try {
      const result = await apiFetchMessages(convId, 5, loadedRows);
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
    return conversations.filter((c) => c.runningRunId || runningConversationIds.has(c.id));
  },

  sendMessage: async (text, files, options) => {
    const newThreadAgentId = options?.newThreadAgentId;
    const question = !newThreadAgentId && openQuestionIn(get().getActiveMessages());
    if (question) return get().resumeInterrupt(text, options?.preUploadedAttachments);

    const state = get();
    const { mode, selectedLlmConfigId } = state;
    const isMine = sameSession();
    const preUploaded = options?.preUploadedAttachments;
    const inputFiles = files ?? [];
    const documentContext = options?.documentContext?.trim();
    const displayContent = [text.trim(), documentContext].filter(Boolean).join('\n\n');
    let convId = newThreadAgentId ? null : state.activeConversationId;
    try {
      convId ??= await get().createConversation(newThreadAgentId);
    } catch (err) {
      if (newThreadAgentId) throw err;
      if (!isMine()) return;
      // Without a conversation the server would have no place to keep it in.
      set({
        returned: { conversationId: null, text: displayContent, attachments: preUploaded ?? [] },
        notice: { conversationId: null, text: `This was not sent. ${asError(err).message}`, failed: true },
      });
      return;
    }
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

    const isWithAgent = isFollowUp && existingConv.conversationType === 'agent';
    const agentId = (selectedJobPositionId && positionMode === 'agents') || isWithAgent ? selectedAgentId : null;
    const isForPlan = !agentId && !!selectedJobPositionId && positionMode === 'free_planning';
    const workflowId = !agentId && !isForPlan && (selectedJobPositionId || isFollowUp || mode !== 'auto') ? selectedWorkflowId : null;

    const request = displayContent || text.trim();
    /** The message goes back into the box, with the reason. */
    const giveBack = (reason: string, planId?: string) => {
      patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== userMsg.id) }));
      endRun(convId);
      set({
        returned: { conversationId: convId, text: request, attachments: preUploaded ?? [] },
        notice: { conversationId: convId, text: reason, failed: true, planId },
      });
    };
    if (!agentId && !workflowId && !isForPlan && mode !== 'auto') return giveBack('Please select a workflow first.');

    forgetStop(convId);
    beginRun(get, set, convId);
    const topic = text.trim() || documentContext || 'Chat';
    const uploads = !preUploaded && inputFiles.length > 0 ? inputFiles : undefined;
    const sent: ExecuteOptions = {
      attachments: preUploaded, files: uploads, messageId: userMsg.id, conversationId: convId,
    };
    nameConversation(convId, topic, selectedWorkflowId ?? undefined, topic.slice(0, 40));

    if (agentId) return get()._executeAgent(agentId, request, sent);

    if (selectedJobPositionId && isForPlan) {
      try {
        const { getJobPosition } = await import('../api/jobPositions');
        const pos = await getJobPosition(selectedJobPositionId);
        if (!isHere()) return;
        const agentIds = pos.agents.map((a) => a.id);
        if (agentIds.length === 0) {
          giveBack('No agents are allocated to this job position. Please allocate agents in the workflow builder first.');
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
        /** The server has written the row of the message, or has taken nothing. */
        const onAnswer = (answer: PlanAnswer) => {
          if (!isHere() || !answer) return;
          if (answer === 'lost') {
            giveBack('The plan was not started.');
          } else if (answer === 'returned') {
            patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== userMsg.id) }));
            const text = 'The plan was not started. Your text is in its message box.';
            set({ notice: { conversationId: convId, text, failed: true, planId: find(convId)?.planId } });
          } else if (answer.message_id) {
            const recordId = answer.message_id;
            patch(convId, (c) => ({
              // The row can have been read before this answer came.
              messages: c.messages.filter((m) => m.recordId !== recordId).map((m) => (m.id === userMsg.id ? { ...m, recordId } : m)),
            }));
          }
        };
        const planId = await plans.sendMessage(request, {
          agentIds, origin: 'free_planning', attachments, chatConversationId: convId, onAnswer,
        });
        if (!isHere()) return;
        endRun(convId);
        if (!planId) throw new Error(useDeepAgentStore.getState().error ?? 'The plan could not be started');
        patch(convId, () => ({ planId }));
        if (get().activeConversationId === convId) _navigate?.(`/deep-agent/${planId}`);
      } catch (err) {
        if (isHere()) giveBack(`Free planning failed: ${asError(err).message}`);
      }
      return;
    }

    if (workflowId) return get()._executeWorkflow(workflowId, request, sent);

    const turn: Turn = { convId, query: request, typed: request, attachments: preUploaded, messageId: userMsg.id };
    await run(turn, uploads, () => startRoute(request, turn.attachments, savedIn(turn), {
      llm_config_id: selectedLlmConfigId ?? undefined, job_position_id: selectedJobPositionId ?? undefined,
    }));
  },

  chooseWorkflow: async ({ id, name }) => {
    const turn = turnOfProposal();
    if (!turn) return;
    Object.assign(turn, { workflowId: id, name });
    await run(turn, undefined, () => startRun(id, turn.query!, find(turn.convId)?.threadId, turn.attachments, savedIn(turn)));
  },

  clarifyProposal: async (text) => {
    const proposed = openProposalIn(get().getActiveMessages())?.proposal?.matchedWorkflow;
    const turn = turnOfProposal();
    if (!turn || !proposed) return;
    await run(turn, undefined, () => startRoute(turn.query!, turn.attachments, savedIn(turn), {
      llm_config_id: get().selectedLlmConfigId ?? undefined,
      routing_context: {
        prior_suggested_workflow_id: proposed.id, prior_suggested_workflow_name: proposed.name, clarification_notes: text,
      },
    }));
  },

  dismissProposal: () => {
    const conv = get().getActiveConversation();
    const message = conv && openProposalIn(conv.messages);
    if (!conv || !message?.recordId || isBusy(conv.id)) return;
    const { id, recordId, proposal } = message;
    const content = `Suggested workflow "${proposal!.matchedWorkflow.name}" was dismissed.`;
    patch(conv.id, (c) => ({ messages: c.messages.map((m) => (m.id === id ? { ...m, content, proposal: undefined } : m)) }));
    tell(conv.id, () => apiUpdateMessage(conv.id, recordId, { response: content, message_type: 'dismissed' }));
  },

  startFreshChat: () => set(NO_CONVERSATION),

  resetChat: () => {
    get().startFreshChat();
    navigateToConversation(null);
  },

  clearAll: () => {
    dropRuns();
    set(initialState());
  },

  _executeWorkflow: async (workflowId, message, { files, conversationId, ...request } = {}) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { ...request, convId, query: message, typed: message, workflowId };
    nameConversation(convId, message, workflowId, request.name || message.slice(0, 40));
    await run(turn, files, () => startRun(workflowId, message, threadId, turn.attachments, savedIn(turn)));
  },

  _executeAgent: async (agentId, message, { files, conversationId, ...request } = {}) => {
    const convId = conversationId ?? get().activeConversationId;
    if (!convId) return;

    const threadId = find(convId)?.threadId;
    const turn: Turn = { ...request, convId, query: message, typed: message, agentId };
    nameConversation(convId, message, undefined, request.name || message.slice(0, 40));
    await run(turn, files, () => startAgentRun(agentId, message, threadId, turn.attachments, undefined, savedIn(turn)));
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
    const state = openQuestionIn(get().getActiveMessages())?.question?.state;
    const isTimedOut = state === 'timed_out' || state === 'timed_out_gone';
    leave(activeConversationId, isTimedOut ? TIMED_OUT : state === 'expired' ? ANSWERED_LONG_AGO : LEFT_QUESTION);
  },

  subscribeToApprovalRun: (runId, threadId) => {
    const convId = get().conversations.find((c) => c.threadId === threadId)?.id;
    if (!convId) return null;
    void get().switchConversation(convId).then(() => {
      if (!isBusy(convId) && openQuestionIn(find(convId)?.messages ?? [])) watch(convId, runId);
    });
    return convId;
  },

  stopExecution: async () => {
    const { activeConversationId } = get();
    if (activeConversationId) await stop(activeConversationId);
  },
  };
});

onSignOut(() => useChatStore.getState().clearAll());
