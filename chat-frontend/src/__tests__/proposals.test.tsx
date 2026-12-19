import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { startRoute, uploadAttachment } from '../api/chat';
import { startRun } from '../api/runs';
import ChatView from '../components/chat/ChatView';
import { useChatStore } from '../stores/chatStore';
import { contents, CONVERSATION, openPage } from './chatPage';
import { forget, history, last, records, streams, write } from './chatServer';
import type { SSEEvent } from '../types/execution';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/runs', async () => (await import('./chatServer')).runs);
vi.mock('../api/agents', async () => (await import('./chatServer')).agents);
vi.mock('../api/chat', async () => ({
  ...(await import('./chatServer')).route, uploadAttachment: vi.fn(), terminateThread: vi.fn(), generateChatTitle: async () => 'Title',
}));
vi.mock('../api/approvals', () => ({ listApprovals: async () => ({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/observability', () => ({ fetchWorkflowAvgDuration: async () => ({}) }));
vi.mock('../api/evaluations', () => ({ pollEvaluation: async () => null }));

const AUTO = { ...CONVERSATION, workflowId: undefined, mode: 'auto' as const };
const PAY = { id: 'w1', name: 'Pay', description: 'Pays bills' };
const MAIL = { id: 'w2', name: 'Mail', description: 'Writes mail' };
const FOUND: SSEEvent = { type: 'route_proposal', matched_workflow: PAY, alternatives: [MAIL] };
const FILE = { original_name: 'bill.pdf', mime_type: 'application/pdf', file_url: 'u', file_type: 'pdf' as const };
const s = () => useChatStore.getState();
const box = () => screen.getByRole('textbox', { name: 'Message' });
const press = (name: string) => userEvent.click(screen.getByRole('button', { name }));
const happens = (event: SSEEvent) => act(async () => last().send(event));

async function open(jobPosition: string | null = null) {
  cleanup();
  await openPage(AUTO);
  useChatStore.setState({ mode: 'auto', selectedJobPositionId: jobPosition });
  render(<MemoryRouter><ChatView /></MemoryRouter>);
}
const ask = () => userEvent.type(box(), 'Pay Bob{Enter}');
async function proposed() {
  await open();
  await ask();
  await happens(FOUND);
}

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
});

describe('the search for a workflow', () => {
  it('is a run of the server, which keeps it with the message', async () => {
    await open();
    await ask();
    expect(startRoute).toHaveBeenCalledWith('Pay Bob', undefined, {
      conversation_id: 'c1', message_id: undefined, request_id: expect.any(String),
    }, { llm_config_id: undefined, job_position_id: undefined });
    await happens({ type: 'routing_step', step: 'analyzing', detail: 'Analyzing your request…', step_number: 1, total_steps: 3 });
    expect(screen.getByText('Analyzing your request…')).toBeInTheDocument();
    expect(history.updateMessage).not.toHaveBeenCalled();
  });

  it('goes on with the workflow in the same run when there is a job position', async () => {
    await open('jp');
    await ask();
    expect(vi.mocked(startRoute).mock.calls[0][3]).toMatchObject({ job_position_id: 'jp' });
    await happens({ type: 'routing_step', step: 'matched', detail: 'Selected: Pay', step_number: 3, total_steps: 3, workflow_name: 'Pay' });
    await happens({ type: 'done', response: 'Paid.' });
    expect(screen.getByText('via Pay')).toBeInTheDocument();
    expect(contents()).toEqual(['user: Pay Bob', 'assistant: Paid.']);
    expect(startRun).not.toHaveBeenCalled();
  });

  it('says that nothing fits, also after a reload', async () => {
    await open();
    await ask();
    await happens({ type: 'done', response: 'Nothing fits.', message_type: 'no_match' } as SSEEvent);
    expect(screen.getByText('Nothing fits.')).toBeInTheDocument();
    await open();
    expect(contents()).toEqual(['user: Pay Bob', 'assistant: Nothing fits.']);
  });

  it('uploads files first, and keeps them with the message', async () => {
    vi.mocked(uploadAttachment).mockResolvedValue({ status: 'ok', attachment: FILE });
    await open();
    await act(() => s().sendMessage('Pay it', [new File(['x'], 'bill.pdf')]));
    expect(vi.mocked(startRoute).mock.calls[0][1]).toEqual([FILE]);
  });

  it('gives the text back when it cannot begin', async () => {
    vi.mocked(startRoute).mockRejectedValueOnce(Object.assign(new Error('No model is set up.'), { status: 503, refused: true }));
    await open();
    await ask();
    expect(screen.getByRole('alert')).toHaveTextContent('No model is set up.');
    expect(box()).toHaveValue('Pay Bob');
    expect(contents()).toEqual([]);
  });

});

describe('a proposed workflow', () => {
  it('is there on every device, also when it was found while the page was closed', async () => {
    await open();
    await ask();
    cleanup();
    write('route', FOUND);
    await open();
    expect(screen.getByText('Pays bills')).toBeInTheDocument();
    expect(screen.queryByText(/was suggested/)).toBeNull();
    expect(Object.keys(localStorage).filter((key) => key.startsWith('chat-'))).toEqual([]);
  });

  it('runs in the row of its message, with its files', async () => {
    await open();
    await act(() => s().sendMessage('Pay it', undefined, { preUploadedAttachments: [FILE] }));
    await happens(FOUND);
    await open();
    await press('Yes');
    expect(startRun).toHaveBeenCalledWith('w1', 'Pay it', 'thread-1', [FILE], {
      conversation_id: 'c1', message_id: records[0].id, request_id: expect.any(String),
    });
    expect(screen.queryByRole('button', { name: 'Yes' })).toBeNull();
    await happens({ type: 'done', response: 'Paid.' });
    expect(contents()).toEqual(['user: Pay it', 'assistant: Paid.']);
    expect(records).toHaveLength(1);
  });

  it('can be another one', async () => {
    await proposed();
    await press('Reject');
    await userEvent.type(screen.getByRole('textbox', { name: 'Why did you reject this workflow?' }), 'No{Enter}');
    await press('Select');
    expect(vi.mocked(startRun).mock.calls[0].slice(0, 2)).toEqual(['w2', 'Pay Bob']);
  });

  it('is searched again with what the person says', async () => {
    await proposed();
    await press('Clarify');
    await userEvent.type(screen.getByRole('textbox', { name: 'What you need' }), ' a mail ');
    await press('Re-suggest workflows');
    expect(startRoute).toHaveBeenLastCalledWith('Pay Bob', undefined, expect.objectContaining({ message_id: records[0].id }), {
      llm_config_id: undefined,
      routing_context: { prior_suggested_workflow_id: 'w1', prior_suggested_workflow_name: 'Pay', clarification_notes: 'a mail' },
    });
    await happens({ ...FOUND, matched_workflow: MAIL, alternatives: [] });
    expect(screen.getByText('Writes mail')).toBeInTheDocument();
    expect(s().conversations[0].messages).toHaveLength(2);
  });

  it('is still there when the server refuses to run it, and nothing goes into the box', async () => {
    vi.mocked(startRun).mockRejectedValueOnce(Object.assign(new Error('The server is busy.'), { status: 503, refused: true }));
    await proposed();
    await press('Yes');
    expect(screen.getByRole('alert')).toHaveTextContent('The server is busy.');
    expect(screen.getByRole('button', { name: 'Yes' })).toBeInTheDocument();
    expect(box()).toHaveValue('');
  });

  it('that was used already cannot be used again: the conversation is shown as it is now, and nothing starts', async () => {
    await proposed();
    // Another page has run it, and that run failed.
    Object.assign(records[0], { message_type: 'error', response: 'Error: No model', metadata: { run_id: 'run-0', error: 'No model' } });
    vi.mocked(startRun).mockRejectedValue(Object.assign(
      new Error('This message has its answer already. Please send a new one.'), { status: 409, code: 'message_has_answer', refused: true },
    ));
    const before = streams.length;
    await press('Yes');
    expect(screen.queryByRole('button', { name: 'Yes' })).not.toBeInTheDocument();
    expect(contents()).toEqual(['user: Pay Bob', 'system: Error: No model']);
    expect(screen.getByRole('alert')).toHaveTextContent('has its answer already');
    expect(box()).toHaveValue('');
    expect(streams).toHaveLength(before);
    expect(s().running).toBe(false);
  });

  it('moves the focus to what takes the place of the button', async () => {
    await proposed();
    await press('Clarify');
    expect(screen.getByRole('textbox', { name: 'What you need' })).toHaveFocus();
    await press('Back');
    expect(screen.getByRole('button', { name: 'Clarify' })).toHaveFocus();
    await press('Reject');
    await userEvent.keyboard('Wrong one{Enter}');
    expect(screen.getByText(/most relevant workflows/)).toHaveFocus();
    expect(startRun).not.toHaveBeenCalled();
  });

  it('has buttons that a finger can hit on a phone', async () => {
    await proposed();
    const big = (...names: string[]) => names.forEach((name) => expect(screen.getByRole('button', { name })).toHaveClass('min-h-[44px]'));
    big('Yes', 'Reject', 'Clarify');
    await press('Clarify');
    big('Re-suggest workflows', 'Back');
    await press('Back');
    await press('Reject');
    big('Submit', 'Cancel');
    await userEvent.keyboard('Wrong one{Enter}');
    big('Select', 'Dismiss');
  });

  it('goes back into the box as text when its run is refused', async () => {
    await proposed();
    await press('Yes');
    await happens({ type: 'error', message: 'Still at work.', code: 'thread_busy', refused: true });
    expect(box()).toHaveValue('Pay Bob');
    expect(contents()).toEqual([]);
  });

  it('is dismissed for good, also when the server is heard only later', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    history.updateMessage.mockRejectedValueOnce(Object.assign(new Error('Network Error'), { code: 'ERR_NETWORK' }));
    await proposed();
    await press('Reject');
    await press('Cancel');
    expect(screen.getByText('Suggested workflow "Pay" was dismissed.')).toBeInTheDocument();
    await act(() => vi.runOnlyPendingTimersAsync());
    vi.useRealTimers();
    expect(records[0]).toMatchObject({ message_type: 'dismissed', metadata: { run_id: 'route' } });
    await open();
    expect(contents()).toEqual(['user: Pay Bob', 'system: Suggested workflow "Pay" was dismissed.']);
  });

  it('needs a reason before others are shown', async () => {
    await proposed();
    await press('Reject');
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: 'Why did you reject this workflow?' }), ' ');
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
  });

  it('is dismissed with Cancel after a rejection, and nothing runs', async () => {
    await proposed();
    await press('Reject');
    await press('Cancel');
    expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull();
    expect(records[0].message_type).toBe('dismissed');
    expect(startRun).not.toHaveBeenCalled();
  });

  it('says so when there are no others', async () => {
    await open();
    await ask();
    await happens({ ...FOUND, alternatives: [] });
    await press('Reject');
    await userEvent.type(screen.getByRole('textbox', { name: 'Why did you reject this workflow?' }), 'No{Enter}');
    expect(screen.getByText('No alternative workflows found')).toBeInTheDocument();
  });

  it('that another page has started already is followed when it is dismissed, without an error', async () => {
    await proposed();
    Object.assign(records[0], { message_type: 'pending', metadata: { run_id: 'run-2', workflow_id: 'w1' } });
    await press('Reject');
    await press('Cancel');
    expect(last().id).toBe('run-2');
    expect(contents()).toEqual(['user: Pay Bob']);
    expect(screen.queryByRole('alert')).toBeNull();
    await happens({ type: 'done', response: 'Paid.' });
    expect(contents()).toEqual(['user: Pay Bob', 'assistant: Paid.']);
  });

  it('cannot be chosen any more after another message', async () => {
    await proposed();
    await userEvent.type(box(), 'Never mind{Enter}');
    await happens({ type: 'done', response: 'All right.' });
    expect(screen.queryByRole('button', { name: 'Yes' })).toBeNull();
    expect(screen.getByText(/"Pay" was suggested. It was not started/)).toBeInTheDocument();
  });
});
