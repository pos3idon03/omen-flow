import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as plans from '../api/deepAgent';
import { resumeAgentChat, streamAgentChat } from '../api/agents';
import { resolveApproval } from '../api/approvals';
import { resumeRun, startRun, subscribeRunEvents, terminateRun } from '../api/runs';
import ApprovalDetailModal from '../components/approvals/ApprovalDetailModal';
import ChatView from '../components/chat/ChatView';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useChatStore } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { approvalRow, guardEvent } from './approvalRow';
import { AGENT_CONVERSATION, CONVERSATION, openPage } from './chatPage';
import { forget, last, open } from './chatServer';
import { waitingPlan } from './waitingPlan';
import type { Conversation } from '../types/chat';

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
vi.mock('../api/agents', () => ({ streamAgentChat: vi.fn(), resumeAgentChat: vi.fn() }));
vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), startDeepAgentRun: vi.fn(), subscribeDeepAgentRunEvents: vi.fn(), saveDeepAgentMessage: vi.fn(),
  getDeepAgentConversation: vi.fn(),
}));

/** The server has received it and has not answered yet: the time in which a second press does harm. */
const noAnswerYet = () => new Promise<never>(() => {});
const twice = (name: string) => userEvent.dblClick(screen.getByRole('button', { name }));
const inPage = (page: JSX.Element) => render(<MemoryRouter>{page}</MemoryRouter>);

async function asked(conversation: Conversation) {
  await openPage(conversation);
  inPage(<ChatView />);
  await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
  await act(async () => last().send({ type: 'interrupt', workflow_id: 'wf', ...guardEvent({ to: 'board' }) } as never));
  await act(async () => last().end());
}

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  vi.mocked(startRun).mockResolvedValue({ run_id: 'run-1', thread_id: 'thread-1', status: 'queued' });
  vi.mocked(subscribeRunEvents).mockImplementation((id, e, f, d) => open(id, e as never, f, d));
  vi.mocked(streamAgentChat).mockImplementation((_a, _m, e, f, d) => open('agent', e as never, f, d));
  vi.mocked(resumeAgentChat).mockImplementation((_a, _t, _c, _b, e, f, d) => open('agent', e as never, f, d));
});

describe('a second press in the same moment does nothing more', () => {
  it.each(['Approve', 'Reject'])('%s in the list of approvals', async (decision) => {
    vi.mocked(resolveApproval).mockImplementation(noAnswerYet);
    inPage(<ApprovalDetailModal approval={approvalRow()} onClose={vi.fn()} open />);
    await twice(decision);
    expect(resolveApproval).toHaveBeenCalledTimes(1);
  });

  it.each(['Approve', 'Reject'])('%s for a workflow in the chat', async (decision) => {
    vi.mocked(resumeRun).mockImplementation(noAnswerYet);
    await asked(CONVERSATION);
    await twice(decision);
    expect(resumeRun).toHaveBeenCalledTimes(1);
  });

  it.each(['Approve', 'Reject'])('%s for an agent in the chat', async (decision) => {
    await asked(AGENT_CONVERSATION);
    await twice(decision);
    expect(resumeAgentChat).toHaveBeenCalledTimes(1);
  });

  it('Approve for a plan', async () => {
    vi.mocked(plans.saveDeepAgentMessage).mockResolvedValue({} as never);
    vi.mocked(plans.startDeepAgentRun).mockImplementation(noAnswerYet);
    const plan = { reasoning: 'Search', steps: [{ step_number: 1, agent_id: 'a', agent_name: 'W', description: 'd', expected_input: '' }] };
    vi.mocked(plans.getDeepAgentConversation).mockResolvedValue(waitingPlan(plan));
    useDeepAgentStore.setState({
      ...useDeepAgentStore.getInitialState(), conversationId: 'A', currentPlan: plan, planStatus: 'awaiting_approval',
      messages: [{ id: 'p', role: 'assistant', content: 'Search', messageType: 'plan', plan, timestamp: '' }],
    }, true);
    inPage(<DeepAgentChat />);
    await twice('Approve Plan');
    await vi.waitFor(() => expect(plans.startDeepAgentRun).toHaveBeenCalled());
    expect(plans.startDeepAgentRun).toHaveBeenCalledTimes(1);
  });

  it('Enter for a message', async () => {
    vi.mocked(startRun).mockImplementation(noAnswerYet);
    await openPage(CONVERSATION);
    inPage(<ChatView />);
    await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), 'Write it{Enter}{Enter}');
    expect(startRun).toHaveBeenCalledTimes(1);
  });

  it('Send for a message, whose place Stop takes', async () => {
    await openPage(CONVERSATION);
    inPage(<ChatView />);
    await userEvent.type(screen.getByRole('textbox', { name: 'Message' }), 'Write it');
    await twice('Send');
    expect(startRun).toHaveBeenCalledTimes(1);
    expect(terminateRun).not.toHaveBeenCalled();
  });

  it('Stop', async () => {
    vi.mocked(terminateRun).mockImplementation(noAnswerYet);
    await openPage(CONVERSATION);
    inPage(<ChatView />);
    await act(async () => { await useChatStore.getState().sendMessage('Write it'); });
    await twice('Stop');
    expect(terminateRun).toHaveBeenCalledTimes(1);
  });

  it('Run for a workflow that was proposed', async () => {
    vi.mocked(startRun).mockImplementation(noAnswerYet);
    await openPage(CONVERSATION);
    useChatStore.setState({ pendingRouteMatch: {
      conversationId: 'c1', userMessage: 'Write it', matchedWorkflow: { id: 'wf', name: 'Memo', description: '' }, alternatives: [],
    } as never });
    inPage(<ChatView />);
    await userEvent.dblClick(screen.getByRole('button', { name: /proceed|confirm|yes|run/i }));
    expect(startRun).toHaveBeenCalledTimes(1);
  });
});
