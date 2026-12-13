import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { resolveApproval } from '../api/approvals';
import { resumeRun, startRun, subscribeRunEvents } from '../api/runs';
import { getTriggerStatus } from '../api/userTriggers';
import ApprovalColumn from '../components/approvals/ApprovalColumn';
import ChatView from '../components/chat/ChatView';
import ConnectedAccounts from '../components/settings/ConnectedAccounts';
import { useChatStore } from '../stores/chatStore';
import { contents, CONVERSATION, openPage } from './chatPage';
import { forget, last, open, records } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('T'),
}));
vi.mock('../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }), resolveApproval: vi.fn(),
}));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn(), subscribeRunEvents: vi.fn(), followRun: vi.fn(),
}));
vi.mock('../api/userTriggers', () => ({
  getTriggerStatus: vi.fn(), activateTrigger: vi.fn(), deactivateTrigger: vi.fn(), deleteTrigger: vi.fn(), makePairingCode: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  vi.mocked(resumeRun).mockResolvedValue({ run_id: 'run-2', thread_id: 'thread-1', status: 'queued' });
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
});

describe('fields that an older server does not send', () => {
  it('are not needed to read and reject an approval', async () => {
    const row = { id: 'a1', title: 'Memo requires approval', description: 'Send the memo', status: 'pending', workflow_name: 'Memo', thread_id: 't', workflow_id: 'w', node_name: 'Writer' };
    vi.mocked(resolveApproval).mockResolvedValue({ ...row, status: 'rejected' } as never);
    render(<MemoryRouter><ApprovalColumn title="To give" approvals={[row as never]} showActions maxPageSize={4} /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: /open|review/i }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Send the memo');
    expect(screen.getByRole('dialog')).not.toHaveTextContent(/undefined|null|Invalid Date|NaN/);
    await userEvent.click(screen.getByRole('button', { name: 'Reject' }));
    expect(resolveApproval).toHaveBeenCalledWith('a1', 'rejected', undefined);
  });

  it('are not needed to show a bot', async () => {
    vi.mocked(getTriggerStatus).mockResolvedValue({
      triggers: [{ service: 'telegram', is_active: true, channel_id: 'c' }, { service: 'slack', is_active: true, channel_id: 'd', connected: true }],
    } as never);
    const { container } = render(<ConnectedAccounts />);
    expect(await screen.findByRole('region', { name: 'Slack' })).toHaveTextContent('Connected');
    expect(container).not.toHaveTextContent(/undefined|null/);
  });

  it('are not needed to ask a question and to answer it', async () => {
    await openPage(CONVERSATION);
    render(<MemoryRouter><ChatView /></MemoryRouter>);
    await act(async () => { await useChatStore.getState().sendMessage('Go'); });
    await act(async () => last().send({ type: 'interrupt', interrupt_prompt: 'Which year?' } as never));
    await act(async () => last().end());
    await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), '2026{Enter}');
    expect(vi.mocked(resumeRun).mock.calls[0].slice(0, 3)).toEqual(['wf', 'thread-1', '2026']);
  });

  it('are not needed to show an old conversation', async () => {
    records.push({ id: 'r', chat_id: 'c1', query: 'Hello', response: 'Hi', order_number: 1, created_at: '2026-01-01T10:00:00Z' } as never);
    await openPage(CONVERSATION);
    const { container } = render(<MemoryRouter><ChatView /></MemoryRouter>);
    expect(contents()).toEqual(['user: Hello', 'assistant: Hi']);
    expect(screen.getByText('Hi')).toBeInTheDocument();
    expect(container).not.toHaveTextContent(/undefined|Invalid Date|NaN/);
  });
});

it('a question that is sent twice is shown and saved once', async () => {
  await openPage(CONVERSATION);
  render(<MemoryRouter><ChatView /></MemoryRouter>);
  await act(async () => { await useChatStore.getState().sendMessage('Go'); });
  const question = { type: 'interrupt', interrupt_id: 'i1', interrupt_prompt: 'Which year?', notification_channel: 'chat' } as never;
  await act(async () => { last().send(question); last().send(question); });
  await act(async () => last().end());
  expect(contents()).toEqual(['user: Go', 'interrupt: Which year?']);
  expect(records).toHaveLength(1);
});
