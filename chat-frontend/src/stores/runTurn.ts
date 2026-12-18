import type { ChatMessage, Conversation } from '../types/chat';
import type { Attachment, QuestionFields, SSEEvent } from '../types/execution';
import type { AgentEvaluation } from '../types/evaluation';
import type { ChatStore } from './chatStore';
import { saveMessage, updateConversation, updateMessage } from '../api/history';
import { pollEvaluation } from '../api/evaluations';
import { terminateThread } from '../api/chat';
import { terminateRun } from '../api/runs';
import { waitForReviewer } from '../api/waitForReviewer';
import { isConversationGone, isLost, isNotTaken, isRefused, isTurnedAway, CONVERSATION_GONE, LOST_REQUEST, NO_LAST_EVENT } from '../utils/failedRequest';
import { afterRefusal, isLastEvent, isQuestionOutdated, keptText, questionOf, type Question } from '../utils/runQuestions';
import { plansAfter, runSummary } from '../utils/runProgress';
import { showStop } from '../utils/stopOutcome';
import { clearActiveRun } from './activeRun';
import { useApprovalStore } from './approvalStore';
import { sameSession } from './session';

type Get = () => ChatStore;
type Set = (partial: Partial<ChatStore>) => void;

/** A text that was sent, and the one record in which everything that comes of it is saved. */
export interface Turn {
  convId: string;
  /** What is saved as the text of the person. */
  query?: string;
  recordId?: string;
  attachments?: Attachment[];
  runId?: string;
  startedAt?: number;
  /** The request is on its way: from now on only its reply says whether the server has taken it. */
  isSent?: boolean;
  /** What its events come through. Each run has its own. */
  stream?: AbortController;
  /** Exactly one of them answers. */
  workflowId?: string;
  agentId?: string;
  /** Of that workflow or agent. */
  name?: string;
  /** The message with the question that this turn has asked last. */
  questionId?: string;
  /** Set while this turn answers a question and nothing has come of the answer yet. */
  answers?: {
    question: ChatMessage;
    /** The message of the answer, when there is one. */
    messageId?: string;
    /** The text that goes back into the box when it is refused. None after a click on a button. */
    typed?: string;
    /** The answer is in the queue: from now on only an outdated question is a refusal. */
    queued?: boolean;
  };
  /** The message of a new request. */
  messageId?: string;
  saving?: Promise<void>;
  /** How far it is, also while another run is on the screen. */
  progress?: RunProgress;
  /** How many tools it has used. */
  tools?: number;
}

/** Nothing is known yet about what a run does. */
const NO_PROGRESS = {
  activeNodeName: null,
  activeStatus: null,
  activePlans: [],
  activeAgents: [],
  activeTrajectory: [],
  activeRoutingSteps: [],
  activeDocumentProgress: null,
} satisfies Partial<ChatStore>;

type RunProgress = Pick<ChatStore, keyof typeof NO_PROGRESS>;

/** No run is shown. */
export const IDLE = {
  running: false,
  runStartedAt: null,
  runningConversationId: null,
  streamingContent: '',
  ...NO_PROGRESS,
} satisfies Partial<ChatStore>;

/** Whether the conversation on the screen is the one with the run that is shown. */
export const isRunningHere = (s: ChatStore) => s.running && s.activeConversationId === s.runningConversationId;

export function generateMsgId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

/** The runs that are at work by conversation, also of those that are not on the screen. */
const atWork = new Map<string, Turn>();

/** Whether a run of this conversation is followed already. */
export const isBusy = (convId: string) => atWork.has(convId);

/** The runs that go on after a reviewer's answer, by conversation. */
const watches = new Map<string, { runId: string; controller: AbortController }>();

export function stopWatching(convId?: string): void {
  for (const [id, { controller }] of [...watches]) {
    if (convId && id !== convId) continue;
    controller.abort();
    watches.delete(id);
  }
}

/** The latest stop of each conversation. The answer to an older one says nothing about the run that is at work now. */
const stops = new Map<string, { sent: boolean }>();

/** Stops to read the run of this conversation, or every run. The runs themselves go on. */
export function dropRuns(convId?: string): void {
  stopWatching(convId);
  for (const [id, turn] of [...atWork]) {
    if (convId && id !== convId) continue;
    atWork.delete(id);
    turn.stream?.abort();
  }
  if (convId) stops.delete(convId);
  else stops.clear();
}

/** The message whose question waits for an answer in this conversation. */
export function openQuestionIn(messages: ChatMessage[]): ChatMessage | null {
  const last = messages[messages.length - 1];
  return last?.role === 'interrupt' && !last.closedReason ? last : null;
}

/** The fields of a question as they are saved with its conversation. The arguments of a tool are not saved. */
function savedQuestion(message: ChatMessage, threadId?: string): Record<string, unknown> {
  return {
    interrupt_node: message.interruptNode,
    interrupt_content: message.interruptContent,
    interrupt_type: message.interruptType,
    notification_channel: message.notificationChannel,
    interrupt_id: message.question?.id,
    resume_run_id: message.question?.runId,
    thread_id: threadId,
    agent_id: message.askedBy?.agentId,
    workflow_id: message.askedBy?.workflowId,
    closed_reason: message.closedReason,
  };
}

/** The message of a question from its saved fields. */
export function restoredQuestion(prompt: string, saved: Record<string, unknown>): Partial<ChatMessage> {
  const text = (key: string) => (typeof saved[key] === 'string' && saved[key] ? (saved[key] as string) : undefined);
  const fields: QuestionFields = {
    interrupt_id: text('interrupt_id'),
    interrupt_prompt: prompt,
    interrupt_node: text('interrupt_node'),
    interrupt_content: text('interrupt_content'),
    interrupt_type: text('interrupt_type'),
    notification_channel: text('notification_channel'),
    resume_run_id: text('resume_run_id'),
  };
  return {
    ...shownFields(fields),
    question: questionOf(fields),
    askedBy: { agentId: text('agent_id'), workflowId: text('workflow_id') },
    closedReason: text('closed_reason'),
  };
}

function shownFields(fields: QuestionFields): Partial<ChatMessage> {
  return {
    interruptNode: fields.interrupt_node,
    interruptContent: fields.interrupt_content,
    interruptType: fields.interrupt_type,
    notificationChannel: fields.notification_channel,
  };
}

/** Everything that can happen to the conversations while a run is at work, for the store. */
export function conversationsOf(get: Get, set: Set) {
  const find = (convId: string) => get().conversations.find((c) => c.id === convId);

  const patch = (convId: string, change: (conv: Conversation) => Partial<Conversation>) =>
    set({ conversations: get().conversations.map((c) => (c.id === convId ? { ...c, ...change(c) } : c)) });

  const add = (convId: string, role: ChatMessage['role'], content: string, more: Partial<ChatMessage> = {}) => {
    const message = { id: generateMsgId(), role, content, timestamp: new Date().toISOString(), ...more };
    patch(convId, (c) => ({ messages: [...c.messages, message] }));
    return message;
  };

  const write = async (turn: Turn, record: Record<string, unknown>) => {
    try {
      if (turn.recordId) await updateMessage(turn.convId, turn.recordId, record);
      else if (turn.query) {
        const saved = await saveMessage(turn.convId, { query: turn.query, response: '', ...record });
        turn.recordId = saved?.id;
      }
    } catch { /* the conversation goes on without it */ }
  };

  /** Saves in the one record of the turn, in the order of the calls. */
  const save = (turn: Turn, { metadata, ...record }: Record<string, unknown>): Promise<void> => {
    const full = { ...record, metadata: { query_attachments: turn.attachments ?? [], ...(metadata as object) } };
    const isMine = sameSession();
    const saving = turn.saving ? turn.saving.then(() => (isMine() ? write(turn, full) : undefined)) : write(turn, full);
    turn.saving = saving;
    void saving.then(() => {
      if (turn.saving === saving) turn.saving = undefined;
    });
    return saving;
  };

  /** The turn that has asked this question, also after a reload. */
  const turnOf = (convId: string, question: ChatMessage): Turn => {
    const messages = find(convId)?.messages ?? [];
    const at = messages.findIndex((m) => m.id === question.id);
    const asked = messages.slice(0, Math.max(at, 0)).reverse().find((m) => m.role === 'user');
    return {
      convId, questionId: question.id, recordId: question.recordId, attachments: asked?.attachments, ...question.askedBy,
    };
  };

  /** Shows a question, in the place of the one that this turn has asked before. */
  const ask = (turn: Turn, fields: QuestionFields, question: Question = questionOf(fields)) => {
    const message: ChatMessage = {
      id: turn.questionId ?? generateMsgId(),
      role: 'interrupt',
      content: fields.interrupt_prompt || 'Human input required',
      timestamp: new Date().toISOString(),
      ...shownFields(fields),
      question,
      askedBy: { agentId: turn.agentId, workflowId: turn.agentId ? undefined : fields.workflow_id ?? turn.workflowId },
      recordId: turn.recordId,
    };
    const before = find(turn.convId)?.messages.find((m) => m.id === message.id);
    // One question of an agent comes as two events, one after the other.
    const known = !!before && before.question?.id === question.id && before.question?.runId === question.runId;
    if (before) {
      if (known) message.question = { ...question, state: before.question?.state };
      patch(turn.convId, (c) => ({ messages: c.messages.map((m) => (m.id === message.id ? message : m)) }));
    } else {
      patch(turn.convId, (c) => ({ messages: [...c.messages, message] }));
    }
    turn.questionId = message.id;
    if (known) return;
    if (question.forReviewer && question.runId) watch(turn.convId, question.runId);
    else stopWatching(turn.convId);

    const saved = savedQuestion(message, fields.thread_id ?? find(turn.convId)?.threadId);
    void save(turn, { response: message.content, message_type: 'clarifier', metadata: saved }).then(() => {
      const { recordId } = turn;
      if (recordId === message.recordId) return;
      patch(turn.convId, (c) => ({ messages: c.messages.map((m) => (m.id === message.id ? { ...m, recordId } : m)) }));
    });
  };

  /** Nothing waits for an answer to this question any more. It stays in the conversation, with the reason. */
  const close = (convId: string, question: ChatMessage, closedReason: string) => {
    const closed = { ...question, closedReason };
    patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === question.id ? { ...m, closedReason } : m)) }));
    const turn = turnOf(convId, question);
    if (turn.recordId) void save(turn, { metadata: savedQuestion(closed, find(convId)?.threadId) });
  };

  const openIn = (convId: string) => openQuestionIn(find(convId)?.messages ?? []);

  /** Changes what is known about the open question. */
  const note = (convId: string, change: Partial<Question>) => {
    const open = openIn(convId);
    if (!open?.question) return;
    const question = { ...open.question, ...change };
    patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === open.id ? { ...m, question } : m)) }));
  };

  const say = (convId: string, text: string, failed = false) => set({ notice: { conversationId: convId, text, failed } });

  /** Nobody here waits for the open question any more. */
  const leave = (convId: string, reason: string) => {
    stopWatching(convId);
    const open = openIn(convId);
    if (open) close(convId, open, reason);
  };

  /** Follows the run that goes on after a reviewer's answer, whatever is on the screen. */
  const watch = (convId: string, runId: string, otherwise: Partial<Turn> = {}) => {
    if (watches.get(convId)?.runId === runId) return;
    stopWatching(convId);
    // For who answers, and for the arguments: those are not saved with the conversation.
    void useApprovalStore.getState().fetchApprovals();

    let handlers: ReturnType<typeof turnHandlers> | undefined;
    const begin = () => {
      const question = openIn(convId);
      const turn: Turn = { convId, ...(question ? turnOf(convId, question) : otherwise), runId };
      beginRun(get, set, convId);
      patch(convId, () => ({ activeRunId: runId }));
      return turnHandlers(get, set, turn);
    };
    const controller = waitForReviewer(runId, {
      onEvent: (event) => {
        handlers ??= begin();
        handlers.onEvent(event as unknown as SSEEvent);
        if (!isLastEvent(event.type)) return;
        if (watches.get(convId)?.runId === runId) watches.delete(convId);
        handlers.onDone();
      },
      onError: (err) => {
        stopWatching(convId);
        if (handlers) handlers.onError(err);
        // Asked again after each reload, it would say the same.
        else if (isRefused(err)) leave(convId, err.message);
        else {
          note(convId, { runId: undefined });
          say(convId, err.message, true);
        }
      },
      onClosed: (reason) => leave(convId, reason),
      onState: (state) => {
        if (openIn(convId)?.question?.state !== state) note(convId, { state });
      },
    });
    watches.set(convId, { runId, controller });
  };

  const setStopping = (convId: string, on: boolean) => {
    if (get().stopping.has(convId) === on) return;
    const stopping = new Set(get().stopping);
    if (on) stopping.add(convId);
    else stopping.delete(convId);
    set({ stopping });
  };

  const forgetStop = (convId: string) => {
    stops.delete(convId);
    setStopping(convId, false);
  };

  /** What ends the run or the question of this conversation. None while the server has not said which run it is. */
  const stopRequest = (convId: string) => {
    const threadId = find(convId)?.threadId;
    const turn = atWork.get(convId);
    const runId = turn ? turn.runId : openIn(convId)?.question?.runId;
    if (runId) return () => terminateRun(runId);
    const isOfThread = turn ? !!turn.agentId : !get().runningConversationIds.has(convId);
    return threadId && isOfThread ? () => terminateThread(threadId) : null;
  };

  /** Sends the stop that the person asked for, as soon as there is a run to stop. */
  const sendStop = async (convId: string) => {
    const mine = stops.get(convId);
    const request = mine && !mine.sent ? stopRequest(convId) : null;
    if (!mine || !request) return;
    mine.sent = true;
    try {
      const answer = await request();
      if (stops.get(convId) !== mine) return;
      const asks = !get().runningConversationIds.has(convId) && !!openIn(convId);
      const isShown = showStop(answer, asks, {
        onStopped: () => leave(convId, 'This was stopped.'),
        onLeave: (reason) => leave(convId, reason),
        onMessage: (text, failed) => say(convId, text, failed),
      });
      if (isShown) forgetStop(convId);
    } catch (err) {
      if (stops.get(convId) !== mine) return;
      forgetStop(convId);
      say(convId, (err as Error).message, true);
    }
  };

  const stop = (convId: string) => {
    stops.set(convId, { sent: false });
    setStopping(convId, true);
    return sendStop(convId);
  };

  return { find, patch, add, save, turnOf, ask, close, leave, watch, stop, sendStop, setStopping, forgetStop };
}

/** Shows the run of this conversation as the one that is at work. */
export const shownRun = (convId: string, startedAt = atWork.get(convId)?.startedAt ?? null) => ({
  ...IDLE, ...atWork.get(convId)?.progress, running: true, runStartedAt: startedAt, runningConversationId: convId,
});

/** A run begins in this conversation. It is shown, unless the run on the screen is another one. */
export function beginRun(get: Get, set: Set, convId: string, startedAt = Date.now()): void {
  const { activeConversationId, runningConversationId } = get();
  const isBehind = convId !== activeConversationId && !!runningConversationId && runningConversationId === activeConversationId;
  set({
    ...(isBehind ? {} : { ...shownRun(convId, startedAt), completionData: null, notice: null }),
    runningConversationIds: new Set(get().runningConversationIds).add(convId),
  });
}

/** Ends the answer of a workflow that was cut off at its step limit (`_CUT_OFF` in the backend). */
const RESULTS_ABOVE = 'Partial results from completed agents are included above.';

/** The answer of a run, with the results it speaks of. Those came before it, and nobody else keeps them. */
function withResults(response: string, results: string[]): string {
  if (!response.includes(RESULTS_ABOVE)) return response;
  if (results.length > 0) return [...results, response].join('\n\n');
  return response.replace(` ${RESULTS_ABOVE}`, '');
}

/** What the store does with the events of a run, wherever the run was started. */
export function turnHandlers(get: Get, set: Set, turn: Turn) {
  const { find, patch, add, save, turnOf, ask, close, sendStop, setStopping, forgetStop } = conversationsOf(get, set);
  const { convId } = turn;
  let over = false;
  const results: string[] = [];
  turn.startedAt ??= Date.now();
  atWork.set(convId, turn);
  /** Not after the person has signed out, the conversation was deleted or the turn has ended. */
  const isWanted = () => atWork.get(convId) === turn;

  const end = (isLost = false) => {
    atWork.delete(convId);
    // A stop that was not answered yet can still end the question.
    if (openQuestionIn(find(convId)?.messages ?? [])) setStopping(convId, false);
    else forgetStop(convId);
    const ids = new Set(get().runningConversationIds);
    ids.delete(convId);
    set({ ...(get().runningConversationId === convId ? IDLE : {}), runningConversationIds: ids });
    patch(convId, (c) => (c.activeRunId === turn.runId ? { activeRunId: undefined } : {}));
    // After a reload the server can say how a lost run goes on.
    if (turn.runId && !isLost) clearActiveRun(turn.runId);
  };

  /** Another conversation can have taken the place of this one on the screen: then it is shown on the way back. */
  const showProgress = (event: SSEEvent) => {
    const progress = (turn.progress ??= NO_PROGRESS);
    const { activePlans, activeAgents, activeTrajectory, activeRoutingSteps, activeDocumentProgress } = progress;
    const show = (change: Partial<RunProgress>) => {
      turn.progress = { ...(turn.progress ?? progress), ...change };
      if (get().runningConversationId === convId) set(change);
    };
    if (activeDocumentProgress && !event.type.startsWith('doc_')) show({ activeDocumentProgress: null });
    const agent = typeof event.node === 'string' ? event.node : '';
    if (agent && ['chunk', 'status', 'plan_progress'].includes(event.type) && !activeAgents.includes(agent)) {
      show({ activeAgents: [...activeAgents, agent] });
    }

    if (event.type === 'status' && event.label && typeof event.label === 'string') {
      show({ activeStatus: event.label });
    } else if (event.type === 'plan_progress') {
      show({ activePlans: plansAfter(activePlans, event.steps, agent) });
    } else if (event.type === 'tool_call' && event.name) {
      turn.tools = (turn.tools ?? 0) + 1;
    } else if (event.type === 'chunk' && event.node) {
      const steps = activeTrajectory.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
      if (!steps.some((s) => s.node === event.node)) steps.push({ node: event.node, status: 'active' });
      show({ activeNodeName: event.node, activeTrajectory: steps });
    } else if (event.type === 'routing_step' && event.step && event.detail) {
      const steps = activeRoutingSteps.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
      show({
        activeRoutingSteps: [...steps, {
          step: event.step,
          detail: event.detail,
          stepNumber: event.step_number ?? steps.length + 1,
          totalSteps: event.total_steps ?? 3,
          status: 'active',
        }],
      });
    } else if (event.type === 'doc_progress' && event.filename) {
      show({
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
    } else if (event.type === 'doc_done' && activeDocumentProgress) {
      show({ activeDocumentProgress: { ...activeDocumentProgress, done: true, progress: 1 } });
    }
  };

  /** What comes of a turn takes the place of its question: they are saved in one record. */
  const result = (role: 'assistant' | 'system', content: string, more: Partial<ChatMessage> = {}) => {
    const { questionId } = turn;
    if (questionId) patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== questionId) }));
    turn.questionId = undefined;
    return add(convId, role, content, more);
  };

  const reportFailure = (content: string, type: 'error' | 'terminated', metadata: Record<string, unknown> = {}) => {
    result('system', content);
    void save(turn, { response: content, message_type: type, metadata });
  };

  /**
   * The server did not take the text: an answer, or a request while a question is open. What was sent goes
   * back into the box, and the question that is open now takes the place of the old one.
   */
  const refuse = (reason: { message?: string; question?: QuestionFields }) => {
    const { answers } = turn;
    const typed = answers ? answers.typed : turn.query;
    const messageId = answers ? answers.messageId : turn.messageId;
    patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== messageId) }));
    if (turn.recordId) void save(turn, { message_type: 'withdrawn' });
    const text = typed ? keptText(typed, reason) : '';
    const isGone = isConversationGone(reason);
    set({
      ...(text || turn.attachments?.length
        ? { returned: { conversationId: convId, text, attachments: turn.attachments ?? [] } }
        : {}),
      notice: {
        conversationId: convId,
        text: `${reason.message || 'This was not sent.'}${isGone ? ' Send your text again to begin a new one here.' : ''}`,
        failed: true,
      },
    });

    if (isGone) {
      patch(convId, () => ({ threadId: undefined }));
      // Not the same refusal again after a reload.
      updateConversation(convId, { thread_id: '' })?.catch(() => {});
      const open = openQuestionIn(find(convId)?.messages ?? []);
      if (open) close(convId, open, CONVERSATION_GONE);
      return;
    }

    if (!isQuestionOutdated(reason)) return;
    const next = afterRefusal(null, reason);
    const old = answers?.question ?? openQuestionIn(find(convId)?.messages ?? []);
    if (next) {
      const { agentId, workflowId } = turn;
      const asked = old ? turnOf(convId, old) : { convId };
      // The refusal of a question for a reviewer does not say what is asked.
      const fields = next.forReviewer && !reason.question
        ? { interrupt_prompt: 'This waits for a reviewer.', notification_channel: 'approvals_page' }
        : reason.question ?? {};
      ask({ ...asked, agentId, workflowId }, fields, next);
    } else if (old) {
      close(convId, old, reason.message || 'This question is not open any more.');
    }
  };

  const finish = (event: SSEEvent) => {
    const response = withResults(event.response || '', results);
    const { activeTrajectory, expectedDuration } = get();
    const onScreen = get().runningConversationId === convId;
    const name = event.workflow_name || turn.name;
    const actualDuration = Date.now() - turn.startedAt!;
    const summary = runSummary(turn.progress?.activePlans ?? [], turn.tools ?? 0, actualDuration);
    const message = result('assistant', response, {
      workflowName: name,
      runSummary: summary,
      attachments: event.attachments?.length ? event.attachments : undefined,
    });
    // The line at the answer says it already.
    if (onScreen && !summary) {
      set({ completionData: { actualDuration, stepsCount: activeTrajectory.length, expectedDuration } });
    }
    void save(turn, {
      response, workflow_name: name, message_type: 'exchange',
      metadata: { response_attachments: event.attachments ?? [], run_summary: summary },
    });

    const pathTaken = event.path_taken || (onScreen ? activeTrajectory.map((s) => s.node) : []);
    if (turn.agentId || pathTaken.length === 0) return;
    const show = (evaluation: AgentEvaluation) =>
      set({ evaluations: { ...get().evaluations, [message.id]: evaluation } });
    show({ threadId: '', traceId: event.trace_id || null, overallScore: null, dimensions: [], pathTaken, status: 'pending' });
    const threadId = find(convId)?.threadId;
    if (threadId) pollEvaluation(threadId).then((result) => result && find(convId) && show(result)).catch(() => {});
  };

  const isRefusal = (reason: SSEEvent | Error) => {
    if (isQuestionOutdated(reason) || (!turn.runId && isTurnedAway(reason))) return true;
    if (!turn.answers || turn.answers.queued) return false;
    // Without a message nothing was answered, so nothing can have been taken.
    return !turn.answers.messageId || isNotTaken(reason);
  };

  const onEvent = (event: SSEEvent) => {
    if (over || !isWanted()) return;
    over = isLastEvent(event.type);
    handle(event);
    if (over) end();
  };

  const handle = (event: SSEEvent) => {
    showProgress(event);
    if (event.type === 'chunk' && event.content && event.node !== '__system__') results.push(event.content);

    // The server reads the files of an answer before it looks whether the question is still open.
    if (turn.answers && !['error', 'thread_id', 'doc_progress', 'doc_done'].includes(event.type)) {
      turn.answers = undefined;
      if (!turn.recordId && !over) void save(turn, { response: '', message_type: 'pending' });
    }

    if (event.type === 'thread_id' && event.thread_id) {
      const { thread_id } = event;
      if (find(convId)?.threadId !== thread_id) {
        patch(convId, () => ({ threadId: thread_id }));
        updateConversation(convId, { thread_id }).catch(() => {});
      }
      void sendStop(convId);
    } else if (event.type === 'interrupt' || event.type === 'guard_pending') {
      ask(turn, event);
    } else if (event.type === 'done') {
      finish(event);
    } else if (event.type === 'error') {
      if (isRefusal(event)) {
        refuse(event);
        return;
      }
      const detail = event.message || 'An unexpected error occurred';
      reportFailure(`Error: ${detail}`, 'error', { error: detail });
    } else if (event.type === 'terminated') {
      reportFailure(
        event.message || 'This was stopped before it ended. An action that was at work may already be partly done.',
        'terminated',
      );
    }
  };

  /** For a request that failed and for a stream that cannot be read any more. */
  const onError = (err: Error) => {
    if (over || !isWanted()) return;
    over = true;
    // After a reload the server can say how the run goes on, and until then nothing else is saved.
    const canAskLater = !!turn.runId && !isRefused(err);
    const text = turn.isSent && isLost(err) ? LOST_REQUEST : `Error: ${err.message}`;
    if (isRefusal(err)) refuse(err);
    else if (canAskLater) add(convId, 'system', `Error: ${err.message}`);
    else reportFailure(text, 'error', { error: err.message });
    end(canAskLater);
  };

  const onDone = () => {
    if (!isWanted()) return;
    if (!over) {
      over = true;
      if (turn.runId) add(convId, 'system', `${NO_LAST_EVENT} Reload the page to see how it goes on.`);
      else reportFailure(NO_LAST_EVENT, 'error', { error: 'no_terminal_event' });
      end(!!turn.runId);
      return;
    }
    end();
  };

  return { onEvent, onError, onDone, isWanted };
}
