import { beforeEach, describe, expect, it, vi } from 'vitest';
import { resumeRun, startRun, withdrawRequest } from '../api/runs';
import { uploadAttachment } from '../api/chat';
import { fetchWorkflowAvgDuration } from '../api/observability';
import { useChatStore } from '../stores/chatStore';
import { isRunningHere } from '../stores/runTurn';
import type { SSEEvent } from '../types/execution';
import { guardEvent } from './approvalRow';
import { contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records, streams, write } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

const s = () => useChatStore.getState();
const flush = () => new Promise((r) => setTimeout(r, 0));

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  emptyPage();
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  history.listConversations.mockResolvedValue([
    { id: 'c1', title: 'Memo', mode: 'manual', workflow_id: 'wf', thread_id: 'thread-1', created_at: 'x' },
  ]);
});

/** A run was started, and the page is loaded again, here or on another device. */
async function reload(event?: SSEEvent) {
  await openPage(CONVERSATION);
  await s().sendMessage('Write it');
  streams.length = 0;
  emptyPage();
  if (event) write('run-1', event);
  await s().hydrate();
  await s().switchConversation('c1');
}

describe('a run after a reload', () => {
  it('is followed from its first event, with the time it began', async () => {
    const before = Date.now();
    await reload();
    expect(streams.map((x) => x.id)).toEqual(['run-1']);
    expect(isRunningHere(s())).toBe(true);
    expect(s().runStartedAt).toBeGreaterThanOrEqual(before);
    expect(fetchWorkflowAvgDuration).toHaveBeenLastCalledWith('wf');
    last().send({ type: 'status', label: 'Reading web pages' });
    last().send({ type: 'chunk', node: 'researcher' });
    last().send({ type: 'chunk', node: 'writer' });
    expect(s().activeStatus).toBe('Reading web pages');
    expect(s().activeTrajectory).toEqual([{ node: 'researcher', status: 'completed' }, { node: 'writer', status: 'active' }]);
    last().send({ type: 'done', response: 'The memo.' });
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
    expect(isRunningHere(s())).toBe(false);
  });

  it.each([
    ['not known', undefined], ['ahead of the clock here', new Date(Date.now() + 3_600_000).toISOString()],
  ])('counts its time from now when the start is %s', async (_what, started_at) => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Write it', response: '', order_number: 1, workflow_name: null, message_type: 'pending',
      created_at: 'x', metadata: { run_id: 'run-1', workflow_id: 'wf', started_at },
    });
    const before = Date.now();
    await openPage(CONVERSATION);
    expect(s().runStartedAt).toBeGreaterThanOrEqual(before);
    expect(s().runStartedAt).toBeLessThanOrEqual(Date.now());
  });

  it.each<[string, SSEEvent, string]>([
    ['done', { type: 'done', response: 'The memo.' }, 'assistant: The memo.'],
    ['error', { type: 'error', message: 'No model.' }, 'system: Error: No model.'],
    ['terminated', { type: 'terminated', message: 'Stopped.' }, 'system: Stopped.'],
    ['interrupt', { type: 'interrupt', ...guardEvent({ to: 'board' }) }, 'interrupt: Writer wants to send memo'],
  ])('that has ended shows how: %s', async (_what, event, shown) => {
    await reload(event);
    expect(contents('c1')[1].startsWith(shown)).toBe(true);
    expect(contents('c1')).toHaveLength(2);
    expect(streams).toEqual([]);
    expect(isRunningHere(s())).toBe(false);
  });

  it('is kept by the server alone', async () => {
    await reload();
    last().send({ type: 'done', response: 'The memo.' });
    expect(history.updateMessage).not.toHaveBeenCalled();
    expect(localStorage).toHaveLength(0);
    expect(sessionStorage).toHaveLength(0);
  });
});

it('a file that could not be sent starts nothing, and the text is back in the box', async () => {
  vi.mocked(uploadAttachment).mockRejectedValue(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
  await openPage(CONVERSATION);
  await s().sendMessage('Write it', [new File(['x'], 'x.txt')]);
  expect(s().returned?.text).toBe('Write it');
  expect(s().notice).toMatchObject({ text: 'Network Error', failed: true });
  expect(startRun).not.toHaveBeenCalled();
});

describe('an answer', () => {
  beforeEach(async () => {
    await openPage(CONVERSATION);
    await s().sendMessage('Write it');
    last().send({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }) });
  });

  it('goes back into the box when the server refused it', async () => {
    vi.mocked(resumeRun).mockRejectedValueOnce(Object.assign(new Error('The queue cannot be reached.'), { status: 503, refused: true }));
    await s().resumeInterrupt('no, shorter');
    expect(s().returned?.text).toBe('no, shorter');
    expect(s().notice?.text).toBe('The queue cannot be reached.');
  });

  it('changes nothing when it only asked for the question', async () => {
    vi.mocked(resumeRun).mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
    vi.mocked(withdrawRequest).mockResolvedValue({ run_id: null, thread_id: null, message_id: null });
    await s().reloadInterrupt();
    expect(contents('c1')).toHaveLength(2);
    expect(s().notice).toMatchObject({ text: expect.stringMatching(/nothing was started/), failed: true });
  });
});
