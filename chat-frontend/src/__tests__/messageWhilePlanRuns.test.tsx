import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as api from '../api/deepAgent';
import ChatView from '../components/chat/ChatView';
import { useChatStore } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { contents, CONVERSATION, openPage } from './chatPage';
import { forget, records } from './chatServer';

vi.mock('../api/history', async () => (await import('./chatServer')).history);
vi.mock('../api/chat', () => ({
  uploadAttachment: vi.fn(), terminateThread: vi.fn(), matchWorkflowRoute: vi.fn(), generateChatTitle: vi.fn().mockResolvedValue('Title'),
}));
vi.mock('../api/jobPositions', () => ({ getJobPosition: vi.fn().mockResolvedValue({ id: 'jp', agents: [{ id: 'a1' }] }) }));
vi.mock('../api/approvals', () => ({ listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }) }));
vi.mock('../api/deepAgent', () => ({
  streamDeepAgentPlan: vi.fn(), startDeepAgentRun: vi.fn(), resumeDeepAgentRun: vi.fn(), subscribeDeepAgentRunEvents: vi.fn(),
  getDeepAgentRunStatus: vi.fn(), terminateDeepAgentRun: vi.fn(), createDeepAgentConversation: vi.fn(),
  saveDeepAgentMessage: vi.fn(), getDeepAgentConversation: vi.fn(),
}));

const PLANNING = { ...CONVERSATION, workflowId: undefined, conversationType: 'free_planning' as const, jobPositionId: 'jp', planId: 'A' };
const plans = () => useDeepAgentStore.getState();
const box = () => screen.getByRole('textbox', { name: 'Message' });
const attachment = { original_name: 'plan.pdf', mime_type: 'application/pdf', file_url: 'u', file_type: 'pdf' as const };

async function open(plan: object) {
  await openPage(PLANNING);
  useChatStore.setState({
    positionMode: 'free_planning',
    conversations: [{ ...PLANNING, messages: [{ id: 'm', role: 'user', content: 'Plan it', timestamp: 'x' }] }],
  });
  useDeepAgentStore.setState({ conversationId: 'A', originalIntent: 'Plan it', ...plan });
  render(<MemoryRouter><ChatView /></MemoryRouter>);
}
const sendIt = () => userEvent.type(box(), 'Now a poem{Enter}');

beforeEach(() => {
  vi.clearAllMocks();
  forget();
  Element.prototype.scrollIntoView = vi.fn();
  useDeepAgentStore.setState(useDeepAgentStore.getInitialState(), true);
  vi.mocked(api.saveDeepAgentMessage).mockResolvedValue({} as never);
  vi.mocked(api.streamDeepAgentPlan).mockReturnValue(new AbortController());
});

describe('a message while the plan of the conversation is at work or waits', () => {
  it.each([
    ['is at work', { planStatus: 'executing', running: true, runId: 'run-A' }, /still at work/],
    ['is being made', { planStatus: 'planning', running: true }, /still at work/],
    ['waits for a reviewer', { planStatus: 'executing', running: true, runId: 'run-A', waiting: { threadId: 't' } }, /waits for a reviewer/],
    ['waits for an approval', { planStatus: 'awaiting_approval' }, /waits for your approval/],
    ['asks a question', { planStatus: 'awaiting_step_clarification', runId: 'run-A' }, /asks you a question/],
    ['is not known', { planStatus: 'unknown', runId: 'run-A' }, /not known/],
    ['was lost', { planStatus: 'error', runId: 'run-A' }, /not known/],
  ])('is not sent, and says why: it %s', async (_what, plan, reason) => {
    await open(plan);
    const before = plans();
    await sendIt();
    expect(await screen.findByRole('alert')).toHaveTextContent(reason);
    expect(screen.getByRole('link', { name: 'Open the plan' })).toHaveAttribute('href', '/deep-agent/A');
    expect(box()).toHaveValue('Now a poem');
    expect(contents()).toEqual(['user: Plan it']);
    expect(records.map((r) => r.message_type)).toEqual(['withdrawn']);
    expect(plans()).toBe(before);
    expect(api.streamDeepAgentPlan).not.toHaveBeenCalled();
    expect(api.resumeDeepAgentRun).not.toHaveBeenCalled();
  });

  it('keeps its files too', async () => {
    await open({ planStatus: 'executing', runId: 'run-A' });
    await act(() => useChatStore.getState().sendMessage('See this', undefined, { preUploadedAttachments: [attachment] }));
    expect(screen.getByText('plan.pdf')).toBeInTheDocument();
    expect(box()).toHaveValue('See this');
  });

  it('asks the server about a plan that is not on the screen', async () => {
    vi.mocked(api.getDeepAgentConversation).mockRejectedValue(new Error('offline'));
    await open({ conversationId: 'B', planStatus: 'done' });
    await sendIt();
    expect(await screen.findByRole('alert')).toHaveTextContent(/not known/);
    expect(api.streamDeepAgentPlan).not.toHaveBeenCalled();
  });

  it.each([
    ['done', {}], ['left', {}], ['awaiting_clarification', {}], ['error', { messages: [{ id: 'x', role: 'user', content: 'x' }] }],
  ])('is sent when nothing would be lost: %s', async (planStatus, more) => {
    await open({ planStatus, ...more });
    await sendIt();
    await vi.waitFor(() => expect(api.streamDeepAgentPlan).toHaveBeenCalled());
    expect(contents()).toEqual(['user: Plan it', 'user: Now a poem']);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(useChatStore.getState().running).toBe(false);
  });
});
