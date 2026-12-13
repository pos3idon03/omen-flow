import { create } from 'zustand';
import type {
  DeepAgentPlan,
  DeepAgentPlanStep,
  DeepAgentSSEEvent,
  DeepAgentConversation,
} from '../api/deepAgent';
import {
  streamDeepAgentPlan,
  startDeepAgentRun,
  resumeDeepAgentRun,
  subscribeDeepAgentRunEvents,
  getDeepAgentRunStatus,
  terminateDeepAgentRun,
  createDeepAgentConversation,
  saveDeepAgentMessage,
  getDeepAgentConversation,
} from '../api/deepAgent';
import { isStillQueued } from '../api/waitForReviewer';
import { isLost, LOST_REQUEST } from '../utils/failedRequest';
import { useApprovalStore } from './approvalStore';
import { sameSession } from './session';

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
  questions?: string[];
  rawOutput?: string;
  metadata?: Record<string, unknown>;
  timestamp: string;
}

interface PausedExecutionState {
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
  activeStep: number | null;
  error: string | null;
  controller: AbortController | null;
  pausedExecution: PausedExecutionState | null;
  runId: string | null;
  origin: string | null;
  waiting: WaitingStep | null;

  /** Returns the conversation of the plan. None when it could not be made, or when another one is on the screen by now. */
  sendMessage: (text: string, agentIds?: string[], origin?: string) => Promise<string | null>;
  approvePlan: () => Promise<void>;
  rejectPlan: (feedback: string) => void;
  answerStepClarification: (answer: string) => Promise<void>;
  /** Goes on without the plan that waits for a reviewer. `isOver`: it does not wait any more, says the server. */
  leaveWaiting: (isOver?: boolean) => void;
  /** Stops the plan on the screen, and begins anew. */
  reset: () => void;
  /** Takes the plan from the screen. It goes on. */
  clear: () => void;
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
} satisfies Partial<DeepAgentState>;

/** How a run of a plan has ended, by its status. */
const ENDS: Record<string, PlanStatus | undefined> = { done: 'done', error: 'error', terminated: 'stopped' };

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

  sendMessage: async (text: string, agentIds?: string[], origin?: string) => {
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
          trimmed.slice(0, 60) || 'Deep Agent Chat',
        );
        if (!isHere()) return null;
        conversationId = conv.id;
        set({ conversationId });
      } catch {
        if (isHere()) set({ error: 'Failed to create conversation', planStatus: 'error' });
        return null;
      }
    }

    const userMsg: DeepAgentChatMessage = {
      id: nextId(),
      role: 'user',
      content: trimmed,
      messageType: 'message',
      timestamp: new Date().toISOString(),
    };

    const resolvedOrigin = origin || 'deep_agent';

    set((s) => ({
      messages: [...s.messages, userMsg],
      planStatus: 'planning',
      running: true,
      streamingContent: '',
      error: null,
      originalIntent: s.originalIntent || trimmed,
      origin: s.origin || resolvedOrigin,
    }));

    const intent = get().originalIntent || trimmed;

    _makePlan(intent, conversationId, agentIds, resolvedOrigin);

    try {
      await saveDeepAgentMessage(conversationId, 'user', trimmed);
    } catch {
      // non-critical
    }
    return conversationId;
  },

  approvePlan: async () => {
    const { currentPlan, conversationId, originalIntent } = get();
    if (!currentPlan || !conversationId) return;

    set({ planStatus: 'executing', running: true, streamingContent: '', activeStep: null });
    await _run(conversationId, 'Failed to start run', () => startDeepAgentRun(
      currentPlan,
      conversationId,
      originalIntent,
      get().origin || undefined,
    ));
  },

  rejectPlan: (feedback: string) => {
    const { conversationId } = get();

    const feedbackMsg: DeepAgentChatMessage = {
      id: nextId(),
      role: 'user',
      content: feedback,
      messageType: 'plan_feedback',
      timestamp: new Date().toISOString(),
    };

    set((s) => ({
      messages: [...s.messages, feedbackMsg],
      currentPlan: null,
      planStatus: 'planning',
      running: true,
      streamingContent: '',
      error: null,
    }));

    const intent = get().originalIntent || feedback;

    _makePlan(intent, conversationId, undefined, get().origin || undefined);

    if (conversationId) {
      saveDeepAgentMessage(conversationId, 'user', feedback, 'plan_feedback').catch(() => {});
    }
  },

  answerStepClarification: async (answer: string) => {
    const { currentPlan, conversationId, originalIntent, pausedExecution } = get();
    if (!currentPlan || !conversationId || !pausedExecution) return;

    const answerMsg: DeepAgentChatMessage = {
      id: nextId(),
      role: 'user',
      content: answer,
      messageType: 'message',
      timestamp: new Date().toISOString(),
    };

    set((s) => ({
      messages: [...s.messages, answerMsg],
      planStatus: 'executing',
      running: true,
      streamingContent: '',
      activeStep: null,
      pausedExecution: null,
    }));

    saveDeepAgentMessage(conversationId, 'user', answer).catch(() => {});
    await _run(conversationId, 'Failed to resume run', () => resumeDeepAgentRun(
      currentPlan,
      conversationId,
      originalIntent,
      pausedExecution.pausedAtStep,
      answer,
      pausedExecution.accumulatedContext,
      get().origin || undefined,
    ));
  },

  leaveWaiting: (isOver = false) => {
    get().controller?.abort();
    set({ waiting: null, planStatus: isOver ? 'done' : 'left', running: false, runId: null, activeStep: null });
  },

  reset: () => {
    const { runId } = get();
    if (runId) {
      terminateDeepAgentRun(runId).catch(() => {});
    }
    get().clear();
  },

  clear: () => {
    view += 1;
    get().controller?.abort();
    set(NOTHING);
  },

  loadConversation: async (id: string) => {
    get().clear();
    set({ conversationId: id });
    const isHere = sameView();

    try {
      const conv = await getDeepAgentConversation(id);
      if (!isHere()) return;
      let activeRunId: string | null = null;
      let askedAt: number | undefined;
      const hydrated: DeepAgentChatMessage[] = (conv.messages || []).map((m) => {
        let plan: DeepAgentPlan | undefined;
        let questions: string[] | undefined;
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
              questions = parsed.questions;
              messageType = 'clarification';
            }
          } catch { /* normal message */ }
        }

        const meta = m.metadata as Record<string, unknown> | undefined;
        if (meta?.type === 'run_id' && typeof meta.run_id === 'string') {
          activeRunId = meta.run_id;
          askedAt = m.created_at ? Date.parse(m.created_at) : undefined;
        }

        if (m.message_type === 'step_result' && meta?.raw_output && typeof meta.raw_output === 'string') {
          rawOutput = meta.raw_output;
        }

        let content: string;
        if (messageType === 'clarification') {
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
        };
      });

      const visible = hydrated.filter((m) => {
        const mt = m.metadata as Record<string, unknown> | undefined;
        return !(mt?.type === 'run_id');
      });

      const lastPlan = [...visible].reverse().find((m) => m.messageType === 'plan');
      const lastUserMsg = [...visible].reverse().find((m) => m.role === 'user');
      // An older plan can end after a newer one has begun: its end says nothing about the newer one.
      const lastRunAt = hydrated.map((m) => m.metadata?.type === 'run_id').lastIndexOf(true);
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

      set({
        messages: visible,
        currentPlan: lastPlan?.plan || null,
        planStatus: runToAskFor ? 'idle' : status,
        originalIntent: lastUserMsg?.content || '',
        conversationId: id,
        runId: runToAskFor,
      });

      if (runToAskFor) await get().reconnectRun(runToAskFor, { status, askedAt, hasEnd: !!end });
    } catch (err) {
      if (isHere()) set({ error: 'Failed to load conversation', planStatus: 'error' });
    }
  },

  reconnectRun: async (runId, stored = { status: 'unknown' }) => {
    const isHere = sameView();
    /** Not when another plan is on the screen by now, or when this one is followed already. */
    const isWanted = () => isHere() && !(get().running && get().controller);
    if (!isWanted()) return;
    const status = await getDeepAgentRunStatus(runId).catch(() => null);
    if (!isWanted()) return;

    const last = status?.last_event;
    const ended = ENDS[status?.status ?? ''];
    if (ended || last?.type === 'execution_paused') {
      set({ running: false, runId: ended ? null : runId, ...(ended ? { planStatus: ended } : {}) });
      if (last && !(ended && stored.hasEnd)) _handleExecuteEvent(last);
    } else if (status?.status === 'running' || (status?.status === 'pending' && isStillQueued(stored.askedAt))) {
      set({ planStatus: 'executing', running: true, runId, streamingContent: '', waiting: waitingStep(last) });
      _subscribe(runId, status.last_event_id);
    } else {
      // Without an answer, what is stored can be older than this run.
      const planStatus = status || stored.hasEnd ? stored.status : 'unknown';
      set({ planStatus, running: false, runId: planStatus === 'unknown' ? runId : null });
    }
  },
}));

/** Lets a stream change the plan on the screen only while it is the one that the stream is of. */
function _whileHere<A extends unknown[]>(isHere: () => boolean, act: (...args: A) => void) {
  return (...args: A) => {
    if (isHere()) act(...args);
  };
}

/** Opens the one stream of the plan on the screen. */
function _listen(open: (isHere: () => boolean) => AbortController): void {
  const { getState, setState } = useDeepAgentStore;
  getState().controller?.abort();
  setState({ controller: open(sameView()) });
}

/** Asks for a plan, with all that was said before. */
function _makePlan(intent: string, conversationId: string | null, agentIds?: string[], origin?: string): void {
  const { getState, setState } = useDeepAgentStore;
  const history = getState().messages.map((m) => ({
    role: m.role,
    content:
      m.messageType === 'clarification' && m.questions?.length
        ? `${m.content}\n${m.questions.map((q, i) => `${i + 1}. ${q}`).join('\n')}`
        : m.content,
  }));
  _listen((isHere) => streamDeepAgentPlan(
    intent,
    history,
    _whileHere(isHere, (event: DeepAgentSSEEvent) => _handlePlanEvent(event, conversationId)),
    _whileHere(isHere, (err: Error) => setState({ error: err.message, planStatus: 'error', running: false })),
    _whileHere(isHere, () => setState({ running: false })),
    conversationId ?? undefined,
    agentIds,
    origin,
  ));
}

function _subscribe(runId: string, lastEventId?: string): void {
  const { setState, getState } = useDeepAgentStore;
  _listen((isHere) => subscribeDeepAgentRunEvents(
    runId,
    _whileHere(isHere, _handleExecuteEvent),
    _whileHere(isHere, (err: Error) => setState({ error: err.message, planStatus: 'error', running: false, waiting: null })),
    _whileHere(isHere, _finishExecutionIfStale),
    lastEventId,
    () => isHere() && !!getState().waiting,
  ));
}

/** Starts a run and shows it. It is saved with its plan, also when another plan is on the screen by then. */
async function _run(conversationId: string, failure: string, request: () => Promise<{ run_id: string }>): Promise<void> {
  const [isHere, isMine] = [sameView(), sameSession()];
  try {
    const { run_id } = await request();
    if (!isMine()) return;
    saveDeepAgentMessage(conversationId, 'system', run_id, 'message', { type: 'run_id', run_id })?.catch(() => {});
    if (!isHere()) return;
    useDeepAgentStore.setState({ runId: run_id });
    _subscribe(run_id);
  } catch (err) {
    if (!isHere()) return;
    const error = isLost(err) ? LOST_REQUEST : err instanceof Error ? err.message : failure;
    useDeepAgentStore.setState({ error, planStatus: 'error', running: false });
  }
}

// ── SSE stream-close safety net ──────────────────────────────────

function _finishExecutionIfStale(): void {
  const { planStatus } = useDeepAgentStore.getState();
  if (planStatus === 'executing') {
    useDeepAgentStore.setState({
      error: 'The connection ended before the server said how this plan ended. Open it again to see its results.',
      planStatus: 'error',
      running: false,
    });
  } else {
    useDeepAgentStore.setState({ running: false });
  }
}

// ── Internal event handlers ─────────────────────────────────────

function _handlePlanEvent(event: DeepAgentSSEEvent, conversationId: string | null): void {
  switch (event.type) {
    case 'planning':
      break;

    case 'plan':
      if (event.plan) {
        const planMsg: DeepAgentChatMessage = {
          id: nextId(),
          role: 'assistant',
          content: toStr(event.plan.reasoning) || 'Here is the execution plan:',
          messageType: 'plan',
          plan: event.plan,
          timestamp: new Date().toISOString(),
        };
        useDeepAgentStore.setState((s) => ({
          messages: [...s.messages, planMsg],
          currentPlan: event.plan!,
          planStatus: 'awaiting_approval',
        }));

        if (conversationId) {
          saveDeepAgentMessage(
            conversationId,
            'assistant',
            JSON.stringify(event.plan),
            'plan',
          ).catch(() => {});
        }
      }
      break;

    case 'clarification': {
      const questions = (event.questions || []).map(toStr);
      const clarifyMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'assistant',
        content: toStr(event.message) || 'I need a bit more information before proceeding:',
        messageType: 'clarification',
        questions,
        timestamp: new Date().toISOString(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, clarifyMsg],
        planStatus: 'awaiting_clarification',
      }));

      if (conversationId) {
        saveDeepAgentMessage(
          conversationId,
          'assistant',
          JSON.stringify({ message: event.message, questions }),
          'message',
        ).catch(() => {});
      }
      break;
    }

    case 'error':
      useDeepAgentStore.setState({
        error: toStr(event.content || event.message) || 'Planning failed',
        planStatus: 'error',
        running: false,
      });
      break;

    case 'done':
      useDeepAgentStore.setState({ running: false });
      break;
  }
}

function _handleExecuteEvent(event: DeepAgentSSEEvent): void {
  const waiting = waitingStep(event);
  useDeepAgentStore.setState({ waiting, ...(waiting ? { activeStep: null, streamingContent: '' } : {}) });
  if (waiting) return;

  switch (event.type) {
    case 'step_start':
      useDeepAgentStore.setState({
        activeStep: event.step ?? null,
        streamingContent: '',
      });
      break;

    case 'chunk':
      useDeepAgentStore.setState((s) => ({
        streamingContent: s.streamingContent + toStr(event.content),
      }));
      break;

    case 'step_done': {
      const stepMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'assistant',
        content: toStr(event.result),
        messageType: 'step_result',
        rawOutput: event.raw_output,
        metadata: { step: event.step, ...(event.timed_out ? { timed_out: true } : {}) },
        timestamp: new Date().toISOString(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, stepMsg],
        streamingContent: '',
        activeStep: null,
      }));
      break;
    }

    case 'step_clarification': {
      const questions = (event.questions || []).map(toStr);
      const clarifyMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'assistant',
        content: toStr(event.message) || `Step ${event.step}: The agent needs more information to proceed.`,
        messageType: 'step_clarification',
        questions,
        rawOutput: event.raw_output,
        metadata: { step: event.step, agent_name: event.agent_name },
        timestamp: new Date().toISOString(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, clarifyMsg],
        streamingContent: '',
        activeStep: null,
      }));
      break;
    }

    case 'execution_paused': {
      useDeepAgentStore.setState({
        planStatus: 'awaiting_step_clarification',
        running: false,
        activeStep: null,
        pausedExecution: {
          pausedAtStep: event.paused_at_step ?? 1,
          remainingSteps: event.remaining_steps ?? [],
          accumulatedContext: event.accumulated_context ?? '',
        },
      });
      break;
    }

    case 'step_error': {
      const errMsg: DeepAgentChatMessage = {
        id: nextId(),
        role: 'system',
        content: `Step ${event.step} error: ${toStr(event.content) || 'Unknown error'}`,
        messageType: 'step_result',
        metadata: { step: event.step, error: true },
        timestamp: new Date().toISOString(),
      };
      useDeepAgentStore.setState((s) => ({
        messages: [...s.messages, errMsg],
        streamingContent: '',
        activeStep: null,
      }));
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
        runId: null,
      });
      break;
  }
}
