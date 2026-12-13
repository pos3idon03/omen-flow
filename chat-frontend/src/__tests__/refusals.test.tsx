import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { streamAgentChat } from '../api/agents';
import { followRun, getRunStatus, resumeRun, startRun, subscribeRunEvents } from '../api/runs';
import { getPersistedRuns, persistActiveRun } from '../stores/activeRun';
import { stopWatching } from '../stores/runTurn';
import { useChatStore } from '../stores/chatStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';
import { AGENT_CONVERSATION, contents, CONVERSATION, openPage } from './chatPage';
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

/** An error as the client makes it from the answer of the server. */
const refused = (status: number, code: string, detail = 'x') =>
  Object.assign(new Error(formatApiErrorMessage({ detail, code })!), { status, code });
const GONE = () => refused(404, 'conversation_not_found');
const BUSY = () => refused(503, 'conversation_owner_unknown', 'This conversation cannot be opened right now. Please try again in a moment.');
const FORBIDDEN = () => refused(403, 'agent_not_allowed');

const s = () => useChatStore.getState();
const box = () => screen.getByRole('textbox', { name: 'Message' });
const send = (text: string) => act(async () => { await s().sendMessage(text); });
const saved = () => records.map((r) => `${r.message_type}: ${r.response}`);

async function page(conversation = CONVERSATION) {
  await openPage(conversation);
  render(<MemoryRouter><ChatView /></MemoryRouter>);
}

beforeEach(() => {
  vi.clearAllMocks();
  stopWatching();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(followRun).mockImplementation((id, e, f) => open(id, e as never, f));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-new', status: 'queued' });
});

it('a file that is not the own one is told, and nothing goes on waiting', async () => {
  vi.mocked(startRun).mockRejectedValueOnce(refused(422, '', 'An attached file is not one of your uploads, so nothing was started. Please attach it again.'));
  await page();
  await send('Read it');
  expect(screen.getByText(/not one of your uploads.*attach it again/)).toBeInTheDocument();
  expect(s().running).toBe(false);
  expect(box()).toBeEnabled();
});

describe('a conversation that the server does not continue', () => {
  it('keeps the text of a workflow request, and the next one begins anew', async () => {
    vi.mocked(startRun).mockRejectedValueOnce(GONE());
    await page();
    await send('Write it');
    expect(screen.getByRole('alert')).toHaveTextContent(/cannot be continued.*Send your text again/);
    expect(box()).toHaveValue('Write it');
    expect(s().running).toBe(false);
    expect(startRun).toHaveBeenCalledTimes(1);
    // Not the same error again after a reload.
    expect(history.updateConversation).toHaveBeenCalledWith('c1', { thread_id: '' });

    await send('Write it');
    expect(vi.mocked(startRun).mock.calls[1][2]).toBeUndefined();
    expect(contents()).toEqual(['user: Write it']);
  });

  it('does the same for an agent', async () => {
    await page(AGENT_CONVERSATION);
    await send('Hi');
    await act(async () => last().fail(GONE()));
    expect(box()).toHaveValue('Hi');
    await send('Hi');
    expect(vi.mocked(streamAgentChat).mock.calls[1][5]).toBeUndefined();
  });

  it('does so too when the stream says it, where there is no status', async () => {
    await page(AGENT_CONVERSATION);
    await send('Hi');
    await act(async () => last().send({ type: 'error', message: 'Gone.', code: 'conversation_not_found' }));
    expect(box()).toHaveValue('Hi');
    expect(saved()).toEqual(['withdrawn: ']);
    await send('Hi');
    expect(vi.mocked(streamAgentChat).mock.calls[1][5]).toBeUndefined();
  });

  it('closes a question that cannot be answered there', async () => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Pay', response: 'To whom?', order_number: 1, workflow_name: null, message_type: 'clarifier',
      created_at: 'x', metadata: { interrupt_id: 'q', workflow_id: 'wf' },
    });
    vi.mocked(resumeRun).mockRejectedValue(GONE());
    await page();
    await send('Bob');
    expect(box()).toHaveValue('Bob');
    await send('Bob');
    expect(resumeRun).toHaveBeenCalledTimes(1);
    expect(startRun).toHaveBeenCalledTimes(1);
  });

  it('knows an emptied thread for none after a reload', async () => {
    history.listConversations.mockResolvedValueOnce([
      { id: 'c1', title: 'x', mode: 'manual', workflow_id: 'wf', thread_id: '', created_at: 'x' },
    ]);
    useChatStore.setState({ conversations: [] });
    await s().hydrate();
    expect(s().conversations[0].threadId).toBeUndefined();
  });
});

it.each([
  ['a server that cannot say it now', BUSY, /try again in a moment/i],
  ['an agent that is not for this person', FORBIDDEN, /may not use this agent.*administrator/],
])('keeps the text after the refusal of %s', async (_what, error, text) => {
  await page(AGENT_CONVERSATION);
  await send('Hi');
  await act(async () => last().fail(error()));
  expect(screen.getByRole('alert')).toHaveTextContent(text);
  expect(box()).toHaveValue('Hi');
  expect(s().running).toBe(false);
  expect(saved()).toEqual(['withdrawn: ']);
  expect(s().conversations[0].threadId).toBe('thread-1');
});

describe('a run that the server does not show', () => {
  it('is forgotten after a reload, and the request says so', async () => {
    await openPage(CONVERSATION);
    const record = await history.saveMessage('c1', { query: 'Write it', response: '', message_type: 'pending' });
    persistActiveRun({ conversationId: 'c1', runId: 'run-1', messageRecordId: record.id, message: 'Write it' });
    vi.mocked(getRunStatus).mockRejectedValue(refused(404, 'run_not_found'));
    await act(() => s().hydrate());
    expect(getPersistedRuns()).toEqual([]);
    expect(saved()).toEqual([expect.stringMatching(/^error: .*cannot be shown/)]);
    await act(() => s().hydrate());
    expect(getRunStatus).toHaveBeenCalledTimes(1);
    expect(s().running).toBe(false);
  });

  it('does not bring its error back each time when it waits for a reviewer', async () => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Pay', response: 'Pay?', order_number: 1, workflow_name: null, message_type: 'clarifier',
      created_at: 'x', metadata: { interrupt_id: 'q', workflow_id: 'wf', notification_channel: 'approvals_page', resume_run_id: 'run-9' },
    });
    await page();
    await act(async () => last().fail(refused(404, 'run_not_found')));
    expect(screen.getByText(/cannot be shown/)).toBeInTheDocument();
    await act(() => openPage(CONVERSATION));
    expect(streams).toHaveLength(1);
    expect(box()).toBeEnabled();
  });
});
