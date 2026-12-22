import type { ChatMessage, Conversation } from '../types/chat';
import type { Attachment, QuestionFields, SSEEvent } from '../types/execution';
import type { AgentEvaluation } from '../types/evaluation';
import type { ChatStore } from './chatStore';
import { closeQuestion, fetchMessages, updateConversation, type MessageRecord } from '../api/history';
import { pollEvaluation } from '../api/evaluations';
import { fetchWorkflowAvgDuration } from '../api/observability';
import { terminateThread } from '../api/chat';
import { askForRun } from '../api/askForRun';
import { followRun, terminateRun, type StartRunResponse } from '../api/runs';
import type { Connection } from '../api/sse';
import { untilReached } from '../api/untilReached';
import { waitForReviewer } from '../api/waitForReviewer';
import { isConversationGone, isRefused, mayHaveBegun, CONVERSATION_GONE, LOST_REQUEST } from '../utils/failedRequest';
import { afterRefusal, isLastEvent, isQuestionOutdated, keptText, questionOf, type Question } from '../utils/runQuestions';
import { filesAfter } from '../utils/filesAfter';
import { plansAfter } from '../utils/runProgress';
import { showStop } from '../utils/stopOutcome';
import { useApprovalStore } from './approvalStore';
import { sendStop as sendUntilAnswered } from './unsentStops';
import type { RunConnection } from '../components/shared/LostConnection';
import { givenBack, merged, planIdOf, proposed, runOf, shownFields } from './storedRows';

type Get = () => ChatStore;
type Set = (partial: Partial<ChatStore>) => void;

/** A text that was sent, and the row of the server in which everything that comes of it is kept. */
export interface Turn {
  convId: string;
  /** The text of the person. None when the open question is only asked for again. */
  query?: string;
  recordId?: string;
  attachments?: Attachment[];
  runId?: string;
  /** Of this press of Send. The server starts one run for it at most. */
  requestId?: string;
  startedAt?: number;
  /** What its events come through. Each run has its own. */
  stream?: AbortController;
  /** Exactly one of them answers. */
  workflowId?: string;
  agentId?: string;
  /** Of that workflow or agent. */
  name?: string;
  /** The message with the question that this turn has asked last, or with the proposal that it is about. */
  questionId?: string;
  /** The message with the text. It goes when the server does not take it. */
  messageId?: string;
  /** What goes back into the box then. None after a click on a button. */
  typed?: string;
  /** The question that this answers. */
  question?: ChatMessage;
  /** Whether it is about a proposed workflow. The server keeps it in the row of the proposal. */
  isOfProposal?: boolean;
  /** How far it is, also while another run is on the screen. */
  progress?: RunProgress;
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
  connection: 'open',
  isQueued: false,
} satisfies Partial<ChatStore>;

type RunProgress = Pick<ChatStore, keyof typeof NO_PROGRESS>;

/** No run is shown. */
export const IDLE = {
  running: false,
  runStartedAt: null,
  runningConversationId: null,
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

/** The runs that were followed on this page. One that could not be read is not opened by itself again. */
const known = new Set<string>();
export const isKnownRun = (runId: string) => known.has(runId);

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
  else {
    stops.clear();
    known.clear();
    givenBack.clear();
  }
}

/** The last message that counts: one that was not started changes nothing. */
const lastOf = (messages: ChatMessage[]) => messages.filter((m) => !m.notStarted).pop();

/** The message whose question waits for an answer in this conversation. */
export function openQuestionIn(messages: ChatMessage[]): ChatMessage | null {
  const last = lastOf(messages);
  return last?.role === 'interrupt' && !last.closedReason ? last : null;
}

/** The workflow that waits to be chosen in this conversation. */
export function openProposalIn(messages: ChatMessage[]): ChatMessage | null {
  const last = lastOf(messages);
  return last?.proposal ? last : null;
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
    const known = !!before?.question && before.question.id === question.id && before.question.runId === question.runId;
    if (before) {
      if (known) message.question = { ...question, state: before.question!.state };
      patch(turn.convId, (c) => ({ messages: c.messages.map((m) => (m.id === message.id ? message : m)) }));
    } else {
      patch(turn.convId, (c) => ({ messages: [...c.messages, message] }));
    }
    turn.questionId = message.id;
    if (known) return;
    if (question.forReviewer && question.runId) watch(turn.convId, question.runId);
    else stopWatching(turn.convId);
  };

  /** Nothing waits for an answer to this question any more. It stays in the conversation, with the reason. */
  const markClosed = (convId: string, question: ChatMessage, closedReason: string) =>
    patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === question.id ? { ...m, closedReason } : m)) }));

  /** Tells the server something until it has heard it, unless it refuses. Then something can be at work on it already. */
  const tell = (convId: string, request: () => Promise<unknown>) => {
    untilReached(request, () => !!find(convId)).catch((err) => {
      if ((err as { status?: number }).status === 409) void showWork(convId);
    });
  };

  /** The same, decided here: the server keeps it, so that it is closed after a reload and on every page. */
  const close = (convId: string, question: ChatMessage, reason: string) => {
    markClosed(convId, question, reason);
    const { recordId } = question;
    if (recordId) tell(convId, () => closeQuestion(convId, recordId, reason));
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
  const watch = (convId: string, runId: string) => {
    if (watches.get(convId)?.runId === runId) return;
    stopWatching(convId);
    known.add(runId);
    // For who answers, and for the arguments: those are not stored with the conversation.
    void useApprovalStore.getState().fetchApprovals();

    let handlers: ReturnType<typeof turnHandlers> | undefined;
    const asked = (): Turn => {
      const question = openIn(convId);
      return { convId, ...(question ? turnOf(convId, question) : {}), runId };
    };
    const begin = () => {
      const turn = asked();
      beginRun(get, set, convId);
      const begun = turnHandlers(get, set, turn);
      begun.onConnection('open');
      return begun;
    };
    const controller = waitForReviewer(runId, {
      onEvent: (event) => {
        handlers ??= begin();
        if (isLastEvent(event.type) && watches.get(convId)?.runId === runId) watches.delete(convId);
        handlers.onEvent(event as unknown as SSEEvent);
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
        // It may be over already, with its events gone.
        if (state !== 'waiting') void showIfOver(asked(), () => !handlers && watches.get(convId)?.runId === runId);
      },
      onConnection: (connection) => handlers?.onConnection(connection),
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
    if (runId) return () => sendUntilAnswered(() => terminateRun(runId));
    return threadId && !get().runningConversationIds.has(convId) ? () => terminateThread(threadId) : null;
  };

  /** Sends the stop that the person asked for, as soon as there is a run to stop. */
  const sendStop = async (convId: string) => {
    const mine = stops.get(convId);
    const request = mine && !mine.sent ? stopRequest(convId) : null;
    if (!mine || !request) return;
    mine.sent = true;
    try {
      const answer = await request();
      if (!answer || stops.get(convId) !== mine) return;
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

  /** Nothing is at work in this conversation any more. */
  const endRun = (convId: string, keepSteps = false) => {
    const { activeRoutingSteps, runningConversationId, runningConversationIds } = get();
    const ids = new Set(runningConversationIds);
    ids.delete(convId);
    forgetStop(convId);
    if (runningConversationId === convId) set(keepSteps ? { ...IDLE, activeRoutingSteps } : IDLE);
    set({ runningConversationIds: ids });
    patch(convId, () => ({ runningRunId: undefined }));
  };

  /** Follows the run of this turn from its first event on, so that the steps, the plan and the count of tools are whole. */
  const follow = (turn: Turn, { onEvent, onError, onConnection }: ReturnType<typeof turnHandlers>) => {
    const { convId, workflowId } = turn;
    void sendStop(convId);
    known.add(turn.runId!);
    turn.stream = followRun<SSEEvent>(turn.runId!, onEvent, onError, undefined, undefined, onConnection);
    if (!workflowId) return;
    fetchWorkflowAvgDuration(workflowId).then((result) => {
      if (result.avg_duration_ms && get().runningConversationId === convId) set({ expectedDuration: result.avg_duration_ms * 1.15 });
    }).catch(() => {});
  };

  /** Shows the latest rows of a conversation, and follows the run that is at work on one of them, whoever has started it. */
  const showRows = (convId: string, rows: MessageRecord[]) => {
    patch(convId, (c) => ({ messages: merged(c.messages, rows), planId: c.planId ?? planIdOf(rows) }));
    if (isBusy(convId)) return;
    const question = openIn(convId)?.question;
    if (question?.forReviewer && question.runId) watch(convId, question.runId);
    else stopWatching(convId);

    const row = [...rows].reverse().find((r) => r.message_type === 'pending' && runOf(r));
    if (!row) return;
    const { query_attachments, workflow_id, agent_id, started_at } = (row.metadata ?? {}) as Record<string, never>;
    const messages = find(convId)?.messages ?? [];
    const at = messages.findIndex((m) => m.recordId === row.id && m.role === 'user');
    const turn: Turn = {
      messageId: messages[at]?.id,
      // What goes back into the box when the run is refused. An answer can be the press of a button.
      typed: openQuestionIn(messages.slice(0, Math.max(at, 0))) ? undefined : row.query,
      convId, recordId: row.id, runId: runOf(row), query: row.query, attachments: query_attachments,
      workflowId: workflow_id ?? undefined, agentId: agent_id ?? undefined,
      // The clock of the server can be ahead.
      startedAt: Math.min(Date.parse(started_at) || Date.now(), Date.now()),
    };
    beginRun(get, set, convId, turn.startedAt);
    follow(turn, turnHandlers(get, set, turn));
  };

  const readRows = (convId: string, isWanted: () => boolean) =>
    untilReached(async () => (await fetchMessages(convId, 5, 0)).messages, isWanted);

  /** Follows what is at work here and this page does not know, for example from another device. The notice stays beside it. */
  const showWork = async (convId: string) => {
    const rows = await readRows(convId, () => !!find(convId) && !isBusy(convId)).catch(() => null);
    if (!rows) return;
    const { notice } = get();
    showRows(convId, rows);
    set({ notice });
  };

  /** Shows what came of a run that has ended while nobody could see it. Its events are kept only for an hour, its row stays. */
  const showIfOver = async (
    { convId, recordId, runId }: Turn, isWanted: () => boolean, refuse?: ReturnType<typeof turnHandlers>['refuse'],
  ) => {
    if (!recordId) return;
    const rows = await readRows(convId, isWanted).catch(() => null);
    const row = rows?.find((r) => r.id === recordId);
    if (!rows || !row || runOf(row) === runId) return;
    if (refuse && row.message_type === 'withdrawn') {
      refuse({ message: row.metadata?.error as string | undefined });
      return;
    }
    dropRuns(convId);
    endRun(convId);
    showRows(convId, rows);
  };

  /** Asks the server for the run of this turn. The server keeps the turn, and this only follows it. */
  const start = async (turn: Turn, handlers: ReturnType<typeof turnHandlers>, request: () => Promise<{ run_id: string }>) => {
    const { convId, messageId } = turn;
    let wasLost = false;
    try {
      const run = await askForRun((requestId) => {
        turn.requestId = requestId;
        return request();
      }, handlers.isWanted, () => {
        wasLost = true;
        handlers.show({ connection: 'unsent' });
      });
      if (!run || !handlers.isWanted()) return;
      turn.runId = run.run_id;
      turn.recordId = run.message_id ?? turn.recordId;
      patch(convId, (c) => ({
        threadId: run.thread_id ?? c.threadId,
        messages: c.messages.map((m) => (m.id === messageId ? { ...m, recordId: turn.recordId } : m)),
      }));
      follow(turn, handlers);
      // It can be over, with its events gone.
      if (wasLost) void showIfOver(turn, handlers.isWanted, handlers.refuse);
    } catch (err) {
      if (!handlers.isWanted()) return;
      if (mayHaveBegun(err)) {
        handlers.fail(LOST_REQUEST);
        return;
      }
      handlers.refuse(err as Error);
      if (!wasLost && (err as { status?: number }).status === 409 && !isQuestionOutdated(err)) await showWork(convId);
    }
  };

  return { find, patch, add, turnOf, ask, markClosed, close, tell, leave, watch, stop, sendStop, setStopping, forgetStop, endRun, showRows, showIfOver, start };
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

/** Ends the answer of a workflow that was cut off at its step limit (PARTIAL_RESULTS in turn_results.py of the backend). */
const RESULTS_ABOVE = 'Partial results from completed agents are included above.';

/** The answer of a run, with the results it speaks of, as the server keeps it. */
function withResults({ response = '', partial_results }: SSEEvent, results: string[]): string {
  if (!partial_results) return response;
  return results.length > 0 ? [...results, response].join('\n\n') : response.replace(` ${RESULTS_ABOVE}`, '');
}

/** What the store does with the events of a run, wherever the run was started. */
export function turnHandlers(get: Get, set: Set, turn: Turn) {
  const { find, patch, add, turnOf, ask, markClosed, close, sendStop, setStopping, forgetStop, showIfOver } = conversationsOf(get, set);
  const { convId } = turn;
  let over = false;
  let hasConnected = false;
  let hasBegun = false;
  const results: string[] = [];
  turn.startedAt ??= Date.now();
  atWork.set(convId, turn);
  /** Not after the person has signed out, the conversation was deleted or the turn has ended. */
  const isWanted = () => atWork.get(convId) === turn;

  const end = () => {
    over = true;
    atWork.delete(convId);
    // A stop that was not answered yet can still end the question.
    if (openQuestionIn(find(convId)?.messages ?? [])) setStopping(convId, false);
    else forgetStop(convId);
    const ids = new Set(get().runningConversationIds);
    ids.delete(convId);
    set({ ...(get().runningConversationId === convId ? IDLE : {}), runningConversationIds: ids });
    patch(convId, () => ({ runningRunId: undefined }));
  };

  /** Another conversation can have taken the place of this one on the screen: then it is shown on the way back. */
  const show = (change: Partial<RunProgress>) => {
    turn.progress = { ...(turn.progress ?? NO_PROGRESS), ...change };
    if (get().runningConversationId === convId) set(change);
  };

  const showProgress = (event: SSEEvent) => {
    const { activePlans, activeAgents, activeTrajectory, activeRoutingSteps, activeDocumentProgress } = turn.progress ?? NO_PROGRESS as RunProgress;
    if (activeDocumentProgress && !event.type.startsWith('doc_')) show({ activeDocumentProgress: null });
    const agent = typeof event.node === 'string' ? event.node : '';
    if (agent && ['chunk', 'status', 'plan_progress'].includes(event.type) && !activeAgents.includes(agent)) {
      show({ activeAgents: [...activeAgents, agent] });
    }

    if (event.type === 'status' && event.label && typeof event.label === 'string') {
      show({ activeStatus: event.label });
    } else if (event.type === 'plan_progress') {
      show({ activePlans: plansAfter(activePlans, event.steps, agent) });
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
    } else if (event.type === 'doc_progress' || event.type === 'doc_done') {
      show({
        activeDocumentProgress: filesAfter(activeDocumentProgress ?? [], event.type, {
          index: event.index,
          filename: event.filename ?? '',
          step: event.step ?? 'processing',
          progress: event.progress ?? 0,
          page: event.page,
          totalPages: event.total_pages,
          method: event.method,
          done: false,
        }),
      });
    }
  };

  /** What comes of a turn takes the place of its question: the server keeps them in one row. */
  const result = (role: 'assistant' | 'system', content: string, more: Partial<ChatMessage> = {}) => {
    const { questionId } = turn;
    if (questionId) patch(convId, (c) => ({ messages: c.messages.filter((m) => m.id !== questionId) }));
    turn.questionId = undefined;
    return add(convId, role, content, { ...more, recordId: turn.recordId });
  };

  /** Nothing can be shown of this run any more. */
  const fail = (text: string) => {
    if (!isWanted()) return;
    result('system', text);
    end();
  };

  /**
   * The server did not take the text: an answer, or a request while a question is open. What was sent goes
   * back into the box, and the question that is open now takes the place of the old one.
   */
  const refuse = (reason: { message?: string; question?: QuestionFields }) => {
    const { typed, question, messageId, questionId, isOfProposal, runId } = turn;
    end();
    // Before its run began, a proposal is still there to choose from.
    const isBack = isOfProposal && !runId;
    if (!isBack) {
      const gone = [messageId, isOfProposal && questionId];
      patch(convId, (c) => ({ messages: c.messages.filter((m) => !gone.includes(m.id)) }));
      if (turn.recordId) givenBack.add(turn.recordId);
    }
    const isReturned = !!messageId && !isBack;
    const text = typed && isReturned ? keptText(typed, reason) : '';
    const isGone = isConversationGone(reason);
    set({
      ...(text || (turn.attachments?.length && isReturned)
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
    const old = question ?? openQuestionIn(find(convId)?.messages ?? []);
    if (next) {
      const { agentId, workflowId } = turn;
      const asked = old ? turnOf(convId, old) : { convId };
      // The refusal of a question for a reviewer does not say what is asked.
      const fields = next.forReviewer && !reason.question
        ? { interrupt_prompt: 'This waits for a reviewer.', notification_channel: 'approvals_page' }
        : reason.question ?? {};
      ask({ ...asked, agentId, workflowId }, fields, next);
    } else if (old) {
      // The server has closed it too.
      markClosed(convId, old, reason.message || 'This question is not open any more.');
    }
  };

  const finish = (event: SSEEvent) => {
    const response = withResults(event, results);
    const { activeTrajectory, expectedDuration } = get();
    const onScreen = get().runningConversationId === convId;
    const name = event.workflow_name || turn.name;
    const actualDuration = Date.now() - turn.startedAt!;
    const message = result('assistant', response, {
      workflowName: name,
      runSummary: event.run_summary,
      attachments: event.attachments?.length ? event.attachments : undefined,
    });
    // The line at the answer says it already.
    if (onScreen && !event.run_summary) {
      set({ completionData: { actualDuration, stepsCount: activeTrajectory.length, expectedDuration } });
    }
    const pathTaken = event.path_taken || (onScreen ? activeTrajectory.map((s) => s.node) : []);
    if (turn.agentId || pathTaken.length === 0) return;
    const show = (evaluation: AgentEvaluation) =>
      set({ evaluations: { ...get().evaluations, [message.id]: evaluation } });
    show({ threadId: '', traceId: event.trace_id || null, overallScore: null, dimensions: [], pathTaken, status: 'pending' });
    const threadId = find(convId)?.threadId;
    if (threadId) pollEvaluation(threadId).then((result) => result && find(convId) && show(result)).catch(() => {});
  };

  const onEvent = (event: SSEEvent) => {
    if (over || !isWanted()) return;
    if (!hasBegun) {
      hasBegun = true;
      show({ isQueued: false });
    }
    handle(event);
    if (isLastEvent(event.type) && !over) end();
  };

  const handle = (event: SSEEvent) => {
    showProgress(event);
    if (event.type === 'chunk' && event.content && event.node !== '__system__') results.push(event.content);
    const attachments = event.attachments?.length ? event.attachments : undefined;

    if (event.type === 'routing_step' && event.workflow_name) {
      turn.name = event.workflow_name;
    } else if (event.type === 'thread_id' && event.thread_id) {
      const { thread_id } = event;
      patch(convId, () => ({ threadId: thread_id }));
    } else if (event.type === 'interrupt' || event.type === 'guard_pending') {
      ask(turn, event);
    } else if (event.type === 'done') {
      finish(event);
    } else if (event.type === 'route_proposal') {
      const { content, ...proposal } = proposed(event);
      result('system', content, proposal);
    } else if (event.type === 'error') {
      // A question that is out of date has an error of its own. A turn without a text only asks, so nothing is lost.
      if (event.refused || isQuestionOutdated(event) || (turn.question && !turn.query)) refuse(event);
      else result('system', `Error: ${event.message || 'An unexpected error occurred'}`, { attachments });
    } else if (event.type === 'terminated') {
      result('system', event.message || 'This was stopped before it ended. An action that was at work may already be partly done.', { attachments });
    }
  };

  /** The events cannot be read: the server refuses them, or the page has a fault. */
  const onError = (err: Error) => {
    const tell = () => fail(`Error: ${err.message}`);
    if (isRefused(err)) void showIfOver(turn, isWanted, refuse).then(tell);
    else tell();
  };

  const onConnection = (connection: Connection) => {
    if (over || !isWanted()) return;
    show({ connection, ...(connection === 'open' && !hasBegun ? { isQueued: true } : {}) });
    if (connection === 'open' && hasConnected) void showIfOver(turn, isWanted, refuse);
    hasConnected = true;
  };

  return { onEvent, onError, onConnection, isWanted, show, refuse, fail };
}
