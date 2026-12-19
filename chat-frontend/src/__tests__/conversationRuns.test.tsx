import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { resumeRun, startRun, terminateRun } from '../api/runs';
import { generateChatTitle, startRoute, uploadAttachment } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import ChatView from '../components/chat/ChatView';
import { isRunningHere } from '../stores/runTurn';
import { useAuthStore } from '../stores/authStore';
import { useChatStore } from '../stores/chatStore';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, records, streams, write } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(), generateChatTitle: vi.fn(),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn() }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

const AGENT = { ...AGENT_CONVERSATION, id: 'c2', threadId: 'thread-2' };
const OTHER = { ...CONVERSATION, id: 'c3', threadId: 'thread-3', workflowId: undefined };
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

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  vi.mocked(generateChatTitle).mockResolvedValue('Title');
  vi.mocked(fetchWorkflowAvgDuration).mockResolvedValue({} as never);
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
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
    }
    await flush();
  };

  it('does not follow a run twice, so its answer is there once', async () => {
    const { agent } = await both();
    agent.send({ type: 'done', response: 'Hello' });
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
    await finishRun();
    expect(contents('c2')).toEqual(['user: Hi', 'assistant: Hello']);
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(s().runningConversationIds.size).toBe(0);
  });

  it('picks up a run once when two pages ask at the same time', async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    emptyPage();
    await s().hydrate();
    await Promise.all([s().switchConversation('c1'), s().switchConversation('c1')]);
    expect(streams.filter((x) => !x.controller.signal.aborted)).toHaveLength(1);
  });

  it('shows a run that has ended once when two pages ask at the same time', async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    emptyPage();
    write('run-1', { type: 'done', response: 'The memo.' });
    await s().hydrate();
    await Promise.all([s().switchConversation('c1'), s().switchConversation('c1')]);
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(streams.filter((x) => !x.controller.signal.aborted)).toEqual([]);
  });

  it('shows the run on the screen as running, also when another one begins behind it', async () => {
    const uploading = later<{ attachment: never }>();
    vi.mocked(uploadAttachment).mockReturnValue(uploading.promise as never);
    await openPage(AGENT, CONVERSATION);
    await s().sendMessage('Hi');
    void s()._executeWorkflow('wf', 'Write it', { conversationId: 'c1' });
    expect(isRunningHere(s())).toBe(true);
    await s().switchConversation('c1');
    expect(isRunningHere(s())).toBe(true);
  });

  it('finds each run again after a reload, when its conversation is opened', async () => {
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
    await s().switchConversation('c1');
    await s().switchConversation('c3');
    expect(streams.map((x) => x.id)).toEqual(['run-1', 'run-3']);
    expect([...s().runningConversationIds]).toEqual(['c1', 'c3']);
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
  const writes = () => history.updateMessage.mock.calls.length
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
    expect(terminateRun).not.toHaveBeenCalled();
    await flush();
    expect(writes()).toBe(before);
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
      const l = later<Awaited<ReturnType<typeof startRoute>>>();
      vi.mocked(startRoute).mockReturnValue(l.promise);
      useChatStore.setState({ mode: 'auto', selectedWorkflowId: null, conversations: s().conversations.map((c) => ({ ...c, workflowId: undefined })) });
      return { reply: () => l.reply({ run_id: 'route', thread_id: 't', status: 'queued' }) };
    }, () => s().sendMessage('Write it')],
    ['a conversation is made', () => {
      const l = later<unknown>();
      history.createConversation.mockReturnValue(l.promise);
      useChatStore.setState({ activeConversationId: null });
      return { reply: () => l.reply(row('c9', 'thread-9')) };
    }, () => s().sendMessage('Write it')],
    ['a conversation is read', () => {
      const l = later<unknown>();
      history.fetchMessages.mockReturnValueOnce(l.promise as never);
      return { reply: () => l.reply({ messages: [{
        id: 'r', chat_id: 'c1', query: 'Write it', response: '', order_number: 1, workflow_name: null, message_type: 'pending',
        created_at: 'x', metadata: { run_id: 'run-1', workflow_id: 'wf' },
      }], has_more: false }) };
    }, () => s().switchConversation('c1')],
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
  });
});

describe('a deleted conversation', () => {
  it('is not followed any more', async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    await s().deleteConversation('c1');
    expect(streams[0].controller.signal.aborted).toBe(true);
    expect(s().runningConversationIds.size).toBe(0);
  });
});

it('stops the agent of the conversation on the screen', async () => {
  await openPage(AGENT, CONVERSATION);
  await s().sendMessage('Hi');
  await s().hydrate();
  vi.mocked(terminateRun).mockResolvedValue({ terminated: true, outcome: 'ended', message: '', thread_id: 't' } as never);
  await s().stopExecution();
  expect(terminateRun).toHaveBeenCalledWith('agent');
});
