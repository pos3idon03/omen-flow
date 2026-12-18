import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import AgentEditorPage from '../pages/AgentEditorPage';
import * as api from '../api/agents';
import apiClient from '../api/client';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { AgentChatEvent, AgentPlannerStreamEvent } from '../types/agent';
import { asRole } from './asRole';
import { guardEvent } from './approvalRow';
import { ANSWER, STRUCTURE } from './plannedPrompt';
import { noteEnd } from '../utils/signInEnd';

vi.mock('../api/agents');

const PLAN = { name: 'Plan prompt' };
const USE = { name: 'Use this prompt' };
const REPLACE = { name: 'Replace the prompt?' };
const OWN = { role: 'My own role', task: 'My own task' };

/** The stream that was opened last, of either panel. */
let send: (event: AgentChatEvent | AgentPlannerStreamEvent) => void;
let ends: () => void;
/** The settings of agent a. Agent b has a prompt of its own. */
let config: Record<string, unknown>;

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
  asRole('Builder');
  config = {};
  vi.spyOn(apiClient, 'get').mockRejectedValue(new Error('offline'));
  useUIStore.setState({ toasts: [] });
  useToolStore.setState({ tools: [{ id: 'w', name: 'Word', source_tool: '', description: '' }] as never, fetchTools: vi.fn() });
  vi.mocked(api.getAgent).mockImplementation(async (id) => ({
    id, name: `Agent ${id}`, description: '', config: id === 'a' ? config : { prompt: OWN },
    department_id: null, created_at: null, updated_at: null,
  }) as never);
  vi.mocked(api.updateAgent).mockImplementation(async (id, changes) => ({ id, ...changes }) as never);
  vi.mocked(api.listChatThreads).mockResolvedValue([]);
  vi.mocked(api.createPlannerConversation).mockResolvedValue({ id: 'new' } as never);
  vi.mocked(api.savePlannerMessage).mockResolvedValue({} as never);
  vi.mocked(api.listPlannerConversations).mockResolvedValue({
    conversations: [{ id: 'old', title: 'Older plan', updated_at: '2026-01-01' }],
  } as never);
  vi.mocked(api.getPlannerConversation).mockImplementation(async (id) => ({
    id, messages: id === 'old' ? [{ role: 'assistant', content: ANSWER }] : [],
  }) as never);
  vi.mocked(api.streamAgentPlanner).mockImplementation((_request, onEvent, _onError, onDone) => {
    [send, ends] = [onEvent as typeof send, onDone];
    return new AbortController();
  });
  vi.mocked(api.streamAgentChat).mockImplementation((_a, _m, _t, _f, onEvent, _onError, onDone) => {
    [send, ends] = [onEvent as typeof send, onDone];
    return new AbortController();
  });
});

async function open() {
  const page = render(
    <MemoryRouter initialEntries={['/agents/a']}>
      <Link to="/agents/b">To agent b</Link>
      <Routes><Route path="/agents/:id" element={<AgentEditorPage />} /></Routes>
    </MemoryRouter>,
  );
  await screen.findByRole('heading', { name: 'Agent a' });
  return page;
}

const press = async (name: string) => userEvent.click(await screen.findByRole('button', { name }));
const field = (name: string) => screen.getByLabelText(name);
const plannerBox = () => screen.getByPlaceholderText('Describe what the agent should do...');
const chatBox = () => screen.getByPlaceholderText('Type a message...');

async function useOlderPlan() {
  await press('Plan prompt');
  await userEvent.click(await screen.findByText('Older plan'));
  await press('Use this prompt');
}

describe('"Plan prompt" of an agent', () => {
  it('puts the prompt in the form of this agent, keeps what was not saved, and saves this agent', async () => {
    await open();
    await userEvent.type(field('Description'), 'Plans things');
    await useOlderPlan();

    // This agent had no prompt at all, so nothing is asked.
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field('Output Structure')).toHaveValue(STRUCTURE);
    expect(useUIStore.getState().toasts.at(-1)?.message).toMatch(/Press Save Changes to save it\.$/);
    expect(api.updateAgent).not.toHaveBeenCalled();

    await press('Back to chat');
    expect(chatBox()).toBeVisible();
    await press('General');
    expect(field('Description')).toHaveValue('Plans things');
    await press('Save Changes');
    await waitFor(() => expect(api.updateAgent).toHaveBeenCalledWith('a', expect.objectContaining({
      description: 'Plans things',
      config: expect.objectContaining({ prompt: expect.objectContaining({ structure: STRUCTURE }), skills: ['w'] }),
    })));
    expect(api.createAgent).not.toHaveBeenCalled();
  });

  it('shows one chat at a time, and begins nothing by itself', async () => {
    await open();
    expect(screen.queryByPlaceholderText('Describe what the agent should do...')).not.toBeInTheDocument();
    await press('Plan prompt');
    expect(plannerBox()).toHaveValue('');
    expect(chatBox()).not.toBeVisible();
    expect(screen.queryByRole('textbox', { name: 'Message' })).not.toBeInTheDocument();
    expect(api.streamAgentPlanner).not.toHaveBeenCalled();
  });

  it('asks before it replaces the text of a prompt that lacks some fields', async () => {
    config = { prompt: OWN };
    await open();
    await useOlderPlan();
    expect(screen.getByRole('dialog', REPLACE)).toHaveTextContent('This answer takes its place in the form. Nothing is saved yet.');
    await press('Cancel');
    await press('Prompt');
    expect(field('Role')).toHaveValue(OWN.role);

    await press('Use this prompt');
    await press('Replace');
    expect(field('Output Structure')).toHaveValue(STRUCTURE);
    expect(field('Role')).not.toHaveValue(OWN.role);
  });

  it('leaves no field of the prompt without a value', async () => {
    config = { prompt: { role: '' } };
    vi.mocked(api.getPlannerConversation).mockResolvedValue({
      id: 'old', messages: [{ role: 'assistant', content: '### Section 1: Role\nA\n### Section 2: SOP\nB' }],
    } as never);
    await open();
    await useOlderPlan();
    await press('Save Changes');
    await waitFor(() => expect(api.updateAgent).toHaveBeenCalled());
    expect(vi.mocked(api.updateAgent).mock.calls[0][1].config?.prompt)
      .toEqual({ role: 'A', task: 'B', constraints: '', structure: '', examples: '' });
  });

  it('is not offered without the Builder role', async () => {
    asRole('Viewer');
    await open();
    expect(screen.getByRole('button', { name: /Back to Agents/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', PLAN)).not.toBeInTheDocument();
  });

  it('takes neither the plan nor its question to another agent', async () => {
    config = { prompt: OWN };
    await open();
    await useOlderPlan();
    expect(screen.getByRole('dialog', REPLACE)).toBeInTheDocument();
    await userEvent.click(screen.getByText('To agent b'));
    await screen.findByRole('heading', { name: 'Agent b' });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(chatBox()).toBeVisible();
    await press('Plan prompt');
    await screen.findByText('Older plan');
    expect(screen.queryByRole('button', USE)).not.toBeInTheDocument();
    await press('Prompt');
    expect(field('Role')).toHaveValue(OWN.role);
  });
});

describe('going to the planner and back loses nothing', () => {
  it('of an open choice of tools, which can still be confirmed', async () => {
    await open();
    await press('Plan prompt');
    await userEvent.type(plannerBox(), 'A planner{Enter}');
    await act(async () => {
      send({
        type: 'awaiting_tool_selection', message: 'Which?', planner_analysis: {},
        recommended_tools: [{ name: 'Word', reason: '' }, { name: 'Excel', reason: '' }],
      });
      ends();
    });
    await userEvent.click(screen.getByRole('checkbox', { name: 'Excel' }));
    await press('Back to chat');
    expect(screen.queryByRole('checkbox', { name: 'Excel' })).not.toBeInTheDocument();
    await press('Plan prompt');
    expect(screen.getByRole('checkbox', { name: 'Excel' })).not.toBeChecked();
    await press('Generate prompt');
    expect(api.streamAgentPlanner).toHaveBeenLastCalledWith(
      expect.objectContaining({ selected_tool_names: ['Word'] }), expect.anything(), expect.anything(), expect.anything(),
    );
  });

  it('of what was typed in either, and the sign-in keeps the text of the one that is shown', async () => {
    const keptText = () => {
      noteEnd('u-1');
      return JSON.parse(sessionStorage.getItem('kept-text') ?? '{}').text;
    };
    const page = await open();
    await userEvent.type(chatBox(), 'For the chat');
    await press('Plan prompt');
    await userEvent.type(plannerBox(), 'For the planner');
    expect(keptText()).toBe('For the planner');
    await press('Back to chat');
    expect(chatBox()).toHaveValue('For the chat');
    expect(plannerBox()).toHaveValue('For the planner');
    expect(keptText()).toBe('For the chat');

    page.unmount();
    await open();
    await waitFor(() => expect(chatBox()).toHaveValue('For the chat'));
    await press('Plan prompt');
    expect(plannerBox()).toHaveValue('');
  });

  it('of a question of the agent, which can still be answered', async () => {
    await open();
    await userEvent.type(chatBox(), 'Write it{Enter}');
    await act(async () => {
      send({ type: 'thread_id', thread_id: 'thread-1' } as never);
      send({ type: 'interrupt', ...guardEvent({ to: 'board' }) } as never);
      ends();
    });
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument();
    await press('Plan prompt');
    expect(screen.queryByRole('button', { name: 'Approve' })).not.toBeInTheDocument();
    await press('Back to chat');
    await press('Approve');
    expect(api.resumeAgentChat).toHaveBeenCalled();
  });

  it('of a reply that goes on meanwhile', async () => {
    await open();
    await userEvent.type(chatBox(), 'Hello{Enter}');
    await press('Plan prompt');
    await act(async () => {
      send({ type: 'done', response: 'Good morning' } as never);
      ends();
    });
    expect(screen.getByText('Good morning')).not.toBeVisible();
    await press('Back to chat');
    expect(screen.getByText('Good morning')).toBeVisible();
    expect(chatBox()).toBeEnabled();
  });
});
