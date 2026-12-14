import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import * as api from '../api/deepAgent';
import type { DeepAgentConversation, DeepAgentSSEEvent } from '../api/deepAgent';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { waitingPlan } from './waitingPlan';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import DeepAgentPage from '../pages/DeepAgentPage';
import ThreadsPage from '../pages/ThreadsPage';

vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), startDeepAgentRun: vi.fn(), resumeDeepAgentRun: vi.fn(), subscribeDeepAgentRunEvents: vi.fn(),
  getDeepAgentRunStatus: vi.fn(), terminateDeepAgentRun: vi.fn(), createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn(), getDeepAgentConversation: vi.fn(),
}));
vi.mock('../api/llm', () => ({ listLLMConfigs: vi.fn().mockResolvedValue([]) }));
vi.mock('../api/history', () => ({
  listThreads: vi.fn().mockResolvedValue({ threads: [{ id: 'A', kind: 'deep_agent', title: 'A', conversation_type: 'deep_agent' }], has_more: false, total: 1 }),
}));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));

const PLAN = { reasoning: 'r', steps: [{ step_number: 1, agent_id: 'a1', agent_name: 'Writer', description: 'd', expected_input: '' }] };
const s = () => useDeepAgentStore.getState();
const flush = () => new Promise((r) => setTimeout(r, 0));
const runOf = (id: string) => ({
  id: 'r', conversation_id: 'A', role: 'system', content: id, message_type: 'message', metadata: { type: 'run_id', run_id: id },
  created_at: new Date().toISOString(),
});
const saves = () => vi.mocked(api.saveDeepAgentMessage).mock.calls.map(([conversation, , content]) => [conversation, content]);

/** Whether the server has a run of plan A. */
let isApproved: boolean;

/** Each stream that was opened, with the conversation that was asked about. It goes on after an abort, as a late event does. */
let streams: { id: string; send: (event: DeepAgentSSEEvent) => void; fail: (err: Error) => void; end: () => void; controller: AbortController }[];
const open = (id: string, send: never, fail: (err: Error) => void, end: () => void) => {
  const controller = new AbortController();
  streams.push({ id, send, fail, end, controller });
  return controller;
};

function later<T>() {
  let reply!: (value: T) => void;
  let refuse!: (err: Error) => void;
  const promise = new Promise<T>((r, f) => { [reply, refuse] = [r, f]; });
  return { promise, reply, refuse };
}

beforeEach(() => {
  vi.clearAllMocks();
  streams = [];
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(api.saveDeepAgentMessage).mockResolvedValue({} as never);
  vi.mocked(api.terminateDeepAgentRun).mockResolvedValue({} as never);
  vi.mocked(api.startDeepAgentRun).mockResolvedValue({ run_id: 'run-A', status: 'queued' });
  vi.mocked(api.subscribeDeepAgentRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(api.streamDeepAgentPlan).mockImplementation((_i, _h, e, f, d) => open('plan', e as never, f, d));
  vi.mocked(api.getDeepAgentRunStatus).mockResolvedValue({ run_id: 'run-A', status: 'running', last_event_id: '1-0' });
  isApproved = true;
  vi.mocked(api.getDeepAgentConversation).mockImplementation(async (id) => (id === 'A' && !isApproved ? waitingPlan(PLAN) : {
    id, title: id, status: id === 'A' ? 'executing' : 'completed', messages: id === 'A' ? [runOf('run-A')] : [],
  }));
});

const onA = (over = {}) => {
  isApproved = false;
  useDeepAgentStore.setState({ conversationId: 'A', currentPlan: PLAN, planStatus: 'awaiting_approval', originalIntent: 'x', ...over });
};
const onlyB = () => expect(s()).toMatchObject({ conversationId: 'B', planStatus: 'done', running: false, runId: null, messages: [], error: null, waiting: null });

describe('a plan that is not on the screen any more', () => {
  it('does not come into the one that is there, when its status arrives late', async () => {
    const status = later<api.DeepAgentRunStatusResponse>();
    vi.mocked(api.getDeepAgentRunStatus).mockReturnValue(status.promise);
    const loaded = s().loadConversation('A');
    await flush();
    await s().loadConversation('B');
    status.reply({ run_id: 'run-A', status: 'running', last_event_id: '1' });
    await loaded;
    expect(streams).toEqual([]);
    onlyB();
  });

  it('does not come into the one that is there, when its messages arrive late', async () => {
    const a = later<DeepAgentConversation>();
    vi.mocked(api.getDeepAgentConversation).mockReturnValueOnce(a.promise);
    const loaded = s().loadConversation('A');
    await s().loadConversation('B');
    a.reply({ id: 'A', title: 'A', status: 'executing', messages: [runOf('run-A')] });
    await loaded;
    onlyB();
    const failing = later<DeepAgentConversation>();
    vi.mocked(api.getDeepAgentConversation).mockReturnValueOnce(failing.promise);
    const failed = s().loadConversation('A');
    await s().loadConversation('B');
    failing.refuse(new Error('x'));
    await failed;
    onlyB();
  });

  it('neither shows nor saves late events there', async () => {
    onA();
    await s().approvePlan();
    await s().loadConversation('B');
    expect(streams[0].controller.signal.aborted).toBe(true);
    vi.mocked(api.saveDeepAgentMessage).mockClear();
    streams[0].send({ type: 'step_done', step: 1, result: 'secret of A' });
    streams[0].send({ type: 'step_clarification', step: 2, message: 'A asks', questions: [] });
    streams[0].fail(new Error('lost'));
    streams[0].end();
    onlyB();
    expect(saves()).toEqual([]);
  });

  it.each([
    ['a new text', () => s().sendMessage('Next')],
    ['a change', () => { s().rejectPlan('Shorter'); }],
  ])('neither shows nor saves a late plan there: %s', async (_what, ask) => {
    onA();
    await ask();
    await s().loadConversation('B');
    vi.mocked(api.saveDeepAgentMessage).mockClear();
    streams[0].send({ type: 'plan', plan: PLAN });
    streams[0].send({ type: 'clarification', message: 'A asks', questions: [] });
    streams[0].fail(new Error('lost'));
    streams[0].end();
    onlyB();
    expect(saves()).toEqual([]);
  });

  it.each([
    ['approved', () => s().approvePlan(), () => api.startDeepAgentRun, 'awaiting_approval'],
    ['answered', () => s().answerStepClarification('Yes'), () => api.resumeDeepAgentRun, 'awaiting_step_clarification'],
  ] as const)('keeps its run when it was %s just before', async (_what, act, request, planStatus) => {
    onA({ planStatus, pausedExecution: { pausedAtStep: 1, remainingSteps: [], accumulatedContext: '' } });
    const started = later<api.StartDeepAgentRunResponse>();
    vi.mocked(request()).mockReturnValue(started.promise);
    const acted = act();
    await s().loadConversation('B');
    started.reply({ run_id: 'run-A', status: 'queued' });
    await acted;
    expect(saves()).toContainEqual(['A', 'run-A']);
    expect(streams).toEqual([]);
    onlyB();
  });

  it('does not take the place of another one with a new conversation', async () => {
    const created = later<DeepAgentConversation>();
    vi.mocked(api.createDeepAgentConversation).mockReturnValue(created.promise);
    const sent = s().sendMessage('Plan it');
    await s().loadConversation('B');
    created.reply({ id: 'A', title: 'A', status: 'planning', messages: [] });
    await sent;
    expect(streams).toEqual([]);
    onlyB();
  });
});

describe('a plan that is on the screen', () => {
  it('is followed once', async () => {
    onA();
    await s().approvePlan();
    await Promise.all([s().reconnectRun('run-A'), s().reconnectRun('run-A')]);
    expect(streams.filter((x) => !x.controller.signal.aborted)).toHaveLength(1);
  });

  it('is followed once when the page that shows it is loaded meanwhile', async () => {
    const loaded = s().loadConversation('A');
    await flush();
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await loaded;
    await flush();
    expect(streams.filter((x) => !x.controller.signal.aborted)).toHaveLength(1);
  });

  it('is not loaded again when a message comes into some other conversation', async () => {
    useAuthStore.setState({ user: { id: 'u', username: 'ana', platform_role: 'user' } as never });
    useChatStore.setState({ hydrate: async () => {} });
    render(
      <MemoryRouter initialEntries={['/threads/A']}>
        <Routes><Route path="/threads/:conversationId" element={<ThreadsPage />} /></Routes>
      </MemoryRouter>,
    );
    await waitFor(() => expect(s().runId).toBe('run-A'));
    await act(async () => useChatStore.setState({ conversations: [] }));
    await act(flush);
    expect(api.getDeepAgentConversation).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['threads', '/threads/:conversationId', <ThreadsPage />],
    ['plan', '/deep-agent/:conversationId', <DeepAgentPage />],
  ])('is loaded when it is opened again after that has failed: %s page', async (_name, path, page) => {
    useAuthStore.setState({ user: { id: 'u', username: 'ana', platform_role: 'user' } as never });
    useChatStore.setState({ hydrate: async () => {} });
    const openIt = () => render(
      <MemoryRouter initialEntries={[path.replace(':conversationId', 'A')]}>
        <Routes><Route path={path} element={page} /></Routes>
      </MemoryRouter>,
    );
    const first = later<DeepAgentConversation>();
    vi.mocked(api.getDeepAgentConversation).mockReturnValueOnce(first.promise);
    const { unmount } = openIt();
    await waitFor(() => expect(api.getDeepAgentConversation).toHaveBeenCalled());
    await act(flush); // A chat that appears after the failure rightly asks again.
    await act(async () => first.refuse(new Error('offline')));
    await screen.findByText('Failed to load conversation');
    await act(flush);
    expect(api.getDeepAgentConversation).toHaveBeenCalledTimes(1);
    unmount();

    openIt();
    await waitFor(() => expect(s().runId).toBe('run-A'));
    expect(screen.queryByText('Failed to load conversation')).not.toBeInTheDocument();
    expect(api.getDeepAgentConversation).toHaveBeenCalledTimes(2);
  });

  it('keeps the messages of a plan that could not be made when it is opened again', async () => {
    onA({ planStatus: 'error', error: 'No model', messages: [{ id: 'm', role: 'user', content: 'Plan it', timestamp: '' }] });
    render(<MemoryRouter><DeepAgentChat /></MemoryRouter>);
    await act(flush);
    expect(api.getDeepAgentConversation).not.toHaveBeenCalled();
    expect(screen.getByText('No model')).toBeInTheDocument();
  });

  it('leaves the question of a step to the server, which saves it', async () => {
    onA();
    await s().approvePlan();
    streams[0].send({ type: 'step_clarification', step: 1, message: 'Which city?', questions: [] });
    expect(saves()).toEqual([['A', 'Plan approved.'], ['A', 'run-A']]);
  });
});

describe('signing out', () => {
  it('stops the stream of the plan, not the plan, and shows nothing of it', async () => {
    onA();
    await s().approvePlan();
    useAuthStore.getState().clearSession();
    expect(streams[0].controller.signal.aborted).toBe(true);
    expect(api.terminateDeepAgentRun).not.toHaveBeenCalled();
    expect(s()).toMatchObject({ conversationId: null, planStatus: 'idle', messages: [], runId: null });
  });

  it('saves nothing of a plan that was started just before', async () => {
    onA();
    const started = later<api.StartDeepAgentRunResponse>();
    vi.mocked(api.startDeepAgentRun).mockReturnValue(started.promise);
    const approved = s().approvePlan();
    useAuthStore.getState().clearSession();
    started.reply({ run_id: 'run-A', status: 'queued' });
    await approved;
    expect(saves()).toEqual([]);
    expect(streams).toEqual([]);
    expect(s().planStatus).toBe('idle');
  });
});
