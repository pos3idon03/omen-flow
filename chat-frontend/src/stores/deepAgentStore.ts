import { create } from 'zustand';
import type {
  ClarifyingQuestion,
  DeepAgentPlan,
  DeepAgentPlanStep,
  DeepAgentSSEEvent,
  DeepAgentConversation,
  PlanOptions,
} from '../api/deepAgent';
import {
  startPlanning,
  startDeepAgentRun,
  resumeDeepAgentRun,
  subscribeDeepAgentRunEvents,
  getDeepAgentRunStatus,
  terminateDeepAgentRun,
  createDeepAgentConversation,
  dismissDeepAgentPlan,
  getDeepAgentConversation,
} from '../api/deepAgent';
import { askForRun } from '../api/askForRun';
import { untilReached } from '../api/untilReached';
import { isStillQueued } from '../api/waitForReviewer';
import type { RunConnection } from '../components/shared/LostConnection';
import type { Attachment } from '../types/execution';
import { isConversationGone, isNotTaken, isRefused, LOST_REQUEST, mayHaveBegun } from '../utils/failedRequest';
import { keepRefused } from '../utils/signInEnd';
import { approvalOf, isNote, NO_PLAN, NOTE, plansOfRuns } from '../utils/storedPlan';
import { useApprovalStore } from './approvalStore';
import { onSignOut } from './session';
import { sendStop, stopAsked, stopBehind } from './unsentStops';

export type PlanStatus =
  | 'idle'
  | 'planning'
  | 'awaiting_approval'
  | 'awaiting_clarification'
  | 'executing'
  | 'awaiting_step_clarification'
  | 'done'
  | 'stopped'
  /** The person does not wait for the reviewer. The plan goes on after the answer. */
  | 'left'
  /** Nobody could say how it stands. */
  | 'unknown'
  | 'error';

export interface DeepAgentChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  messageType: 'message' | 'plan' | 'plan_feedback' | 'step_result' | 'clarification' | 'step_clarification' | 'execution_done';
  plan?: DeepAgentPlan;
  questions?: ClarifyingQuestion[];
  rawOutput?: string;
  metadata?: Record<string, unknown>;
  timestamp: string;
  /** Of the end of a plan: the message with that plan, when it is known. */
  planMessageId?: string;
}

/**
 * What came of a request: its run, or where the text is that the server did not take. `lost`: in no message box, as
 * the plan is not on the screen any more. Undefined when nobody knows.
 */
export type PlanAnswer = { message_id?: string | null } | 'returned' | 'lost' | undefined;

export type SendOptions = Omit<PlanOptions, 'isFeedback'> & { onAnswer?: (answer: PlanAnswer) => void };

interface PausedExecutionState {
  /** The run that has asked. */
  askedBy?: string;
  pausedAtStep: number;
  remainingSteps: DeepAgentPlanStep[];
  accumulatedContext: string;
}

/** A step whose agent waits for a reviewer. The plan goes on by itself after the answer. */
export interface WaitingStep {
  step?: number;
  agentName?: string;
  /** The thread of the step's agent, which its approval names too. */
  threadId: string;
}

/** The step that is at work, and what its agent does now. */
export interface ActiveStep {
  step: number;
  agentName: string;
  description: string;
  label: string;
  /** Null when nobody knows: no time is better than a wrong one. */
  startedAt: number | null;
}

/** What the saved conversation says about its last run. */
interface StoredState {
  status: PlanStatus;
  askedAt?: number;
  /** It has an end that does not say of which run it is. */
  hasEnd?: boolean;
}

interface DeepAgentState {
  messages: DeepAgentChatMessage[];
  currentPlan: DeepAgentPlan | null;
  planStatus: PlanStatus;
  conversationId: string | null;
  originalIntent: string;
  running: boolean;
  streamingContent: string;
  activeStep: ActiveStep | null;
  error: string | null;
  controller: AbortController | null;
  pausedExecution: PausedExecutionState | null;
  runId: string | null;
  origin: string | null;
  waiting: WaitingStep | null;
  /** To the run. It goes on while its events cannot be read. */
  connection: RunConnection;
  /** The server has the run, and nothing has come of it yet. */
  isQueued: boolean;
  /** What was sent and not taken by the server: it goes back into the message box. */
  returned: { text: string; attachments: Attachment[] } | null;

  /** Returns the conversation of the plan. None when it could not be made, or when another one is on the screen by now. */
  sendMessage: (text: string, options?: SendOptions) => Promise<string | null>;
  approvePlan: () => Promise<void>;
  rejectPlan: (feedback: string) => void;
  answerStepClarification: (answer: string) => Promise<void>;
  /** Goes on without the plan that waits for a reviewer. `isOver`: it does not wait any more, says the server. */
  leaveWaiting: (isOver?: boolean) => void;
  /** Stops the plan on the screen, and begins anew. */
  reset: () => void;
  /** Takes the plan from the screen. It goes on. */
  clear: () => void;
  takeReturned: () => void;
  loadConversation: (id: string) => Promise<void>;
  /** Shows how this run goes on, or how it ended. `stored` is what its conversation says. */
  reconnectRun: (runId: string, stored?: StoredState) => Promise<void>;
}

let _idCounter = 0;
function nextId(): string {
  _idCounter += 1;
  return `da-${Date.now()}-${_idCounter}`;
}

function toStr(value: unknown): string {
  if (value == null) return '';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** Questions of an event or a saved message: older ones are plain strings. */
export function toQuestions(raw: unknown): ClarifyingQuestion[] {
  if (!Array.isArray(raw)) return [];
  return raw.flatMap((q) => {
    const { question, options, multi_select } = (q && typeof q === 'object' ? q : { question: q }) as {
      question?: unknown;
      options?: unknown;
      multi_select?: unknown;
    };
    const text = question == null ? '' : toStr(question).trim();
    if (!text) return [];
    // Each option once: the same one twice could not be told apart.
    const choices = Array.isArray(options) ? [...new Set(options.map(toStr).filter(Boolean))] : [];
    // Choosing several needs at least two to choose from. Mirrors questions_of of the backend (deep_agent_orchestrator.py).
    return [{ question: text, options: choices, multi_select: multi_select === true && choices.length > 1 }];
  });
}

/** The step that waits after this event, if one does. Who answers is in the list of approvals. */
function waitingStep(event?: DeepAgentSSEEvent): WaitingStep | null {
  if (!event?.waits_for_reviewer) return null;
  void useApprovalStore.getState().fetchApprovals();
  return { step: event.step, agentName: event.agent_name, threadId: event.waits_for_reviewer.thread_id };
}

const NOTHING = {
  messages: [],
  currentPlan: null,
  planStatus: 'idle',
  conversationId: null,
  originalIntent: '',
  running: false,
  streamingContent: '',
  activeStep: null,
  error: null,
  controller: null,
  pausedExecution: null,
  runId: null,
  origin: null,
  waiting: null,
  connection: 'open',
  isQueued: false,
  returned: null,
} satisfies Partial<DeepAgentState>;

/** How a run of a plan has ended, by its status. */
const ENDS: Record<string, PlanStatus | undefined> = { done: 'done', error: 'error', terminated: 'stopped' };

const newMessage = (
  role: DeepAgentChatMessage['role'], messageType: DeepAgentChatMessage['messageType'], content: string, more: Partial<DeepAgentChatMessage> = {},
): DeepAgentChatMessage => ({ id: nextId(), role, content, messageType, timestamp: new Date().toISOString(), ...more });

/** What was not taken. When the sign-in has ended, the page with its boxes goes away before it can show it. */
function giveBack(err: unknown, text: string, attachments: Attachment[] = []): DeepAgentState['returned'] {
  if ((err as { status?: number }).status === 401) keepRefused(text);
  return { text, attachments };
}

/** Counts the plans that were on the screen. */
let view = 0;

/**
 * Returns a question to ask after each `await` and in each event: is the plan of that time still on the screen?
 * It is not after another one was opened, or after the person has signed out.
 */
function sameView(): () => boolean {
  const mine = view;
  return () => mine === view;
}

export const useDeepAgentStore = create<DeepAgentState>((set, get) => ({
  ...NOTHING,

  sendMessage: async (text: string, { agentIds, origin, attachments, chatConversationId, onAnswer }: SendOptions = {}) => {
    const trimmed = text.trim();
    if (!trimmed) return null;

    const isHere = sameView();
    let { conversationId } = get();
    if (get().planStatus === 'awaiting_step_clarification') {
      void get().answerStepClarification(trimmed);
      return conversationId;
    }

    if (!conversationId) {
      try {
        const conv = await createDeepAgentConversation(
          trimmed.slice(0, 60) || 'Complex task',
        );
        if (!isHere()) return null;
        conversationId = conv.id;
        set({ conversationId });
      } catch (err) {
        if (isHere()) {
          set({ error: 'Failed to create conversation', planStatus: 'error', returned: giveBack(err, trimmed, attachments) });
        }
        return null;
      }
    }

    const id = conversationId;
    const { planStatus, originalIntent, origin: known } = get();
    const options = { agentIds, origin: origin || 'deep_agent', attachments, chatConversationId };
    const said = newMessage('user', 'message', trimmed, attachments?.length ? { metadata: { query_attachments: attachments } } : {});
    set({ originalIntent: originalIntent || trimmed, origin: known || options.origin });
    void _begin('planning', (requestId) => startPlanning(id, trimmed, requestId, options), { planStatus }, said).then(onAnswer);
    return conversationId;
  },

  approvePlan: async () => {
    const { currentPlan, conversationId, originalIntent, origin, planStatus } = get();
    if (!currentPlan || !conversationId || planStatus !== 'awaiting_approval') return;
    await _begin('executing', (requestId) => startDeepAgentRun(currentPlan, conversationId, originalIntent, origin || undefined, requestId), { planStatus });
  },

  rejectPlan: (feedback: string) => {
    const { conversationId, planStatus, currentPlan, origin } = get();
    if (!conversationId) return;
    const options = { origin: origin || undefined, isFeedback: true };
    void _begin(
      'planning', (requestId) => startPlanning(conversationId, feedback, requestId, options),
      { planStatus, currentPlan }, newMessage('user', 'plan_feedback', feedback),
    );
    set({ currentPlan: null });
  },

  answerStepClarification: async (answer: string) => {
    const { currentPlan, conversationId, originalIntent, pausedExecution, planStatus, origin } = get();
    if (!currentPlan || !conversationId || !pausedExecution) return;
    set({ pausedExecution: null });
    await _begin('executing', (requestId) => resumeDeepAgentRun(
      currentPlan,
      conversationId,
      originalIntent,
      pausedExecution.pausedAtStep,
      answer,
      pausedExecution.accumulatedContext,
      origin || undefined,
      requestId,
      pausedExecution.askedBy,
    ), { planStatus, pausedExecution }, newMessage('user', 'message', answer));
  },

  leaveWaiting: (isOver = false) => {
    get().controller?.abort();
    set({ waiting: null, planStatus: isOver ? 'done' : 'left', running: false, runId: null, activeStep: null });
  },

  reset: () => {
    const { runId, planStatus, conversationId, running } = get();
    get().clear();
    if (runId) void stopBehind(sendStop(() => terminateDeepAgentRun(runId)));
    else if (running && asking) {
      asking.stop = true;
      void stopBehind(stopAsked(asking.run, terminateDeepAgentRun));
    } else if (conversationId && planStatus === 'awaiting_approval') {
      // Not once it is on the screen again: then the person decides there.
      void stopBehind(sendStop(() => dismissDeepAgentPlan(conversationId), () => get().conversationId !== conversationId));
    }
  },

  clear: () => {
    view += 1;
    get().controller?.abort();
    set(NOTHING);
  },

  takeReturned: () => set({ returned: null }),

  loadConversation: async (id: string) => {
    const { conversationId, returned } = get();
    get().clear();
    // What was not sent waits for the message box, which is not there while the plan is at work.
    set({ conversationId: id, running: true, ...(id === conversationId ? { returned } : {}) });
    const isHere = sameView();

    try {
      const conv = await getDeepAgentConversation(id);
      if (!isHere()) return;
      conv.messages ??= [];
      const approval = approvalOf(conv);
      const plansByRun = plansOfRuns(conv);
      let activeRunId: string | null = null;
      let askedAt: number | undefined;
      const hydrated: DeepAgentChatMessage[] = conv.messages.map((m) => {
        let plan: DeepAgentPlan | undefined;
        let questions: ClarifyingQuestion[] | undefined;
        let rawOutput: string | undefined;
        let messageType = (m.message_type || 'message') as DeepAgentChatMessage['messageType'];

        if (m.message_type === 'plan') {
          try {
            plan = JSON.parse(m.content);
          } catch { /* keep raw content */ }
        }

        if (m.message_type === 'message' && m.role === 'assistant') {
          try {
            const parsed = JSON.parse(m.content);
            if (parsed.questions) {
              questions = toQuestions(parsed.questions);
              // Of a step that asked while the plan was carried out.
              messageType = m.metadata?.step == null ? 'clarification' : 'step_clarification';
            }
          } catch { /* normal message */ }
        }

        const meta = m.metadata as Record<string, unknown> | undefined;
        if (meta?.type === NOTE.run && typeof meta.run_id === 'string') {
          activeRunId = meta.run_id;
          askedAt = m.created_at ? Date.parse(m.created_at) : undefined;
        }

        if (m.message_type === 'step_result' && meta?.raw_output && typeof meta.raw_output === 'string') {
          rawOutput = meta.raw_output;
        }

        let content: string;
        if (questions) {
          try {
            content = JSON.parse(m.content).message || m.content;
          } catch {
            content = m.content;
          }
        } else if (plan) {
          content = plan.reasoning || 'Execution plan';
        } else {
          content = m.content;
        }

        return {
          id: m.id,
          role: m.role as 'user' | 'assistant' | 'system',
          content,
          messageType,
          plan,
          questions,
          rawOutput,
          metadata: meta,
          timestamp: m.created_at || new Date().toISOString(),
          ...(messageType === 'execution_done' ? { planMessageId: plansByRun.get(meta?.run_id) } : {}),
        };
      });

      const visible = hydrated.filter((m) => !isNote(m));

      const lastPlan = [...visible].reverse().find((m) => m.messageType === 'plan');
      const last = visible[visible.length - 1];
      const shown = {
        messages: visible,
        currentPlan: lastPlan?.plan || null,
        originalIntent: visible.find((m) => m.role === 'user')?.content || '',
        origin: typeof lastPlan?.metadata?.origin === 'string' ? lastPlan.metadata.origin : null,
        running: false,
      };
      // The server names the run in the message that it is for, and has put a result after it when that is over.
      if (last?.role === 'user' && typeof last.metadata?.run_id === 'string') {
        set({ ...shown, planStatus: 'planning', running: true, runId: last.metadata.run_id });
        _subscribe(last.metadata.run_id, _handlePlanEvent);
        return;
      }
      const isAsking = last?.messageType === 'clarification' && !!last.metadata?.run_id;
      const noPlan = isAsking ? 'awaiting_clarification' : NO_PLAN[last?.metadata?.type as string];
      if (noPlan || approval) {
        const status = { waiting: 'awaiting_approval', unknown: 'unknown', dropped: 'done' } as const;
        set({ ...shown, planStatus: noPlan ?? status[approval!] });
        return;
      }
      // An older plan can end after a newer one has begun: its end says nothing about the newer one.
      const lastRunAt = hydrated.map((m) => m.metadata?.type === NOTE.run).lastIndexOf(true);
      const ends = hydrated.filter((m) => m.messageType === 'execution_done');
      const namedEnd = activeRunId && ends.find((m) => m.metadata?.run_id === activeRunId);
      const laterEnd = [...hydrated.slice(lastRunAt + 1)].reverse().find((m) => m.messageType === 'execution_done');
      const isOfOlderRun = !!activeRunId && !namedEnd && !!laterEnd?.metadata?.run_id;
      const end = namedEnd || (isOfOlderRun ? undefined : laterEnd);
      const isOver = !!end && (!activeRunId || !!namedEnd);
      let status: PlanStatus = 'idle';
      // The server stores a plan that the person stopped as a failed one, too.
      if (end) status = end.metadata?.error ? 'error' : end.role === 'system' ? 'stopped' : 'done';
      else if (isOfOlderRun) status = 'unknown';
      else if (conv.status === 'completed') status = 'done';
      else if (conv.status === 'failed') status = 'error';
      else if (conv.status === 'executing') status = 'unknown';
      else if (lastPlan) status = 'done';
      const runToAskFor = isOver ? null : activeRunId;

      set({ ...shown, planStatus: runToAskFor ? 'idle' : status, runId: runToAskFor, running: !!runToAskFor });

      if (runToAskFor) await get().reconnectRun(runToAskFor, { status, askedAt, hasEnd: !!end });
    } catch (err) {
      if (!isHere()) return;
      const isGone = (err as { status?: number }).status === 404;
      set(isGone
        ? { error: 'This plan does not exist any more.', planStatus: 'error', conversationId: null, running: false }
        : { running: false, error: isNotTaken(err) ? (err as Error).message : 'Failed to load conversation', planStatus: 'error' });
    }
  },

  reconnectRun: async (runId, stored = { status: 'unknown' }) => {
    const isHere = sameView();
    /** Not when another plan is on the screen by now, or when this one is followed already. */
    const isWanted = () => isHere() && !(get().running && get().controller);
    if (!isWanted()) return;
    // A run that the server does not show is like one that it has forgotten.
    const status = await getDeepAgentRunStatus(runId)
      .catch((err) => (isRefused(err) ? { run_id: runId, status: 'refused', last_event: undefined, last_event_id: undefined } : null));
    if (!isWanted()) return;

    const last = status?.last_event;
    const ended = ENDS[status?.status ?? ''];
    if (ended || last?.type === 'execution_paused') {
      set({ running: false, runId: ended ? null : runId, ...(ended ? { planStatus: ended } : {}) });
      if (last && !(ended && stored.hasEnd)) _handleExecuteEvent(last);
    } else if (status?.status === 'running' || (status?.status === 'pending' && isStillQueued(stored.askedAt))) {
      set({ planStatus: 'executing', running: true, runId, streamingContent: '', waiting: waitingStep(last) });
      _subscribe(runId, _handleExecuteEvent);
    } else {
      // Without an answer, what is stored can be older than this run.
      const planStatus = status || stored.hasEnd ? stored.status : 'unknown';
      set({ planStatus, running: false, runId: planStatus === 'unknown' ? runId : null });
    }
  },
}));

/** The request for a run that is on its way. `stop`: the person does not want that run any more. */
let asking: { stop: boolean; run?: Promise<{ run_id: string } | null> } | null = null;

/**
 * Asks for a run of the plan on the screen, and follows it. The server keeps all of it: what was said, that run and
 * what comes of it. `before` is how it stood: so it is again when the server has taken nothing.
 */
async function _begin(
  planStatus: PlanStatus, request: (requestId: string) => Promise<{ run_id: string }>,
  before: Partial<DeepAgentState>, said?: DeepAgentChatMessage,
): Promise<PlanAnswer> {
  const { setState, getState } = useDeepAgentStore;
  const isHere = sameView();
  const mine: NonNullable<typeof asking> = { stop: false };
  asking = mine;
  getState().controller?.abort();
  setState((s) => ({
    messages: said ? [...s.messages, said] : s.messages,
    planStatus, running: true, runId: null, streamingContent: '', activeStep: null, error: null, connection: 'open', isQueued: false,
  }));
  try {
    const asked = askForRun(request, () => isHere() || mine.stop, () => isHere() && setState({ connection: 'unsent' }));
    mine.run = asked;
    const run = await asked;
    if (!run) return undefined;
    if (!isHere()) return run;
    setState({ runId: run.run_id });
    _subscribe(run.run_id, planStatus === 'planning' ? _handlePlanEvent : _handleExecuteEvent);
    return run;
  } catch (err) {
    if (!isHere()) return mayHaveBegun(err) ? undefined : 'lost';
    const error = (err as Error).message;
    if (mayHaveBegun(err)) {
      setState({ error: LOST_REQUEST, planStatus: 'unknown', running: false, connection: 'open' });
      return undefined;
    }
    const back = { error, returned: said ? giveBack(err, said.content, said.metadata?.query_attachments as Attachment[]) : null };
    // Another page was first, and has changed the plan or is at work on it.
    const isOutdated = ['plan_not_waiting', 'thread_busy'].includes((err as { code?: string }).code ?? '');
    const { conversationId } = getState();
    if (isOutdated && conversationId) {
      await getState().loadConversation(conversationId);
      if (getState().conversationId !== conversationId) return 'lost';
      setState(back);
      return 'returned';
    }
    setState((s) => ({
      ...before, ...back, running: false, connection: 'open', messages: s.messages.filter((m) => m !== said),
      // The next request begins a new one.
      ...(isConversationGone(err) ? { conversationId: null } : {}),
    }));
    return 'returned';
  } finally {
    if (asking === mine) asking = null;
  }
}

/** Follows the run of the plan on the screen, however often the connection is lost. */
function _subscribe(runId: string, handle: (event: DeepAgentSSEEvent, id?: string) => void): void {
  const { setState, getState } = useDeepAgentStore;
  getState().controller?.abort();
  const isHere = sameView();
  let hasBegun = false;
  let hasConnected = false;
  const isFollowed = () => isHere() && getState().controller === controller;
  const controller = subscribeDeepAgentRunEvents(
    runId,
    (event, id) => {
      if (!isHere()) return;
      hasBegun = true;
      if (getState().isQueued) setState({ isQueued: false });
      handle(event, id);
    },
    (err) => {
      if (!isHere()) return;
      setState({ error: err.message, planStatus: 'error', running: false, waiting: null, ...(isRefused(err) ? { runId: null } : {}) });
    },
    (connection) => {
      if (!isHere()) return;
      setState({ connection, isQueued: connection === 'open' && !hasBegun });
      if (connection === 'open' && hasConnected) void _showIfOver(runId, isFollowed);
      hasConnected = true;
    },
  );
  setState({ controller });
}

/** Shows what came of a run that has ended while this page was away: its events are kept only for an hour. */
async function _showIfOver(runId: string, isFollowed: () => boolean): Promise<void> {
  const { getState } = useDeepAgentStore;
  const id = getState().conversationId!;
  const conv = await untilReached(() => getDeepAgentConversation(id), () => isFollowed() && getState().running).catch(() => null);
  if (!conv || conv.running_run_id === runId) return;
  // One that waits for a reviewer is not at work, and is not over.
  const isOver = conv.messages?.some((m) => m.message_type === 'execution_done' && m.metadata?.run_id === runId);
  if (!getState().waiting || isOver) await getState().loadConversation(id);
}

onSignOut(() => useDeepAgentStore.getState().clear());

// ── Internal event handlers ─────────────────────────────────────

const add = (message: DeepAgentChatMessage, change: Partial<DeepAgentState> = {}) =>
  useDeepAgentStore.setState((s) => ({ messages: [...s.messages, message], ...change }));

function _handlePlanEvent(event: DeepAgentSSEEvent): void {
  const isOver = { running: false, runId: null };
  switch (event.type) {
    case 'plan':
      if (event.plan) {
        const content = toStr(event.plan.reasoning) || 'Here is the execution plan:';
        add(newMessage('assistant', 'plan', content, { plan: event.plan }), { ...isOver, currentPlan: event.plan, planStatus: 'awaiting_approval' });
      }
      break;

    case 'clarification':
      add(newMessage('assistant', 'clarification', toStr(event.message) || 'I need a bit more information before proceeding:', {
        questions: toQuestions(event.questions),
      }), { ...isOver, planStatus: 'awaiting_clarification' });
      break;

    case 'error':
    case 'terminated': {
      const isError = event.type === 'error';
      const content = toStr(event.content || event.message) || (isError ? 'Planning failed' : 'Planning was stopped.');
      add(newMessage('system', 'message', content, { metadata: { type: isError ? 'plan_error' : 'plan_stopped' } }), {
        ...isOver, planStatus: isError ? 'error' : 'stopped',
      });
      break;
    }

    case 'done': {
      // With nothing before it, the result was saved, and is not in these events.
      const { planStatus, conversationId, loadConversation } = useDeepAgentStore.getState();
      if (planStatus === 'planning' && conversationId) void loadConversation(conversationId);
      break;
    }
  }
}

/** The run that is followed is always of this plan. */
const newestPlanId = () => useDeepAgentStore.getState().messages.filter((m) => m.messageType === 'plan').pop()?.id;

/** Whether the result of this step is here already: a page that comes back reads the rows and then all events. */
function isKnownStep(step?: number): boolean {
  const { messages } = useDeepAgentStore.getState();
  const at = messages.map((m) => m.messageType).lastIndexOf('plan');
  return messages.slice(at + 1).some((m) => m.messageType === 'step_result' && m.metadata?.step === step);
}

/** When the server sent an event: its id begins with the milliseconds. Not later than now, if the clocks differ. */
const sentAt = (id?: string) => (id ? Math.min(parseInt(id, 10), Date.now()) || null : null);

function _handleExecuteEvent(event: DeepAgentSSEEvent, id?: string): void {
  const waiting = waitingStep(event);
  useDeepAgentStore.setState({ waiting, ...(waiting ? { activeStep: null, streamingContent: '' } : {}) });
  if (waiting) return;

  switch (event.type) {
    case 'step_start':
      useDeepAgentStore.setState({
        activeStep: event.step == null ? null : {
          step: event.step, agentName: toStr(event.agent_name), description: toStr(event.description), label: 'Thinking', startedAt: sentAt(id),
        },
        streamingContent: '',
      });
      break;

    case 'status': {
      const { activeStep } = useDeepAgentStore.getState();
      const label = toStr(event.label);
      // One of an earlier step can come late.
      if (label && activeStep && activeStep.step === event.step) useDeepAgentStore.setState({ activeStep: { ...activeStep, label } });
      break;
    }

    case 'chunk':
      useDeepAgentStore.setState((s) => ({
        streamingContent: s.streamingContent + toStr(event.content),
      }));
      break;

    case 'step_done':
    case 'step_error': {
      const { attachments } = event;
      const isError = event.type === 'step_error';
      const change = { streamingContent: '', activeStep: null };
      if (isKnownStep(event.step)) useDeepAgentStore.setState(change);
      else if (isError) {
        const content = `Step ${event.step} error: ${toStr(event.content) || 'Unknown error'}`;
        add(newMessage('system', 'step_result', content, { metadata: { step: event.step, error: true, attachments } }), change);
      } else {
        add(newMessage('assistant', 'step_result', toStr(event.result), {
          rawOutput: event.raw_output, metadata: { step: event.step, ...(event.went_idle ? { went_idle: true } : {}), attachments },
        }), change);
      }
      break;
    }

    case 'step_clarification': {
      const content = toStr(event.message) || `Step ${event.step}: The agent needs more information to proceed.`;
      const last = useDeepAgentStore.getState().messages.slice(-1)[0];
      const change = { streamingContent: '', activeStep: null };
      if (last?.messageType === 'step_clarification') useDeepAgentStore.setState(change);
      else {
        add(newMessage('assistant', 'step_clarification', content, {
          questions: toQuestions(event.questions), rawOutput: event.raw_output,
          metadata: { step: event.step, agent_name: event.agent_name, attachments: event.attachments },
        }), change);
      }
      break;
    }

    case 'execution_paused': {
      useDeepAgentStore.setState({
        planStatus: 'awaiting_step_clarification',
        running: false,
        activeStep: null,
        pausedExecution: {
          askedBy: useDeepAgentStore.getState().runId ?? undefined,
          pausedAtStep: event.paused_at_step ?? 1,
          remainingSteps: event.remaining_steps ?? [],
          accumulatedContext: event.accumulated_context ?? '',
        },
      });
      break;
    }

    case 'done': {
      const summaryText = toStr(event.summary) || 'Execution complete.';
      const doneMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'assistant',
        content: summaryText,
        messageType: 'execution_done',
        metadata: {
          step_count: event.step_count,
          completed_count: event.completed_count,
        },
        timestamp: new Date().toISOString(),
        planMessageId: newestPlanId(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, doneMsg],
        planStatus: 'done',
        running: false,
        activeStep: null,
        runId: null,
      }));
      break;
    }

    case 'terminated': {
      const terminatedMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'system',
        content: toStr(event.message) || 'Run was cancelled.',
        messageType: 'execution_done',
        timestamp: new Date().toISOString(),
        planMessageId: newestPlanId(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, terminatedMsg],
        planStatus: 'stopped',
        running: false,
        activeStep: null,
        runId: null,
      }));
      break;
    }

    case 'error':
      useDeepAgentStore.setState({
        error: toStr(event.content || event.message) || 'Execution failed',
        planStatus: 'error',
        running: false,
        activeStep: null,
        runId: null,
      });
      break;
  }
}
