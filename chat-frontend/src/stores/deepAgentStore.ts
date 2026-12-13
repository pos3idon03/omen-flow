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
import { useApprovalStore } from './approvalStore';

export type PlanStatus =
  | 'idle'
  | 'planning'
  | 'awaiting_approval'
  | 'awaiting_clarification'
  | 'executing'
  | 'awaiting_step_clarification'
  | 'done'
  | 'stopped'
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

  sendMessage: (text: string, agentIds?: string[], origin?: string) => Promise<void>;
  approvePlan: () => void;
  rejectPlan: (feedback: string) => void;
  answerStepClarification: (answer: string) => void;
  /** Nothing waits any more, and the stream did not say so. */
  leaveWaiting: () => void;
  reset: () => void;
  loadConversation: (id: string) => Promise<void>;
  reconnectRun: (runId: string) => Promise<void>;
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

export const useDeepAgentStore = create<DeepAgentState>((set, get) => ({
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

  sendMessage: async (text: string, agentIds?: string[], origin?: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;

    const { planStatus } = get();
    if (planStatus === 'awaiting_step_clarification') {
      get().answerStepClarification(trimmed);
      return;
    }

    let { conversationId } = get();
    if (!conversationId) {
      try {
        const conv = await createDeepAgentConversation(
          trimmed.slice(0, 60) || 'Deep Agent Chat',
        );
        conversationId = conv.id;
        set({ conversationId });
      } catch {
        set({ error: 'Failed to create conversation', planStatus: 'error' });
        return;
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

    const history = get().messages.map((m) => ({
      role: m.role,
      content:
        m.messageType === 'clarification' && m.questions?.length
          ? `${m.content}\n${m.questions.map((q, i) => `${i + 1}. ${q}`).join('\n')}`
          : m.content,
    }));

    const intent = get().originalIntent || trimmed;

    const controller = streamDeepAgentPlan(
      intent,
      history,
      (event: DeepAgentSSEEvent) => _handlePlanEvent(event),
      (err: Error) => {
        set({ error: err.message, planStatus: 'error', running: false });
      },
      () => {
        set({ running: false });
      },
      conversationId ?? undefined,
      agentIds,
      resolvedOrigin,
    );

    set({ controller });

    try {
      if (conversationId) {
        await saveDeepAgentMessage(conversationId, 'user', trimmed);
      }
    } catch {
      // non-critical
    }
  },

  approvePlan: async () => {
    const { currentPlan, conversationId, originalIntent } = get();
    if (!currentPlan || !conversationId) return;

    set({ planStatus: 'executing', running: true, streamingContent: '', activeStep: null });

    try {
      const { run_id } = await startDeepAgentRun(
        currentPlan,
        conversationId,
        originalIntent,
        get().origin || undefined,
      );
      _follow(run_id, conversationId);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to start run';
      set({ error: message, planStatus: 'error', running: false });
    }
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

    const history = get().messages.map((m) => ({
      role: m.role,
      content:
        m.messageType === 'clarification' && m.questions?.length
          ? `${m.content}\n${m.questions.map((q, i) => `${i + 1}. ${q}`).join('\n')}`
          : m.content,
    }));

    const intent = get().originalIntent || feedback;

    const controller = streamDeepAgentPlan(
      intent,
      history,
      (event: DeepAgentSSEEvent) => _handlePlanEvent(event),
      (err: Error) => {
        set({ error: err.message, planStatus: 'error', running: false });
      },
      () => {
        set({ running: false });
      },
      conversationId ?? undefined,
      undefined,
      get().origin || undefined,
    );

    set({ controller });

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

    try {
      const { run_id } = await resumeDeepAgentRun(
        currentPlan,
        conversationId,
        originalIntent,
        pausedExecution.pausedAtStep,
        answer,
        pausedExecution.accumulatedContext,
        get().origin || undefined,
      );
      _follow(run_id, conversationId);
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to resume run';
      set({ error: message, planStatus: 'error', running: false });
    }

    saveDeepAgentMessage(conversationId, 'user', answer).catch(() => {});
  },

  leaveWaiting: () => {
    get().controller?.abort();
    set({ waiting: null, planStatus: 'done', running: false, runId: null, activeStep: null });
  },

  reset: () => {
    const { controller, runId } = get();
    if (controller) controller.abort();
    if (runId) {
      terminateDeepAgentRun(runId).catch(() => {});
    }
    set({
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
    });
  },

  loadConversation: async (id: string) => {
    const { controller } = get();
    if (controller) controller.abort();

    set({
      messages: [],
      currentPlan: null,
      planStatus: 'idle',
      conversationId: id,
      originalIntent: '',
      running: false,
      streamingContent: '',
      activeStep: null,
      error: null,
      controller: null,
      pausedExecution: null,
      runId: null,
      waiting: null,
    });

    try {
      const conv = await getDeepAgentConversation(id);
      let activeRunId: string | null = null;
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
      const hasDone = visible.some((m) => m.messageType === 'execution_done');
      let status: PlanStatus = 'idle';
      if (conv.status === 'completed') status = 'done';
      else if (conv.status === 'failed') {
        // The server stores a plan that the person stopped as a failed one, too.
        const end = [...visible].reverse().find((m) => m.messageType === 'execution_done');
        status = end && !end.metadata?.error ? 'stopped' : 'error';
      }
      else if (conv.status === 'executing') status = 'done';
      else if (hasDone) status = 'done';
      else if (lastPlan) status = 'done';

      set({
        messages: visible,
        currentPlan: lastPlan?.plan || null,
        planStatus: status,
        originalIntent: lastUserMsg?.content || '',
        conversationId: id,
        runId: activeRunId,
      });

      if (activeRunId) {
        get().reconnectRun(activeRunId).catch(() => {});
      }
    } catch (err) {
      set({ error: 'Failed to load conversation', planStatus: 'error' });
    }
  },

  reconnectRun: async (runId: string) => {
    try {
      const status = await getDeepAgentRunStatus(runId);
      if (status.status === 'done' || status.status === 'error' || status.status === 'terminated') {
        set((s) => ({
          planStatus: s.planStatus === 'executing' ? 'done' : s.planStatus,
          running: false,
          runId: null,
        }));
        return;
      }

      set({
        planStatus: 'executing',
        running: true,
        runId,
        streamingContent: '',
        waiting: waitingStep(status.last_event),
      });

      _subscribe(runId, status.last_event_id);
    } catch {
      set((s) => ({
        planStatus: s.planStatus === 'executing' ? 'done' : s.planStatus,
        running: false,
        runId: null,
      }));
    }
  },
}));

function _subscribe(runId: string, lastEventId?: string): void {
  const { setState, getState } = useDeepAgentStore;
  const controller = subscribeDeepAgentRunEvents(
    runId,
    _handleExecuteEvent,
    (err: Error) => setState({ error: err.message, planStatus: 'error', running: false, waiting: null }),
    _finishExecutionIfStale,
    lastEventId,
    () => !!getState().waiting,
  );
  setState({ controller });
}

/** Shows a run that the server has taken, also after a reload. */
function _follow(runId: string, conversationId: string): void {
  useDeepAgentStore.setState({ runId });
  saveDeepAgentMessage(conversationId, 'system', runId, 'message', { type: 'run_id', run_id: runId })?.catch(() => {});
  _subscribe(runId);
}

// ── SSE stream-close safety net ──────────────────────────────────

function _finishExecutionIfStale(): void {
  const { planStatus } = useDeepAgentStore.getState();
  if (planStatus === 'executing') {
    useDeepAgentStore.setState({
      error: 'The connection ended before the server said how this plan ended. Open it again to see its results.',
      planStatus: 'error',
      running: false,
      runId: null,
    });
  } else {
    useDeepAgentStore.setState({ running: false });
  }
}

// ── Internal event handlers ─────────────────────────────────────

function _handlePlanEvent(event: DeepAgentSSEEvent): void {
  const state = useDeepAgentStore.getState();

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

        if (state.conversationId) {
          saveDeepAgentMessage(
            state.conversationId,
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

      if (state.conversationId) {
        saveDeepAgentMessage(
          state.conversationId,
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

      const state = useDeepAgentStore.getState();
      if (state.conversationId) {
        saveDeepAgentMessage(
          state.conversationId,
          'assistant',
          JSON.stringify({ message: event.message, questions, step: event.step }),
          'message',
        ).catch(() => {});
      }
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
      });
      break;
  }
}
