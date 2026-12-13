import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { streamAgentChat } from '../api/agents';
import { getRunStatus, resumeRun, startRun, subscribeRunEvents } from '../api/runs';
import { generateChatTitle, matchWorkflowRoute, terminateThread, uploadAttachment } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import ChatView from '../components/chat/ChatView';
import { isRunningHere } from '../stores/runTurn';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import type { PendingRouteMatch } from '../types/chat';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, open, records, streams } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn(),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn() }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));

const AGENT = { ...AGENT_CONVERSATION, id: 'c2', threadId: 'thread-2' };
const OTHER = { ...CONVERSATION, id: 'c3', threadId: 'thread-3', workflowId: undefined };
const AUTO = { ...CONVERSATION, workflowId: undefined };
const PAY = { id: 'wf9', name: 'Pay', description: '' };
const s = () => useChatStore.getState();
const flush = () => new Promise((r) => setTimeout(r, 0));
const saved = (id: string) => records.filter((r) => r.chat_id === id).map((r) => `${r.message_type}: ${r.response}`);
const row = (id: string, thread_id: string, extra = {}) =>
  ({ id, title: 'x', mode: 'manual', workflow_id: 'wf', thread_id, created_at: 'x', ...extra });

/** A reply that comes when the test says so. */
function later<T>() {
  let reply!: (value: T) => void;
  const promise = new Promise<T>((r) => { reply = r; });
  return { promise, reply };
}

const proposal = (over: Partial<PendingRouteMatch> = {}): PendingRouteMatch => ({
  conversationId: 'c1', userMessage: 'Pay Bob', matchedWorkflow: PAY, alternatives: [{ id: 'wf8', name: 'Other', description: '' }],
  rejected: false, userMessageId: 'm1', ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  vi.mocked(generateChatTitle).mockResolvedValue('Title');
  vi.mocked(fetchWorkflowAvgDuration).mockResolvedValue({} as never);
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'running', last_event_id: '1-0' });
  vi.mocked(matchWorkflowRoute).mockResolvedValue({ matched_workflow: PAY, alternatives: [], available_workflows: [] });
  history.listConversations.mockResolvedValue([
    row('c1', 'thread-1'), row('c2', 'thread-2', { agent_id: 'a1', conversation_type: 'agent' }),
  ]);
});

describe('two runs at work, and another page is opened', () => {
  async function both() {
    await openPage(CONVERSATION, AGENT);
    await s().sendMessage('Write it');
    await s().switchConversation('c2');
    useChatStore.setState({ positionMode: 'agents', selectedAgentId: 'a1' });
    await s().sendMessage('Hi');
    return { agent: streams.find((x) => x.id === 'agent')! };
  }
  const finishRun = async () => {
    for (const st of streams.filter((x) => x.id === 'run-1')) {
      st.send({ type: 'done', response: 'The memo.' });
      st.end();
    }
    await flush();
  };

  it('does not follow a run twice, so its answer is there once', async () => {
    const { agent } = await both();
    agent.send({ type: 'done', response: 'Hello' });
    agent.end();
    await s().hydrate();
    await finishRun();
    expect(streams.filter((x) => x.id === 'run-1')).toHaveLength(1);
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
  });

  it('keeps both streams, the screen and the answers', async () => {
    const { agent } = await both();
    await s().hydrate();
    expect(streams.map((x) => x.controller.signal.aborted)).toEqual([false, false]);
    expect(s().activeConversationId).toBe('c2');
    expect(isRunningHere(s())).toBe(true);
    agent.send({ type: 'done', response: 'Hello' });
    agent.end();
    await finishRun();
    expect(contents('c2')).toEqual(['user: Hi', 'assistant: Hello']);
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(s().runningConversationIds.size).toBe(0);
  });

  it('picks up a run once when two pages ask at the same time', async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    emptyPage();
    await Promise.all([s().hydrate(), s().hydrate()]);
    expect(streams.filter((x) => !x.controller.signal.aborted)).toHaveLength(1);
  });

  it.each([['open', true], ['not loaded', false]])('shows a run that has ended once when two pages ask at the same time: %s', async (_what, isOpen) => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    const last_event = { type: 'done', response: 'The memo.' };
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'done', last_event: last_event as never });
    if (isOpen) await openPage(CONVERSATION);
    else emptyPage();
    await Promise.all([s().hydrate(), s().hydrate()]);
    if (!isOpen) await s().switchConversation('c1');
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(saved('c1')).toEqual(['exchange: The memo.']);
  });

  it('shows the run on the screen as running, also when another one begins behind it', async () => {
    const uploading = later<{ attachment: never }>();
    vi.mocked(uploadAttachment).mockReturnValue(uploading.promise as never);
    vi.mocked(getRunStatus).mockReturnValue(new Promise(() => {}));
    await openPage(AGENT, CONVERSATION);
    await s().sendMessage('Hi');
    void s()._executeWorkflow('wf', 'Write it', undefined, undefined, undefined, undefined, undefined, undefined, 'c1');
    expect(isRunningHere(s())).toBe(true);
    await s().switchConversation('c1');
    expect(isRunningHere(s())).toBe(true);
  });

  it('keeps both runs for after a reload', async () => {
    await openPage(CONVERSATION, OTHER);
    await s().sendMessage('One');
    await s().switchConversation('c3');
    vi.mocked(startRun).mockResolvedValue({ run_id: 'run-3', thread_id: 'thread-3', status: 'queued' });
    useChatStore.setState({ selectedWorkflowId: 'wf' });
    await s().sendMessage('Three');
    emptyPage();
    streams.length = 0;
    history.listConversations.mockResolvedValue([row('c1', 'thread-1'), row('c3', 'thread-3')]);
    await s().hydrate();
    expect(streams.map((x) => x.id).sort()).toEqual(['run-1', 'run-3']);
  });
});

it('a new chat leaves the runs at work', async () => {
  await openPage(CONVERSATION);
  await s().sendMessage('Write it');
  s().resetChat();
  expect(isRunningHere(s())).toBe(false);
  streams[0].send({ type: 'done', response: 'The memo.' });
  expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
});

describe('a proposed workflow', () => {
  it.each([
    ['confirmed', () => s().confirmWorkflow(), 'wf9'],
    ['replaced by an alternative', () => s().selectAlternative('wf8'), 'wf8'],
  ])('runs in its own conversation when it is %s from another one', async (_how, act, workflow) => {
    await openPage(CONVERSATION, OTHER);
    const record = await history.saveMessage('c1', { query: 'Pay Bob', response: '', message_type: 'pending' });
    useChatStore.setState({ pendingRouteMatch: proposal({ messageRecordId: record.id }) });
    await s().switchConversation('c3');
    await act();
    await flush();
    expect(startRun).toHaveBeenCalledWith(workflow, 'Pay Bob', 'thread-1', undefined);
    streams[0].send({ type: 'done', response: 'Paid.' });
    await flush();
    expect(contents('c3')).toEqual([]);
    expect(saved('c1')).toEqual(['exchange: Paid.']);
    expect(saved('c3')).toEqual([]);
  });

  it('is shown only there', async () => {
    await openPage(CONVERSATION, OTHER);
    useChatStore.setState({
      pendingRouteMatch: proposal(),
      conversations: s().conversations.map((c) => ({ ...c, messages: [{ id: 'm', role: 'user', content: 'Hey', timestamp: 'x' }] })),
    });
    Element.prototype.scrollIntoView = vi.fn();
    const { rerender } = render(<MemoryRouter><ChatView /></MemoryRouter>);
    expect(screen.getByText('Suggested Workflow')).toBeInTheDocument();
    await s().switchConversation('c3');
    rerender(<MemoryRouter><ChatView /></MemoryRouter>);
    expect(screen.queryByText('Suggested Workflow')).not.toBeInTheDocument();
  });

  it('is still of its conversation after a reload, and one that does not say of which is forgotten', async () => {
    await openPage(AUTO);
    useChatStore.setState({ mode: 'auto', selectedWorkflowId: null, selectedJobPositionId: null });
    await s().sendMessage('Pay Bob');
    expect(s().pendingRouteMatch?.conversationId).toBe('c1');
    emptyPage();
    await s().hydrate();
    expect(s().pendingRouteMatch?.conversationId).toBe('c1');

    emptyPage();
    localStorage.setItem('chat-pending-route-match', JSON.stringify(proposal({ conversationId: undefined })));
    await s().hydrate();
    expect(s().pendingRouteMatch).toBeNull();
  });

  it('keeps its files when another page is opened', async () => {
    const files = [new File(['x'], 'x.txt')];
    await openPage(CONVERSATION);
    useChatStore.setState({ pendingRouteMatch: proposal({ files }) });
    localStorage.setItem('chat-pending-route-match', JSON.stringify(proposal()));
    await s().hydrate();
    expect(s().pendingRouteMatch?.files).toBe(files);
  });

  it('is dismissed in the record of its request', async () => {
    await openPage(CONVERSATION, OTHER);
    const record = await history.saveMessage('c1', { query: 'Pay Bob', response: '', message_type: 'pending' });
    useChatStore.setState({ pendingRouteMatch: proposal({ messageRecordId: record.id }) });
    await s().switchConversation('c3');
    s().cancelRouteMatch();
    await flush();
    expect(records).toHaveLength(1);
    expect(saved('c1')[0]).toMatch(/^dismissed: .*Pay/);
  });

  it('is made again from the history of its conversation, and a failure is told there', async () => {
    await openPage(CONVERSATION, OTHER);
    useChatStore.setState({
      pendingRouteMatch: proposal(),
      conversations: s().conversations.map((c) => ({ ...c, messages: [{ id: 'm', role: 'user', content: `Text of ${c.id}`, timestamp: 'x' }] })),
    });
    const routing = later<never>();
    vi.mocked(matchWorkflowRoute).mockReturnValue(routing.promise.then(() => { throw new Error('No router'); }));
    await s().switchConversation('c3');
    const asked = s().submitRoutingClarification('Cheaper');
    expect(isRunningHere(s())).toBe(false);
    routing.reply(undefined as never);
    await asked;
    expect(vi.mocked(matchWorkflowRoute).mock.calls[0][2]?.conversationHistory).toEqual([{ role: 'user', content: 'Text of c1' }]);
    expect(contents('c3')).toEqual(['user: Text of c3']);
    expect(contents('c1')[1]).toMatch(/No router/);
  });

  it('does not come back when it was dismissed while a new one was made', async () => {
    await openPage(CONVERSATION);
    const routing = later<Awaited<ReturnType<typeof matchWorkflowRoute>>>();
    vi.mocked(matchWorkflowRoute).mockReturnValue(routing.promise);
    useChatStore.setState({ pendingRouteMatch: proposal() });
    const asked = s().submitRoutingClarification('Cheaper');
    s().cancelRouteMatch();
    routing.reply({ matched_workflow: PAY, alternatives: [], available_workflows: [] });
    await asked;
    expect(s().pendingRouteMatch).toBeNull();
  });
});

describe('finding a workflow', () => {
  it('reads only the conversation of the request, whatever is on the screen', async () => {
    await openPage(AUTO, OTHER);
    useChatStore.setState({
      mode: 'auto', selectedWorkflowId: null,
      conversations: s().conversations.map((c) => (c.id === 'c3' ? { ...c, messages: [
        { id: 'x', role: 'user', content: 'SECRET of c3', timestamp: 'x' }, { id: 'y', role: 'assistant', content: 'answer c3', timestamp: 'x' },
      ] } : c)),
    });
    const sent = s().sendMessage('route me');
    await s().switchConversation('c3');
    await sent;
    expect(vi.mocked(matchWorkflowRoute).mock.calls[0][2]?.conversationHistory).toBeUndefined();
  });

  it.each([
    ['finds none', () => vi.mocked(matchWorkflowRoute).mockResolvedValue({ matched_workflow: null, alternatives: [], available_workflows: [] }), /^no_match: /],
    ['fails', () => vi.mocked(matchWorkflowRoute).mockRejectedValue(new Error('No router')), /^error: .*No router/],
  ])('saves one record when it %s', async (_what, given, expected) => {
    given();
    await openPage(AUTO);
    useChatStore.setState({ mode: 'auto', selectedWorkflowId: null });
    await s().sendMessage('route me');
    await flush();
    expect(saved('c1')).toEqual([expect.stringMatching(expected)]);
  });
});

describe('a new conversation', () => {
  it('does not take the place of the one that was opened meanwhile', async () => {
    await openPage(OTHER);
    useChatStore.setState({ activeConversationId: null, selectedWorkflowId: 'wf' });
    const created = later<unknown>();
    history.createConversation.mockReturnValue(created.promise);
    const sent = s().sendMessage('Write it');
    await s().switchConversation('c3');
    created.reply(row('c9', undefined as never));
    await sent;
    expect(s().activeConversationId).toBe('c3');
    expect(contents('c9')).toEqual(['user: Write it']);
  });
});

describe('an old question that does not say who asked it', () => {
  const asked = (over = {}) => records.push({
    id: 'old', chat_id: 'c4', query: 'Go', response: 'Which city?', order_number: 1, workflow_name: null, message_type: 'clarifier',
    metadata: { interrupt_node: 'n', interrupt_type: 'clarification', notification_channel: 'chat', ...over }, created_at: 'x',
  });

  it.each([
    ['workflow', { ...CONVERSATION, id: 'c4', workflowId: undefined }],
    ['thread', { ...CONVERSATION, id: 'c4', threadId: undefined }],
  ])('gives the answer back and says why: no %s', async (_what, conversation) => {
    asked();
    await openPage(conversation);
    await s().sendMessage('Paris');
    expect(s().returned).toEqual({ conversationId: 'c4', text: 'Paris', attachments: [] });
    expect(s().notice).toMatchObject({ conversationId: 'c4', failed: true, text: expect.stringMatching(/cannot be answered/) });
    expect(contents('c4')).toEqual(['user: Go', 'interrupt: Which city?']);
    expect(resumeRun).not.toHaveBeenCalled();
  });

  it('is not sent to the workflow that happens to be selected, and the text can be sent as a new request', async () => {
    asked();
    await openPage({ ...CONVERSATION, id: 'c4', workflowId: undefined });
    useChatStore.setState({ selectedWorkflowId: 'unrelated' });
    await s().sendMessage('Paris');
    expect(resumeRun).not.toHaveBeenCalled();
    await s().sendMessage('Go to Paris');
    expect(startRun).toHaveBeenCalled();
  });
});

describe('signing out', () => {
  const signOut = () => useAuthStore.getState().clearSession();
  const writes = () => history.saveMessage.mock.calls.length + history.updateMessage.mock.calls.length
    + history.updateConversation.mock.calls.length;

  it('stops every stream, forgets the runs and saves nothing after it', async () => {
    await openPage(CONVERSATION, AGENT);
    await s().sendMessage('Write it');
    await s().switchConversation('c2');
    useChatStore.setState({ positionMode: 'agents', selectedAgentId: 'a1' });
    await s().sendMessage('Hi');
    signOut();
    const before = writes();
    expect(streams.map((x) => x.controller.signal.aborted)).toEqual([true, true]);
    await flush();
    expect(writes()).toBe(before);
    expect(localStorage.getItem('chat-active-run')).toBeNull();
    expect(s().runningConversationIds.size).toBe(0);
    await s().hydrate();
    expect(streams).toHaveLength(2);
  });

  const DURING: [string, () => { reply: () => void }, () => Promise<unknown>][] = [
    ['a run is started', () => {
      const l = later<Awaited<ReturnType<typeof startRun>>>();
      vi.mocked(startRun).mockReturnValue(l.promise);
      return { reply: () => l.reply({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' }) };
    }, () => s().sendMessage('Write it')],
    ['a file is uploaded', () => {
      const l = later<{ attachment: never }>();
      vi.mocked(uploadAttachment).mockReturnValue(l.promise as never);
      return { reply: () => l.reply({ attachment: {} as never }) };
    }, () => s().sendMessage('Write it', [new File(['x'], 'x.txt')])],
    ['a workflow is looked for', () => {
      const l = later<Awaited<ReturnType<typeof matchWorkflowRoute>>>();
      vi.mocked(matchWorkflowRoute).mockReturnValue(l.promise);
      useChatStore.setState({ mode: 'auto', selectedWorkflowId: null, conversations: s().conversations.map((c) => ({ ...c, workflowId: undefined })) });
      return { reply: () => l.reply({ matched_workflow: PAY, alternatives: [], available_workflows: [] }) };
    }, () => s().sendMessage('Write it')],
    ['a conversation is made', () => {
      const l = later<unknown>();
      history.createConversation.mockReturnValue(l.promise);
      useChatStore.setState({ activeConversationId: null });
      return { reply: () => l.reply(row('c9', 'thread-9')) };
    }, () => s().sendMessage('Write it')],
    ['the runs are looked up', () => {
      localStorage.setItem('chat-active-run', JSON.stringify({ conversationId: 'c1', runId: 'run-1', startedAt: Date.now(), messageRecordId: 'r' }));
      const l = later<Awaited<ReturnType<typeof getRunStatus>>>();
      vi.mocked(getRunStatus).mockReturnValue(l.promise);
      return { reply: () => l.reply({ run_id: 'run-1', status: 'running', last_event_id: '1-0' }) };
    }, () => s().hydrate()],
  ];
  it.each(DURING)('ends it all while %s', async (_what, prepare, act) => {
    await openPage(CONVERSATION);
    const { reply } = prepare();
    const acted = act();
    await flush();
    signOut();
    const before = [writes(), vi.mocked(startRun).mock.calls.length];
    reply();
    await acted;
    await flush();
    expect([writes(), vi.mocked(startRun).mock.calls.length]).toEqual(before);
    expect(streams).toEqual([]);
    expect(s().conversations).toEqual([]);
    expect(s().runningConversationIds.size).toBe(0);
    expect(s().pendingRouteMatch).toBeNull();
    expect(localStorage.getItem('chat-active-run')).toBeNull();
  });
});

describe('a deleted conversation', () => {
  it('is not followed any more, also after a reload', async () => {
    await openPage(CONVERSATION);
    useChatStore.setState({ pendingRouteMatch: proposal() });
    await s().sendMessage('Write it');
    await s().deleteConversation('c1');
    expect(streams[0].controller.signal.aborted).toBe(true);
    expect(localStorage.getItem('chat-active-run')).toBeNull();
    expect(s().pendingRouteMatch).toBeNull();
    expect(s().runningConversationIds.size).toBe(0);
  });
});

it('stops the agent of the conversation on the screen', async () => {
  await openPage(AGENT, CONVERSATION);
  await s().sendMessage('Hi');
  await s().hydrate();
  vi.mocked(terminateThread).mockResolvedValue({ terminated: true, outcome: 'ended', message: '', thread_id: 't' } as never);
  await s().stopExecution();
  expect(terminateThread).toHaveBeenCalledWith('thread-2');
});
