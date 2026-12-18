import { describe, expect, it, vi, beforeEach } from 'vitest';
import { toQuestions, useDeepAgentStore } from '../deepAgentStore';
import { waitingPlan } from '../../__tests__/waitingPlan';

const mockStreamDeepAgentPlan = vi.fn();
const mockCreateConversation = vi.fn();
const mockSaveMessage = vi.fn();
const mockGetConversation = vi.fn();
const mockStartDeepAgentRun = vi.fn();
const mockSubscribeRunEvents = vi.fn();
const mockGetRunStatus = vi.fn();
const mockTerminateRun = vi.fn();
const mockResumeRun = vi.fn();

vi.mock('../../api/deepAgent', () => ({
  streamDeepAgentPlan: (...args: unknown[]) => mockStreamDeepAgentPlan(...args),
  createDeepAgentConversation: (...args: unknown[]) => mockCreateConversation(...args),
  saveDeepAgentMessage: (...args: unknown[]) => mockSaveMessage(...args),
  getDeepAgentConversation: (...args: unknown[]) => mockGetConversation(...args),
  startDeepAgentRun: (...args: unknown[]) => mockStartDeepAgentRun(...args),
  subscribeDeepAgentRunEvents: (...args: unknown[]) => mockSubscribeRunEvents(...args),
  getDeepAgentRunStatus: (...args: unknown[]) => mockGetRunStatus(...args),
  terminateDeepAgentRun: (...args: unknown[]) => mockTerminateRun(...args),
  resumeDeepAgentRun: (...args: unknown[]) => mockResumeRun(...args),
}));

describe('deepAgentStore', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockTerminateRun.mockResolvedValue(undefined);
    mockGetConversation.mockImplementation(async () => waitingPlan(useDeepAgentStore.getState().currentPlan!));
    useDeepAgentStore.getState().reset();
  });

  it('starts with idle state', () => {
    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('idle');
    expect(state.messages).toEqual([]);
    expect(state.currentPlan).toBeNull();
    expect(state.conversationId).toBeNull();
    expect(state.running).toBe(false);
  });

  it('sendMessage creates a conversation and adds user message', async () => {
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockCreateConversation.mockResolvedValue({ id: 'conv-123', title: 'Test' });
    mockStreamDeepAgentPlan.mockReturnValue(mockController);
    mockSaveMessage.mockResolvedValue({});

    await useDeepAgentStore.getState().sendMessage('Hello agent');

    const state = useDeepAgentStore.getState();
    expect(state.conversationId).toBe('conv-123');
    expect(state.messages.length).toBe(1);
    expect(state.messages[0].role).toBe('user');
    expect(state.messages[0].content).toBe('Hello agent');
    expect(state.planStatus).toBe('planning');
    expect(mockStreamDeepAgentPlan).toHaveBeenCalledTimes(1);
  });

  it('sendMessage gives the files to the plan and keeps them with the message', async () => {
    const file = { file_url: 'u', file_type: 'pdf' as const, mime_type: 'application/pdf', original_name: 'doc.pdf', storage_path: 'p' };
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockStreamDeepAgentPlan.mockReturnValue(new AbortController());
    mockSaveMessage.mockResolvedValue({});

    await useDeepAgentStore.getState().sendMessage('Sum it up', { attachments: [file] });

    expect(mockStreamDeepAgentPlan.mock.calls[0][5]).toMatchObject({ conversationId: 'conv-1', attachments: [file] });
    expect(useDeepAgentStore.getState().messages[0].metadata).toEqual({ query_attachments: [file] });
    expect(mockSaveMessage).toHaveBeenCalledWith('conv-1', 'user', 'Sum it up', 'message', { query_attachments: [file] });
  });

  it('sendMessage does not send empty text', async () => {
    await useDeepAgentStore.getState().sendMessage('   ');
    const state = useDeepAgentStore.getState();
    expect(state.messages).toEqual([]);
    expect(mockCreateConversation).not.toHaveBeenCalled();
  });

  it('sendMessage sets error on conversation creation failure', async () => {
    mockCreateConversation.mockRejectedValue(new Error('DB down'));

    await useDeepAgentStore.getState().sendMessage('Test');

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('error');
    expect(state.error).toBe('Failed to create conversation');
  });

  it('approvePlan does nothing without a plan', () => {
    useDeepAgentStore.getState().approvePlan();
    expect(mockStartDeepAgentRun).not.toHaveBeenCalled();
  });

  it('approvePlan starts execution when plan exists', async () => {
    const plan = {
      reasoning: 'test',
      steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Agent', description: 'Do X', expected_input: '' }],
    };
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStartDeepAgentRun.mockResolvedValue({ run_id: 'run-1' });
    mockSubscribeRunEvents.mockReturnValue(mockController);
    mockSaveMessage.mockResolvedValue({});

    useDeepAgentStore.setState({
      currentPlan: plan,
      conversationId: 'conv-1',
      originalIntent: 'test intent',
      planStatus: 'awaiting_approval',
    });

    await useDeepAgentStore.getState().approvePlan();

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('executing');
    expect(state.running).toBe(true);
    expect(mockStartDeepAgentRun).toHaveBeenCalledTimes(1);
    expect(mockSubscribeRunEvents).toHaveBeenCalledTimes(1);
  });

  it('rejectPlan adds feedback message and re-triggers planning', () => {
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockReturnValue(mockController);
    mockSaveMessage.mockResolvedValue({});

    useDeepAgentStore.setState({
      conversationId: 'conv-1',
      currentPlan: { reasoning: 'old', steps: [] },
      planStatus: 'awaiting_approval',
    });

    useDeepAgentStore.getState().rejectPlan('Use a different agent');

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('planning');
    expect(state.currentPlan).toBeNull();
    const lastMsg = state.messages[state.messages.length - 1];
    expect(lastMsg.content).toBe('Use a different agent');
    expect(lastMsg.messageType).toBe('plan_feedback');
    expect(mockStreamDeepAgentPlan).toHaveBeenCalledTimes(1);
  });

  it('reset clears all state', () => {
    useDeepAgentStore.setState({
      messages: [{ id: '1', role: 'user', content: 'test', messageType: 'message', timestamp: '' }],
      currentPlan: { reasoning: 'x', steps: [] },
      planStatus: 'done',
      conversationId: 'conv-1',
      running: false,
      error: 'some error',
    });

    useDeepAgentStore.getState().reset();

    const state = useDeepAgentStore.getState();
    expect(state.messages).toEqual([]);
    expect(state.currentPlan).toBeNull();
    expect(state.planStatus).toBe('idle');
    expect(state.conversationId).toBeNull();
    expect(state.error).toBeNull();
  });

  it('reset aborts running controller', () => {
    const mockAbort = vi.fn();
    useDeepAgentStore.setState({
      controller: { abort: mockAbort, signal: new AbortController().signal } as unknown as AbortController,
    });

    useDeepAgentStore.getState().reset();
    expect(mockAbort).toHaveBeenCalled();
  });

  it('preserves originalIntent across multiple sendMessage calls', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockReturnValue(mockController);
    mockSaveMessage.mockResolvedValue({});

    await useDeepAgentStore.getState().sendMessage('First request');
    expect(useDeepAgentStore.getState().originalIntent).toBe('First request');

    await useDeepAgentStore.getState().sendMessage('Follow-up');
    expect(useDeepAgentStore.getState().originalIntent).toBe('First request');
  });

  it('handles clarification SSE event by setting awaiting_clarification', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Do something vague');
    expect(capturedOnEvent).not.toBeNull();

    capturedOnEvent!({
      type: 'clarification',
      message: 'Need more info',
      questions: ['What specifically?', 'Which format?'],
    });

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('awaiting_clarification');

    const clarifyMsg = state.messages.find((m) => m.messageType === 'clarification');
    expect(clarifyMsg).toBeDefined();
    expect(clarifyMsg!.content).toBe('Need more info');
    expect(clarifyMsg!.questions).toEqual([
      { question: 'What specifically?', options: [], multi_select: false },
      { question: 'Which format?', options: [], multi_select: false },
    ]);
  });

  it('handles plan SSE event with type field correctly', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Search and email');
    expect(capturedOnEvent).not.toBeNull();

    capturedOnEvent!({
      type: 'plan',
      plan: {
        reasoning: 'Will search then email',
        steps: [
          { step_number: 1, agent_id: 'a1', agent_name: 'Searcher', description: 'Search', expected_input: 'query' },
        ],
      },
    });

    const state = useDeepAgentStore.getState();
    expect(state.planStatus).toBe('awaiting_approval');
    expect(state.currentPlan).not.toBeNull();
    expect(state.currentPlan!.steps.length).toBe(1);
  });

  it('sends original intent and includes clarification questions in history', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    let capturedIntent = '';
    let capturedHistory: { role: string; content: string }[] = [];
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (intent: string, hist: { role: string; content: string }[], onEvent: (event: unknown) => void) => {
        capturedIntent = intent;
        capturedHistory = hist;
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Search for restaurants');
    capturedOnEvent!({
      type: 'clarification',
      message: 'Need details',
      questions: [{ question: 'Which city?', options: ['Athens', 'Patras'] }, { question: 'Cuisine type?', options: [] }],
    });
    capturedOnEvent!({ type: 'done' });

    await useDeepAgentStore.getState().sendMessage('Athens, Greek food');

    expect(capturedIntent).toBe('Search for restaurants');

    const clarifyInHistory = capturedHistory.find(
      (m) => m.role === 'assistant' && m.content.includes('1. Which city?'),
    );
    expect(clarifyInHistory).toBeDefined();
    expect(clarifyInHistory!.content).toContain('2. Cuisine type?');
  });

  it('loadConversation hydrates messages from the API', async () => {
    mockGetConversation.mockResolvedValue({
      id: 'conv-99',
      title: 'Loaded conv',
      status: 'completed',
      messages: [
        { id: 'm1', conversation_id: 'conv-99', role: 'user', content: 'Find places', message_type: 'message', created_at: '2026-04-27T10:00:00Z' },
        {
          id: 'm2', conversation_id: 'conv-99', role: 'assistant',
          content: JSON.stringify({ reasoning: 'Will search', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Searcher', description: 'Search', expected_input: '' }] }),
          message_type: 'plan', created_at: '2026-04-27T10:00:01Z',
        },
        { id: 'm3', conversation_id: 'conv-99', role: 'assistant', content: 'Results found.', message_type: 'step_result', metadata: { step: 1 }, created_at: '2026-04-27T10:00:02Z' },
      ],
    });

    await useDeepAgentStore.getState().loadConversation('conv-99');

    const state = useDeepAgentStore.getState();
    expect(state.conversationId).toBe('conv-99');
    expect(state.messages.length).toBe(3);
    expect(state.messages[0].role).toBe('user');
    expect(state.messages[1].messageType).toBe('plan');
    expect(state.messages[1].plan).toBeDefined();
    expect(state.messages[1].plan!.steps.length).toBe(1);
    expect(state.planStatus).toBe('done');
  });

  it('loadConversation handles API errors gracefully', async () => {
    mockGetConversation.mockRejectedValue(new Error('Network error'));

    await useDeepAgentStore.getState().loadConversation('bad-id');

    const state = useDeepAgentStore.getState();
    expect(state.error).toBe('Failed to load conversation');
    expect(state.planStatus).toBe('error');
  });

  it('coerces object plan reasoning to string in plan SSE event', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Search and email');
    expect(capturedOnEvent).not.toBeNull();

    capturedOnEvent!({
      type: 'plan',
      plan: {
        reasoning: 'Will search then email',
        steps: [
          {
            step_number: 1,
            agent_id: 'a1',
            agent_name: 'Searcher',
            description: 'Search for data',
            expected_input: { query: 'some search' },
          },
        ],
      },
    });

    const state = useDeepAgentStore.getState();
    const planMsg = state.messages.find((m) => m.messageType === 'plan');
    expect(planMsg).toBeDefined();
    expect(typeof planMsg!.content).toBe('string');
  });

  it('coerces object step_done result to string', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Test');
    capturedOnEvent!({
      type: 'plan',
      plan: { reasoning: 'plan', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'A', description: 'D', expected_input: '' }] },
    });

    useDeepAgentStore.setState({ conversationId: 'conv-1', originalIntent: 'Test' });

    let execOnEvent: ((event: unknown) => void) | null = null;
    mockStartDeepAgentRun.mockResolvedValue({ run_id: 'run-coerce' });
    mockSubscribeRunEvents.mockImplementation(
      (_runId: string, onEvent: (event: unknown) => void) => {
        execOnEvent = onEvent;
        return mockController;
      },
    );
    await useDeepAgentStore.getState().approvePlan();

    execOnEvent!({
      type: 'step_done',
      step: 1,
      result: { to: 'user@test.com', subject: 'Hello', body: 'World' },
    });

    const state = useDeepAgentStore.getState();
    const stepMsg = state.messages.find((m) => m.messageType === 'step_result');
    expect(stepMsg).toBeDefined();
    expect(typeof stepMsg!.content).toBe('string');
    expect(stepMsg!.content).toContain('user@test.com');
  });

  it('marks a step that was stopped for doing nothing', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        onEvent({
          type: 'plan',
          plan: { reasoning: 'plan', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'A', description: 'D', expected_input: '' }] },
        });
        return mockController;
      },
    );
    await useDeepAgentStore.getState().sendMessage('Test');
    useDeepAgentStore.setState({ conversationId: 'conv-1', originalIntent: 'Test' });

    let execOnEvent: ((event: unknown) => void) | null = null;
    mockStartDeepAgentRun.mockResolvedValue({ run_id: 'run-idle' });
    mockSubscribeRunEvents.mockImplementation(
      (_runId: string, onEvent: (event: unknown) => void) => {
        execOnEvent = onEvent;
        return mockController;
      },
    );
    await useDeepAgentStore.getState().approvePlan();

    execOnEvent!({ type: 'step_done', step: 1, result: 'Half of it', went_idle: true });

    const stepMsg = useDeepAgentStore.getState().messages.find((m) => m.messageType === 'step_result');
    expect(stepMsg!.metadata).toEqual({ step: 1, went_idle: true });
  });

  describe('reconnectRun', () => {
    it('transitions planStatus to done when run is already completed', async () => {
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-1', status: 'done' });

      useDeepAgentStore.setState({
        runId: 'run-1',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-1');

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('done');
      expect(state.running).toBe(false);
      expect(state.runId).toBeNull();
      expect(mockSubscribeRunEvents).not.toHaveBeenCalled();
    });

    it('transitions planStatus to error when run has error status', async () => {
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-1', status: 'error' });

      useDeepAgentStore.setState({
        runId: 'run-1',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-1');

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('error');
      expect(state.running).toBe(false);
      expect(state.runId).toBeNull();
    });

    it('transitions planStatus to stopped when run was terminated', async () => {
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-1', status: 'terminated' });

      useDeepAgentStore.setState({
        runId: 'run-1',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-1');

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('stopped');
      expect(state.running).toBe(false);
    });

    it('subscribes to events when run is still running', async () => {
      const mockController = { abort: vi.fn(), signal: new AbortController().signal };
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-1', status: 'running', last_event_id: 'evt-5' });
      mockSubscribeRunEvents.mockReturnValue(mockController);

      useDeepAgentStore.setState({
        runId: 'run-1',
        planStatus: 'done',
        running: false,
      });

      await useDeepAgentStore.getState().reconnectRun('run-1');

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('executing');
      expect(state.running).toBe(true);
      expect(mockSubscribeRunEvents).toHaveBeenCalledWith(
        'run-1',
        expect.any(Function),
        expect.any(Function),
        expect.any(Function),
        'evt-5',
        expect.any(Function),
      );
    });

    it('says that the state is not known when status API throws, and keeps the run', async () => {
      mockGetRunStatus.mockRejectedValue(new Error('Not found'));

      useDeepAgentStore.setState({
        runId: 'run-1',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-1');

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('unknown');
      expect(state.running).toBe(false);
      expect(state.runId).toBe('run-1');
    });
  });

  describe('SSE stream-close safety net', () => {
    it('does not call a plan done when the stream ends without its last event', async () => {
      const mockController = { abort: vi.fn(), signal: new AbortController().signal };
      let capturedOnDone: (() => void) | null = null;
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-2', status: 'running' });
      mockSubscribeRunEvents.mockImplementation(
        (_runId: string, _onEvent: unknown, _onError: unknown, onDone: () => void) => {
          capturedOnDone = onDone;
          return mockController;
        },
      );

      useDeepAgentStore.setState({
        runId: 'run-2',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-2');
      expect(capturedOnDone).not.toBeNull();

      capturedOnDone!();

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('error');
      expect(state.error).toContain('before the server said how this plan ended');
      expect(state.running).toBe(false);
      expect(state.runId).toBe('run-2');
    });

    it('only sets running=false when planStatus is not executing on SSE close', async () => {
      const mockController = { abort: vi.fn(), signal: new AbortController().signal };
      let capturedOnDone: (() => void) | null = null;
      let capturedOnEvent: ((event: unknown) => void) | null = null;
      mockGetRunStatus.mockResolvedValue({ run_id: 'run-3', status: 'running' });
      mockSubscribeRunEvents.mockImplementation(
        (_runId: string, onEvent: (event: unknown) => void, _onError: unknown, onDone: () => void) => {
          capturedOnEvent = onEvent;
          capturedOnDone = onDone;
          return mockController;
        },
      );

      useDeepAgentStore.setState({
        runId: 'run-3',
        planStatus: 'executing',
        running: true,
      });

      await useDeepAgentStore.getState().reconnectRun('run-3');

      capturedOnEvent!({
        type: 'done',
        summary: 'All done',
        step_count: 1,
        completed_count: 1,
      });

      expect(useDeepAgentStore.getState().planStatus).toBe('done');

      capturedOnDone!();

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('done');
      expect(state.running).toBe(false);
    });

    it('does not call a plan done on SSE close during approvePlan flow', async () => {
      const mockController = { abort: vi.fn(), signal: new AbortController().signal };
      let capturedOnDone: (() => void) | null = null;
      mockStartDeepAgentRun.mockResolvedValue({ run_id: 'run-approve' });
      mockSubscribeRunEvents.mockImplementation(
        (_runId: string, _onEvent: unknown, _onError: unknown, onDone: () => void) => {
          capturedOnDone = onDone;
          return mockController;
        },
      );
      mockSaveMessage.mockResolvedValue({});

      useDeepAgentStore.setState({
        currentPlan: { reasoning: 'test', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'A', description: 'D', expected_input: '' }] },
        conversationId: 'conv-1',
        originalIntent: 'test intent',
        planStatus: 'awaiting_approval',
      });

      await useDeepAgentStore.getState().approvePlan();
      expect(capturedOnDone).not.toBeNull();

      expect(useDeepAgentStore.getState().planStatus).toBe('executing');

      capturedOnDone!();

      const state = useDeepAgentStore.getState();
      expect(state.planStatus).toBe('error');
      expect(state.error).toContain('before the server said how this plan ended');
      expect(state.running).toBe(false);
      expect(state.runId).toBe('run-approve');
    });
  });

  it('coerces non-string clarification questions to strings', async () => {
    mockCreateConversation.mockResolvedValue({ id: 'conv-1', title: 'Test' });
    mockSaveMessage.mockResolvedValue({});

    let capturedOnEvent: ((event: unknown) => void) | null = null;
    const mockController = { abort: vi.fn(), signal: new AbortController().signal };
    mockStreamDeepAgentPlan.mockImplementation(
      (_intent: string, _hist: unknown[], onEvent: (event: unknown) => void) => {
        capturedOnEvent = onEvent;
        return mockController;
      },
    );

    await useDeepAgentStore.getState().sendMessage('Do something');
    capturedOnEvent!({
      type: 'clarification',
      message: { detail: 'Need more info' },
      questions: [{ query: 'Which one?' }, 'Normal question'],
    });

    const state = useDeepAgentStore.getState();
    const clarifyMsg = state.messages.find((m) => m.messageType === 'clarification');
    expect(clarifyMsg).toBeDefined();
    expect(typeof clarifyMsg!.content).toBe('string');
    expect(clarifyMsg!.questions!.every((q) => typeof q.question === 'string')).toBe(true);
  });
});

describe('toQuestions', () => {
  it('turns old string questions into questions without options', () => {
    expect(toQuestions(['Which city?', 'Budget?'])).toEqual([
      { question: 'Which city?', options: [], multi_select: false },
      { question: 'Budget?', options: [], multi_select: false },
    ]);
  });

  it('keeps questions with options, and makes odd option values text', () => {
    expect(toQuestions([{ question: 'Which city?', options: ['Athens', 2] }, { question: 'Why?' }])).toEqual([
      { question: 'Which city?', options: ['Athens', '2'], multi_select: false },
      { question: 'Why?', options: [], multi_select: false },
    ]);
  });

  it('drops questions without text and things that are no question', () => {
    expect(toQuestions(['', '  ', null, { question: ' ' }, { query: 'x' }, 'Budget?'])).toEqual([
      { question: 'Budget?', options: [], multi_select: false },
    ]);
  });

  it('offers each option once', () => {
    expect(toQuestions([{ question: 'Which city?', options: ['Athens', 'Patras', 'Athens', '', 2, '2'] }])).toEqual([
      { question: 'Which city?', options: ['Athens', 'Patras', '2'], multi_select: false },
    ]);
  });

  it('keeps multi select only when it is true and there are two options or more', () => {
    expect(
      toQuestions([
        { question: 'Which cities?', options: ['Athens', 'Patras'], multi_select: true },
        { question: 'One city?', options: ['Athens', 'Athens'], multi_select: true },
        { question: 'Which cuisines?', options: ['Greek', 'Italian'], multi_select: 'true' },
        { question: 'Budget?', multi_select: true },
      ]).map((q) => q.multi_select),
    ).toEqual([true, false, false, false]);
  });

  it('has none when there are none', () => {
    expect(toQuestions(undefined)).toEqual([]);
  });
});
