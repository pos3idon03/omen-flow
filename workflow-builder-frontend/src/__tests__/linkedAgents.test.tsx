import { useState } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentSelectorModal from '../components/modals/AgentSelectorModal';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import { askFirst } from '../components/shared/askFirst';
import { listVersions } from '../api/versions';
import { useAgentStore } from '../stores/agentStore';
import { asCopy } from '../utils/agentLink';
import { asRole } from './asRole';

vi.mock('../api/client');
vi.mock('../api/versions');
vi.mock('../components/shared/askFirst');

const AGENTS = [{ id: 'a', name: 'Mailer', description: '', config: {} }, { id: 'b', name: 'Writer', description: '', config: {} }];
const PROMPT = { role: 'Clerk', task: 'Answer.', constraints: '', structure: '', examples: '' };
const version = (sha: string) => ({ sha, short_sha: sha, message: '', author: 'ana', timestamp: '2026-01-01T00:00:00Z' });
let config: Record<string, unknown>;

function Step({ start }: { start: Record<string, unknown> }) {
  const [own, setOwn] = useState(start);
  config = own;
  return (
    <MemoryRouter>
      <WorkflowNodeConfigTabs
        mode="edit" nodeType="agent" name="Reply" description="" config={own} onNameChange={vi.fn()}
        onDescriptionChange={vi.fn()} onConfigChange={setOwn} onSave={vi.fn()} saving={false}
      />
    </MemoryRouter>
  );
}
const agentField = () => screen.getByLabelText('Shared agent');
const saved = (more = {}, link = {}) => ({ agent_link: { agent_id: 'a', version: null, ...link }, position: { x: 1, y: 1 }, prompt: PROMPT, ...more });

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  useAgentStore.setState({ agents: AGENTS as never, loading: false, error: null, fetchAgents: vi.fn() });
  vi.mocked(listVersions).mockResolvedValue({ versions: [version('new'), version('old')], total: 2 });
});

describe('a step with a shared agent', () => {
  it('asks before the settings of the step are replaced, and keeps its place', async () => {
    const user = userEvent.setup();
    render(<Step start={{ prompt: PROMPT, position: { x: 1, y: 1 } }} />);
    vi.mocked(askFirst).mockResolvedValue(false);
    await user.selectOptions(agentField(), 'a');
    expect(config).toHaveProperty('prompt');
    vi.mocked(askFirst).mockResolvedValue(true);
    await user.selectOptions(agentField(), 'a');
    await waitFor(() => expect(config).toEqual({ agent_link: { agent_id: 'a', version: null }, position: { x: 1, y: 1 } }));
  });

  it('shows no field that the agent decides', () => {
    render(<Step start={saved()} />);
    expect(screen.getByRole('button', { name: 'General' })).toBeInTheDocument();
    for (const name of ['LLM', 'Prompt', 'Skills', 'Knowledge', 'Config']) expect(screen.queryByRole('button', { name })).toBeNull();
  });

  it('stays on a version, and says when there is a newer one', async () => {
    const user = userEvent.setup();
    render(<Step start={saved()} />);
    await screen.findByRole('option', { name: /Version old/ });
    await user.selectOptions(screen.getByLabelText('Version'), 'old');
    expect(config.agent_link).toEqual({ agent_id: 'a', version: 'old' });
    expect(screen.getByRole('status')).toHaveTextContent('newer version');
    await user.click(screen.getByRole('button', { name: 'Take the newest' }));
    expect(config.agent_link).toEqual({ agent_id: 'a', version: 'new' });
    expect(screen.getByRole('status')).toHaveTextContent('stays on this version');
  });

  it('becomes a copy that does the same', async () => {
    const user = userEvent.setup();
    render(<Step start={saved()} />);
    await user.type(screen.getByLabelText('Instructions only for this step'), 'Be short.');
    await user.selectOptions(agentField(), '');
    expect(config).toEqual({ position: { x: 1, y: 1 }, prompt: { ...PROMPT, task: 'Answer.\n\n## Only for this step\nBe short.' } });
    expect(asCopy(saved({ prompt: config.prompt, step_instructions: '' })).prompt).toEqual(PROMPT);
  });

  it('is no copy before the server gave it the settings of the agent', () => {
    render(<Step start={{ agent_link: { agent_id: 'a', version: null } }} />);
    expect(screen.queryByRole('option', { name: /None/ })).toBeNull();
  });

  it('says that its agent was deleted', () => {
    render(<Step start={saved({}, { agent_id: 'gone', missing: true })} />);
    expect(screen.getByRole('alert')).toHaveTextContent('cannot run');
  });

  it('is only shown to those who may not build', () => {
    asRole('Viewer');
    render(<Step start={saved()} />);
    expect(agentField()).toBeDisabled();
    expect(screen.getByLabelText('Version')).toBeDisabled();
  });
});

it('a new step shares the agent, or copies it when asked', async () => {
  const user = userEvent.setup();
  const select = vi.fn();
  render(<AgentSelectorModal open onClose={vi.fn()} onSelectExisting={select} onCreateNew={vi.fn()} />);
  await user.selectOptions(screen.getByRole('combobox'), 'a');
  await user.click(screen.getByRole('button', { name: 'Add Node' }));
  await user.click(screen.getByRole('radio', { name: /Make a copy/ }));
  await user.click(screen.getByRole('button', { name: 'Add Node' }));
  expect(select.mock.calls.map(([agent, isLinked]) => [agent.id, isLinked])).toEqual([['a', true], ['a', false]]);
});
