import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import apiClient from '../api/client';
import PromptsPage from '../pages/PromptsPage';
import SkillsPage from '../pages/SkillsPage';
import { usePromptStore } from '../stores/promptStore';
import { useSkillStore } from '../stores/skillStore';
import { asRole } from './asRole';

const deleted = vi.fn();
const step = (id: string, name: string, state: string | null) => ({ id, name, state, workflow_id: 'w1', workflow_name: 'Posts' });
const uses = (state: string | null) => ({ agents: [{ id: 'a1', name: 'Ann', state }], steps: [step('n1', 'Write', state), step('n2', 'Check', null)] });

beforeEach(() => {
  vi.clearAllMocks();
  usePromptStore.setState({
    prompts: [{ id: 'p1', name: 'Mail', role: '', task: '', constraints: '', structure: '', examples: '' }],
    loading: false, fetchPrompts: vi.fn(), deletePrompt: deleted,
  });
  useSkillStore.setState({
    skills: [{ id: 's1', name: 'mail', description: 'D', source: 'editor', required_tools: [], has_scripts: false }],
    loading: false, fetchSkills: vi.fn(), deleteSkill: deleted,
  });
});

describe.each([
  { page: <PromptsPage />, path: '/prompts/p1/uses', state: 'behind', remove: 'Delete prompt', then: 'They keep their text.' },
  { page: <SkillsPage />, path: '/skills/s1/uses', state: null, remove: 'Delete skill', then: 'They go on without it.' },
])('who uses it: $path', ({ page, path, state, remove, then }) => {
  it('is shown to everyone, with links', async () => {
    asRole('Viewer');
    const get = vi.spyOn(apiClient, 'get').mockResolvedValue({ data: uses(state) });
    render(<MemoryRouter>{page}</MemoryRouter>);
    await userEvent.click(screen.getByTitle('Used by'));
    expect(await screen.findByRole('link', { name: 'Ann' })).toHaveAttribute('href', '/agents/a1');
    expect(screen.getByRole('link', { name: 'Posts: Write' })).toHaveAttribute('href', '/workflows/w1/nodes/n1');
    expect(screen.queryAllByText('Older version')).toHaveLength(state ? 2 : 0);
    expect(get).toHaveBeenCalledWith(path);
  });

  it('is said when nobody does, and an error is no "nobody"', async () => {
    asRole('Builder');
    const get = vi.spyOn(apiClient, 'get').mockResolvedValueOnce({ data: { agents: [], steps: [] } });
    render(<MemoryRouter>{page}</MemoryRouter>);
    await userEvent.click(screen.getByTitle('Used by'));
    expect(await screen.findByText('No agent and no workflow uses it.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    get.mockRejectedValueOnce(new Error('offline'));
    await userEvent.click(screen.getByTitle('Used by'));
    expect(await screen.findByRole('alert')).toHaveTextContent('offline');
    expect(screen.queryByText('No agent and no workflow uses it.')).toBeNull();
  });

  it('is named before it is deleted', async () => {
    asRole('Builder');
    vi.spyOn(apiClient, 'get').mockResolvedValue({ data: uses(state) });
    render(<MemoryRouter>{page}</MemoryRouter>);
    await userEvent.click(screen.getByTitle(remove));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent(`Used by the agent 'Ann' and by the workflow 'Posts'. ${then}`);
    expect(deleted).not.toHaveBeenCalled();
    await userEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
    expect(deleted).toHaveBeenCalled();
  });
});
