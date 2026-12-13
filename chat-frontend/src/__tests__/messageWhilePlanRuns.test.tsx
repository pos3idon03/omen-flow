import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import * as api from '../api/deepAgent';
import ChatView from '../components/chat/ChatView';
import { useChatStore } from '../stores/chatStore';
import { useDeepAgentStore } from '../stores/deepAgentStore';
import { contents, CONVERSATION, openPage } from './chatPage';
import { forget, history, records } from './chatServer';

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

describe('a message while a plan of another conversation is made or waits', () => {
  it.each([
    ['is being made', { planStatus: 'planning', running: true }, /another conversation is still being made/],
    ['waits for an approval', { planStatus: 'awaiting_approval' }, /another conversation waits for your approval/],
    ['asks a question', { planStatus: 'awaiting_clarification' }, /another conversation asks you a question/],
  ])('is not sent, and leads to that plan: it %s', async (_what, plan, reason) => {
    for (const planId of [undefined, 'A']) {
      await open({ conversationId: 'B', ...plan });
      useChatStore.setState({ conversations: useChatStore.getState().conversations.map((c) => ({ ...c, planId })) });
      const before = plans();
      await sendIt();
      expect(await screen.findByRole('alert')).toHaveTextContent(reason);
      expect(screen.getByRole('link', { name: 'Open the plan' })).toHaveAttribute('href', '/deep-agent/B');
      expect(box()).toHaveValue('Now a poem');
      expect(plans()).toBe(before);
      expect(api.streamDeepAgentPlan).not.toHaveBeenCalled();
      expect(api.getDeepAgentConversation).not.toHaveBeenCalled();
      cleanup();
    }
  });

  it('is not sent from a new conversation either', async () => {
    await open({ conversationId: 'B', planStatus: 'awaiting_approval' });
    vi.mocked(history.createConversation).mockResolvedValue({
      id: 'new', title: 'New Chat', mode: 'manual', created_at: 'x', conversation_type: 'free_planning', job_position_id: 'jp',
    });
    await act(async () => useChatStore.getState().startFreshChat());
    await act(() => useChatStore.getState().sendMessage('Now a poem'));
    expect(plans()).toMatchObject({ conversationId: 'B', planStatus: 'awaiting_approval' });
    expect(useChatStore.getState().notice).toMatchObject({ conversationId: 'new', planId: 'B', failed: true });
    expect(box()).toHaveValue('Now a poem');
  });

  it('is sent while one is at work that goes on by itself', async () => {
    await open({ conversationId: 'B', planStatus: 'executing', running: true, runId: 'run-B' });
    useChatStore.setState({ conversations: useChatStore.getState().conversations.map((c) => ({ ...c, planId: undefined })) });
    vi.mocked(api.createDeepAgentConversation).mockResolvedValue({ id: 'C' } as never);
    await sendIt();
    await vi.waitFor(() => expect(api.streamDeepAgentPlan).toHaveBeenCalled());
    expect(api.terminateDeepAgentRun).not.toHaveBeenCalled();
  });
});

describe('a conversation after a reload', () => {
  const reload = () => openPage({ ...PLANNING, planId: undefined });
  const planId = () => useChatStore.getState().getActiveConversation()?.planId;

  it('still knows its plan, also when later messages were refused', async () => {
    await open({ conversationId: null });
    useChatStore.setState({ conversations: [{ ...PLANNING, planId: undefined }] });
    vi.mocked(api.createDeepAgentConversation).mockResolvedValue({ id: 'C' } as never);
    await sendIt();
    await vi.waitFor(() => expect(records[0].metadata).toMatchObject({ plan_id: 'C' }));
    await reload();
    expect(planId()).toBe('C');

    await sendIt();
    expect(await screen.findByRole('alert')).toHaveTextContent(/still at work/);
    records.shift();
    await reload();
    expect(planId()).toBe('C');
  });

  it('makes a new plan when that one was deleted', async () => {
    await open({ conversationId: null });
    vi.mocked(api.getDeepAgentConversation).mockRejectedValue(Object.assign(new Error('gone'), { status: 404 }));
    vi.mocked(api.createDeepAgentConversation).mockResolvedValue({ id: 'C' } as never);
    await sendIt();
    await vi.waitFor(() => expect(planId()).toBe('C'));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
