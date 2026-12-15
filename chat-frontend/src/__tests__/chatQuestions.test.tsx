import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ChatView from '../components/chat/ChatView';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { resumeRun, startRun } from '../api/runs';
import { toMessages, useChatStore } from '../stores/chatStore';
import { guardEvent, notShownError, notShownEvent, openQuestion, reviewerWaitsError } from './approvalRow';
import { AGENT_CONVERSATION, contents, CONVERSATION, emptyPage, openPage } from './chatPage';
import { forget, last, records } from './chatServer';
import type { Conversation } from '../types/chat';
import type { SSEEvent } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(),
  generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: vi.fn().mockResolvedValue({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: vi.fn().mockResolvedValue(null) }));
vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }), resolveApproval: vi.fn(),
}));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(),
  followRun: vi.fn(),
}));
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));

const INPUT = {
  type: 'interrupt' as const, workflow_id: 'wf', interrupted: true, interrupt_id: 'i-text', interrupt_prompt: 'Check the numbers',
  interrupt_content: 'Draft: 12', interrupt_node: 'Check', interrupt_type: 'input', notification_channel: 'chat',
};
const GUARD = { type: 'interrupt' as const, workflow_id: 'wf', ...guardEvent({ to: 'board' }) };
const NO_QUESTION = { code: 'no_question_waiting' };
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
  await act(async () => last().end());
  const user = userEvent.setup();
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  return user;
}

describe('a question in the chat', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    forget();
    Element.prototype.scrollIntoView = vi.fn();
    const runs = await import('../api/runs');
    const { open } = await import('./chatServer');
    vi.mocked(runs.subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
    let run = 0;
    const started = async () => ({ run_id: `run-${++run}`, thread_id: 'thread-1', status: 'queued' });
    vi.mocked(startRun).mockImplementation(started);
    vi.mocked(resumeRun).mockImplementation(started);
    vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
    vi.mocked(resumeAgentChat).mockImplementation((_a, _t, _c, _b, e, f, d) => open('agent', e as never, f, d));
  });

  it('is answered by its id with a typed text, and a new request has none', async () => {
    const user = await asked(INPUT);
    expect(vi.mocked(startRun).mock.calls[0]).toEqual(['wf', 'Write it', 'thread-1', undefined]);
    await user.type(box(), '13{Enter}');
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', '13', undefined, 'i-text');

    await send({ type: 'done', response: 'Thanks.' });
    await act(async () => last().end());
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
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'approved', undefined, 'i1');
  });

  it('has the focus while it is open, and the box has it afterwards', async () => {
    const user = await asked(GUARD);
    expect(screen.getByRole('group', { name: 'Tool Approval Required' })).toHaveFocus();
    expect(screen.queryByText('Writer wants to send memo')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await send({ type: 'done', response: 'Sent.' });
    await act(async () => last().end());
    expect(box()).toHaveFocus();
  });

  it('cannot be approved when not all of the action is shown', async () => {
    const user = await asked({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }, { too_long: true }) });
    expect(screen.getByRole('button', { name: 'Approve' })).toBeDisabled();
    await user.type(screen.getByLabelText('Comment (optional)'), 'shorter');
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'rejected: shorter', undefined, 'i1');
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
    expect(vi.mocked(resumeAgentChat).mock.calls[0].slice(0, 4)).toEqual(['a1', 'thread-1', 'rejected', undefined]);
    expect(vi.mocked(resumeAgentChat).mock.calls[0][7]).toBe('i1');
  });

  it('is saved with what is needed to answer it, but without the arguments of the tool', async () => {
    await asked(GUARD);
    expect(records).toHaveLength(1);
    expect(records[0].metadata).toEqual({
      query_attachments: [], interrupt_node: 'Writer', interrupt_type: 'guard', notification_channel: 'chat',
      interrupt_id: 'i1', thread_id: 'thread-1', workflow_id: 'wf',
    });
  });

  it('keeps its id over a reload', async () => {
    await asked(INPUT);
    await act(() => openPage(CONVERSATION));
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', 'approved', undefined, 'i-text');
  });

  it('offers no Approve after a reload when its id was not saved', async () => {
    records.push({
      id: 'old', chat_id: 'c1', query: 'Write it', response: 'Check the numbers', order_number: 1, workflow_name: null,
      message_type: 'clarifier', metadata: { interrupt_node: 'Check', interrupt_type: 'input' }, created_at: '2026-12-01T10:00:00Z',
    });
    const { user } = await show();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await user.type(box(), '13{Enter}');
    expect(resumeRun).toHaveBeenCalledWith('wf', 'thread-1', '13', undefined, undefined);
  });

  it('about a tool is read again after a reload before it can be approved, and nothing is decided by that', async () => {
    await asked(GUARD);
    await act(() => openPage(CONVERSATION));
    const user = userEvent.setup();
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();

    vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(openQuestion({ to: 'the press' }, 'i1')));
    await user.click(screen.getByRole('button', { name: 'Show it again' }));
    const [, , text, , id] = vi.mocked(resumeRun).mock.calls[0];
    expect(text).toBe('no');
    expect(id).not.toBe('i1');
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);

    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenLastCalledWith('wf', 'thread-1', 'approved', undefined, 'i1');
  });

  it('is replaced, on the screen and in what is saved, when another one is open', async () => {
    const user = await asked(GUARD);
    vi.mocked(resumeRun).mockRejectedValueOnce(notShownError(openQuestion({ to: 'the press' }, 'i-open')));
    await user.click(screen.getByRole('button', { name: 'Approve' }));

    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(screen.getByRole('alert')).toHaveTextContent('Read it first, then answer again.');
    expect(resumeRun).toHaveBeenCalledTimes(1);
    expect(records).toHaveLength(1);
    expect(records[0].metadata).toMatchObject({ interrupt_id: 'i-open' });
    expect(box()).toHaveValue('');

    await user.click(screen.getByRole('button', { name: 'Approve' }));
    expect(resumeRun).toHaveBeenLastCalledWith('wf', 'thread-1', 'approved', undefined, 'i-open');
  });

  it('goes when none waits, and the typed text stays in the box', async () => {
    const user = await asked(INPUT);
    vi.mocked(resumeRun).mockRejectedValueOnce(gone());
    await user.type(box(), 'Use 13{Enter}');
    expect(box()).toHaveValue('Use 13');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(contents()).toEqual(['user: Write it', 'interrupt: Check the numbers']);

    // It is not open after a reload either, and the text is a new request then.
    await act(() => openPage(CONVERSATION));
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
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
    expect(records[0].metadata).toMatchObject({ notification_channel: 'approvals_page' });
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
    await act(async () => last().end());
    expect(contents().slice(-2)).toEqual(['user: Use 13', 'system: Error: The model is not reachable.']);
    expect(box()).toHaveValue('');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
  });

  it('of an agent is replaced when the stream of the answer says so', async () => {
    const user = await asked(GUARD, AGENT_CONVERSATION);
    await user.click(screen.getByRole('button', { name: 'Approve' }));
    await send({ type: 'thread_id', thread_id: 'thread-1' });
    await send(notShownEvent(openQuestion({ to: 'the press' })));
    await act(async () => last().end());
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(records).toHaveLength(1);
    expect(records[0].metadata).toMatchObject({ interrupt_id: 'i-open', agent_id: 'a1' });
  });

  it('has not got its answer while the files of it are only read', async () => {
    const user = await asked({ ...INPUT }, AGENT_CONVERSATION);
    await user.type(box(), 'Use 13{Enter}');
    await send({ type: 'thread_id', thread_id: 'thread-1' });
    await send({ type: 'doc_progress', filename: 'a.pdf', step: 'processing', progress: 0 });
    await send({ type: 'doc_done', filename: 'a.pdf' });
    await send(notShownEvent(openQuestion({ to: 'the press' })));
    await act(async () => last().end());
    expect(contents()).toEqual(['user: Write it', 'interrupt: Writer wants to send memo']);
    expect(box()).toHaveValue('Use 13');
  });

  it('of a workflow is replaced when another answer was faster in the queue', async () => {
    const user = await asked(GUARD);
    await user.click(screen.getByRole('button', { name: 'Reject' }));
    await send(notShownEvent(openQuestion({ to: 'the press' })));
    await act(async () => last().end());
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
    await send(notShownEvent(openQuestion({ to: 'board' })));
    await act(async () => last().end());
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
    await act(async () => { first.send(GUARD); first.end(); });
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    expect(contents('c2')).toEqual(['user: Hi', 'assistant: Hello']);
    expect(box()).toBeEnabled();

    await act(() => useChatStore.getState().switchConversation('c1'));
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });

  it('is in the history when the run asked it while the page was closed', async () => {
    const { getRunStatus } = await import('../api/runs');
    const { history } = await import('./chatServer');
    await openPage(CONVERSATION);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    emptyPage();
    history.listConversations.mockResolvedValueOnce([
      { id: 'c1', title: 'Memo', mode: 'manual', workflow_id: 'wf', thread_id: 'thread-1', created_at: '2026-12-01T10:00:00Z' },
    ]);
    vi.mocked(getRunStatus).mockResolvedValue({ run_id: 'run-1', status: 'interrupted', last_event: INPUT as never });
    await useChatStore.getState().hydrate();
    await useChatStore.getState().switchConversation('c1');
    expect(contents()).toEqual(['user: Write it', 'interrupt: Check the numbers']);
    render(<MemoryRouter><ChatView /></MemoryRouter>);
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
  });
});
