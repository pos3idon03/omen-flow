import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router-dom';
import AgentsPage from '../pages/AgentsPage';
import AgentPlannerPage from '../pages/AgentPlannerPage';
import * as api from '../api/agents';
import apiClient from '../api/client';
import { usePromptStore } from '../stores/promptStore';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import { AGENT_DEFAULT_PROMPT } from '../utils/nodeDefaults';
import { asRole } from './asRole';
import { ANSWER, STRUCTURE } from './plannedPrompt';
import { planner, plannerEvent, plannerRuns } from './plannerRun';
import { followRun } from '../api/runs';

vi.mock('../api/agents');
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));

const CHOOSE = 'Select which of the proposed MCP tools to include.';
const USE = { name: 'Use this prompt' };
const tool = (id: string, name: string, source_tool = '') => ({ id, name, source_tool, description: '' });

const updatePrompt = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  asRole('Builder');
  vi.spyOn(apiClient, 'get').mockRejectedValue(new Error('offline'));
  useUIStore.setState({ toasts: [] });
  useToolStore.setState({ tools: [tool('w', 'Word'), tool('x', 'Excel'), tool('m', 'Reader', 'crawl4ai')] as never, fetchTools: vi.fn() });
  usePromptStore.setState({
    prompts: [{ id: 'p', name: 'From the library', role: 'L', task: 'L', constraints: 'L', structure: 'L' }] as never,
    fetchPrompts: vi.fn(), updatePrompt,
  });
  vi.mocked(api.createAgent).mockResolvedValue({ id: 'a' } as never);
  vi.mocked(api.findSimilarAgents).mockResolvedValue([]);
  vi.mocked(api.listPlannerConversations).mockResolvedValue({
    conversations: [{ id: 'old', title: 'Older chat', updated_at: '2026-01-01' }],
  } as never);
  vi.mocked(api.getPlannerConversation).mockImplementation(async (id) => ({
    id, messages: id === 'old' ? [
      { role: 'user', content: ANSWER }, { role: 'assistant', content: CHOOSE }, { role: 'assistant', content: ANSWER },
    ] : [],
  }) as never);
  const follow = plannerRuns();
  vi.mocked(followRun).mockImplementation((_id, onEvent) => follow(onEvent as never));
  render(<MemoryRouter><AgentPlannerPage /></MemoryRouter>);
});

const tab = (name: string) => userEvent.click(screen.getByRole('button', { name }));
const field = (name: string) => screen.getByLabelText(name);
const said = () => useUIStore.getState().toasts.map((t) => t.message).join(' | ');
const openOlder = async () => userEvent.click(await screen.findByText('Older chat'));
const use = async () => userEvent.click(await screen.findByRole('button', USE));

async function saved() {
  await tab('General');
  await userEvent.type(field('Name'), 'Planner');
  await userEvent.click(screen.getByRole('button', { name: 'Create agent' }));
  await waitFor(() => expect(api.createAgent).toHaveBeenCalled());
  return vi.mocked(api.createAgent).mock.calls[0][0].config as Record<string, never>;
}

describe('"Plan with AI" on the Agents page', () => {
  it('leads to the earlier conversations, sends nothing by itself, and goes on with the chosen one', async () => {
    cleanup();
    const pages = [{ path: '/agents', element: <AgentsPage /> }, { path: '/agents/planner', element: <AgentPlannerPage /> }];
    const router = createMemoryRouter(pages, { initialEntries: ['/agents'] });
    render(<RouterProvider router={router} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Plan with AI' }));
    expect(router.state.location.pathname).toBe('/agents/planner');
    const box = () => screen.getByLabelText('What the agent should do');
    expect(box()).toHaveValue('');
    expect(await screen.findByText('Older chat')).toBeInTheDocument();
    expect(api.getPlannerConversation).not.toHaveBeenCalled();

    await openOlder();
    expect(await screen.findByText(CHOOSE)).toBeInTheDocument();
    const { state } = router.state.location;

    // The browser gives the page its state again.
    cleanup();
    render(<RouterProvider router={createMemoryRouter(pages, { initialEntries: [{ pathname: '/agents/planner', state }] })} />);
    expect(await screen.findByText(CHOOSE)).toBeInTheDocument();
    expect(api.startAgentPlanner).not.toHaveBeenCalled();

    await userEvent.type(box(), 'Shorter{Enter}');
    await waitFor(() => expect(api.startAgentPlanner).toHaveBeenCalledTimes(1));
    expect(JSON.stringify(vi.mocked(api.startAgentPlanner).mock.calls[0])).toMatch(/Shorter.*"old"|"old".*Shorter/);
  });
});

describe('"Use this prompt"', () => {
  it('fills the fields of an older conversation, opens the Prompt tab and saves nothing', async () => {
    await openOlder();
    await use();
    expect(field('Role')).toHaveValue('#### Identity\nYou are a business planner.\n\n#### Persona\nCareful, direct');
    expect((field('Execution Protocol (SOP)') as HTMLTextAreaElement).value).toMatch(/^\*\*Step 1:\*\*[^]*with Word\.$/);
    expect(field('Constraints')).toHaveValue('#### Negative Constraints\n- Never invent a number.');
    expect(field('Output Structure')).toHaveValue(STRUCTURE);
    expect(said()).toMatch(/not saved yet.*Tools added: Word\..*Not found: Crystal Ball.*Press Create agent to save it\.$/);
    expect(api.createAgent).not.toHaveBeenCalled();

    // Also when another tab was opened since. Nothing would be lost, so nothing is asked.
    await tab('General');
    await use();
    expect(field('Role')).toBeInTheDocument();
    const config = await saved();
    expect(config).toMatchObject({ skills: ['w'], prompt: { examples: '' } });
  });

  it('stands only at the finished prompt', async () => {
    await openOlder();
    expect(await screen.findByText(CHOOSE)).toBeInTheDocument();
    expect(screen.getAllByRole('button', USE)).toHaveLength(1);
  });

  it.each([
    ['those that were ticked', ['Reader'], ['x', 'm']], ['one that goes by its other name', ['crawl4ai'], ['x', 'm']], ['none when none was ticked', [], ['x']],
  ])('adds to the chosen tools %s, not those of the text', async (_what, ticked, skills) => {
    await tab('Skills');
    await userEvent.click(screen.getByRole('button', { name: /Custom/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /Excel/ }));
    await userEvent.type(screen.getByPlaceholderText('Describe what the agent should do...'), 'A planner{Enter}');
    await act(async () => {
      planner(plannerEvent('awaiting_tool_selection', { message: CHOOSE, recommended_tools: ['Word', 'Reader', 'crawl4ai'].map((name) => ({ name, reason: '' })) }));
      planner({ type: 'done' });
    });
    await userEvent.click(screen.getByRole('button', { name: 'Clear all' }));
    // The last one is that of the chat; the Skills tab has one as well.
    for (const name of ticked) await userEvent.click(screen.getAllByRole('checkbox', { name }).at(-1)!);
    await userEvent.click(screen.getByRole('button', { name: 'Generate prompt' }));
    await act(async () => {
      planner(plannerEvent('result', { content: ANSWER, recommended_tools: ticked.map((name) => ({ name, reason: '' })) }));
    });
    await use();
    expect(said()).not.toMatch(/Not found/);
    expect((await saved()).skills).toEqual(skills);
  });

  it('adds no tool when several have its name, and says so; a name goes before a source', async () => {
    act(() => useToolStore.setState({
      tools: [tool('w1', 'Word'), tool('w2', 'Word'), tool('c', 'Crystal Ball'), tool('s', 'Other', 'crystal ball')] as never,
    }));
    await openOlder();
    await use();
    expect(said()).toMatch(/Tools added: Crystal Ball\. More than one tool is called: Word\. Choose in the Skills tab\./);
    expect(said()).not.toMatch(/Not found/);
    expect((await saved()).skills).toEqual(['c']);
  });

  it('asks before it replaces what the person wrote, and changes nothing on Cancel', async () => {
    await tab('Prompt');
    await userEvent.type(field('Constraints'), ' Mine.');
    await openOlder();
    await use();
    expect(screen.getByRole('dialog', { name: 'Replace the prompt?' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByRole('button', USE)).toHaveFocus();
    expect(field('Constraints')).toHaveValue(`${AGENT_DEFAULT_PROMPT.constraints} Mine.`);
    expect(field('Role')).toHaveValue('');
    expect(said()).toBe('');

    await use();
    await userEvent.click(screen.getByRole('button', { name: 'Replace' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field('Constraints')).toHaveValue('#### Negative Constraints\n- Never invent a number.');
  });

  it('leaves the prompt of the library as it is', async () => {
    await tab('Prompt');
    await userEvent.selectOptions(screen.getByRole('combobox'), 'p');
    await openOlder();
    await use();
    await userEvent.click(screen.getByRole('button', { name: 'Replace' }));
    expect(screen.getByRole('combobox')).toHaveValue('');
    expect(said()).toMatch(/library/);
    expect((await saved()).prompt_id).toBeUndefined();
    expect(updatePrompt).not.toHaveBeenCalled();
  });

  it('leaves a field whose section is missing, and does not ask about it', async () => {
    vi.mocked(api.getPlannerConversation).mockResolvedValue({
      id: 'old', messages: [{ role: 'assistant', content: '### Section 1: Role\nA\n### Section 2: SOP\nB' }],
    } as never);
    await tab('Prompt');
    await userEvent.type(field('Constraints'), ' Mine.');
    await openOlder();
    await use();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(field('Role')).toHaveValue('A');
    expect(field('Constraints')).toHaveValue(`${AGENT_DEFAULT_PROMPT.constraints} Mine.`);
  });
});

it('the title says that this is a new agent, and follows its name', async () => {
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/^New agent$/);
  await userEvent.type(field('Name'), 'Planner');
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/^New agent: Planner$/);
  await userEvent.clear(field('Name'));
  await userEvent.type(field('Name'), ' ');
  expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(/^New agent$/);
});

it('an error of the planner is shown in the words of the server', async () => {
  await userEvent.type(screen.getByPlaceholderText('Describe what the agent should do...'), 'A planner{Enter}');
  const why = 'The key of gemini is not valid. Check it in LLM Vendors.';
  await act(async () => planner({ type: 'error', content: why }));
  expect(screen.getByRole('alert')).toHaveTextContent(why);
});

describe('a wish that was given with the page', () => {
  it('is sent once, also when the page is loaded again: then its conversation is open', async () => {
    cleanup();
    const entries = [{ pathname: '/agents/new', state: { initialIntent: 'A planner', initialName: 'Trips' } }];
    const router = createMemoryRouter([{ path: '*', element: <AgentPlannerPage /> }], { initialEntries: entries });
    const { unmount } = render(<RouterProvider router={router} />);
    await waitFor(() => expect(api.startAgentPlanner).toHaveBeenCalledWith(
      expect.objectContaining({ intent: 'A planner' }), null, expect.any(String),
    ));
    await waitFor(() => expect(router.state.location.state).toMatchObject({ conversationId: 'new', initialName: 'Trips' }));
    unmount();

    render(<RouterProvider router={router} />);
    await waitFor(() => expect(api.getPlannerConversation).toHaveBeenCalledWith('new'));
    expect(api.startAgentPlanner).toHaveBeenCalledTimes(1);
  });
});
