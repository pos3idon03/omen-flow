import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { startAgentRun } from '../api/agents';
import { startRoute } from '../api/chat';
import { resumeRun, startRun } from '../api/runs';
import { dropRuns, stopWatching } from '../stores/runTurn';
import { useChatStore } from '../stores/chatStore';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

/** An error as the client makes it from the answer of the server. */
const refused = (status: number, code: string, detail = 'x') =>
  Object.assign(new Error(formatApiErrorMessage({ detail, code })!), { status, code, refused: true });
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
    vi.mocked(startAgentRun).mockRejectedValueOnce(GONE());
    await page(AGENT_CONVERSATION);
    await send('Hi');
    expect(box()).toHaveValue('Hi');
    await send('Hi');
    expect(vi.mocked(startAgentRun).mock.calls[1][2]).toBeUndefined();
  });

  it('does so too when the stream says it, where there is no status', async () => {
    await page(AGENT_CONVERSATION);
    await send('Hi');
    await act(async () => last().send({ type: 'error', message: 'Gone.', code: 'conversation_not_found', refused: true }));
    expect(box()).toHaveValue('Hi');
    expect(saved()).toEqual(['withdrawn: ']);
    await send('Hi');
    expect(vi.mocked(startAgentRun).mock.calls[1][2]).toBeUndefined();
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
  vi.mocked(startAgentRun).mockRejectedValueOnce(error());
  await page(AGENT_CONVERSATION);
  await send('Hi');
  expect(screen.getByRole('alert')).toHaveTextContent(text);
  expect(box()).toHaveValue('Hi');
  expect(s().running).toBe(false);
  expect(saved()).toEqual([]);
  expect(s().conversations[0].threadId).toBe('thread-1');
});

describe('a run that the server does not show', () => {
  it('is told in its conversation, where the person can go on', async () => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Write it', response: '', order_number: 1, workflow_name: null, message_type: 'pending',
      created_at: 'x', metadata: { run_id: 'run-1', workflow_id: 'wf' },
    });
    await page();
    await act(async () => last().fail(refused(404, 'run_not_found')));
    expect(contents()).toEqual(['user: Write it', expect.stringMatching(/^system: Error: .*cannot be shown/)]);
    expect(s().running).toBe(false);
    expect(box()).toBeEnabled();
    expect(history.updateMessage).not.toHaveBeenCalled();
  });

  it('says so in the place of a question for a reviewer, and the person can go on', async () => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Pay', response: 'Pay?', order_number: 1, workflow_name: null, message_type: 'clarifier',
      created_at: 'x', metadata: { interrupt_id: 'q', workflow_id: 'wf', notification_channel: 'approvals_page', resume_run_id: 'run-9' },
    });
    await page();
    await act(async () => last().fail(refused(404, 'run_not_found')));
    expect(screen.getByText(/cannot be shown/)).toBeInTheDocument();
    expect(box()).toBeEnabled();
  });
});

describe('a conversation that is still at work, for example from another device', () => {
  it('does not take the row of that run away, and follows the run', async () => {
    records.push({
      id: 'r', chat_id: 'c1', query: 'Write it', response: '', order_number: 1, workflow_name: null, message_type: 'pending',
      created_at: 'x', metadata: { run_id: 'run-7', workflow_id: 'wf' },
    });
    vi.mocked(startRun).mockRejectedValueOnce(refused(409, 'thread_busy', 'This conversation is still working on your last message.'));
    await openPage(CONVERSATION);
    dropRuns();
    await act(() => s()._executeWorkflow('wf', 'Write it', { recordId: 'r' }));
    expect(history.updateMessage).not.toHaveBeenCalled();
    expect(last().id).toBe('run-7');
    expect(s().notice?.text).toMatch(/still working/);
  });

  it.each([['an agent', AGENT_CONVERSATION], ['a workflow', CONVERSATION]])('gives the text back when its run says so: %s', async (_what, conversation) => {
    await page(conversation);
    await send('Hi');
    await act(async () => last().send({ type: 'error', message: 'This conversation is still working.', code: 'thread_busy', refused: true }));
    expect(box()).toHaveValue('Hi');
    expect(contents()).toEqual([]);
  });

  it('gives the text back after a reload too', async () => {
    await page();
    await send('Hi');
    await act(() => openPage(CONVERSATION));
    await act(async () => last().send({ type: 'error', message: 'Busy.', code: 'thread_busy', refused: true }));
    expect(box()).toHaveValue('Hi');
    expect(contents()).toEqual([]);
  });
});

describe('a new chat that the server does not make', () => {
  const FILE = { original_name: 'a.pdf', mime_type: 'application/pdf', file_url: 'u', file_type: 'pdf' as const };

  it.each([
    ['a workflow', { positionMode: 'workflows' as const, selectedWorkflowId: 'wf' }],
    ['an agent', { positionMode: 'agents' as const, selectedAgentId: 'a1' }],
    ['a plan', { positionMode: 'free_planning' as const }],
    ['a search', { mode: 'auto' as const }],
  ])('starts nothing, and gives the text and the files back with the reason: %s', async (_what, selected) => {
    history.createConversation.mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
    emptyPage();
    useChatStore.setState({ selectedJobPositionId: 'jp', ...selected });
    render(<MemoryRouter><ChatView /></MemoryRouter>);
    await act(() => s().sendMessage('Write it', undefined, { preUploadedAttachments: [FILE] }));
    expect(screen.getByRole('alert')).toHaveTextContent('This was not sent. Network Error');
    expect(box()).toHaveValue('Write it');
    expect(screen.getByText('a.pdf')).toBeInTheDocument();
    expect(s()).toMatchObject({ conversations: [], activeConversationId: null, running: false });
    expect([startRun, startAgentRun, startRoute].flatMap((start) => vi.mocked(start).mock.calls)).toEqual([]);
  });
});

describe('a message that the worker refused', () => {
  const row = (id: string, message_type: string, query: string, response = '', metadata: object = {}) => ({
    id, chat_id: 'c1', query, response, order_number: records.length + 1, workflow_name: null, message_type, created_at: 'x',
    metadata: { workflow_id: 'wf', ...metadata },
  });

  it('is there after a reload, with the reason, when nobody was connected', async () => {
    records.push(row('r', 'withdrawn', 'Send 100 EUR', '', { error: 'You may not use this workflow.' }));
    await page();
    expect(contents()).toEqual(['user: Send 100 EUR', 'system: Not started: You may not use this workflow.']);
    expect(screen.getByText('Not started: You may not use this workflow.')).toBeInTheDocument();
    expect(box()).toBeEnabled();
  });

  it('is not there when the text went back to the person', async () => {
    records.push(row('r', 'withdrawn', 'Send 100 EUR'));
    await page();
    expect(contents()).toEqual([]);
  });

  it('is only in the box of the page that got it back, also when that reads the conversation again', async () => {
    await page();
    await send('Hi');
    await act(async () => last().send({ type: 'error', message: 'Busy.', code: 'thread_busy', refused: true }));
    await act(() => s().switchConversation('c1'));
    expect(box()).toHaveValue('Hi');
    expect(contents()).toEqual([]);
    await act(() => openPage(CONVERSATION));
    expect(contents()).toEqual(['user: Hi', 'system: Not started: Busy.']);
  });

  it('leaves the question before it open', async () => {
    records.push(
      row('q', 'clarifier', 'Pay', 'To whom?', { interrupt_id: 'i1' }),
      row('r', 'withdrawn', 'Bob', '', { error: 'The server was restarted.' }),
    );
    await page();
    await send('Bob');
    expect(vi.mocked(resumeRun).mock.calls[0].slice(2, 5)).toEqual(['Bob', undefined, 'i1']);
  });
});
