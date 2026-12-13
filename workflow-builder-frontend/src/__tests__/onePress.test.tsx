import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentChatPanel from '../components/agents/AgentChatPanel';
import ExecuteModal from '../components/modals/ExecuteModal';
import ApprovalsPage from '../pages/ApprovalsPage';
import RAGPage from '../pages/RAGPage';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { listApprovals, resolveApproval } from '../api/approvals';
import { createRAGStore } from '../api/rag';
import { followRun, resumeRun, startRun, terminateRun } from '../api/runs';
import { approvalRow, guardEvent } from './approvalRow';
import { asRole } from './asRole';

vi.mock('../api/execution', () => ({ uploadAttachment: vi.fn(), terminateThread: vi.fn() }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn(), resolveApproval: vi.fn() }));
vi.mock('../api/rag', () => ({ listRAGStores: vi.fn().mockResolvedValue([]), createRAGStore: vi.fn() }));
vi.mock('../api/runs', () => ({
  startRun: vi.fn(), resumeRun: vi.fn(), followRun: vi.fn(), terminateRun: vi.fn(), getRunStatus: vi.fn(),
}));
vi.mock('../api/agents', () => ({
  streamAgentChat: vi.fn(), resumeAgentChat: vi.fn(), getChatHistory: vi.fn().mockResolvedValue({ thread_id: 't', messages: [] }),
}));

/** The server has received it and has not answered yet: the time in which a second press does harm. */
const noAnswerYet = () => new Promise<never>(() => {});
const twice = async (name: string) => userEvent.dblClick(await screen.findByRole('button', { name }));
const inPage = (page: JSX.Element) => render(<MemoryRouter>{page}</MemoryRouter>);
const QUESTION = { type: 'interrupt' as const, ...guardEvent({ to: 'board' }), notification_channel: 'chat' };

describe('a second press in the same moment does nothing more', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    asRole('workflow_creator');
    vi.mocked(listApprovals).mockResolvedValue({ to_give: [approvalRow()], to_receive: [], done: [] });
    vi.mocked(startRun).mockResolvedValue({ run_id: 'r1', thread_id: 't1', status: 'queued' });
  });

  it.each(['Approve', 'Reject'])('%s in the list of approvals', async (decision) => {
    vi.mocked(resolveApproval).mockImplementation(noAnswerYet);
    inPage(<ApprovalsPage />);
    await twice(decision);
    expect(resolveApproval).toHaveBeenCalledTimes(1);
  });

  it('Run, Approve and Stop of a workflow', async () => {
    let send!: (event: never) => void;
    vi.mocked(followRun).mockImplementation((_id, onEvent) => {
      send = onEvent as never;
      return new AbortController();
    });
    vi.mocked(resumeRun).mockResolvedValue({ run_id: 'r2', thread_id: 't1', status: 'queued' });
    vi.mocked(terminateRun).mockImplementation(noAnswerYet);
    inPage(<ExecuteModal open workflowId="wf" onClose={vi.fn()} />);
    await userEvent.type(screen.getByLabelText('Message'), 'Go');
    await twice('Run');
    expect(startRun).toHaveBeenCalledTimes(1);
    // Stop is now where Run was.
    expect(terminateRun).not.toHaveBeenCalled();
    await act(async () => send(QUESTION as never));
    await twice('Approve');
    expect(resumeRun).toHaveBeenCalledTimes(1);
    await twice('Stop');
    expect(terminateRun).toHaveBeenCalledTimes(1);
  });

  it('Enter for a message to an agent, and Approve for its tool', async () => {
    let send!: (event: never) => void;
    let end!: () => void;
    vi.mocked(streamAgentChat).mockImplementation((_a, _m, _t, _f, onEvent, _e, onDone) => {
      [send, end] = [onEvent as never, onDone];
      return new AbortController();
    });
    vi.mocked(resumeAgentChat).mockReturnValue(new AbortController());
    inPage(<AgentChatPanel agentId="a1" />);
    await userEvent.type(screen.getByPlaceholderText('Type a message...'), 'Write it{Enter}{Enter}');
    expect(streamAgentChat).toHaveBeenCalledTimes(1);
    await act(async () => send({ type: 'thread_id', thread_id: 't1' } as never));
    await act(async () => send(QUESTION as never));
    await act(async () => end());
    await twice('Approve');
    expect(resumeAgentChat).toHaveBeenCalledTimes(1);
  });

  it('Send for a message to an agent, whose place Stop takes', async () => {
    const run = new AbortController();
    vi.mocked(streamAgentChat).mockReturnValue(run);
    inPage(<AgentChatPanel agentId="a1" />);
    await userEvent.type(screen.getByPlaceholderText('Type a message...'), 'Write it');
    await twice('Send');
    expect(streamAgentChat).toHaveBeenCalledTimes(1);
    expect(run.signal.aborted).toBe(false);
  });

  it('Create for a knowledge base', async () => {
    vi.mocked(createRAGStore).mockImplementation(noAnswerYet);
    inPage(<RAGPage />);
    await userEvent.click(screen.getAllByRole('button', { name: /new|create/i })[0]);
    await userEvent.type(screen.getByLabelText('Name'), 'Laws');
    await twice('Create');
    expect(createRAGStore).toHaveBeenCalledTimes(1);
  });
});
