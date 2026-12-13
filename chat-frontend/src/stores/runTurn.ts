import type { ChatMessage, Conversation } from '../types/chat';
import type { Attachment, QuestionFields, SSEEvent } from '../types/execution';
import type { AgentEvaluation } from '../types/evaluation';
import type { ChatStore } from './chatStore';
import { saveMessage, updateConversation, updateMessage } from '../api/history';
import { pollEvaluation } from '../api/evaluations';
import { afterRefusal, isLastEvent, isQuestionOutdated, keptText, questionOf, type Question } from '../utils/runQuestions';
import { clearActiveRun, updatePersistedRunProgress } from './activeRun';
import { useApprovalStore } from './approvalStore';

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
}

/** No run is shown. */
export const IDLE = {
  running: false,
  runStartedAt: null,
  runningConversationId: null,
  controller: null,
  streamingContent: '',
  activeNodeName: null,
  activeThinking: [],
  activeToolCalls: [],
  activeTrajectory: [],
  activeRoutingSteps: [],
  activeDocumentProgress: null,
} satisfies Partial<ChatStore>;

export function generateMsgId(): string {
  return `msg-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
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
    const saving = turn.saving ? turn.saving.then(() => write(turn, full)) : write(turn, full);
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

    const saved = savedQuestion(message, fields.thread_id ?? find(turn.convId)?.threadId);
    void save(turn, { response: message.content, message_type: 'clarifier', metadata: saved }).then(() => {
      const { recordId } = turn;
      if (recordId === message.recordId) return;
      patch(turn.convId, (c) => ({ messages: c.messages.map((m) => (m.id === message.id ? { ...m, recordId } : m)) }));
    });
    if (question.forReviewer) void useApprovalStore.getState().fetchApprovals();
  };

  /** Nothing waits for an answer to this question any more. It stays in the conversation, with the reason. */
  const close = (convId: string, question: ChatMessage, closedReason: string) => {
    const closed = { ...question, closedReason };
    patch(convId, (c) => ({ messages: c.messages.map((m) => (m.id === question.id ? { ...m, closedReason } : m)) }));
    const turn = turnOf(convId, question);
    if (turn.recordId) void save(turn, { metadata: savedQuestion(closed, find(convId)?.threadId) });
  };

  return { find, patch, add, save, turnOf, ask, close };
}

/** Shows the run of a turn as the one that is at work. */
export function beginRun(get: Get, set: Set, convId: string, startedAt = Date.now()): void {
  set({
    ...IDLE,
    running: true,
    runStartedAt: startedAt,
    runningConversationId: convId,
    completionData: null,
    notice: null,
    runningConversationIds: new Set(get().runningConversationIds).add(convId),
  });
}

/** What the store does with the events of a run, wherever the run was started. */
export function turnHandlers(get: Get, set: Set, turn: Turn) {
  const { find, patch, add, save, turnOf, ask, close } = conversationsOf(get, set);
  const { convId } = turn;
  const who = turn.agentId ? 'agent' : 'workflow';
  let over = false;

  const end = () => {
    const ids = new Set(get().runningConversationIds);
    ids.delete(convId);
    set({ ...(get().runningConversationId === convId ? IDLE : {}), runningConversationIds: ids });
    patch(convId, (c) => (c.activeRunId === turn.runId ? { activeRunId: undefined } : {}));
    if (turn.runId) clearActiveRun(turn.runId);
  };

  /** Steps and thoughts. Another conversation can have taken their place on the screen. */
  const showProgress = (event: SSEEvent) => {
    if (get().runningConversationId !== convId) return;
    const { activeThinking, activeToolCalls, activeTrajectory, activeRoutingSteps, activeDocumentProgress } = get();

    if (event.type === 'thinking' && event.content) {
      set({ activeThinking: [...activeThinking, event.content] });
    } else if (event.type === 'tool_call' && event.name) {
      const { name } = event;
      set({
        activeToolCalls: [...activeToolCalls, name],
        activeTrajectory: activeTrajectory.map((step, i) =>
          i === activeTrajectory.length - 1 ? { ...step, tools: [...step.tools, name] } : step),
      });
    } else if (event.type === 'chunk' && event.node) {
      const steps = activeTrajectory.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
      if (!steps.some((s) => s.node === event.node)) steps.push({ node: event.node, status: 'active', tools: [] });
      set({ activeNodeName: event.node, activeTrajectory: steps });
      if (turn.runId) updatePersistedRunProgress(turn.runId, event.node, steps);
    } else if (event.type === 'routing_step' && event.step && event.detail) {
      const steps = activeRoutingSteps.map((s) => (s.status === 'active' ? { ...s, status: 'completed' as const } : s));
      set({
        activeRoutingSteps: [...steps, {
          step: event.step,
          detail: event.detail,
          stepNumber: event.step_number ?? steps.length + 1,
          totalSteps: event.total_steps ?? 3,
          status: 'active',
        }],
      });
    } else if (event.type === 'doc_progress' && event.filename) {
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
    } else if (event.type === 'doc_done' && activeDocumentProgress) {
      set({ activeDocumentProgress: { ...activeDocumentProgress, done: true, progress: 1 } });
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
    set({
      ...(text || turn.attachments?.length
        ? { returned: { conversationId: convId, text, attachments: turn.attachments ?? [] } }
        : {}),
      notice: { conversationId: convId, text: reason.message || 'This was not sent.', failed: true },
    });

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
    const response = event.response || '';
    const { runStartedAt, activeTrajectory, expectedDuration } = get();
    const onScreen = get().runningConversationId === convId;
    const name = event.workflow_name || turn.name;
    const message = result('assistant', response, {
      workflowName: name,
      attachments: event.attachments?.length ? event.attachments : undefined,
    });
    if (onScreen) {
      set({
        completionData: {
          actualDuration: runStartedAt ? Date.now() - runStartedAt : 0, stepsCount: activeTrajectory.length, expectedDuration,
        },
      });
    }
    void save(turn, {
      response, workflow_name: name, message_type: 'exchange', metadata: { response_attachments: event.attachments ?? [] },
    });

    const pathTaken = event.path_taken || (onScreen ? activeTrajectory.map((s) => s.node) : []);
    if (turn.agentId || pathTaken.length === 0) return;
    const show = (evaluation: AgentEvaluation) =>
      set({ evaluations: { ...get().evaluations, [message.id]: evaluation } });
    show({ threadId: '', traceId: event.trace_id || null, overallScore: null, dimensions: [], pathTaken, status: 'pending' });
    const threadId = find(convId)?.threadId;
    if (threadId) pollEvaluation(threadId).then((result) => result && show(result)).catch(() => {});
  };

  const isRefusal = (reason: SSEEvent | Error) =>
    (!!turn.answers && !turn.answers.queued) || isQuestionOutdated(reason);

  const onEvent = (event: SSEEvent) => {
    if (over) return;
    over = isLastEvent(event.type);
    showProgress(event);

    if (turn.answers && event.type !== 'error' && event.type !== 'thread_id') {
      turn.answers = undefined;
      if (!turn.recordId && !over) void save(turn, { response: '', message_type: 'pending' });
    }

    if (event.type === 'thread_id' && event.thread_id) {
      const { thread_id } = event;
      if (find(convId)?.threadId === thread_id) return;
      patch(convId, () => ({ threadId: thread_id }));
      updateConversation(convId, { thread_id }).catch(() => {});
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
      reportFailure(
        turn.agentId
          ? `The agent encountered an error. Please try again.\n\nDetails: ${detail}`
          : `The workflow was terminated due to an error and could not produce results. Please try again or contact support if the issue persists.\n\nDetails: ${detail}`,
        'error',
        { error: detail },
      );
    } else if (event.type === 'terminated') {
      reportFailure(
        `The ${who} was terminated before it could complete. No results were produced. You can try sending your message again.`,
        'terminated',
      );
    }
  };

  /** For a request that failed and for a stream that cannot be read any more. */
  const onError = (err: Error) => {
    if (over) return;
    over = true;
    if (isRefusal(err)) refuse(err);
    else add(convId, 'system', `Error: ${err.message}`);
    end();
  };

  const onDone = () => {
    if (!over) {
      over = true;
      reportFailure(
        `The ${who} completed without producing a response. This may indicate an internal issue. Please try again.`,
        'error',
        { error: 'no_terminal_event' },
      );
    }
    end();
  };

  return { onEvent, onError, onDone };
}
