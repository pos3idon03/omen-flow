import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { resumeAgentRun } from '../api/agents';
import { resumeRun, startRun } from '../api/runs';
import { toMessages, useChatStore } from '../stores/chatStore';
import { guardEvent, notShownError, notShownEvent, openQuestion, reviewerWaitsError } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, history, last, records, write } from './chatServer';
import type { Conversation } from '../types/chat';
import type { SSEEvent } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), startRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }), resolveApproval: vi.fn(),
}));
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);

const INPUT = {
  type: 'interrupt' as const, workflow_id: 'wf', interrupted: true, interrupt_id: 'i-text', interrupt_prompt: 'Check the numbers',
  interrupt_content: 'Draft: 12', interrupt_node: 'Check', interrupt_type: 'input', notification_channel: 'chat',
};
const GUARD = { type: 'interrupt' as const, workflow_id: 'wf', ...guardEvent({ to: 'board' }) };
const NO_QUESTION = { code: 'no_question_waiting' };
/** The answer was not taken, and the question that is open now is this one. */
const refusedBy = (question: object) => ({ ...notShownEvent(question), refused: true });

/** Where the server keeps the turn: each request gets a row of its own. */
const PLACE = { conversation_id: 'c1', message_id: undefined, request_id: expect.any(String) };
const gone = () => Object.assign(new Error('No question is waiting for an answer.'), NO_QUESTION);
const box = () => screen.getByRole('textbox', { name: 'Message' });
const send = (event: SSEEvent) => act(async () => last().send(event));

async function show(conversation: Conversation = CONVERSATION) {
  const user = userEvent.setup();
  await openPage(conversation);
  const view = render(<MemoryRouter><ChatView /></MemoryRouter>);
  return { user, ...view };
}

async function asked(event: SSEEvent, conversation: Conversation = CONVERSATION) {
  await openPage(conversation);
  await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
  await send(event);
  const user = userEvent.setup();
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  return user;
}

describe('a question in the chat', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    forget();
    Element.prototype.scrollIntoView = vi.fn();
    let run = 0;
    const started = async () => ({ run_id: `run-${++run}`, thread_id: 'thread-1', status: 'queued' });
    vi.mocked(startRun).mockImplementation(started);
    vi.mocked(resumeRun).mockImplementation(started);
  });

  it('is answered by its id with a typed text, and a new request has none', async () => {
    const user = await asked(INPUT);
    expect(vi.mocked(startRun).mock.calls[0]).toEqual(['wf', 'Write it', 'thread-1', undefined, PLACE]);
    await user.type(box(), '13{Enter}');
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', '13', undefined, 'i-text', PLACE);

    await send({ type: 'done', response: 'Thanks.' });
    await user.type(box(), 'Next{Enter}');
    expect(startRun).toHaveBeenCalledTimes(2);
    expect(contents()).toEqual([
      'user: Write it', 'interrupt: Check the numbers', 'user: 13', 'assistant: Thanks.', 'user: Next',
    ]);
  });

  it('is answered by its id with a button', async () => {
    const user = await asked(GUARD);
    expect(box()).toBeDisabled();
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'approved', undefined, 'i1', PLACE);
  });

  it('has the focus while it is open, and the box has it afterwards', async () => {
    const user = await asked(GUARD);
    expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveFocus();
    expect(screen.queryByText('Writer wants to send memo')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await send({ type: 'done', response: 'Sent.' });
    expect(box()).toHaveFocus();
  });

  it('cannot be approved when not all of the action is shown', async () => {
    const user = await asked({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }, { too_long: true }) });
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
    await user.type(screen.getByLabelText('Comment (optional)'), 'shorter');
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'rejected: shorter', undefined, 'i1', PLACE);
  });

  it('shows the text for review without remote images', async () => {
    await asked({ ...INPUT, interrupt_content: '![x](https://host.example/p.png?d=secret)' });
    expect(document.querySelector('img')).toBeNull();
    expect(screen.getByText('https://host.example/p.png?d=secret')).toBeInTheDocument();
  });

  it('of an agent is answered by the agent', async () => {
    const user = await asked(GUARD, AGENT_CONVERSATION);
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(resumeRun).not.toHaveBeenCalled();
    expect(vi.mocked(resumeAgentRun).mock.calls[0]).toEqual(['a1', 'thread-1', 'rejected', undefined, 'i1', PLACE]);
  });

  it('and its answer are kept by the server alone', async () => {
    const user = await asked(INPUT);
    await user.type(box(), '13{Enter}');
    await send({ type: 'done', response: 'Thanks.' });
    expect(history.updateMessage).not.toHaveBeenCalled();
    await act(() => openPage(CONVERSATION));
    expect(contents()).toEqual(['user: Write it', 'interrupt: Check the numbers', 'user: 13', 'assistant: Thanks.']);
  });

  it('keeps its id over a reload', async () => {
    await asked(INPUT);
    await act(() => openPage(CONVERSATION));
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'approved', undefined, 'i-text', PLACE);
  });

  it('offers no Approve after a reload when its id was not saved', async () => {
    records.push({
      id: 'old', chat_id: 'c1', query: 'Write it', response: 'Check the numbers', order_number: 1, workflow_name: null,
      message_type: 'clarifier', metadata: { interrupt_node: 'Check', interrupt_type: 'input' }, created_at: '2026-12-01T10:00:00Z',
    });
    const { user } = await show();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await user.type(box(), '13{Enter}');
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', '13', undefined, undefined, PLACE);
  });

  it('about a tool is read again after a reload before it can be approved, and nothing is decided by that', async () => {
    await asked(GUARD);
    await act(() => openPage(CONVERSATION));
    const user = userEvent.setup();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();

    vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(openQuestion({ to: 'the press' }, 'i1')));
    await user.click(screen.getByRole('button', { name: 'Show it again' }));
    const [, , text, , id, place] = vi.mocked(resumeRun).mock.calls[0];
    expect(text).toBe('no');
    // The server keeps nothing of it.
    expect(place).toEqual({ request_id: expect.any(String) });
    expect(id).not.toBe('i1');
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);

    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenLastCalledWith('wf', 'thread-1', 'approved', undefined, 'i1', PLACE);
  });

  it('is replaced when another one is open', async () => {
    const user = await asked(GUARD);
    vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(openQuestion({ to: 'the press' }, 'i-open')));
    await user.click(screen.getByRole('button', { name: 'Approve' }));

    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
    expect(resumeRun).toHaveBeenCalledTimes(1);
    expect(records).toHaveLength(1);
    expect(box()).toHaveValue('');

    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenLastCalledWith('wf', 'thread-1', 'approved', undefined, 'i-open', PLACE);
  });

  it('goes when none waits, and the typed text stays in the box', async () => {
    const user = await asked(INPUT);
    vi.mocked(resumeRun).mockRejectedValueOnce(gone());
    await user.type(box(), 'Use 13{Enter}');
    expect(box()).toHaveValue('Use 13');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(contents()).toEqual(['user: Write it', 'interrupt: Check the numbers']);

    // The text is a new request now.
    await user.type(box(), '{Enter}');
    expect(startRun).toHaveBeenCalledTimes(2);
  });

  it('puts no bare approval back into the box when another question is shown', async () => {
    const user = await asked(INPUT);
    vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(openQuestion({ to: 'the press' })));
    await user.type(box(), 'yes{Enter}');
    expect(box()).toHaveValue('');
  });

  it('gives way to the one for a reviewer', async () => {
    const user = await asked(INPUT);
    vi.mocked(resumeRun).mockRejectedValueOnce(reviewerWaitsError());
    await user.type(box(), 'Use 13{Enter}');
    expect(screen.queryByText('Check the numbers')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('stays after any other refusal', async () => {
    const user = await asked(GUARD);
    vi.mocked(resumeRun).mockRejectedValueOnce(Object.assign(new Error('This conversation is busy.'), { status: 409 }));
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(screen.getByRole('alert')).toHaveTextContent('This conversation is busy.');
    expect(screen.getByRole('button', { name: 'Approve' })).toBeEnabled();
    expect(records).toHaveLength(1);
    expect(records[0].metadata).toMatchObject({ interrupt_id: 'i1' });
  });

  it('is answered when the agent fails at once after it: the answer does not go back into the box', async () => {
    const user = await asked({ type: 'interrupt', ...INPUT }, AGENT_CONVERSATION);
    await user.type(box(), 'Use 13{Enter}');
    await send({ type: 'thread_id', thread_id: 'thread-1' });
    await send({ type: 'error', message: 'The model is not reachable.' });
    expect(contents().slice(-2)).toEqual(['user: Use 13', 'system: Error: The model is not reachable.']);
    expect(box()).toHaveValue('');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('of an agent is replaced when the stream of the answer says so', async () => {
    const user = await asked(GUARD, AGENT_CONVERSATION);
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await send({ type: 'thread_id', thread_id: 'thread-1' });
    await send(refusedBy(openQuestion({ to: 'the press' })));
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(records.map((r) => r.message_type)).toEqual(['clarifier', 'withdrawn']);
  });

  it('has not got its answer while the files of it are only read', async () => {
    const user = await asked({ ...INPUT }, AGENT_CONVERSATION);
    await user.type(box(), 'Use 13{Enter}');
    await send({ type: 'thread_id', thread_id: 'thread-1' });
    await send({ type: 'doc_progress', filename: 'a.pdf', step: 'processing', progress: 0 });
    await send({ type: 'doc_done', filename: 'a.pdf' });
    await send(refusedBy(openQuestion({ to: 'the press' })));
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(box()).toHaveValue('Use 13');
  });

  it('of a workflow is replaced when another answer was faster in the queue', async () => {
    const user = await asked(GUARD);
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    await send(refusedBy(openQuestion({ to: 'the press' })));
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(box()).toHaveValue('');
    expect(toMessages(records).map((m) => m.content)).toEqual(['Write it', 'Writer wants to send memo']);
  });

  it('comes to a message that was sent while it was open in another tab', async () => {
    const { user } = await show(AGENT_CONVERSATION);
    await act(() => openPage(AGENT_CONVERSATION));
    useChatStore.setState((s) => ({
      conversations: s.conversations.map((c) => ({
        ...c, messages: [{ id: 'm', role: 'assistant' as const, content: 'Hello', timestamp: '2026-12-01T10:00:00Z' }],
      })),
    }));
    await user.type(await screen.findByRole('textbox', { name: 'Message' }), 'And the date?{Enter}');
    await send(refusedBy(openQuestion({ to: 'board' })));
    expect(box()).toHaveValue('And the date?');
    expect(contents()).toEqual(['assistant: Hello', 'interrupt: Writer wants to send memo']);
    expect(records.map((r) => r.message_type)).toEqual(['withdrawn']);
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });

  it('does not come into another conversation that was selected during the run', async () => {
    const other = { ...CONVERSATION, id: 'c2', title: 'Other', threadId: 'thread-2' };
    await openPage(CONVERSATION, other);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    const first = last();
    records.push({
      id: 'r-other', chat_id: 'c2', query: 'Hi', response: 'Hello', order_number: 1, workflow_name: null,
      message_type: 'exchange', created_at: '2026-12-01T10:00:00Z',
    });
    await act(() => useChatStore.getState().switchConversation('c2'));
    render(<MemoryRouter><ChatView /></MemoryRouter>);
    await act(async () => { first.send(GUARD); });
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(contents('c2')).toEqual(['user: Hi', 'assistant: Hello']);
    expect(box()).toBeEnabled();

    await act(() => useChatStore.getState().switchConversation('c1'));
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });

  it('is in the history when the run asked it while the page was closed', async () => {
    await openPage(CONVERSATION);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    emptyPage();
    write('run-1', INPUT);
    await openPage(CONVERSATION);
    expect(contents()).toEqual(['user: Write it', 'interrupt: Check the numbers']);
    render(<MemoryRouter><ChatView /></MemoryRouter>);
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });
});
