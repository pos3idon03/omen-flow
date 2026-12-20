import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import AgentConfigTabs from '../components/agents/AgentConfigTabs';
import WorkflowNodeConfigTabs from '../components/editor/WorkflowNodeConfigTabs';
import apiClient from '../api/client';
import { listSkills } from '../api/skills';
import { useSkillStore } from '../stores/skillStore';
import { useToolStore } from '../stores/toolStore';
import type { SkillSummary } from '../types/skill';
import { asRole } from './asRole';

vi.mock('../api/skills', () => ({ listSkills: vi.fn() }));

const skill = (id: string, name: string, required_tools: string[] = []): SkillSummary => ({
  id, name, description: `About ${name}.`, source: 'editor', required_tools, has_scripts: false,
});
const SKILLS = [skill('k1', 'web-research', ['tavily_search']), skill('k2', 'weekly-report')];

const onConfigChange = vi.fn();
const FIELDS = {
  name: 'N', description: '', onNameChange: vi.fn(), onDescriptionChange: vi.fn(),
  onConfigChange, onSave: vi.fn(), saving: false,
};
const FORMS = {
  agent: (config: Record<string, unknown>) => <AgentConfigTabs {...FIELDS} config={config} />,
  node: (config: Record<string, unknown>) => (
    <WorkflowNodeConfigTabs
      {...FIELDS} config={config} mode="edit" nodeType="agent" departmentId="" onDepartmentChange={vi.fn()}
    />
  ),
};

beforeEach(() => {
  vi.clearAllMocks();
  asRole('Builder');
  vi.spyOn(apiClient, 'get').mockRejectedValue(new Error('offline'));
  vi.mocked(listSkills).mockResolvedValue({ skills: SKILLS, total: 2 });
  useSkillStore.setState(useSkillStore.getInitialState(), true);
  useToolStore.setState({ tools: [], fetchTools: vi.fn().mockResolvedValue(undefined) });
});

describe.each(['agent', 'node'] as const)('skills from the library in the %s form', (form) => {
  async function open(config: Record<string, unknown>) {
    const user = userEvent.setup();
    render(<MemoryRouter>{FORMS[form](config)}</MemoryRouter>);
    await user.click(screen.getByRole('button', { name: 'Skills' }));
    await screen.findByText('web-research');
    return user;
  }

  it('lists every skill with its description and the tools it names', async () => {
    await open({});
    expect(screen.getByText('Skills from the library')).toBeInTheDocument();
    expect(screen.getByText('About web-research.')).toBeInTheDocument();
    expect(screen.getByText(/Names tools: tavily_search/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /web-research/ })).not.toBeChecked();
  });

  it('adds a skill to the agent', async () => {
    const user = await open({ skills: ['t1'] });
    await user.click(screen.getByRole('checkbox', { name: /weekly-report/ }));
    expect(onConfigChange).toHaveBeenLastCalledWith(expect.objectContaining({ skills: ['t1'], library_skills: ['k2'] }));
  });

  it('takes a skill away and keeps the ids of skills that are no longer in the library', async () => {
    const user = await open({ library_skills: ['gone', 'k1', 'k2'] });
    expect(screen.getByRole('checkbox', { name: /web-research/ })).toBeChecked();
    await user.click(screen.getByRole('checkbox', { name: /web-research/ }));
    expect(onConfigChange).toHaveBeenLastCalledWith(expect.objectContaining({ library_skills: ['gone', 'k2'] }));
  });

  it('points to the Skills page when the library is empty', async () => {
    vi.mocked(listSkills).mockResolvedValue({ skills: [], total: 0 });
    const user = userEvent.setup();
    render(<MemoryRouter>{FORMS[form]({})}</MemoryRouter>);
    await user.click(screen.getByRole('button', { name: 'Skills' }));
    expect(await screen.findByText(/No skills in the library yet/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Skills page' })).toHaveAttribute('href', '/skills');
  });
});
