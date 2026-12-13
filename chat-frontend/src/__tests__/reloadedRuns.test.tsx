import { beforeEach, describe, expect, it, vi } from 'vitest';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { getRunStatus, resumeRun, startRun, subscribeRunEvents } from '../api/runs';
import { matchWorkflowRoute, uploadAttachment } from '../api/chat';
import { isRunningHere } from '../stores/runTurn';
import { useChatStore } from '../stores/chatStore';
import { guardEvent } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, open, records, streams } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));

const s = () => useChatStore.getState();
const flush = () => new Promise((r) => setTimeout(r, 0));
const kept = () => localStorage.getItem('chat-active-run');
const HOUR = 3_600_000;
/** As axios says it (through `api/client`), and as `fetch` does. */
const NETWORK = () => Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' });
const FETCH = () => new TypeError('Failed to fetch');
const refusal = (status: number, message = 'No.') => Object.assign(new Error(message), { status });

beforeEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
  forget();
  emptyPage();
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(resumeAgentChat).mockImplementation((_a, _t, _d, _f, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  history.listConversations.mockResolvedValue([
    { id: 'c1', title: 'Memo', mode: 'manual', workflow_id: 'wf', thread_id: 'thread-1', created_at: 'x' },
  ]);
});

/** A run was started, and the page is loaded again after this time. */
async function reload(after = 0) {
  await openPage(CONVERSATION);
  await s().sendMessage('Write it');
  streams.length = 0;
  emptyPage();
  if (after) vi.useFakeTimers({ now: Date.now() + after, toFake: ['Date'] });
  await s().hydrate();
  await s().switchConversation('c1');
}
const status = (value: string, more = {}) =>
  vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: value, ...more });

describe('a run after a reload', () => {
  it.each(['running', 'queued', 'pending'])('is followed while it is %s', async (value) => {
    status(value);
    await reload();
    expect(streams.map((x) => x.id)).toEqual(['run-1']);
    expect(isRunningHere(s())).toBe(true);
    last().send({ type: 'done', response: 'The memo.' });
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(kept()).toBeNull();
  });

  it('without a trace is gone an hour later, and that is said and saved', async () => {
    status('pending');
    await reload(HOUR + 60_000);
    expect(streams).toEqual([]);
    expect(kept()).toBeNull();
    expect(contents('c1')).toEqual(['user: Write it', expect.stringMatching(/^system: .*not known how this ended/)]);
    expect(isRunningHere(s())).toBe(false);
  });

  it.each([
    ['network', NETWORK()], ['server', refusal(500)], ['gateway', refusal(502)],
  ])('is kept when the state cannot be asked for: %s', async (_what, err) => {
    vi.mocked(getRunStatus).mockRejectedValue(err);
    await reload();
    expect(kept()).toContain('run-1');
    expect(streams).toEqual([]);
    status('running', { last_event_id: '1-0' });
    await s().hydrate();
    expect(streams).toHaveLength(1);
  });

  it('is forgotten when the server refuses', async () => {
    vi.mocked(getRunStatus).mockRejectedValue(refusal(403));
    await reload();
    expect(kept()).toBeNull();
  });

  it.each([
    ['done', { type: 'done', response: 'The memo.' }, 'assistant: The memo.'],
    ['error', { type: 'error', message: 'No model.' }, 'system: Error: No model.'],
    ['terminated', { type: 'terminated', message: 'Stopped.' }, 'system: Stopped.'],
    ['interrupt', { type: 'interrupt', ...guardEvent({ to: 'board' }) }, 'interrupt: Writer wants to send memo'],
    ['interrupted', undefined, 'system: Error: It is not known how this ended.'],
  ])('that has ended shows how: %s', async (value, last_event, shown) => {
    status(value, { last_event });
    await reload();
    expect(contents('c1')[1].startsWith(shown)).toBe(true);
    expect(contents('c1')).toHaveLength(2);
    expect(kept()).toBeNull();
  });
});

describe('a stream that ends without a last event', () => {
  it('leaves the run for after a reload, and nothing false is saved', async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    last().end();
    await flush();
    expect(contents('c1')[1]).toMatch(/before the server said how this ended/);
    expect(kept()).toContain('run-1');
    expect(records.map((r) => r.message_type)).toEqual(['pending']);
  });

  it('is the end of an agent, which nobody can ask about', async () => {
    await openPage(AGENT_CONVERSATION);
    await s().sendMessage('Hi');
    last().end();
    await flush();
    expect(records.map((r) => r.message_type)).toEqual(['error']);
  });
});

describe('a start that failed', () => {
  it.each([
    ['workflow', CONVERSATION, () => vi.mocked(startRun).mockRejectedValue(refusal(409, 'A run is at work here.'))],
    ['agent', AGENT_CONVERSATION, () => vi.mocked(streamAgentChat).mockImplementation((_a, _m, _e, fail) => {
      queueMicrotask(() => fail(refusal(409, 'A run is at work here.')));
      return new AbortController();
    })],
  ])('is there with its reason after a reload: %s', async (_what, conversation, given) => {
    given();
    await openPage(conversation);
    await s().sendMessage('Write it');
    await flush();
    const said = ['user: Write it', 'system: Error: A run is at work here.'];
    expect(contents('c1')).toEqual(said);
    await openPage(conversation);
    expect(contents('c1')).toEqual(said);
  });

  it('is not certain when the connection was lost', async () => {
    vi.mocked(startRun).mockRejectedValue(NETWORK());
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    await flush();
    expect(contents('c1')[1]).toMatch(/^system: The connection was lost\. The server may have received this/);
    expect(records[0].response).toBe(contents('c1')[1].slice('system: '.length));
  });

  it('is certain when already the file could not be sent', async () => {
    vi.mocked(uploadAttachment).mockRejectedValue(NETWORK());
    await openPage(CONVERSATION);
    await s().sendMessage('Write it', [new File(['x'], 'x.txt')]);
    expect(contents('c1')[1]).toBe('system: Error: Network Error');
    expect(startRun).not.toHaveBeenCalled();
  });
});

describe('an answer on whose way the connection was lost', () => {
  const ask = async (conversation: typeof CONVERSATION) => {
    await openPage(conversation);
    await s().sendMessage('Write it');
    last().send({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }) });
    last().end();
    await flush();
  };

  it.each([
    ['workflow', CONVERSATION, () => vi.mocked(resumeRun).mockRejectedValue(NETWORK())],
    ['agent', AGENT_CONVERSATION, () => vi.mocked(resumeAgentChat).mockImplementation((_a, _t, _d, _f, _e, fail) => {
      queueMicrotask(() => fail(FETCH()));
      return new AbortController();
    })],
  ])('is not called refused: %s', async (_what, conversation, given) => {
    await ask(conversation);
    given();
    await s().decideInterrupt('approved');
    await flush();
    const now = contents('c1');
    expect(now.slice(-2)).toEqual(['user: approved', expect.stringMatching(/^system: .*The server may have received this/)]);
    expect(s().returned).toBeNull();
    expect(isRunningHere(s())).toBe(false);
    await openPage(conversation);
    expect(contents('c1')).toEqual(now);
  });

  it('goes back into the box when the server did refuse it', async () => {
    await ask(CONVERSATION);
    vi.mocked(resumeRun).mockRejectedValue(refusal(503, 'The queue cannot be reached.'));
    await s().resumeInterrupt('no, shorter');
    expect(s().returned?.text).toBe('no, shorter');
    expect(s().notice?.text).toBe('The queue cannot be reached.');
  });

  it('changes nothing when it only asked for the question', async () => {
    await ask(CONVERSATION);
    vi.mocked(resumeRun).mockRejectedValue(NETWORK());
    await s().reloadInterrupt();
    expect(contents('c1')).toHaveLength(2);
    expect(s().notice).toMatchObject({ text: 'Network Error', failed: true });
  });
});

it('a search for a workflow that fails is saved with its reason', async () => {
  vi.mocked(matchWorkflowRoute).mockRejectedValue(new Error('No router'));
  await openPage({ ...CONVERSATION, workflowId: undefined });
  useChatStore.setState({ mode: 'auto', selectedWorkflowId: null });
  await s().sendMessage('Write it');
  await flush();
  expect(records).toMatchObject([{ message_type: 'error', response: 'Routing failed: No router' }]);
});
