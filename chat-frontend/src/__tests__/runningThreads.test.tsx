import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ThreadsTable from '../components/threads/ThreadsTable';
import { useRunningThreads } from '../hooks/useRunningThreads';
import { startRun } from '../api/runs';
import { useChatStore } from '../stores/chatStore';
import { contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records, streams } from './chatServer';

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
const row = (id: string, running_run_id: string | null = null) => ({
  id, title: `Title ${id}`, mode: 'manual', workflow_id: 'wf', thread_id: `thread-${id}`, created_at: 'x', running_run_id,
});
const listed = (...rows: object[]) => history.listConversations.mockResolvedValue(rows);
const running = () => s().getRunningConversations().map((c) => c.id);
const pass = (ms = 0) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const atWork = (runId: string) => records.push({
  id: 'r', chat_id: 'c1', query: 'Write it', response: '', order_number: 1, workflow_name: null, message_type: 'pending', created_at: 'x',
  metadata: { run_id: runId, workflow_id: 'wf' },
});

function Page() {
  useRunningThreads();
  return null;
}
const open = async () => {
  render(<Page />);
  await pass();
};

let isHidden: boolean;
vi.spyOn(document, 'hidden', 'get').mockImplementation(() => isHidden);

beforeEach(() => {
  isHidden = false;
  vi.clearAllMocks();
  vi.useFakeTimers();
  forget();
  emptyPage();
  listed();
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
});
afterEach(() => vi.useRealTimers());

describe('the conversations with a run at work', () => {
  it('are known on any device without reading their runs, until they end', async () => {
    listed(row('c1', 'run-1'), row('c2'), row('c3', 'run-3'));
    await open();
    expect(running()).toEqual(['c1', 'c3']);
    expect(streams).toEqual([]);
    expect(history.fetchMessages).not.toHaveBeenCalled();
    listed(row('c1'), row('c2'), row('c3', 'run-3'));
    await pass(30_000);
    expect(running()).toEqual(['c3']);
  });

  it('are asked for only while one of them runs, and not while the page is hidden', async () => {
    listed(row('c1', 'run-1'));
    await open();
    isHidden = true;
    await pass(600_000);
    expect(history.listConversations).toHaveBeenCalledTimes(1);
    isHidden = false;
    listed(row('c1'));
    await pass(30_000);
    expect(history.listConversations).toHaveBeenCalledTimes(2);
    await pass(600_000);
    expect(history.listConversations).toHaveBeenCalledTimes(2);
  });

  it.each([
    ['the network is back', () => window.dispatchEvent(new Event('online'))],
    ['the page is seen again', () => document.dispatchEvent(new Event('visibilitychange'))],
  ])('are asked for when %s', async (_what, happens) => {
    listed(row('c1'));
    await open();
    listed(row('c1', 'run-1'));
    await act(async () => { happens(); });
    expect(running()).toEqual(['c1']);
  });

  it('are asked for when a run ends here, which is over at once', async () => {
    await openPage(CONVERSATION);
    await open();
    await act(() => s().sendMessage('Write it'));
    expect(running()).toEqual(['c1']);
    await pass(600_000);
    expect(history.listConversations).toHaveBeenCalledTimes(1);
    listed(row('c1'), row('c2', 'run-2'));
    await act(async () => last().send({ type: 'done', response: 'The memo.' }));
    expect(running()).toEqual(['c2']);
  });

  it('are not changed by an answer that is older than the one that is shown', async () => {
    let reply!: (rows: unknown[]) => void;
    history.listConversations.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    const older = s().loadConversations();
    listed(row('c1'));
    await s().loadConversations();
    reply([row('c1', 'run-1')]);
    await older;
    expect(running()).toEqual([]);
  });
});

describe('the list that is read again', () => {
  it('does not bring back what was deleted meanwhile, nor an old name', async () => {
    listed(row('c1'), row('c2'));
    await s().loadConversations();
    let reply!: (rows: unknown[]) => void;
    history.listConversations.mockReturnValueOnce(new Promise((r) => { reply = r; }));
    const asked = s().loadConversations();
    await s().deleteConversation('c2');
    reply([{ ...row('c1'), title: 'New Chat' }, row('c2')]);
    await asked;
    expect(s().conversations.map((c) => c.title)).toEqual(['Title c1']);
  });

  it('shows the run that was begun on another device in the open conversation', async () => {
    await openPage(CONVERSATION);
    await open();
    atWork('run-9');
    listed(row('c1', 'run-9'));
    await act(async () => { window.dispatchEvent(new Event('online')); });
    expect(last().id).toBe('run-9');
    await act(async () => last().send({ type: 'done', response: 'The memo.' }));
    expect(contents('c1')).toEqual(['user: Write it', 'assistant: The memo.']);
  });

  it('does not open a run again and again that cannot be read', async () => {
    atWork('run-9');
    listed(row('c1', 'run-9'));
    await openPage(CONVERSATION);
    await open();
    expect(streams).toHaveLength(1);
    await act(async () => last().fail(new Error('A fault of the page')));
    await pass(600_000);
    expect(streams).toHaveLength(1);
  });
});

it('a thread with a run says so in words', () => {
  const thread = {
    id: 'c1', job_role_name: null, conversation_type: 'workflow', title: 'T', query: 'Q', created_at: '2026-12-01T10:00:00Z',
    kind: 'chat' as const, entity_name: 'Memo',
  };
  render(
    <MemoryRouter>
      <ThreadsTable threads={[{ ...thread, running_run_id: 'run-1' }, { ...thread, id: 'c2', entity_name: 'Other' }]} onSelect={vi.fn()} onDelete={vi.fn()} />
    </MemoryRouter>,
  );
  expect(screen.getByRole('button', { name: /^Memo Running/ })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /^Other/ })).not.toHaveTextContent('Running');
});
