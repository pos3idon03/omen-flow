import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import AgentPlannerChatPanel from '../components/agents/AgentPlannerChatPanel';
import * as api from '../api/agents';
import { listTemplates } from '../api/templates';
import { followRun } from '../api/runs';
import { useFillPrompt } from '../hooks/useFillPrompt';
import { useTemplateStore } from '../stores/templateStore';
import { useToolStore } from '../stores/toolStore';
import { useUIStore } from '../stores/uiStore';
import type { PlannerRecommendedArtifact } from '../types/agent';
import { ANSWER } from './plannedPrompt';
import { planner, plannerEvent, plannerRuns } from './plannerRun';

vi.mock('../api/agents');
vi.mock('../api/templates');
vi.mock('../api/runs', () => ({ followRun: vi.fn(), getRunStatus: vi.fn(), terminateRun: vi.fn() }));

const BRAND: PlannerRecommendedArtifact = { id: 'p', name: 'Brand', category: 'palette', reason: 'Its colors' };
const LOGO: PlannerRecommendedArtifact = { id: 'l', name: 'New logo', category: 'logo', reason: '' };
const STORED = [BRAND, LOGO, { id: 'old', name: 'Old logo', category: 'logo' }, { id: 'h', name: 'House', category: 'image' }];
const word = { name: 'Word', reason: 'Writes' };

let config: Record<string, unknown>;
function Form({ start, conversationId }: { start: Record<string, unknown>; conversationId: string | null }) {
  const [now, setNow] = useState(start);
  config = now;
  const { handleUsePrompt } = useFillPrompt(now, setNow, 'Save');
  return <AgentPlannerChatPanel conversationId={conversationId} onUsePrompt={handleUsePrompt} />;
}
const press = async (name: string) => userEvent.click(await screen.findByRole('button', { name }));
const box = (name: RegExp) => screen.getByRole('checkbox', { name });
const said = () => useUIStore.getState().toasts.map((t) => t.message).join(' | ');

/** A saved conversation that ends with an answer. */
async function openSaved(recommended_artifacts: unknown, template_ids?: string[]) {
  vi.mocked(api.getPlannerConversation).mockResolvedValue({
    id: 'c', messages: [{ role: 'user', content: 'Posts' }, {
      role: 'assistant', content: ANSWER, metadata: { type: 'result', recommended_tools: [], recommended_artifacts },
    }],
  } as never);
  const page = render(<Form start={template_ids ? { template_ids } : {}} conversationId="c" />);
  await screen.findByRole('button', { name: 'Use this prompt' });
  await act(async () => {});
  return page;
}

beforeEach(() => {
  vi.resetAllMocks();
  Element.prototype.scrollIntoView = vi.fn();
  useUIStore.setState({ toasts: [] });
  useToolStore.setState({ tools: [], fetchTools: vi.fn() });
  useTemplateStore.setState({ templates: [], loading: false, error: null });
  vi.mocked(listTemplates).mockResolvedValue(STORED as never);
  const follow = plannerRuns();
  vi.mocked(followRun).mockImplementation((_id, onEvent) => follow(onEvent as never));
});

describe('the artifacts that the Agent Planner recommends', () => {
  it('stand beside the tools, and one that is left out there stays out of the agent', async () => {
    render(<Form start={{}} conversationId={null} />);
    await userEvent.type(screen.getByLabelText('What the agent should do'), 'Posts{Enter}');
    const recommended_artifacts = [BRAND, LOGO];
    await act(async () => {
      planner(plannerEvent('awaiting_tool_selection', { message: 'Which?', recommended_tools: [word], recommended_artifacts }));
      planner({ type: 'done' });
    });
    expect(screen.getByRole('group', { name: 'Templates / Artifacts' })).toHaveTextContent(/Brand.*Color palette.*Its colors/);
    expect(box(/Brand/)).toBeChecked();

    await press('Clear all');
    for (const name of [/Word/, /Brand/, /New logo/]) expect(box(name)).not.toBeChecked();
    await press('Select all');
    for (const name of [/Word/, /Brand/, /New logo/]) expect(box(name)).toBeChecked();
    await userEvent.click(box(/New logo/));

    await press('Generate prompt');
    await act(async () => {
      planner(plannerEvent('result', { content: ANSWER, recommended_tools: [word], recommended_artifacts }));
      planner({ type: 'done' });
    });
    expect(box(/Brand/)).toBeChecked();
    expect(box(/New logo/)).not.toBeChecked();
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['p']);
    expect(said()).toMatch(/Artifacts added: Brand\./);
  });

  it('of a saved answer are added to the chosen ones, each once, and can still be left out', async () => {
    await openSaved([BRAND, LOGO], ['h', 'p']);
    await userEvent.click(box(/New logo/));
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['h', 'p']);
    await userEvent.click(box(/New logo/));
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['h', 'p', 'l']);
    expect(said()).toMatch(/Artifacts added: New logo\./);
  });

  it('do not replace the logo of the agent, and that is said', async () => {
    await openSaved([BRAND, LOGO], ['old']);
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['old', 'p']);
    expect(said()).toMatch(/An agent has one logo: 'Old logo' stays, 'New logo' was not added\./);
  });

  it('bring one logo at most', async () => {
    await openSaved([LOGO, { ...LOGO, id: 'old', name: 'Old logo' }]);
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['l']);
  });

  it('have one ticked logo, which the person can change', async () => {
    const other = { ...LOGO, id: 'old', name: 'Old logo' };
    await openSaved([BRAND, LOGO, other]);
    expect(screen.getByText('An agent has one logo. Tick the one that fits.')).toBeInTheDocument();
    expect(box(/New logo/)).toBeChecked();
    expect(box(/Old logo/)).not.toBeChecked();
    await userEvent.click(box(/Old logo/));
    expect(box(/New logo/)).not.toBeChecked();
    expect(box(/Old logo/)).toBeChecked();
    expect(box(/Brand/)).toBeChecked();
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['p', 'old']);
    await userEvent.click(box(/Old logo/));
    for (const name of [/New logo/, /Old logo/]) expect(box(name)).not.toBeChecked();
  });

  it('are ticked afresh in another conversation', async () => {
    const page = await openSaved([BRAND, LOGO]);
    await userEvent.click(box(/Brand/));
    expect(box(/Brand/)).not.toBeChecked();
    page.rerender(<Form start={{}} conversationId="other" />);
    await waitFor(() => expect(api.getPlannerConversation).toHaveBeenLastCalledWith('other'));
    expect(await screen.findByRole('checkbox', { name: /Brand/ })).toBeChecked();
  });

  it('keep to one logo with "Select all"', async () => {
    render(<Form start={{}} conversationId={null} />);
    await userEvent.type(screen.getByLabelText('What the agent should do'), 'Posts{Enter}');
    await act(async () => {
      planner(plannerEvent('awaiting_tool_selection', {
        message: 'Which logo?', recommended_tools: [], recommended_artifacts: [BRAND, LOGO, { ...LOGO, id: 'old', name: 'Old logo' }],
      }));
      planner({ type: 'done' });
    });
    await userEvent.click(box(/Old logo/));
    await userEvent.click(box(/Brand/));
    await press('Select all');
    expect(box(/Brand/)).toBeChecked();
    expect(box(/Old logo/)).toBeChecked();
    expect(box(/New logo/)).not.toBeChecked();
    await press('Clear all');
    await press('Select all');
    expect(box(/New logo/)).toBeChecked();
    expect(box(/Old logo/)).not.toBeChecked();
  });

  it('that were deleted since are not added', async () => {
    await openSaved([{ ...BRAND, id: 'gone', name: 'Gone' }], ['h']);
    await press('Use this prompt');
    expect(config.template_ids).toEqual(['h']);
    expect(said()).toMatch(/No longer stored: Gone\./);
  });

  it('bring no logo when it is not known whether the agent has one', async () => {
    vi.mocked(listTemplates).mockRejectedValue(new Error('offline'));
    await openSaved([BRAND, LOGO], ['old']);
    await press('Use this prompt');
    await waitFor(() => expect(config.template_ids).toEqual(['old', 'p']));
    expect(said()).toMatch(/Could not check whether the agent has a logo, so 'New logo' was not added\./);
  });

  it.each([undefined, null, []])('are not shown and change nothing when there are none (%s)', async (none) => {
    await openSaved(none);
    expect(screen.queryByText(/Artifacts/)).not.toBeInTheDocument();
    await press('Use this prompt');
    expect(config.prompt).toBeTruthy();
    expect(config).not.toHaveProperty('template_ids');
    expect(listTemplates).not.toHaveBeenCalled();
  });
});
